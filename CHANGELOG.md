# Changelog

Todos los cambios relevantes de este fork. El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/)
y el versionado [SemVer](https://semver.org/lang/es/).

All notable changes to this fork. The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/)
and [SemVer](https://semver.org/).

## [1.2.0] - 2026-12-03

### Español

#### Cambiado / Compatibilidad

- **Versión mínima de Home Assistant fijada en `2026.12.0` (`hacs.json`).** A partir de este punto la integración **solo es compatible con Home Assistant `2026.12.0` o superior** (Python 3.14+).
- **`core/client.py`:** Eliminado el import de `UNDEFINED` y `UndefinedType` desde `homeassistant.helpers.entity` (retirado en HA 2026.12.0); `suggested_area` se pasa a `device_registry.async_get_or_create` únicamente cuando tiene valor.
- **`alarm_control_panel.py`:** `self._attr_device_info` pasa a construirse con `DeviceInfo(...)` en lugar de un `dict` plano, alineado con el modelo `dataclass` de `DeviceInfo` en HA 2026.11/2026.12.
- **CI (`.github/workflows/ha-tests.yaml`):** Actualizado el *smoke test* de importación (`import-smoke`) a `2026.12.0`.

### English

#### Changed / Compatibility

- **Minimum Home Assistant version bumped to `2026.12.0` (`hacs.json`).** From this point onward, the integration **only supports Home Assistant `2026.12.0` and newer** (Python 3.14+).
- **`core/client.py`:** Removed the `UNDEFINED` and `UndefinedType` import from `homeassistant.helpers.entity` (removed in HA 2026.12.0); `suggested_area` is now passed to `device_registry.async_get_or_create` only when set.
- **`alarm_control_panel.py`:** `self._attr_device_info` is now constructed with `DeviceInfo(...)` instead of a plain `dict`, matching the `DeviceInfo` dataclass model in HA 2026.11/2026.12.
- **CI (`.github/workflows/ha-tests.yaml`):** Updated the `import-smoke` job to `2026.12.0`.
