"""Regression tests for the alarm entity creation path.

History: 1.1.4 rewrote ``async_add_alarm`` and passed no ``update_before_add`` when
adding the entities. The alarm entity is created **before** the panel has sent any
data, and ``VisonicAlarm.async_update`` is what fills ``_attr_device_info`` and the
alarm state, so without it the entity was added with no device and no state. That
broke a working installation.

These tests pin the two things that must not change for a panel without partitions
(the common case), and the bookkeeping that the partition support adds on top:

* ``update_before_add=True`` is passed to ``async_add_entities``;
* ``async_update()`` really produces the device info and the state;
* a panel without partitions gets exactly one entity (the new code is unreachable);
* the per-partition entities are tracked, so a repeated dispatch does not duplicate
  them.

They involve ``homeassistant`` imports; see ``tests/ha/conftest.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock

from homeassistant.components.alarm_control_panel import (
    DOMAIN as ALARM_PANEL_DOMAIN,
)
from homeassistant.components.alarm_control_panel import (
    AlarmControlPanelState,
)
from homeassistant.helpers.dispatcher import async_dispatcher_send
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.visonic_alarm_ng import alarm_control_panel as alarm_module
from custom_components.visonic_alarm_ng.const import DOMAIN, VisonicConfigData
from custom_components.visonic_alarm_ng.protocol.const import AlPanelStatus


class _Recorder:
    """Stand-in for ``async_add_entities`` that keeps the call arguments."""

    def __init__(self) -> None:
        self.calls: list[tuple[list[object], bool]] = []

    @property
    def added(self) -> list[object]:
        return [entity for batch, _ in self.calls for entity in batch]

    @property
    def update_before_add_flags(self) -> list[bool]:
        return [flag for _, flag in self.calls]

    def __call__(self, entities, update_before_add=False, **kwargs) -> None:
        self.calls.append((list(entities), bool(update_before_add)))


def _fake_client(partitions=None) -> MagicMock:
    """Client stub with the values VisonicAlarm reads (construction and update)."""
    client = MagicMock()
    client.getPanelID.return_value = 0
    client.getAlarmPanelUniqueIdent.return_value = "Visonic Alarm"
    client.onChange.return_value = lambda: None
    client.getPartitionsInUse.return_value = partitions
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


def _signal(entry: MockConfigEntry) -> str:
    return f"{DOMAIN}_{entry.entry_id}_add_{ALARM_PANEL_DOMAIN}"


async def _setup_platform(hass, entry, client) -> _Recorder:
    entry.add_to_hass(hass)
    entry.runtime_data = VisonicConfigData(client=client)
    recorder = _Recorder()
    await alarm_module.async_setup_entry(hass, entry, recorder)
    return recorder


async def test_update_before_add_is_passed(hass):
    """``async_update`` must run before the first state write.

    This is the regression that 1.1.4 introduced: the entity is created before the
    panel sends any data, so the first ``async_update`` is the one that sets the
    device and the state.
    """
    entry = _entry()
    recorder = await _setup_platform(hass, entry, _fake_client(partitions=None))

    async_dispatcher_send(hass, _signal(entry), True)
    await hass.async_block_till_done()

    assert recorder.update_before_add_flags == [True]


async def test_async_update_provides_the_device_and_the_state(hass):
    """Without ``async_update`` the entity would have no device and no state."""
    client = _fake_client(partitions=None)
    entry = _entry()
    await _setup_platform(hass, entry, client)

    entity = alarm_module.VisonicAlarm(hass=hass, client=client, partition=None)
    assert entity.device_info is None
    assert entity.alarm_state is None

    await entity.async_update()

    assert entity.device_info is not None
    identifiers = (
        entity.device_info.identifiers
        if hasattr(entity.device_info, "identifiers")
        else entity.device_info["identifiers"]
    )
    assert identifiers
    assert entity.alarm_state is AlarmControlPanelState.DISARMED


async def test_a_panel_without_partitions_gets_one_entity(hass):
    """The partition code must stay unreachable for a single partition panel."""
    entry = _entry()
    recorder = await _setup_platform(hass, entry, _fake_client(partitions=None))

    async_dispatcher_send(hass, _signal(entry), True)
    async_dispatcher_send(hass, _signal(entry), False)
    await hass.async_block_till_done()

    assert len(recorder.added) == 1
    assert entry.runtime_data.partition_entities == {}


async def test_one_entity_per_partition_and_no_duplicates(hass):
    """With several partitions each gets an entity, and a repeat adds nothing."""
    client = _fake_client(partitions={1, 2})
    entry = _entry()
    recorder = await _setup_platform(hass, entry, client)

    # First dispatch creates the main entity only (1.1.3 behaviour).
    async_dispatcher_send(hass, _signal(entry), True)
    await hass.async_block_till_done()
    assert len(recorder.added) == 1
    assert entry.runtime_data.partition_entities == {}

    # The later dispatch adds one entity per partition.
    async_dispatcher_send(hass, _signal(entry), False)
    await hass.async_block_till_done()
    assert len(recorder.added) == 3
    assert sorted(entry.runtime_data.partition_entities) == [1, 2]

    # And repeating it does not duplicate anything.
    async_dispatcher_send(hass, _signal(entry), False)
    await hass.async_block_till_done()
    assert len(recorder.added) == 3

    unique_ids = [entity.unique_id for entity in recorder.added]
    assert len(set(unique_ids)) == 3


async def test_partition_zero_never_gets_an_entity(hass):
    """Partition 0 is the aggregate view, not a real partition."""
    client = _fake_client(partitions={0, 1})
    entry = _entry()
    recorder = await _setup_platform(hass, entry, client)

    async_dispatcher_send(hass, _signal(entry), True)
    await hass.async_block_till_done()
    async_dispatcher_send(hass, _signal(entry), False)
    await hass.async_block_till_done()

    assert sorted(entry.runtime_data.partition_entities) == [1]
    assert len(recorder.added) == 2


def _entry() -> MockConfigEntry:
    return MockConfigEntry(domain=DOMAIN, version=5, data={}, options={})
