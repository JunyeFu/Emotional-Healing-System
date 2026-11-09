"""Connection recovery is preview-only and never joins recording segments."""
import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace

import pytest

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
sys.path.insert(0, str(ROOT.parent))

from bigrun.driver import BigRunDriver
from test_bigrun_connection import Client, Recorder


def test_old_windows_link_must_clear_before_return(monkeypatch):
    from unittest.mock import AsyncMock
    from bigrun import connector

    probe = AsyncMock(side_effect=[True, True, False])
    sleep = AsyncMock()
    monkeypatch.setattr(connector, "windows_target_connected", probe)
    monkeypatch.setattr(connector.asyncio, "sleep", sleep)
    asyncio.run(connector.wait_for_release("test"))
    assert probe.await_count == 3 and sleep.await_count == 2


def test_desktop_ectri_startup_capture_vector(monkeypatch):
    from datetime import datetime
    import bigrun.driver as module
    from bigrun.driver import STANDARD_NOTIFY
    from bigrun.protocol import NOTIFY_UUID

    async def run():
        order = []
        stopped = []
        delays = []
        async def sleep(seconds):
            delays.append(seconds)
        class Clock(datetime):
            @classmethod
            def now(cls):
                return cls(2026, 11, 2, 22, 48, 34)
        monkeypatch.setattr(module, "datetime", Clock)
        monkeypatch.setattr(module.asyncio, "sleep", sleep)
        class DesktopClient(Client):
            async def start_notify(self, char, callback):
                order.append(char)
                await super().start_notify(char, callback)
            async def stop_notify(self, char):
                stopped.append(char)
        driver = BigRunDriver("test", Recorder(), client_factory=DesktopClient, desktop_profile=True)
        await driver.connect()
        driver.standard_rx = [char for _, char in STANDARD_NOTIFY]
        await driver.start_streaming()
        assert order == [*driver.standard_rx, NOTIFY_UUID]
        assert delays == [.5, .5, 1.]
        # Phone capture 224527 frames 1018..1046, with zero padding on wire.
        prefixes = "fc002611022248340155 fc0f05 fc0f06 fc0f6402 fc4206 fc4201 fc420b fc0f60 fc0f62 fc0f61 fc14040001 fc0f65 fc2e02 fc0f91 fc0f89 fc5600"
        assert driver.client.writes == [bytes.fromhex(h).ljust(20, b"\0") for h in prefixes.split()]
        await driver.stop()
        assert stopped == list(reversed(order))
    asyncio.run(run())


@pytest.mark.parametrize("props,response", [(["write", "write-without-response"], False),
                                             (["write"], True)])
def test_efe1_transport(props, response):
    from unittest.mock import AsyncMock

    async def run():
        driver = BigRunDriver("test", Recorder())
        driver.tx = SimpleNamespace(properties=props)
        driver.failure = asyncio.get_running_loop().create_future()
        driver.client = SimpleNamespace(write_gatt_char=AsyncMock())
        await driver._write(b"test")
        driver.client.write_gatt_char.assert_awaited_once_with(driver.tx, b"test", response=response)

    asyncio.run(run())


def test_selected_ble_device_does_not_trigger_a_second_scan(monkeypatch):
    import bleak

    device = SimpleNamespace(address="test", name="BRT-test")

    async def unexpected(*args, **kwargs):
        pytest.fail("Do not discard the device just discovered by the connector")

    monkeypatch.setattr(bleak.BleakScanner, "find_device_by_address", unexpected)
    from bigrun.protocol import NOTIFY_UUID, WRITE_UUID
    from bigrun.driver import SERVICE_UUID, private_endpoints
    chars = {NOTIFY_UUID: SimpleNamespace(properties=["notify"]),
             WRITE_UUID: SimpleNamespace(properties=["write"])}
    service = SimpleNamespace(get_characteristic=chars.get)
    services = SimpleNamespace(get_service={SERVICE_UUID: service}.get)
    class WinClient(Client):
        mtu_size = 64
    WinClient.services = services
    monkeypatch.setattr(bleak, "BleakClient", WinClient)

    async def run():
        snapshots = []
        recorder = Recorder()
        recorder.gatt_snapshot = lambda s, mtu: snapshots.append((s, mtu))
        driver = BigRunDriver(device.address, recorder, ble_device=device)
        await driver.connect()
        assert snapshots == [(services, 64)]
        assert driver.rx is chars.pop(NOTIFY_UUID)
        with pytest.raises(ConnectionError, match="EFE3"):
            private_endpoints(services)
        with pytest.raises(ConnectionError, match="EFE0"):
            private_endpoints(SimpleNamespace(get_service={}.get))
        assert driver.client.is_connected
        await driver.stop()

    asyncio.run(run())


@pytest.mark.skipif(sys.platform != "win32", reason="WinRT backend selection")
def test_desktop_uses_full_primary_discovery_and_observed_random_address(monkeypatch):
    import bleak
    from unittest.mock import AsyncMock
    from winrt.windows.devices.bluetooth import BluetoothAddressType
    from bigrun.driver import SERVICE_UUID
    from bigrun.winrt_profile import EctriWinRTClient
    from bigrun.protocol import NOTIFY_UUID, WRITE_UUID

    adv = SimpleNamespace(bluetooth_address_type=BluetoothAddressType.RANDOM)
    device = SimpleNamespace(address="synthetic", details=SimpleNamespace(adv=adv))
    endpoints = {NOTIFY_UUID: SimpleNamespace(properties=["notify"]),
                 WRITE_UUID: SimpleNamespace(properties=["write-without-response"])}
    service = SimpleNamespace(get_characteristic=endpoints.get)
    def factory(target, **options):
        assert target is device and options["backend"] is EctriWinRTClient
        assert "services" not in options
        assert options["winrt"] == {"address_type": "random", "use_cached_services": False}
        return SimpleNamespace(connect=AsyncMock(), disconnect=AsyncMock(), is_connected=True,
                               services=SimpleNamespace(get_service={SERVICE_UUID: service}.get), mtu_size=23)
    monkeypatch.setattr(bleak, "BleakClient", factory)
    driver = BigRunDriver(device.address, Recorder(), ble_device=device, desktop_profile=True)
    async def run():
        assert await driver.connect()
        await driver.stop()
    asyncio.run(run())


def setup_connector(monkeypatch, tmp_path, client_type):
    import bigrun.driver as driver_module
    monkeypatch.setattr(driver_module, "ECTRI_READY_DELAY", 0)
    from bigrun import connector as module
    from bigrun.recording import CandidateRecording
    import bleak

    device = SimpleNamespace(address="test", name="BRT-test")
    rescans = []

    async def find(address, **kwargs):
        rescans.append(address)
        return device

    monkeypatch.setattr(bleak.BleakScanner, "find_device_by_address", find)
    async def no_windows_devices():
        return []

    monkeypatch.setattr(module, "windows_devices", no_windows_devices)
    async def not_connected(address):
        return False
    monkeypatch.setattr(module, "windows_target_connected", not_connected)
    monkeypatch.setattr(module, "RETRY_DELAY", .001)
    monkeypatch.setattr(module, "POLL_SECONDS", .005)
    monkeypatch.setattr(module, "CandidateRecording", lambda root, sid, source, settings:
                        CandidateRecording(root, sid, "replay", settings))
    monkeypatch.setattr(module, "BigRunDriver", lambda *a, **kw:
                        BigRunDriver(*a, **kw, client_factory=client_type))
    events = []
    connector = module.PreviewConnector(tmp_path, events.append)
    return module, connector, device, events, rescans


def test_disconnect_recovers_into_a_new_archive_and_stops_manually(monkeypatch, tmp_path):
    from bigrun.recording import open_recording

    class DropClient(Client):
        instances = []

        async def start_notify(self, uuid, callback):
            await super().start_notify(uuid, callback)
            self.instances.append(self)

        async def write_gatt_char(self, uuid, data, **kwargs):
            await super().write_gatt_char(uuid, data, **kwargs)
            if data[:5] == bytes.fromhex("fc14040001"):
                self.callback(None, bytes.fromhex("140600001cdd0000000000000000000000000000"))
                if len(self.instances) == 1:
                    asyncio.get_running_loop().call_later(.02, self.drop)

        def drop(self):
            self.is_connected = False
            self.disconnected(self)

    _, connector, device, events, rescans = setup_connector(monkeypatch, tmp_path, DropClient)

    async def run():
        task = asyncio.create_task(connector.run(device, td=False, reconnect=True))
        while len(DropClient.instances) < 2:
            await asyncio.sleep(.005)
        await asyncio.sleep(.02)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(run(), 2))
    segments = list((tmp_path / "sessions").iterdir())
    assert len(segments) == 2
    assert rescans == ["test"]
    assert any(e.get("phase") == "retry_wait" for e in events)
    assert all(open_recording(p).verify().valid for p in segments)
    import json
    log, = (tmp_path / "connector-logs").glob("*.jsonl")
    rows = [json.loads(line) for line in log.read_text(encoding="utf-8").splitlines()]
    starts = [row for row in rows if row["event"] == "segment_created"]
    assert [row["attempt"] for row in starts] == [1, 2]
    assert [r["attempt"] for r in rows if r["event"] == "first_stream_packet"] == [1, 2]
    assert any(r["event"] == "recovery_advertisement" and r["found"] and r["attempt"] == 2
               for r in rows)
    assert {row["archive"] for row in starts} == {p.name for p in segments}
    assert any(row["event"] == "segment_ended" and row["last_data_ns"] for row in rows)
    assert not any(c.is_connected for c in DropClient.instances)
    assert events[-1]["type"] == "ended"


def test_no_reconnect_when_disabled(monkeypatch, tmp_path):
    class Unreachable(Client):
        async def connect(self):
            raise ConnectionError("GATT Unreachable")

    _, connector, device, events, rescans = setup_connector(monkeypatch, tmp_path, Unreachable)
    asyncio.run(connector.run(device, td=False, reconnect=False))
    assert not rescans
    assert len(list((tmp_path / "sessions").iterdir())) == 1
    assert any("GATT Unreachable" in e.get("error", "") for e in events)


def test_stable_data_renews_budget_but_connection_alone_does_not(monkeypatch, tmp_path):
    from unittest.mock import AsyncMock
    import json

    class Cycle(Client):
        n = 0
        async def connect(self):
            type(self).n += 1
            if self.n != 2:
                raise TimeoutError("connect timeout")
            await super().connect()

        async def write_gatt_char(self, uuid, data, **kwargs):
            await super().write_gatt_char(uuid, data, **kwargs)
            if data.startswith(bytes.fromhex("fc14040001")):
                raw = bytes.fromhex("140600001cdd") + bytes(14)
                self.callback(None, raw)
                loop = asyncio.get_running_loop()
                loop.call_later(.02, self.callback, None, raw)
                loop.call_later(.04, self.disconnected, self)

    module, connector, dev, events, _ = setup_connector(monkeypatch, tmp_path, Cycle)
    monkeypatch.setattr(module, "MAX_RETRIES", 1)
    monkeypatch.setattr(module, "STABLE_SECONDS", .01)
    held = AsyncMock(side_effect=[True, False])
    wait = AsyncMock()
    monkeypatch.setattr(module, "windows_target_connected", held)
    monkeypatch.setattr(module, "wait_for_release", wait)
    asyncio.run(connector.run(dev, td=False))
    rows = [json.loads(s) for s in next((tmp_path/"connector-logs").glob("*.jsonl")).read_text(
        encoding="utf8").splitlines()]
    assert [r["attempt"] for r in rows if r["event"] == "segment_created"] == [1, 2, 3]
    assert [r["previous"] for r in rows if r["event"] == "retry_budget_reset"] == [1]
    if sys.platform == "win32":
        wait.assert_awaited_once_with(dev.address)
        assert held.await_count == 2


def test_missing_advertisement_has_a_bounded_recovery_budget(monkeypatch, tmp_path):
    import bleak

    class Unreachable(Client):
        async def connect(self):
            raise ConnectionError("GATT Unreachable")

    module, connector, device, events, _ = setup_connector(monkeypatch, tmp_path, Unreachable)

    async def missing(address, **kwargs):
        return None

    monkeypatch.setattr(bleak.BleakScanner, "find_device_by_address", missing)
    monkeypatch.setattr(module, "MAX_RETRIES", 2)
    asyncio.run(connector.run(device, td=False, reconnect=True))
    assert sum(e.get("phase") == "retry_wait" for e in events) == 2
    assert any(e.get("phase") == "failed" for e in events)


def test_data_stall_is_not_reported_as_receiving(monkeypatch, tmp_path):
    module, connector, device, events, _ = setup_connector(monkeypatch, tmp_path, Client)
    monkeypatch.setattr(module, "STALL_SECONDS", .02)
    asyncio.run(connector.run(device, td=False, reconnect=False))
    assert any("DATA_STALLED" in e.get("error", "") for e in events)
    assert not any(e.get("phase") == "receiving" for e in events)


def test_storage_error_is_fatal_not_a_bluetooth_retry(monkeypatch, tmp_path):
    module, connector, device, events, rescans = setup_connector(monkeypatch, tmp_path, Client)

    def disk_full(*args):
        raise OSError("disk full")

    monkeypatch.setattr(module, "CandidateRecording", disk_full)
    asyncio.run(connector.run(device, td=False, reconnect=True))
    assert not rescans
    assert any(e.get("phase") == "failed" and "disk full" in e.get("error", "") for e in events)


def test_cancelling_retry_wait_does_not_reconnect(monkeypatch, tmp_path):
    class Unreachable(Client):
        async def connect(self):
            raise ConnectionError("unreachable")

    module, connector, device, events, rescans = setup_connector(monkeypatch, tmp_path, Unreachable)
    monkeypatch.setattr(module, "RETRY_DELAY", 30)

    async def run():
        task = asyncio.create_task(connector.run(device, td=False, reconnect=True))
        while not any(e.get("phase") == "retry_wait" for e in events):
            await asyncio.sleep(.005)
        task.cancel()
        with pytest.raises(asyncio.CancelledError):
            await task

    asyncio.run(asyncio.wait_for(run(), 2))
    assert not rescans
    assert events[-1]["type"] == "ended"


def test_callback_disk_error_during_initialization_is_not_retried(monkeypatch, tmp_path):
    class WriteFailure(Client):
        async def start_notify(self, uuid, callback):
            await super().start_notify(uuid, callback)
            self.callback(None, bytes.fromhex("140600001cdd0000000000000000000000000000"))

    module, connector, device, events, rescans = setup_connector(monkeypatch, tmp_path, WriteFailure)
    original = module.CandidateRecording

    def make_recording(*args):
        recording = original(*args)

        def fail(*args):
            raise OSError("disk full on notification")

        recording.record = fail
        return recording

    monkeypatch.setattr(module, "CandidateRecording", make_recording)
    asyncio.run(connector.run(device, td=False, reconnect=True))
    assert not rescans
    assert any("disk full on notification" in e.get("error", "") for e in events)


def test_discovery_includes_windows_belt_without_an_advertisement(monkeypatch):
    from bigrun import connector as module
    from bleak.backends.device import BLEDevice

    device = BLEDevice("C2:22:61:0B:C5:C7", "BRT08898", None)

    async def windows():
        return [module.DeviceCandidate(device, connected=False, paired=True)]

    async def scan(**kwargs):
        return {}

    monkeypatch.setattr(module, "windows_devices", windows)
    monkeypatch.setattr(module.BleakScanner, "discover", scan)
    candidates = asyncio.run(module.discover())
    assert len(candidates) == 1
    assert candidates[0].device is device
    assert candidates[0].paired and candidates[0].connected is False
    assert candidates[0].advertising is False
    assert candidates[0].rssi is None


def test_discovery_merges_sources_and_keeps_live_rssi(monkeypatch):
    from bigrun import connector as module
    from bleak.backends.device import BLEDevice

    known = BLEDevice("C2:22:61:0B:C5:C7", "BRT08898", None)
    advertised = BLEDevice(known.address, known.name, object())

    async def windows():
        return [module.DeviceCandidate(known, connected=True, paired=True)]

    async def scan(**kwargs):
        return {known.address: (advertised, SimpleNamespace(local_name=None, rssi=-56, service_uuids=[]))}

    monkeypatch.setattr(module, "windows_devices", windows)
    monkeypatch.setattr(module.BleakScanner, "discover", scan)
    candidates = asyncio.run(module.discover())
    assert len(candidates) == 1
    assert candidates[0].device is advertised
    assert candidates[0].rssi == -56
    assert candidates[0].connected is True and candidates[0].advertising


def test_discovery_does_not_drop_known_address_or_name_due_to_advertising_name(monkeypatch):
    from bigrun import connector as module
    from bleak.backends.device import BLEDevice

    known = BLEDevice("C2:22:61:0B:C5:C7", "BRT08898", None)
    broadcast = BLEDevice(known.address, None, object())
    named = BLEDevice("C2:22:61:00:00:01", "BRT-other", object())
    private = BLEDevice("C2:22:61:00:00:02", None, object())
    other = BLEDevice("C2:22:61:00:00:03", "unrelated", object())

    async def windows():
        return [module.DeviceCandidate(known, connected=False, paired=True)]

    async def scan(**kwargs):
        return {d.address: (d, SimpleNamespace(local_name="BLE", rssi=-60,
                service_uuids=[module.SCAN_UUID] if d is private else []))
                for d in (broadcast, named, private, other)}

    monkeypatch.setattr(module, "windows_devices", windows)
    monkeypatch.setattr(module.BleakScanner, "discover", scan)
    results = asyncio.run(module.discover())
    assert {r.device.address for r in results} == {known.address, named.address, private.address}


@pytest.mark.parametrize("live", [False, True])
def test_recovery_requires_target_advertisement_even_if_windows_lists_connected(monkeypatch, live):
    from bigrun import connector as module
    from bleak.backends.device import BLEDevice

    device = BLEDevice("C2:22:61:0B:C5:C7", "BRT08898", None)

    async def windows():
        return [module.DeviceCandidate(device, connected=True, paired=True)]

    advertised = BLEDevice(device.address, None, object()) if live else None

    async def scan(address, **kwargs):
        assert address.upper() == device.address
        return advertised

    monkeypatch.setattr(module, "windows_devices", windows)
    monkeypatch.setattr(module.BleakScanner, "find_device_by_address", scan)
    assert asyncio.run(module.resolve_device(device.address.lower())) is advertised


@pytest.mark.skipif(sys.platform != "win32", reason="Windows named mutex")
def test_single_instance_prevents_duplicate_connectors_and_releases(monkeypatch):
    from bigrun import desktop
    from uuid import uuid4

    monkeypatch.setattr(desktop, "INSTANCE_NAME", "Local\\SRP.BigRunConnector.test." + uuid4().hex)
    with desktop.single_instance() as first:
        assert first
        with desktop.single_instance() as second:
            assert not second
    with desktop.single_instance() as reopened:
        assert reopened


def test_windows_only_row_does_not_invent_online_state_or_rssi():
    from bleak.backends.device import BLEDevice
    from bigrun.connector import DeviceCandidate
    from bigrun.desktop import device_row

    entry = DeviceCandidate(BLEDevice("C2:22:61:0B:C5:C7", "BRT08898", None),
                            connected=False, paired=True)
    row = device_row(entry)
    assert row[2:] == ("Windows记录", "已配对 / 未连接", "--")


def test_advertisement_only_row_does_not_claim_windows_connection():
    from bleak.backends.device import BLEDevice
    from bigrun.connector import DeviceCandidate
    from bigrun.desktop import device_row

    entry = DeviceCandidate(BLEDevice("C2:22:61:0B:C5:C7", None, None), -70, advertising=True)
    row = device_row(entry)
    assert row[0] == "未命名协议候选"
    assert row[2:] == ("BLE广播", "未查询", -70)
