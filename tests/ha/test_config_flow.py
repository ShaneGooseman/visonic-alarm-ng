"""Home Assistant level tests for the config flow.

These cover the parts that do not need a panel: the first form, the ethernet step
(with the connection probe stubbed) and the duplicate-panel guard. They need
``homeassistant`` installed; see ``tests/ha/conftest.py``.
"""

from __future__ import annotations

import pytest
from homeassistant import data_entry_flow
from homeassistant.const import CONF_HOST, CONF_PORT
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.visonic_alarm_ng.const import (
    CONF_DEVICE_TYPE,
    CONF_PANEL_NUMBER,
    DOMAIN,
    VISONIC_UNIQUE_NAME,
)

# The panel is never contacted in these tests.
HOST = "192.168.1.50"
PORT = "30000"


@pytest.fixture(autouse=True)
def _no_translation_lookup(monkeypatch):
    """Keep the setup side effects (translation tables) out of the flow tests."""
    monkeypatch.setattr("custom_components.visonic_alarm_ng.translateLanguage", lambda _hass: None)


@pytest.fixture
def probe_ok(monkeypatch):
    """Pretend the ethernet/thread adapter answers."""
    calls: list[tuple[str, object]] = []

    async def _validate(host, port):
        calls.append((host, port))
        return None

    monkeypatch.setattr(
        "custom_components.visonic_alarm_ng.config_flow.async_validate_ethernet_connection",
        _validate,
    )
    return calls


@pytest.fixture
def probe_unreachable(monkeypatch):
    """Pretend the adapter is not reachable."""
    from custom_components.visonic_alarm_ng.config_flow import (
        TRANSLATE_ERROR_CONNECTION_REFUSED,
    )

    async def _validate(host, port):
        return TRANSLATE_ERROR_CONNECTION_REFUSED

    monkeypatch.setattr(
        "custom_components.visonic_alarm_ng.config_flow.async_validate_ethernet_connection",
        _validate,
    )
    return TRANSLATE_ERROR_CONNECTION_REFUSED


async def test_user_step_asks_for_the_device_type(hass):
    """The first form is the device type / panel number step."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "device"
    assert result["errors"] in (None, {})


async def test_ethernet_flow_reaches_the_parameters_step(hass, probe_ok):
    """Device type -> ethernet settings -> parameters, with the probe stubbed."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE_TYPE: "Ethernet", CONF_PANEL_NUMBER: 0},
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "myethernet"

    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: HOST, CONF_PORT: PORT},
    )
    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "parameters1"
    assert probe_ok == [(HOST, PORT)]


async def test_ethernet_flow_reports_an_unreachable_adapter(hass, probe_unreachable):
    """A refused connection keeps the user on the ethernet form with an error."""
    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE_TYPE: "Ethernet", CONF_PANEL_NUMBER: 0},
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_HOST: HOST, CONF_PORT: PORT},
    )

    assert result["type"] is data_entry_flow.FlowResultType.FORM
    assert result["step_id"] == "myethernet"
    assert result["errors"] == {"base": probe_unreachable}


async def test_duplicate_panel_number_aborts(hass):
    """The panel number is the unique id, so a second entry for it is rejected."""
    unique_id = f"{VISONIC_UNIQUE_NAME}_panel_0".lower()
    MockConfigEntry(domain=DOMAIN, unique_id=unique_id, data={}).add_to_hass(hass)

    result = await hass.config_entries.flow.async_init(
        DOMAIN, context={"source": "user"}
    )
    result = await hass.config_entries.flow.async_configure(
        result["flow_id"],
        {CONF_DEVICE_TYPE: "Ethernet", CONF_PANEL_NUMBER: 0},
    )

    assert result["type"] is data_entry_flow.FlowResultType.ABORT
    assert result["reason"] == "already_configured"
