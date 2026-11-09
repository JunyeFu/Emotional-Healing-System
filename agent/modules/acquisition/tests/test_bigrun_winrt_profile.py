"""Native result handling with no radio, including the observed empty inventory."""
import asyncio
from pathlib import Path
import sys
from types import SimpleNamespace
from unittest.mock import AsyncMock, Mock

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
sys.path.insert(0, str(Path(__file__).resolve().parents[2]))
pytestmark = pytest.mark.skipif(sys.platform != "win32", reason="WinRT desktop backend")


@pytest.mark.parametrize("second_ok", [True, False])
def test_full_inventory_retry_same_session_and_disposal(monkeypatch, second_ok):
    from bigrun import winrt_profile as w
    from bigrun.driver import SERVICE_UUID, PrivateServiceMissing
    from bigrun.protocol import NOTIFY_UUID, WRITE_UUID
    from winrt.windows.devices.bluetooth.genericattributeprofile import GattCharacteristicProperties as P

    success = w.GattCommunicationStatus.SUCCESS
    def result(**values):
        return SimpleNamespace(status=success, protocol_error=None, **values)

    irrelevant = SimpleNamespace(uuid="irrelevant", attribute_handle=1, close=Mock())
    chars = [SimpleNamespace(uuid=u.lower(), attribute_handle=h, characteristic_properties=p)
             for u, h, p in [(NOTIFY_UUID, 45, P.NOTIFY), (WRITE_UUID, 43, P.WRITE_WITHOUT_RESPONSE)]]
    private = SimpleNamespace(uuid=SERVICE_UUID, attribute_handle=41, close=Mock(),
                              get_characteristics_with_cache_mode_async=AsyncMock(
                                  return_value=result(characteristics=chars)))
    enumerate_all = AsyncMock(side_effect=[result(services=[irrelevant]),
                                          result(services=[private] if second_ok else [])])
    client = object.__new__(w.EctriWinRTClient)
    client._requester = SimpleNamespace(get_gatt_services_with_cache_mode_async=enumerate_all)
    client.observe = Mock()
    monkeypatch.setattr(w, "FutureLike", lambda operation: operation)
    monkeypatch.setattr(w.asyncio, "sleep", AsyncMock())
    if second_ok:
        services = asyncio.run(client._get_services())
        assert services.get_characteristic(NOTIFY_UUID).handle == 45
        private.close.assert_not_called()
    else:
        with pytest.raises(PrivateServiceMissing, match="EFE0"):
            asyncio.run(client._get_services())
    irrelevant.close.assert_called_once()
    assert enumerate_all.await_count == 2
    assert all(c.args == (w.BluetoothCacheMode.UNCACHED,) for c in enumerate_all.await_args_list)


@pytest.mark.parametrize("status", ["UNREACHABLE", "ACCESS_DENIED", "PROTOCOL_ERROR"])
def test_primary_failure_is_not_missing_service(monkeypatch, status):
    from bigrun import winrt_profile as w
    from bigrun.driver import PrivateServiceMissing
    client = object.__new__(w.EctriWinRTClient)
    result = SimpleNamespace(status=getattr(w.GattCommunicationStatus, status), protocol_error=None)
    client._requester = SimpleNamespace(get_gatt_services_with_cache_mode_async=AsyncMock(return_value=result))
    client.observe = Mock()
    monkeypatch.setattr(w, "FutureLike", lambda op: op)
    with pytest.raises(ConnectionError, match="GATT_PRIMARY_"+status) as failure:
        asyncio.run(client._get_services())
    assert not isinstance(failure.value, PrivateServiceMissing)
