"""Home Assistant level tests for the config entry lifecycle.

These cover the error paths added when the integration stopped returning ``False``
from ``async_setup_entry``: a configuration problem is permanent and must raise
``ConfigEntryError`` (no retry, the user has to act), while an unreachable panel
raises ``ConfigEntryNotReady`` so Home Assistant retries with a backoff.

They need ``homeassistant`` installed; see ``tests/ha/conftest.py``.
"""

from __future__ import annotations

from unittest.mock import MagicMock

import pytest
from homeassistant.config_entries import ConfigEntryState
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.visonic_alarm_ng.const import (
    CONF_PANEL_NUMBER,
    DOMAIN,
    VisonicConfigData,
)


def _entry(**data) -> MockConfigEntry:
    """Build a config entry with the version the config flow writes today.

    The entry id is left to ``MockConfigEntry``: deriving it from the data made two
    entries with identical settings collide.
    """
    return MockConfigEntry(
        domain=DOMAIN,
        version=5,
        data=data,
        options={},
    )


@pytest.fixture(autouse=True)
def _no_translation_lookup(monkeypatch):
    """``translateLanguage`` asks Home Assistant for 160+ translated states.

    It is not what these tests are about, and the translation cache is not
    populated in a unit test, so it is replaced by a no-op.
    """
    monkeypatch.setattr("custom_components.visonic_alarm_ng.translateLanguage", lambda _hass: None)


async def test_missing_panel_number_raises_config_entry_error(hass):
    """A configuration without a panel number can never work: no retry.

    ``ConfigEntry.async_setup`` catches ``ConfigEntryError``, records the reason in ``entry.reason`` and
    puts the entry in ``SETUP_ERROR`` instead of retrying, so the assertion is on the
    resulting state and reason (a ``pytest.raises`` would never fire).
    """
    # No device type either: with one, setup would stop earlier at the connection
    # probe and end in SETUP_RETRY instead.
    entry = _entry()
    entry.add_to_hass(hass)

    await hass.config_entries.async_setup(entry.entry_id)

    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "panel number" in str(entry.reason).lower()


async def test_duplicate_panel_number_raises_config_entry_error(hass):
    """Two entries with the same panel number would fight over the same zones."""
    first = _entry(**{CONF_PANEL_NUMBER: 1})
    first.add_to_hass(hass)
    # ``findClient`` walks the loaded entries and asks the client for its panel id;
    # a mock is enough, it must not be set up (that would need a real panel).
    first.runtime_data = VisonicConfigData(
        client=MagicMock(getPanelID=MagicMock(return_value=1))
    )

    second = _entry(**{CONF_PANEL_NUMBER: 1})
    second.add_to_hass(hass)

    await hass.config_entries.async_setup(second.entry_id)

    assert second.state is ConfigEntryState.SETUP_ERROR
    assert "already used" in str(second.reason)


async def test_find_client_only_matches_the_same_panel_number(hass):
    """The duplicate guard is driven by ``findClient``; pin its matching rule."""
    from custom_components.visonic_alarm_ng import findClient

    first = _entry(**{CONF_PANEL_NUMBER: 1})
    first.add_to_hass(hass)
    first.runtime_data = VisonicConfigData(
        client=MagicMock(getPanelID=MagicMock(return_value=1))
    )

    assert findClient(hass, 1) is first.runtime_data.client
    assert findClient(hass, 2) is None
