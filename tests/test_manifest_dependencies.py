"""Guard: every third-party module imported at import time must be declared.

Home Assistant installs the packages listed in ``manifest.json``
(``requirements``) before loading the integration. Anything imported at module
level that is neither in that list, nor part of the standard library, nor
provided by Home Assistant itself, makes the integration fail to import on a
clean installation - and it fails with a traceback the user cannot act on.

This test only looks at **module-level, unconditional** imports, which is
exactly the set that can break ``async_setup_entry`` before it runs. Imports
inside a function (lazy), inside ``if`` (e.g. the MicroPython branches) or
inside ``try`` (standalone fallbacks) are deliberately ignored: they cannot
break the import, and several of them are intentional.

Run with::

    python -m unittest tests.test_manifest_dependencies -v
"""

from __future__ import annotations

import ast
import json
import re
import sys
import unittest
from collections import Counter
from pathlib import Path

REPO_ROOT = Path(__file__).resolve().parents[1]
INTEGRATION_DIR = REPO_ROOT / "custom_components" / "visonic_alarm_ng"
MANIFEST_PATH = INTEGRATION_DIR / "manifest.json"

# Modules that Home Assistant itself provides to integrations, so they must NOT be
# listed in "requirements". The second half of the rule matters as much as the
# first: hassfest rejects a manifest that declares an HA dependency, with
# "[REQUIREMENTS] Requirement <name> is a dependency of Home Assistant itself and
# must not be listed in the manifest of a custom integration".
PROVIDED_BY_HOME_ASSISTANT = {
    "homeassistant",  # the platform itself
    "voluptuous",  # config schema validation, a hard dependency of HA core
    "requests",  # HTTP client shipped and pinned by HA core
}

# Module root -> distribution name on PyPI, for the cases where they differ.
# Empty today; keep it as the place to record a mapping instead of loosening the
# comparison if one is ever needed.
MODULE_TO_DISTRIBUTION: dict[str, str] = {}


def _normalise_requirement(requirement: str) -> str:
    """'serialx>=1.0,<2' -> 'serialx'."""
    return re.split(r"[<>=!~\[\]; ]", requirement.strip(), maxsplit=1)[0].lower()


def declared_requirements() -> set[str]:
    """Distribution names listed in manifest.json."""
    manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
    return {_normalise_requirement(req) for req in manifest.get("requirements", [])}


def top_level_imports(path: Path) -> Counter[str]:
    """Module roots imported at module level and unconditionally."""
    tree = ast.parse(path.read_text(encoding="utf-8"), str(path))
    roots: Counter[str] = Counter()
    for statement in tree.body:  # direct children only: skips try/if/def bodies
        if isinstance(statement, ast.Import):
            for alias in statement.names:
                roots[alias.name.split(".")[0]] += 1
        elif isinstance(statement, ast.ImportFrom):
            # level > 0 means a relative import (first party); module is None for
            # "from . import x".
            if statement.level == 0 and statement.module:
                roots[statement.module.split(".")[0]] += 1
    return roots


def _integration_modules() -> list[Path]:
    return sorted(
        path
        for path in INTEGRATION_DIR.rglob("*.py")
        if "examples" not in path.parts and "__pycache__" not in path.parts
    )


class TestManifestDependencies(unittest.TestCase):
    """Import-time dependencies and the manifest must agree."""

    def test_no_undeclared_third_party_imports(self) -> None:
        """Every import-time third-party module is declared in the manifest."""
        declared = declared_requirements()
        stdlib = set(sys.stdlib_module_names)
        first_party = {"protocol", "core", "visonic"}

        offenders: list[str] = []
        for path in _integration_modules():
            for root in top_level_imports(path):
                if root in stdlib or root in first_party:
                    continue
                if root in PROVIDED_BY_HOME_ASSISTANT:
                    continue
                distribution = MODULE_TO_DISTRIBUTION.get(root, root).lower()
                if distribution not in declared:
                    offenders.append(
                        f"{path.relative_to(REPO_ROOT).as_posix()} imports '{root}' "
                        f"(distribution '{distribution}') which is not in "
                        f"manifest.json requirements {sorted(declared)}"
                    )

        self.assertEqual(
            offenders,
            [],
            "Undeclared import-time dependencies found:\n  " + "\n  ".join(offenders),
        )

    def test_declared_requirements_are_importable_names(self) -> None:
        """Declared requirements are normalised to plain distribution names."""
        declared = declared_requirements()
        self.assertTrue(declared, "manifest.json declares no requirements")
        for requirement in declared:
            self.assertRegex(
                requirement,
                r"^[a-z0-9][a-z0-9._-]*$",
                f"unexpected requirement name after normalisation: {requirement!r}",
            )

    def test_provided_by_home_assistant_is_not_declared(self) -> None:
        """The manifest must not list modules that Home Assistant provides.

        Declaring one makes hassfest fail the build, so the rule is checked here
        as well to catch it before pushing.
        """
        declared = declared_requirements()
        offenders = sorted(declared & set(PROVIDED_BY_HOME_ASSISTANT))
        self.assertEqual(
            offenders,
            [],
            "manifest.json declares requirements that Home Assistant itself "
            f"provides and hassfest will reject: {offenders}",
        )

    def test_manifest_is_valid_json_with_expected_keys(self) -> None:
        """The manifest parses and keeps the keys the integration relies on."""
        manifest = json.loads(MANIFEST_PATH.read_text(encoding="utf-8"))
        for key in ("domain", "name", "version", "config_flow", "requirements"):
            self.assertIn(key, manifest, f"manifest.json is missing '{key}'")
        self.assertEqual(manifest["domain"], "visonic_alarm_ng")


if __name__ == "__main__":
    unittest.main()
