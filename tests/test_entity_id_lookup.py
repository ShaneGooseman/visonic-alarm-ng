"""Regression tests for the entity_id resolution used by services and events.

The zone-info service and the ``visonic_alarm_command_to_panel`` events used to
build the entity_id from the panel data (``binary_sensor.visonic_z01``). That is
not the id Home Assistant generates for these entities - with ``has_entity_name``
the object id is derived from the device name plus the entity name, e.g.
``binary_sensor.visonic_z01_zone`` - so the published lists pointed at entities
that do not exist.

``core.registry.find_entity_id`` resolves the id from the entities the client
already tracks, which also survives a user rename. These tests pin that
behaviour without needing Home Assistant.
"""

from __future__ import annotations

import sys
import unittest
from pathlib import Path
from typing import Any

VISONIC_DIR = Path(__file__).resolve().parents[1] / "custom_components" / "visonic_alarm_ng"
if str(VISONIC_DIR) not in sys.path:
    sys.path.append(str(VISONIC_DIR))

from core.registry import find_entity_id  # noqa: E402


class FakeEntity:
    """Minimal stand-in for a Home Assistant entity."""

    def __init__(self, entity_id: Any, unique_id: Any) -> None:
        self.entity_id = entity_id
        self.unique_id = unique_id


class TestFindEntityId(unittest.TestCase):
    """The resolver must return the real id, or nothing at all."""

    def _zone_entities(self) -> list[FakeEntity]:
        # Creation order used by binary_sensor.py: the zone sensor first, then the
        # diagnostic ones; the select/measurement entities live in the same list.
        return [
            FakeEntity("binary_sensor.visonic_z01_zone", "visonic_z01_sensor"),
            FakeEntity("binary_sensor.visonic_z01_tamper", "visonic_z01_tamper"),
            FakeEntity("binary_sensor.visonic_z01_battery", "visonic_z01_battery"),
            FakeEntity("sensor.visonic_z01_temperature", "visonic_z01_temperature"),
            FakeEntity("select.visonic_z01_arm_mode", "visonic_z01_select"),
        ]

    def test_returns_the_zone_sensor_and_not_a_diagnostic_entity(self) -> None:
        """The `_sensor` suffix must win over `_tamper`/`_battery`."""
        self.assertEqual(
            find_entity_id(self._zone_entities(), "binary_sensor", "_sensor"),
            "binary_sensor.visonic_z01_zone",
        )

    def test_survives_a_user_rename(self) -> None:
        """A renamed entity still resolves: the id comes from Home Assistant."""
        entities = [
            FakeEntity("binary_sensor.kitchen_door", "visonic_z01_sensor"),
            FakeEntity("binary_sensor.visonic_z01_tamper", "visonic_z01_tamper"),
        ]
        self.assertEqual(
            find_entity_id(entities, "binary_sensor", "_sensor"),
            "binary_sensor.kitchen_door",
        )

    def test_ignores_entities_that_are_not_added_yet(self) -> None:
        """`entity_id` is None until the platform adds the entity."""
        entities = [
            FakeEntity(None, "visonic_z01_sensor"),
            FakeEntity("binary_sensor.visonic_z01_zone", "visonic_z01_sensor"),
        ]
        self.assertEqual(
            find_entity_id(entities, "binary_sensor", "_sensor"),
            "binary_sensor.visonic_z01_zone",
        )

    def test_returns_none_when_nothing_matches(self) -> None:
        """No match means the caller must omit the entry, not invent an id."""
        self.assertIsNone(find_entity_id([], "binary_sensor", "_sensor"))
        self.assertIsNone(find_entity_id((), "binary_sensor", "_sensor"))
        self.assertIsNone(find_entity_id(self._zone_entities(), "switch", "_switch"))
        self.assertIsNone(find_entity_id(self._zone_entities(), "binary_sensor", "_image"))

    def test_domain_must_match(self) -> None:
        """An entity from another domain is never returned."""
        entities = [FakeEntity("sensor.visonic_x01_switch", "visonic_x01_switch")]
        self.assertIsNone(find_entity_id(entities, "switch", "_switch"))
        self.assertEqual(
            find_entity_id(entities, "sensor", "_switch"), "sensor.visonic_x01_switch"
        )

    def test_x10_switch_resolution(self) -> None:
        """The switch entity of an X10 device resolves by its `_switch` suffix."""
        entities = [
            FakeEntity("switch.visonic_x01", "visonic_x01_switch"),
        ]
        self.assertEqual(
            find_entity_id(entities, "switch", "_switch"), "switch.visonic_x01"
        )

    def test_entity_without_unique_id_is_skipped(self) -> None:
        """Defensive: an object without a unique_id cannot be matched."""
        entities = [
            FakeEntity("binary_sensor.something", None),
            FakeEntity("binary_sensor.visonic_z01_zone", "visonic_z01_sensor"),
        ]
        self.assertEqual(
            find_entity_id(entities, "binary_sensor", "_sensor"),
            "binary_sensor.visonic_z01_zone",
        )


if __name__ == "__main__":
    unittest.main()
