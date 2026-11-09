"""ECTRI-style primary discovery on the existing Bleak 3.0.2 WinRT session."""
import asyncio

from bleak.assigned_numbers import gatt_char_props_to_strs
from bleak.backends.characteristic import BleakGATTCharacteristic
from bleak.backends.service import BleakGATTService, BleakGATTServiceCollection
from bleak.backends.winrt.client import BleakClientWinRT, FutureLike
from winrt.windows.devices.bluetooth import BluetoothCacheMode
from winrt.windows.devices.bluetooth.genericattributeprofile import GattCommunicationStatus

from .driver import PrivateServiceMissing, SERVICE_UUID, STANDARD_NOTIFY, private_endpoints

WANTED = {SERVICE_UUID, *(service for service, _ in STANDARD_NOTIFY)}


class EctriWinRTClient(BleakClientWinRT):
    def __init__(self, *args, discovery_observer=None, **kwargs):
        super().__init__(*args, **kwargs)
        self.observe = discovery_observer

    def _status(self, operation, result, **values):
        if self.observe:
            self.observe("winrt", operation, status=result.status.name,
                         protocol_error=result.protocol_error, **values)

    async def connect(self, pair, **kwargs):
        await super().connect(pair, **kwargs)
        if not self.observe:
            return
        try:
            params = self._requester.get_connection_parameters()
            phy = self._requester.get_connection_phy()
            values = dict(interval_ms=params.connection_interval * 1.25,
                          latency=params.connection_latency, timeout_ms=params.link_timeout * 10,
                          tx_2m=phy.transmit_info.is_uncoded2_m_phy,
                          rx_2m=phy.receive_info.is_uncoded2_m_phy)
        except (AttributeError, OSError) as exc:
            # These diagnostic getters require a recent OS; not a streaming gate.
            values = dict(unavailable=str(exc))
        self.observe("winrt", "negotiated_after_discovery", **values)

    async def _get_services(self, *, service_cache_mode=None, cache_mode=None):
        # Full primary enumeration like Android; only open characteristics of
        # acquisition services. Querying unrelated protected services can fail.
        for attempt in (1, 2):
            result = await FutureLike(self._requester.get_gatt_services_with_cache_mode_async(
                BluetoothCacheMode.UNCACHED))
            services = list(result.services) if result.status == GattCommunicationStatus.SUCCESS else []
            keep = set()
            try:
                self._status("enumerate_primary", result, pass_number=attempt,
                             uuids=[str(s.uuid) for s in services])
                if result.status == GattCommunicationStatus.UNREACHABLE:
                    raise ConnectionError(f"GATT_PRIMARY_{result.status.name}")
                if result.status != GattCommunicationStatus.SUCCESS:
                    raise ConnectionError(f"GATT_PRIMARY_{result.status.name} att={result.protocol_error}")
                if not services:
                    raise PrivateServiceMissing("GATT_EMPTY_INVENTORY: EFE0 not enumerated")
                collection = BleakGATTServiceCollection()
                for native in services:
                    uuid = str(native.uuid).lower()
                    if uuid not in WANTED:
                        continue
                    chars = await FutureLike(native.get_characteristics_with_cache_mode_async(
                        BluetoothCacheMode.UNCACHED))
                    self._status("enumerate_characteristics", chars, uuid=uuid, pass_number=attempt)
                    if chars.status != GattCommunicationStatus.SUCCESS:
                        if uuid == SERVICE_UUID:
                            raise ConnectionError(f"GATT_CHARACTERISTICS_{chars.status.name} EFE0 att={chars.protocol_error}")
                        continue
                    service = BleakGATTService(native, native.attribute_handle, uuid)
                    collection.add_service(service)
                    for ch in chars.characteristics:
                        collection.add_characteristic(BleakGATTCharacteristic(
                            ch, ch.attribute_handle, str(ch.uuid), list(gatt_char_props_to_strs(
                                ch.characteristic_properties)), lambda: self.mtu_size - 3, service))
                private_endpoints(collection)
                # Bleak owns these native services until disconnect. WinRT
                # subscribes via its CCCD API, not a descriptor handle.
                keep = {s.handle for s in collection}
                return collection
            except PrivateServiceMissing:
                if attempt == 2:
                    raise
            finally:
                for s in services:
                    if s.attribute_handle not in keep:
                        s.close()
            await asyncio.sleep(.5)
