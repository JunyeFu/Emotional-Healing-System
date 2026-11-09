"""Desktop connector's real-only preview; recovery never resumes an experiment."""
import asyncio
from collections import deque
from dataclasses import dataclass
from datetime import datetime, timezone
import json
from pathlib import Path
import platform
import sys
import time
from uuid import uuid4

from bleak import BleakScanner
from bleak.backends.device import BLEDevice
from bleak.exc import BleakError

from .driver import BigRunDriver, PrivateServiceMissing, SERVICE_UUID
from .recording import CandidateRecording
from .td_stream import TDPublisher

POLL_SECONDS = .5
STALL_SECONDS = 8
RETRY_DELAY = 3
MAX_RETRIES = 5
STABLE_SECONDS = 30
SCAN_UUID = "0000efe0-0000-1000-8000-00805f9b34fb"


class LinkLost(ConnectionError):
    pass


async def windows_target_connected(address):
    from winrt.windows.devices.bluetooth import BluetoothLEDevice
    from winrt.windows.devices.enumeration import DeviceInformation

    selector = (BluetoothLEDevice.get_device_selector()
                + ' AND System.Devices.Aep.DeviceAddress:="' + address + '"'
                + ' AND System.Devices.Aep.IsConnected:=System.StructuredQueryType.Boolean#True')
    return bool(await DeviceInformation.find_all_async_aqs_filter(selector))


async def wait_for_release(address):
    try:
        async with asyncio.timeout(125):
            while await windows_target_connected(address):
                await asyncio.sleep(2)
    except TimeoutError as exc:
        raise TimeoutError("Windows 尚未确认旧连接释放，已停止重试") from exc


@dataclass(frozen=True)
class DeviceCandidate:
    device: BLEDevice
    rssi: int | None = None
    advertising: bool = False
    connected: bool | None = None
    paired: bool | None = None


def bigrun_name(name):
    return bool(name and name.casefold().startswith(("brt", "bigrun")))


async def windows_devices():
    if sys.platform != "win32":
        return []
    from winrt.windows.devices.bluetooth import BluetoothLEDevice, BluetoothConnectionStatus
    from winrt.windows.devices.enumeration import DeviceInformation

    infos = await DeviceInformation.find_all_async_aqs_filter(BluetoothLEDevice.get_device_selector())
    devices = []
    for info in infos:
        if not bigrun_name(info.name):
            continue
        native = await BluetoothLEDevice.from_id_async(info.id)
        if native is None:
            continue
        try:
            address = ":".join(f"{native.bluetooth_address:012X}"[i:i + 2] for i in range(0, 12, 2))
            # Bleak 3.0.2 WinRT consumes BLEDevice.address, not advertisement details.
            device = BLEDevice(address, native.name or info.name, None)
            devices.append(DeviceCandidate(device, connected=native.connection_status == BluetoothConnectionStatus.CONNECTED,
                                           paired=native.device_information.pairing.is_paired))
        finally:
            native.close()
    return devices


async def discover():
    candidates = {entry.device.address.upper(): entry for entry in await windows_devices()}
    advertisements = await BleakScanner.discover(timeout=8, return_adv=True)
    for device, adv in advertisements.values():
        key = device.address.upper()
        known = candidates.get(key)
        if (known or bigrun_name(adv.local_name) or bigrun_name(device.name)
                or any(uuid.lower() in (SCAN_UUID, SERVICE_UUID) for uuid in adv.service_uuids)):
            candidates[key] = DeviceCandidate(device, adv.rssi, advertising=True,
                                              connected=known.connected if known else None,
                                              paired=known.paired if known else None)
    return list(candidates.values())


async def resolve_device(address, observe=None):
    # Recovery must observe the target again, not reuse a Windows pairing entry.
    try:
        device = await BleakScanner.find_device_by_address(address, timeout=8)
    except (BleakError, OSError) as exc:
        raise LinkLost(f"recovery_scan: {type(exc).__name__}: {exc}") from exc
    if observe:
        observe("ble_scanner", "recovery_advertisement", found=device is not None)
    return device


class PreviewConnector:
    def __init__(self, root, emit, *, replay_client=None):
        self.root, self.emit = root, emit
        self.replay_client = replay_client

    def state(self, phase, **values):
        if self.log_file is not None:
            details = dict(values)
            if "attempt" in details:
                details["retry_number"] = details.pop("attempt")
            self.log("connector", phase, **details)
        self.emit(dict(type="state", phase=phase, **values))

    log_file = None

    def log(self, source, event, **values):
        row = dict(schema=1, utc=datetime.now(timezone.utc).isoformat(),
                   monotonic_ns=time.monotonic_ns(), attempt=self.attempt,
                   source=source, event=event, **values)
        try:
            self.log_file.write(json.dumps(row, ensure_ascii=False) + "\n")
            self.log_file.flush()
        except OSError as exc:
            self.log_file.close()
            self.log_file = None
            raise RuntimeError(f"CONNECTOR_LOG_WRITE_FAILED: {exc}") from exc

    async def run(self, device, *, td=True, reconnect=True, discovery=None):
        address = device.address
        retry = 0
        try:
            folder = Path(self.root) / "connector-logs"
            folder.mkdir(parents=True, exist_ok=True)
            self.attempt = 1
            self.log_file = (folder / (uuid4().hex + ".jsonl")).open("x", encoding="utf-8")
            self.log("host", "run_started", os=platform.system(), os_version=platform.version(),
                     python=platform.python_version(), target=device.name, address=address,
                     forward_td=td, reconnect=reconnect)
            if discovery is not None:
                self.log("discovery", "selected_scan_result", windows_connected=discovery.connected,
                         windows_paired=discovery.paired, advertised=discovery.advertising,
                         rssi_dbm=discovery.rssi)
            while True:
                self.stable_stream = False
                try:
                    if device is None:
                        self.state("wait_advertisement", attempt=retry)
                        device = await resolve_device(address, self.log)
                        if device is None:
                            raise LinkLost("BIGRUN_NOT_ADVERTISING")
                    await self._segment(device, td)
                except LinkLost as error:
                    if self.stable_stream and retry:
                        self.log("connector", "retry_budget_reset", previous=retry)
                        retry = 0
                    self.state("disconnected", error=str(error))
                    if not reconnect or retry >= MAX_RETRIES:
                        self.state("failed", error=str(error))
                        return
                    if sys.platform == "win32" and self.replay_client is None:
                        held = await windows_target_connected(address)
                        self.log("windows", "recovery_connection_state", connected=held)
                        if held:
                            self.state("wait_release")
                            await wait_for_release(address)
                            self.log("windows", "target_no_longer_listed_connected")
                    retry += 1
                    delay = min(RETRY_DELAY * 2 ** (retry - 1), 12)
                    self.state("retry_wait", attempt=retry, delay_s=delay, error=str(error))
                    await asyncio.sleep(delay)
                    self.attempt += 1
                    device = None
        except asyncio.CancelledError:
            self.state("stopped")
            raise
        except Exception as error:
            # The GUI is the error boundary. Storage/decoder failures must not retry BLE.
            self.state("failed", error=f"{type(error).__name__}: {error}")
        finally:
            if self.log_file is not None:
                self.log_file.close()
                self.log_file = None
            self.emit(dict(type="ended"))

    async def _segment(self, device, td):
        recording = CandidateRecording(self.root, "BIGRUN-" + uuid4().hex, "replay" if self.replay_client else "real",
                                       {"mode_requested": "observe", "entry": "desktop_connector"})
        publisher = None
        driver = None
        error = None
        latest = {}
        curves = {"ecg": deque(maxlen=360), "acc": deque(maxlen=180)}
        last_data_ns = None
        stable_since = None

        def packet_observer(packet, received_ns, source, proxy):
            nonlocal last_data_ns, stable_since
            if packet.samples and packet.kind in {"ecg", "rr", "hr", "acc"}:
                if last_data_ns is None:
                    self.log("receiver", "first_stream_packet", kind=packet.kind,
                             received_ns=received_ns)
                    self.emit(dict(type="first_packet", kind=packet.kind))
                if last_data_ns is None or received_ns - last_data_ns >= 3_000_000_000:
                    stable_since = received_ns
                if received_ns - stable_since >= STABLE_SECONDS * 1e9:
                    self.stable_stream = True
                last_data_ns = received_ns
                latest[packet.kind] = (received_ns, packet.samples[-1])
                if packet.kind == "ecg":
                    curves["ecg"].extend(packet.samples)
                elif packet.kind == "acc":
                    curves["acc"].extend(sample[2] for sample in packet.samples)
            if publisher:
                publisher.packet(packet, received_ns, source, proxy)

        snapshot = {}
        self.emit(dict(type="segment", archive=str(recording.path)))
        try:
            self.log("connector", "segment_created", archive=recording.path.name)
            if td:
                publisher = TDPublisher(recording, None, None, **({"replay": True} if self.replay_client else {}))
            driver = BigRunDriver(device.address, recording, mode="observe",
                                  ble_device=device, packet_observer=packet_observer, desktop_profile=True,
                                  discovery_observer=self.log, **({"client_factory": self.replay_client} if self.replay_client else {}))
            self.state("connect_gatt")
            try:
                await driver.connect()
                self.state("initialize")
                await driver.start_streaming()
            except (BleakError, OSError) as exc:
                if (driver.failure.done() and driver.failure.exception() is exc
                        and not isinstance(exc, ConnectionError)):
                    raise
                raise LinkLost(f"phase={driver.connection_phase}: {type(exc).__name__}: {exc}") from exc
            recording.connection_status(driver.connection_phase)
            begin = time.monotonic_ns()
            next_sample = begin
            while True:
                await asyncio.wait({driver.failure}, timeout=POLL_SECONDS)
                if driver.failure.done():
                    failure = driver.failure.exception()
                    if isinstance(failure, ConnectionError):
                        raise LinkLost(str(failure)) from failure
                    raise failure
                if not driver.is_connected:
                    raise LinkLost("BIGRUN_DISCONNECTED")
                now = time.monotonic_ns()
                age = (now - (last_data_ns if last_data_ns is not None else begin)) / 1e9
                if now >= next_sample:
                    self.log("receiver", "stream_status", gatt_connected=driver.is_connected,
                             counts=dict(recording.counts), last_data_ns=last_data_ns,
                             device_reported_config=dict(driver.config),
                             standard_notifications=dict(driver.standard_values))
                    next_sample = now + 5_000_000_000
                if age >= STALL_SECONDS:
                    raise LinkLost(f"DATA_STALLED: {age:.1f}s without HR/ECG/RR/ACC")
                phase = "receiving" if last_data_ns is not None and age < 3 else "waiting_for_data"
                fresh = {kind: value if now - stamp < 2_000_000_000 else None
                         for kind, (stamp, value) in latest.items()}
                snapshot = dict(connection_phase=phase, packet_counts=dict(recording.counts),
                                heart_rate_bpm=fresh.get("hr"),
                                heart_source="device_hr_packet" if fresh.get("hr") is not None else None,
                                respiration_proxy=None, respiration_status="UNCALIBRATED",
                                breath_phase="unknown", reported_config=dict(driver.config),
                                mode_readback_verified=False)
                self.emit(dict(type="telemetry", phase=phase, elapsed_s=(now - begin) / 1e9,
                               data_age_s=age if last_data_ns is not None else None,
                               latest=fresh, curves={k: list(v) for k, v in curves.items()}, **snapshot))
                if publisher:
                    publisher.status(driver, snapshot)
        except BaseException as exc:
            error = f"{type(exc).__name__}: {exc}" if not isinstance(exc, asyncio.CancelledError) else "MANUAL_STOP"
            recording.connection_status(driver.connection_phase if driver else "setup", error)
            if self.log_file is not None:
                self.log("receiver", "segment_ended", phase=driver.connection_phase if driver else "setup",
                         gatt_connected=driver.is_connected if driver else None,
                         last_data_ns=last_data_ns, counts=dict(recording.counts), error=error)
            raise
        finally:
            try:
                if driver:
                    try:
                        await driver.stop()
                    except (BleakError, OSError) as cleanup_error:
                        if error is None:
                            raise
                        # A drop during CCCD teardown must not replace the
                        # original link failure and bypass recovery.
                        self.log("winrt", "cleanup_failed", error=str(cleanup_error))
            finally:
                if driver and driver.failure and driver.failure.done() and not driver.failure.cancelled():
                    driver.failure.exception()
                try:
                    if publisher and driver:
                        publisher.status(driver, snapshot, error)
                finally:
                    if publisher:
                        publisher.close()
                    recording.close("ABORTED")
