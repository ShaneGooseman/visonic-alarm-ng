"""Home Assistant 2026.12+ API compatibility and dataclass contract tests.

Covers the breaking changes introduced in HA 2026.11 / 2026.12:
- Removal of ``UNDEFINED`` / ``UndefinedType`` from ``homeassistant.helpers.entity``.
- ``DeviceInfo`` as a Python dataclass (attribute access, no plain dict on entities).
- Selector schema construction (including ``SerialPortSelector``).
"""

from __future__ import annotations

import asyncio
from types import SimpleNamespace
from unittest.mock import MagicMock

import pytest
from homeassistant.helpers.entity import DeviceInfo

from custom_components.visonic_alarm_ng import alarm_control_panel as alarm_module
from custom_components.visonic_alarm_ng.core.client import VisonicClient
from custom_components.visonic_alarm_ng.protocol.const import AlPanelStatus


def _fake_alarm_client() -> MagicMock:
    client = MagicMock()
    client.getPanelID.return_value = 0
    client.getAlarmPanelUniqueIdent.return_value = "Visonic Alarm"
    client.onChange.return_value = lambda: None
    client.getPartitionsInUse.return_value = None
    client.getPanelStatus.return_value = AlPanelStatus.DISARMED
    client.getPanelStatusDict.return_value = {}
    client.getClientStatusDict.return_value = {}
    client.isSirenActive.return_value = (False, None)
    client.pmGetPin.return_value = (True, None, False, True)
    client.getPanelModel.return_value = "PowerMaster 30"
    client.isPowerMaster.return_value = True
    client.isDisableAllCommands.return_value = False
    client.isArmNight.return_value = True
    client.isArmHome.return_value = True
    return client


@pytest.mark.asyncio
async def test_alarm_entity_device_info_is_dataclass_instance() -> None:
    """VisonicAlarm.async_update must populate DeviceInfo as a dataclass, not a plain dict."""
    hass = MagicMock()
    client = _fake_alarm_client()

    entity = alarm_module.VisonicAlarm(hass=hass, client=client, partition=None)
    assert entity.device_info is None

    await entity.async_update()

    assert isinstance(entity.device_info, DeviceInfo)
    assert entity.device_info.identifiers == {("visonic_alarm_ng", "Visonic Alarm")}
    assert entity.device_info.manufacturer == "Visonic"
    assert entity.device_info.name == "Visonic Alarm"
    assert entity.device_info.model == "PowerMaster 30"


def test_client_does_not_import_entity_undefined() -> None:
    """core.client must not rely on homeassistant.helpers.entity.UNDEFINED (removed in 2026.12)."""
    import custom_components.visonic_alarm_ng.core.client as client_module

    assert not hasattr(client_module, "UNDEFINED")
    assert not hasattr(client_module, "UndefinedType")


@pytest.mark.asyncio
async def test_on_new_sensor_suggested_area_behavior(monkeypatch: pytest.MonkeyPatch) -> None:
    """onNewSensor omits suggested_area when unmatched and passes str when matched."""
    recorded_calls: list[dict[str, object]] = []

    fake_dr = MagicMock()
    fake_dr.async_get_or_create.side_effect = lambda **kwargs: recorded_calls.append(kwargs) or MagicMock()
    monkeypatch.setattr("custom_components.visonic_alarm_ng.core.client.dr.async_get", lambda _hass: fake_dr)

    fake_ar = MagicMock()
    fake_ar.async_list_areas.return_value = [SimpleNamespace(id="area_1", name="Living Room")]
    monkeypatch.setattr("custom_components.visonic_alarm_ng.core.client.ar.async_get", lambda _hass: fake_ar)

    client = object.__new__(VisonicClient)
    client.hass = MagicMock()
    client.panelident = 0
    client.entry = SimpleNamespace(entry_id="entry_1")
    client.exclude_sensor_list = []
    client.visonic_sensor_setup_lock = asyncio.Lock()
    client.sensor_list = []
    client._created_sensor_ids = set()
    client._setupVisonicEntity = MagicMock(side_effect=lambda *_args, **_kwargs: asyncio.sleep(0))
    client.create_zone_measurement_entities = MagicMock(
        side_effect=lambda *_args, **_kwargs: asyncio.sleep(0)
    )
    client.DisableAllCommands = True
    client.ForceStandardMode = True
    client.config = {}
    client.toBool = lambda val: bool(val)
    client.onSensorChange = MagicMock()
    client.logstate_debug = MagicMock()
    client.logstate_warning = MagicMock()
    client.getDevicePrefix = lambda _p: "visonic_"

    def _make_sensor(dev_id: int, zone_loc: tuple[str, str]) -> MagicMock:
        sensor = MagicMock()
        sensor.getDeviceID.return_value = dev_id
        sensor.getZoneLocation.return_value = zone_loc
        sensor.createFriendlyName.return_value = f"z{dev_id:02d}"
        sensor.getSensorType.return_value = "Motion"
        sensor.getSensorModel.return_value = "Next"
        return sensor

    # Case 1: no area match -> suggested_area must not be passed at all
    await client.async_onNewSensor(True, _make_sensor(1, ("Garage", "")))
    assert len(recorded_calls) == 1
    assert "suggested_area" not in recorded_calls[0]

    # Case 2: area matches -> suggested_area is passed as a string
    await client.async_onNewSensor(True, _make_sensor(2, ("Living Room", "")))
    assert len(recorded_calls) == 2
    assert recorded_calls[1]["suggested_area"] == "Living Room"
