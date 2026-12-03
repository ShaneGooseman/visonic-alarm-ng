"""Home Assistant 2026.12+ import smoke and metadata contract tests.

These tests run directly against ``homeassistant>=2026.12.0`` with ``pytest`` and
do not depend on ``pytest-homeassistant-custom-component``.
"""

from __future__ import annotations

import importlib
import json
from pathlib import Path

from homeassistant.const import __version__ as HA_VERSION

REPO_ROOT = Path(__file__).resolve().parents[2]
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "visonic_alarm_ng"


def _parse_ha_version(version: str) -> tuple[int, int]:
    parts = version.split(".")
    return int(parts[0]), int(parts[1])


def test_home_assistant_version_is_2026_12_or_newer() -> None:
    """The test environment must run on Home Assistant 2026.12.0 or newer."""
    assert _parse_ha_version(HA_VERSION) >= (2026, 12), f"Expected HA >= 2026.12, got {HA_VERSION}"


def test_integration_and_all_platforms_import_cleanly() -> None:
    """Every integration module and platform must import without errors on HA 2026.12+."""
    modules = [
        "custom_components.visonic_alarm_ng",
        "custom_components.visonic_alarm_ng.config_flow",
        "custom_components.visonic_alarm_ng.const",
        "custom_components.visonic_alarm_ng.core.client",
        "custom_components.visonic_alarm_ng.core.registry",
        "custom_components.visonic_alarm_ng.core.schema",
        "custom_components.visonic_alarm_ng.alarm_control_panel",
        "custom_components.visonic_alarm_ng.binary_sensor",
        "custom_components.visonic_alarm_ng.button",
        "custom_components.visonic_alarm_ng.sensor",
        "custom_components.visonic_alarm_ng.select",
        "custom_components.visonic_alarm_ng.siren",
        "custom_components.visonic_alarm_ng.switch",
        "custom_components.visonic_alarm_ng.image",
        "custom_components.visonic_alarm_ng.diagnostics",
    ]
    for name in modules:
        mod = importlib.import_module(name)
        assert mod is not None


def test_hacs_minimum_version_is_2026_12_or_newer() -> None:
    """hacs.json must declare at least Home Assistant 2026.12.0."""
    hacs = json.loads((REPO_ROOT / "hacs.json").read_text(encoding="utf-8"))
    assert _parse_ha_version(hacs["homeassistant"]) >= (2026, 12)


def test_manifest_and_client_version_match() -> None:
    """manifest.json version and CLIENT_VERSION in core/client.py must stay in sync."""
    from custom_components.visonic_alarm_ng.core.client import CLIENT_VERSION

    manifest = json.loads((INTEGRATION_DIR / "manifest.json").read_text(encoding="utf-8"))
    assert manifest["version"] == CLIENT_VERSION
