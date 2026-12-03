"""Regression test: setting up the integration must not delete registry entities.

``cleanup_stale_entities`` used to run at the very start of ``async_setup_entry`` and
delete **every** entity whose ``entity_id`` matched ``visonic_[zsx]\\d\\d``, without
comparing against the entities the integration actually provides. The pattern does not
match anything the code generates today, so it was inert, but widening it (the
"obvious fix") would have deleted every zone entity on each start-up, losing the
registry customisations: renamed entity_ids, areas and enabled state.

The function is gone. This test registers entities with both the legacy-looking and the
current-looking ids and asserts that a set-up leaves them alone, so an unconditional
clean-up cannot come back unnoticed.

The clean-up that is allowed lives in ``core.registry.rationalise_panel_devices`` and
only removes what the panel no longer reports, using the live lists.
"""

from __future__ import annotations

from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.visonic_alarm_ng.const import DOMAIN

PLATFORM = "binary_sensor"


def _entry() -> MockConfigEntry:
    # No panel number: the set-up ends in SETUP_ERROR right after the point where the
    # removed clean-up used to run, which is exactly what this test needs.
    return MockConfigEntry(domain=DOMAIN, version=5, data={}, options={})


def _legacy_ids() -> list[tuple[str, str]]:
    """(unique_id, suggested object id) pairs, legacy shape first."""
    return [
        ("legacy_z01", "visonic_z01"),  # what the old pattern matched
        ("visonic_z02_sensor", "visonic_z02_zone"),  # what the code generates today
        ("visonic_x01_switch", "visonic_x01"),  # an X10 switch, legacy shape again
    ]


async def test_setup_does_not_remove_registry_entities(hass):
    """Neither the current nor the legacy looking ids may be touched."""
    entry = _entry()
    entry.add_to_hass(hass)

    device_registry = dr.async_get(hass)
    device = device_registry.async_get_or_create(
        config_entry_id=entry.entry_id,
        identifiers={(DOMAIN, "visonic_z01")},
        name="Visonic Z01",
    )

    registry = er.async_get(hass)
    created: list[str] = []
    for unique_id, suggested in _legacy_ids():
        registered = registry.async_get_or_create(
            domain=PLATFORM,
            platform=DOMAIN,
            unique_id=unique_id,
            suggested_object_id=suggested,
            config_entry=entry,
            device_id=device.id,
        )
        created.append(registered.entity_id)

    # The set-up is expected to fail (no panel number), but it must not touch the
    # registry on its way out.
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    for entity_id in created:
        assert registry.async_get(entity_id) is not None, (
            f"{entity_id} was removed by the set-up; an unconditional registry clean-up "
            "must not come back"
        )

    # And the device is still there too.
    assert device_registry.async_get(device.id) is not None


async def test_setup_keeps_the_entity_count(hass):
    """The number of registry entries for the entry does not shrink."""
    entry = _entry()
    entry.add_to_hass(hass)

    registry = er.async_get(hass)
    before = len(er.async_entries_for_config_entry(registry, entry.entry_id))

    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()

    after = len(er.async_entries_for_config_entry(registry, entry.entry_id))
    assert after >= before
