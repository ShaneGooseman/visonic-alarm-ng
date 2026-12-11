# Changelog

Todos los cambios relevantes de **Visonic Alarm NG** (`visonic_alarm_ng`), forked desde [davesmeghead/visonic](https://github.com/davesmeghead/visonic) (`0.12.6.0`). El formato sigue [Keep a Changelog](https://keepachangelog.com/es-ES/1.1.0/) y el versionado [SemVer](https://semver.org/lang/es/).

All notable changes to **Visonic Alarm NG** (`visonic_alarm_ng`), forked from [davesmeghead/visonic](https://github.com/davesmeghead/visonic) (`0.12.6.0`). The format follows [Keep a Changelog](https://keepachangelog.com/en/1.1.0/) and [SemVer](https://semver.org/).

## [1.2.13] - 2026-12-11

### Español

#### Corregido
- **Reconexión automática tras caídas del panel o del proxy (`core/client.py`, `__init__.py`):**
  - `_initialise(preserve_entities=True)` ya no borra `totalAttempts` ni `delayBetweenAttempts` durante un reinicio de conexión.
  - Cuando `retry_connection_count > 0`, tras agotar los intentos iniciales se notifica el problema y se marcan las entidades como no disponibles, pero la integración continúa reintentando en segundo plano con backoff exponencial acotado (hasta 600 s) hasta recuperar la conexión o descargar la integración.
  - `onProblem` fuerza ahora un reinicio completo del protocolo (`allow_comms=False`), `async_reconnect_and_restart` no aborta un reinicio ya en curso y `async_panel_stop` cancela `doingRestart` aunque `SystemStarted` sea `False`.

### English

#### Fixed
- **Automatic recovery after panel or proxy disconnections (`core/client.py`, `__init__.py`):**
  - `_initialise(preserve_entities=True)` no longer resets `totalAttempts` or `delayBetweenAttempts` during a connection restart.
  - When `retry_connection_count > 0`, after exhausting the initial attempts the integration notifies the connection problem and marks entities unavailable, while continuing to retry in the background with capped exponential backoff (up to 600 s) until the connection recovers or the entry is unloaded.
  - `onProblem` now forces a full protocol restart (`allow_comms=False`), `async_reconnect_and_restart` no longer cancels an active restart, and `async_panel_stop` cancels `doingRestart` even when `SystemStarted` is `False`.

## [1.2.12] - 2026-12-04

### Español

#### Añadido
- **Cambio automático a `38400` bps para USR-TCP232 (`core/transport.py`, `core/client.py`):** cuando `direct_connection` está activo sobre Ethernet sin entidad `select` de ESPHome, tras enviar `PM_SETBAUD(38400)` al panel se envía la trama `55 AA 55 00 96 00 03 99` (*Similar RFC2217 / Sync Baudrate*) para subir el adaptador a `38400` bps.

#### Corregido
- **Timeout de inactividad `F4` de 45 s (`protocol/visonic.py`):** si dejan de llegar paquetes `0x03`/`0x05` durante 45 s, cierra automáticamente cualquier estado `"downloading"` residual (`complete` al `100 %` si `image_id >= total_images`, o `timeout`), evitando que el progreso quede bloqueado al `90 %` y liberando todos los botones **Download Image**.
- **Umbral de calidad equilibrado (`protocol/visonic.py`):** ajustado a `>= 85 %` o `2` intentos antes de guardar/acusar cada fotograma para evitar demoras excesivas a `9600` bps.

### English

#### Added
- **Automatic `38400` bps switch for USR-TCP232 (`core/transport.py`, `core/client.py`):** when `direct_connection` is enabled over Ethernet without an ESPHome `select` entity, sends the 8-byte USR *Similar RFC2217 / Sync Baudrate* packet (`55 AA 55 00 96 00 03 99`) after `PM_SETBAUD(38400)`.

#### Fixed
- **45 s `F4` inactivity timeout (`protocol/visonic.py`):** clears any stale `"downloading"` state after 45 s without `0x03`/`0x05` packets (`complete` at `100%` if `image_id >= total_images`, otherwise `timeout`), preventing permanent `90%` stalls and unlocking all **Download Image** buttons.
- **Balanced quality gate (`protocol/visonic.py`):** accepts frames at `>= 85%` completeness or `2` attempts to keep burst duration practical at `9600` bps.

## [1.2.11] - 2026-12-03

### Español

#### Añadido
- **Filtro mínimo de calidad antes de aceptar/guardar (`protocol/helper.py`, `protocol/visonic.py`):** no guarda la imagen ni envía `0d f4 07 00` hasta alcanzar `>= 95 %` del tamaño declarado o agotar 3 intentos, permitiendo que los reintentos completen los bloques faltantes para mejorar la calidad de las fotos y del GIF/MP4.
- **Bloqueo global del botón *Download Image* (`button.py`, `core/client.py`, `protocol/visonic.py`):** deshabilita el botón de descarga en todas las cámaras mientras haya cualquier descarga en curso.

### English

#### Added
- **Minimum quality gate before ack/save (`protocol/helper.py`, `protocol/visonic.py`):** defers saving and `0d f4 07 00` acknowledgement until `>= 95%` of declared bytes are assembled or 3 attempts complete, so retries fill missing blocks for higher-quality JPEGs and GIF/MP4 clips.
- **Global *Download Image* button lock (`button.py`, `core/client.py`, `protocol/visonic.py`):** disables the download button across all camera entities while any image download is active.

## [1.2.10] - 2026-12-03

### Español

#### Corregido
- **Guardado multimedia con tupla de ubicación (`core/client.py`, `core/camera_media.py`):** corregido el error `'tuple' object has no attribute 'strip'` al extraer `getZoneLocation()[0]` y añadida deduplicación (`_saved_camera_frames`) para no reescribir el mismo fotograma en actualizaciones de progreso.

### English

#### Fixed
- **Burst media saving with location tuple (`core/client.py`, `core/camera_media.py`):** fixed `'tuple' object has no attribute 'strip'` by extracting `getZoneLocation()[0]` and added `_saved_camera_frames` deduplication so progress updates do not rewrite identical frames.

## [1.2.9] - 2026-12-03

### Español

#### Añadido
- **Guardado completo de ráfagas PIR y vídeo/GIF (`core/camera_media.py`, `core/client.py`):** guarda cada fotograma (`img_01.jpg`..`img_10.jpg`) en `<media>/visonic/zone_<id>_<ubicacion>/<fecha_hora>/` y genera automáticamente `animation.gif` (Pillow) y `video.mp4` (si `ffmpeg` está disponible) para verlos en *Medios → Local Media*.
- **Documentación actualizada (`README.md`, `info.md`):** documentado el flujo de cámaras PIR, progreso de descarga, cooldown y guardado multimedia.

#### Corregido
- **Fin real de ráfaga al 100 % (`protocol/visonic.py`):** marca la descarga como `complete` (`100 %`) cuando `lastimage == True` o cuando `total_images != 255` e `image_id >= total_images`, evitando que el contador quede al `96 %`.

### English

#### Added
- **Full Camera PIR burst & video/GIF saving (`core/camera_media.py`, `core/client.py`):** saves every frame (`img_01.jpg`..`img_10.jpg`) under `<media>/visonic/zone_<id>_<location>/<timestamp>/` and automatically builds `animation.gif` (Pillow) and `video.mp4` (when `ffmpeg` is available) for *Media → Local Media*.
- **Updated documentation (`README.md`, `info.md`):** documented Camera PIR bursts, download progress, cooldown, and media storage.

#### Fixed
- **100% burst completion (`protocol/visonic.py`):** marks download progress as `complete` (`100%`) when `lastimage == True` or `total_images != 255` and `image_id >= total_images`, preventing the sensor from stalling at `96%`.

## [1.2.8] - 2026-12-03

### Español

#### Corregido
- **Flujo `F4` sin comandos redundantes (`protocol/visonic.py`):** eliminado el envío extra de `0d f4 10 00` tras `0d f4 07 00` al completar una imagen, evitando colisiones con el arranque inmediato de la siguiente foto.
- **Timeout de bloqueo en `F4` (`protocol/visonic.py`):** reactivado `terminateIfExceededTimeout(10)` para liberar transferencias estancadas tras 10 s sin paquetes `0x05`, conservando los bloques parciales para el siguiente reintento.
- **Protección contra peticiones concurrentes (`protocol/visonic.py`):** `getJPG` rechaza nuevas peticiones si ya hay una descarga activa en cualquier cámara o si no han transcurrido 10 s desde la petición anterior.

### English

#### Fixed
- **Clean `F4` image-advance flow (`protocol/visonic.py`):** removed the redundant `0d f4 10 00` queued after `0d f4 07 00` on image completion so it no longer collides with the next photo header.
- **Stalled `F4` transfer timeout (`protocol/visonic.py`):** re-enabled `terminateIfExceededTimeout(10)` to clear stalled transfers after 10 s without `0x05` packets while preserving partial chunks for retry.
- **Global `getJPG` concurrency & cooldown guard (`protocol/visonic.py`):** rejects new requests while any camera download is active or within 10 s of the previous request.

## [1.2.7] - 2026-12-03

### Español

#### Corregido
- **Checksum CRC-16-CCITT en comandos `F4` (`protocol/visonic.py`):** sustituidos los bytes fijos (`fnoseA`/`fnoseB`) de los comandos `0d f4 07 00` y `0d f4 10 00` por el cálculo real de CRC-16-CCITT (`0x1021`, `init=0`, little-endian) mediante `_build_f4_command`.

### English

#### Fixed
- **CRC-16-CCITT checksum in `F4` commands (`protocol/visonic.py`):** replaced the hardcoded `fnoseA`/`fnoseB` bytes in `0d f4 07 00` and `0d f4 10 00` commands with computed little-endian CRC-16-CCITT (`0x1021`, `init=0`) via `_build_f4_command`.

## [1.2.6] - 2026-12-03

### Español

#### Añadido
- **Reparación automática de cabecera `DHT` JPEG (`protocol/helper.py`):** detecta cuando una tabla Huffman estándar `FF C4 01 A2` llega truncada por 192 bytes antes de `FF C0` y reinserta el bloque estándar faltante para que el JPEG sea decodificable y pase `_get_jpeg_dimensions`.
- **Fusión de bloques entre reintentos (`protocol/helper.py`):** conserva y alinea los bloques recibidos entre reintentos de un mismo `(unique_id, image_id, size)`, incluidos los intentos terminados por timeout sin paquete corto final.

### English

#### Added
- **Automatic JPEG `DHT` header repair (`protocol/helper.py`):** detects a standard `FF C4 01 A2` Huffman table truncated by 192 bytes before `FF C0` and reinserts the missing standard block so the JPEG decodes and passes `_get_jpeg_dimensions`.
- **Cross-retry chunk merging (`protocol/helper.py`):** preserves and aligns received chunks across retries for the same `(unique_id, image_id, size)`, including attempts that time out without a short trailing packet.

## [1.2.5] - 2026-12-03

### Español

#### Añadido
- **Logging detallado de paquetes `F4 0x05` (`protocol/visonic.py`):** registra en debug `len`, `seq`, `datalen` y los bytes crudos completos (`raw`) de cada paquete `0x05`, además del motivo exacto y desplazamiento cuando `_get_jpeg_dimensions` no encuentra la cabecera SOF.
- **Diagnóstico en `terminateImage` (`protocol/helper.py`):** registra cabecera, cola y marcadores JPEG `FF D8` / `FF D9` cuando la transferencia termina de forma manual o por timeout.

#### Corregido
- **Versión de cliente dinámica (`core/client.py`):** `CLIENT_VERSION` se lee automáticamente desde `manifest.json` para evitar desincronizaciones en los logs respecto a la versión instalada.

### English

#### Added
- **Detailed `F4 0x05` packet logging (`protocol/visonic.py`):** logs `len`, `seq`, `datalen`, and full raw hex bytes (`raw`) for every `0x05` packet at debug level, plus the exact failure reason and offset when `_get_jpeg_dimensions` cannot parse an SOF header.
- **`terminateImage` diagnostics (`protocol/helper.py`):** logs head/tail hex bytes and `FF D8` / `FF D9` JPEG markers when an image transfer terminates manually or times out.

#### Fixed
- **Dynamic `CLIENT_VERSION` (`core/client.py`):** reads `CLIENT_VERSION` dynamically from `manifest.json` so logs always match the installed version.

## [1.2.4] - 2026-12-03

### Español

#### Añadido
- **Diagnóstico de paquetes cortos `F4` (`protocol/helper.py`):** al recibir un paquete `< 192` bytes antes de alcanzar el tamaño declarado en la cabecera `0x03`, se registran en debug la cabecera/cola en hexadecimal y si están presentes los marcadores JPEG `FF D8` / `FF D9`.

#### Corregido
- **Finalización automática de JPEG completo (`protocol/helper.py`):** si un paquete corto `< 192` bytes cierra un JPEG válido (`FF D8 ... FF D9`) antes del tamaño declarado, la imagen se da por completada inmediatamente para no bloquear la descarga en bucle.

### English

#### Added
- **`F4` short-packet diagnostics (`protocol/helper.py`):** when a `< 192`-byte packet arrives before the header-declared size, debug logs record head/tail hex bytes and `FF D8` / `FF D9` JPEG markers.

#### Fixed
- **Early completion for valid JPEGs (`protocol/helper.py`):** if a `< 192`-byte packet completes a valid JPEG (`FF D8 ... FF D9`) before the declared size, the image is marked complete immediately instead of stalling in a retry loop.

## [1.2.3] - 2026-12-03

### Español

#### Añadido
- **Sensor de progreso de descarga de imágenes (`sensor.py`):** cuando `direct_connection` está activo, cada cámara PIR añade un sensor **`Image Download Progress`** (`%`) con atributos de estado (`status`, `image_id`, `total_images`, `bytes_received`, `bytes_total`) para mostrarlo como barra o medidor en Home Assistant.

#### Corregido
- **Reintentos de cabecera `F4` (`protocol/visonic.py`):** si el panel reenvía la cabecera `0x03` de la misma zona durante una descarga incompleta, se reinicia la transferencia en lugar de bloquear la zona en `image_ignore`.
- **`AlImageManager.setCurrent` (`protocol/helper.py`):** crea automáticamente la entrada de zona si no existía aún para no descartar tramas `F4` tras un reinicio.

### English

##### Added
- **Image download progress sensor (`sensor.py`):** when `direct_connection` is enabled, each Camera PIR adds an **`Image Download Progress`** (`%`) sensor with progress attributes (`status`, `image_id`, `total_images`, `bytes_received`, `bytes_total`) for Home Assistant gauge/bar cards.

#### Fixed
- **`F4` header retries (`protocol/visonic.py`):** if the panel retries a `0x03` header for the same zone while a transfer is incomplete, the transfer restarts instead of banning the zone into `image_ignore`.
- **`AlImageManager.setCurrent` (`protocol/helper.py`):** auto-creates the zone entry when missing so `F4` frames after a restart are not silently dropped.

## [1.2.2] - 2026-12-03

### Español

#### Corregido
- **Botón `Download Image` (`button.py`):** solo queda disponible (`available`) cuando la integración ha completado el arranque (`SystemStarted` y modo de panel válido), evitando pulsaciones prematuras durante `DOWNLOAD`.
- **Descarga de imágenes (`protocol/visonic.py`):** `getJPG` elimina la zona solicitada de `image_ignore` para no descartar las tramas `F4` tras una petición manual.

### English

#### Fixed
- **`Download Image` button (`button.py`):** remains unavailable until the integration has finished starting up (`SystemStarted` and valid panel mode), preventing premature presses during `DOWNLOAD`.
- **Image download (`protocol/visonic.py`):** `getJPG` removes the requested zone from `image_ignore` so manual requests do not discard incoming `F4` image frames.

## [1.2.1] - 2026-12-03

### Español

#### Añadido
- **Conexión directa con la alarma (sin proxy):** nueva opción `direct_connection` en configuración/opciones (`parameters10`, desactivada por defecto). Cuando está activa, crea un botón **`Download Image`** (`button.py`) en cada sensor Camera PIR para solicitar la descarga de imágenes bajo demanda sin afectar a instalaciones con `visonic_proxy`.

### English

##### Added
- **Direct panel connection (no proxy):** new `direct_connection` option in config/options (`parameters10`, disabled by default). When enabled, creates an on-demand **`Download Image`** button (`button.py`) on each Camera PIR sensor without affecting `visonic_proxy` setups.

## [1.2.0] - 2026-12-03

Primera release de **Visonic Alarm NG** (`visonic_alarm_ng`), que consolida toda la modernización realizada desde el fork de `davesmeghead/visonic` (`0.12.6.0`) junto con la compatibilidad exclusiva para Home Assistant `2026.12.0+`.

Initial release of **Visonic Alarm NG** (`visonic_alarm_ng`), consolidating all modernization work since the fork from `davesmeghead/visonic` (`0.12.6.0`) together with dedicated Home Assistant `2026.12.0+` compatibility.

### Español

#### Compatibilidad, dominio y marca (`Visonic Alarm NG`)
- **Dominio e identidad independientes:** renombrado el dominio a `visonic_alarm_ng` (`custom_components/visonic_alarm_ng/`) para publicar en HACS sin conflicto con `davesmeghead/visonic`, con nuevos iconos y logos (`brand/`), títulos actualizados en 5 idiomas (`EN`, `ES`, `FR`, `IT`, `NL`) y wiki bilingüe en GitHub.
- **Versión mínima de Home Assistant fijada en `2026.12.0` (`hacs.json`):** compatible con Home Assistant `2026.12.0` o superior (Python 3.14+).
- **`core/client.py`:** eliminado el import de `UNDEFINED` y `UndefinedType` de `homeassistant.helpers.entity` (retirado en HA 2026.12.0); `suggested_area` se pasa a `device_registry.async_get_or_create` únicamente cuando tiene valor, y `getMyString()` delega en `getDevicePrefix()` para evitar dispositivos duplicados.
- **`alarm_control_panel.py`:** `self._attr_device_info` se construye con `DeviceInfo(...)` en lugar de un `dict` plano.

#### Arquitectura y funcionalidades
- **Arquitectura por capas:** código reorganizado en `core/` (cliente, transporte, coordinador de eventos, registro y esquema) y `protocol/` (protocolo, enums, EPROM y helpers); `examples/` movido fuera del paquete de integración para no distribuirse en HACS.
- **Entidades nativas por zona:** sensores binarios de diagnóstico (`Tamper`, `Batería`) y sensores de medición (`Temperatura` °C e `Iluminancia` lx) en detectores PowerMaster compatibles.
- **Flujo de configuración y reconfiguración:** flujo `reconfigure` en caliente (Ethernet/USB sin borrar la integración), `OptionsFlow` combinando `data` y `options` sin abortar con `device_error`, y descripciones (`data_description`) en ES/EN.
- **Interoperabilidad `visonic_proxy` (PowerLink 3.1):** soporte optimizado para `ShaneGooseman/visonic_proxy` (socket `5002` / WebSocket `8082`) y omisión de `Send.ALIVE` en modo bridge.

#### Rendimiento y fiabilidad
- **Camino de recepción ×3,35 más rápido** (`51 → 171 flujos/s` en `WARNING`, `39 → 92` en `DEBUG`): eliminadas funciones anidadas por byte, tabla de despacho `pmDecodeMessage` constante, logging perezoso, `strlog` con `collections.deque(maxlen=1000)`, eliminados imports no usados en arranque y formateo innecesario en `translateLanguage`.
- **APIs modernas y asincronía completa:** `Entity`/`Device` Registry, `has_entity_name`, ciclo de vida de `ConfigEntry` (`ConfigEntryError` / `ConfigEntryNotReady`), reconexión con backoff exponencial, re-vinculación de entidades sin duplicar `unique_id`, entidades de alarma por partición idempotentes con `update_before_add=True`, y cola de envío síncrona (`_add_message_to_send_queue`).
- **Correcciones de protocolo y entidades:** resolución real de `entity_id` en `alarm_panel_zoneinfo` y eventos (respetando renombrados), guardas contra tramas `A3`/`A6` truncadas o con secuencia `0`, `available` en entidad de imagen, `aioesphomeapi` importado de forma defensiva, retirada de código muerto peligroso (`cleanup_stale_entities`) y eliminación de argumentos por defecto mutables.

#### Seguridad
- **Rutas de log endurecidas (`core/event_log.py`):** se rechaza escribir archivos de eventos fuera del directorio de configuración de Home Assistant.
- **Ofuscación de secretos:** `VisonicListEntry.__str__` oculta PIN/DownloadCode cuando `OBFUS` está activo.

#### Calidad, pruebas y CI
- **Baterías de pruebas:** tests unitarios (`tests/`), arnés de tramas doradas del protocolo (`test_protocol_golden.py`) y del secuenciador (`test_sequencer_golden.py`), pruebas de capa HA (`tests/ha/` y `tests/ha_2026_12/`) y guarda de dependencias (`test_manifest_dependencies.py`).
- **Control de calidad y CI:** configuración fijada de Ruff y Mypy (`pyproject.toml` + `scripts/quality_gate.py`) y workflows de GitHub Actions para HACS, `hassfest`, `Quality gates`, `Run Tests` y `Home Assistant tests` (`2026.12.0`).

---

### English

#### Compatibility, Domain & Branding (`Visonic Alarm NG`)
- **Independent domain & identity:** renamed domain to `visonic_alarm_ng` (`custom_components/visonic_alarm_ng/`) for HACS publishing without conflicting with `davesmeghead/visonic`, with dedicated brand icons/logos (`brand/`), updated titles across 5 languages (`EN`, `ES`, `FR`, `IT`, `NL`), and a bilingual GitHub Wiki.
- **Minimum Home Assistant version set to `2026.12.0` (`hacs.json`):** supports Home Assistant `2026.12.0` and newer (Python 3.14+).
- **`core/client.py`:** removed `UNDEFINED` and `UndefinedType` imports from `homeassistant.helpers.entity` (removed in HA 2026.12.0); `suggested_area` is passed to `device_registry.async_get_or_create` only when set, and `getMyString()` delegates to `getDevicePrefix()` to prevent duplicate devices.
- **`alarm_control_panel.py`:** `self._attr_device_info` is built using `DeviceInfo(...)` instead of a plain `dict`.

#### Architecture & Features
- **Layered architecture:** codebase organized into `core/` (client, transport, event coordinator, registry, schema) and `protocol/` (protocol, enums, EPROM, helpers); `examples/` moved out of the integration directory so it is not shipped via HACS.
- **Native per-zone entities:** diagnostic binary sensors (`Tamper`, `Battery`) and measurement sensors (`Temperature` °C, `Illuminance` lx) on supported PowerMaster detectors.
- **Config & reconfigure flows:** in-place `reconfigure` flow (Ethernet/USB without removing the integration), `OptionsFlow` merging `data` and `options` cleanly, and UI `data_description` strings in EN/ES.
- **`visonic_proxy` (PowerLink 3.1) interoperability:** tailored support for `ShaneGooseman/visonic_proxy` (socket `5002` / WebSocket `8082`) and skipping `Send.ALIVE` in bridge mode.

#### Performance & Reliability
- **×3.35 faster receive path** (`51 → 171 streams/s` at `WARNING`, `39 → 92` at `DEBUG`): removed per-byte nested functions, constant `pmDecodeMessage` dispatch table, lazy debug logging, `collections.deque(maxlen=1000)` for `strlog`, and removal of unused startup imports and eager `translateLanguage` formatting.
- **Modern async APIs:** `Entity`/`Device` Registry, `has_entity_name`, `ConfigEntryError` / `ConfigEntryNotReady` lifecycle, exponential-backoff reconnection with entity rebinding, idempotent per-partition alarm entities with `update_before_add=True`, and synchronous send-queue insertion (`_add_message_to_send_queue`).
- **Protocol & entity fixes:** real `entity_id` lookup in `alarm_panel_zoneinfo` and command events (preserving user renames), guards against truncated or zero-sequence `A3`/`A6` frames, `available` state on image entity, defensive `aioesphomeapi` import, removal of unsafe `cleanup_stale_entities` dead code, and removal of mutable default arguments.

#### Security
- **Hardened event log paths (`core/event_log.py`):** refuses writes outside the Home Assistant configuration directory.
- **Secret obfuscation:** `VisonicListEntry.__str__` masks PIN/DownloadCode when `OBFUS` is enabled.

#### Quality, Testing & CI
- **Test suites:** unit tests (`tests/`), protocol & sequencer golden-frame harnesses (`test_protocol_golden.py`, `test_sequencer_golden.py`), Home Assistant layer tests (`tests/ha/`, `tests/ha_2026_12/`), and manifest dependency guard (`test_manifest_dependencies.py`).
- **Quality gates & CI:** pinned Ruff and Mypy configuration (`pyproject.toml` + `scripts/quality_gate.py`) and GitHub Actions workflows for HACS, `hassfest`, `Quality gates`, `Run Tests`, and `Home Assistant tests` (`2026.12.0`).
