[![](https://img.shields.io/github/release/ShaneGooseman/visonic-alarm-ng/all.svg?style=for-the-badge)](https://github.com/ShaneGooseman/visonic-alarm-ng/releases)
[![](https://img.shields.io/badge/FORK%20MAINTAINER-%40ShaneGooseman-blue?style=for-the-badge)](https://github.com/ShaneGooseman)
[![](https://img.shields.io/badge/ORIGINAL%20AUTHOR-%40davesmeghead-green?style=for-the-badge)](https://github.com/davesmeghead/visonic)

[![Validated with HACS](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/validate.yaml/badge.svg)](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/validate.yaml)
[![Validate with hassfest](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/hassfest.yaml/badge.svg)](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/hassfest.yaml)
[![Unit Tests](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/tests.yaml/badge.svg)](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/tests.yaml)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/custom-components/hacs)

[English](#english) | [Español](#español)

---

<a name="english"></a>
# Visonic Alarm NG for Home Assistant

This is a *custom integration* for [Home Assistant](https://www.home-assistant.io/), forked from [davesmeghead/visonic](https://github.com/davesmeghead/visonic) and modernized for Home Assistant Marketplace (formerly HACS) compliance, layered architecture (`core/` and `protocol/`), native diagnostic/measurement zone entities, hardened security, and improved `visonic_proxy` (PowerLink 3.1) interoperability.

## Introduction
This custom integration allows local control and monitoring of a Visonic alarm system over Ethernet (TCP / ESPHome / `visonic_proxy`) or USB/RS-232.

> **Minimum Home Assistant version:** Starting from version `1.2.0`, this integration **only supports Home Assistant `2026.12.0` and newer** (Python 3.14+). Older Home Assistant versions are no longer supported.

Compatible models:

> **Note on `visonic_proxy`:** This integration is specifically designed to work with [`ShaneGooseman/visonic_proxy`](https://github.com/ShaneGooseman/visonic_proxy) (socket mode on port `5002` or WebSocket mode on port `8082`), although it also works with the original [`msp1974/visonic_proxy`](https://github.com/msp1974/visonic_proxy) from which it is forked.
- PowerMax+ (plus), PowerMax Express, PowerMax Pro, PowerMax Pro Plus, PowerMax Complete and PowerMax Complete Plus
- PowerMaster-10, PowerMaster-30 and PowerMaster-33
- PowerMaster-360 and PowerMaster-360R (limited to Standard Plus mode)

This Home Assistant Integration allows you to:
- Control the alarm panel to arm and disarm
- Bypass/Arm individual sensors
- Expose zones as native Home Assistant devices and entities, including diagnostic binary sensors (`Tamper`, `Battery`) and measurement sensors (`Temperature` °C, `Illuminance` lx) on supported PowerMaster detectors
- Use X10 and PGM switches (on supported panel types)
- On PowerMaster panels, trigger the Siren, Panic Alarm, Emergency and Fire alarms, and retrieve Camera PIR images
- Reconfigure Ethernet/USB connection parameters in-place without removing the integration
- Use Home Assistant UI in English, **Spanish**, French, Italian, and Dutch

### Camera PIR Bursts & Media
On PowerMaster panels with Camera PIR detectors (e.g., Next CAM PG2) and `direct_connection` enabled:
- Each camera exposes a **Download Image** button and an **Image Download Progress** sensor (`0–100%`) with a 10 s cooldown between requests to avoid overloading the panel. While any download is in progress, **Download Image** is disabled across all camera entities to prevent overlapping transfers.
- Received `F4` transfers use CRC-16-CCITT flow acknowledgements, automatic truncated `DHT` header repair, cross-retry chunk merging, a balanced quality gate (`>= 85%` completeness or 2 attempts), and a 45 s `F4` inactivity timeout to clear stalled downloads cleanly.
- Every frame in the burst (`img_01.jpg`..`img_10.jpg`) is saved under `<media>/visonic/zone_<id>_<location>/<timestamp>/` along with an animated `animation.gif` (via Pillow) and `video.mp4` (when `ffmpeg` is available), visible in **Media → Local Media → visonic**.

| Camera PIR Device & Download Button | Media Library: Zone Folders |
| :---: | :---: |
| ![Camera PIR device in Home Assistant](docs/images/ha_camera_pir_device.jpg) | ![Visonic media folders by zone](docs/images/ha_media_visonic_zones.jpg) |

| Capture Timestamps per Zone | Burst Files (`animation.gif`, `img_01.jpg`..`img_10.jpg`, `video.mp4`) |
| :---: | :---: |
| ![Capture timestamp folders](docs/images/ha_media_zone_timestamps.jpg) | ![Burst files inside capture folder](docs/images/ha_media_burst_files.jpg) |

### Direct Ethernet-to-Serial Adapter (`USR-TCP232-E2`) & `38400` bps on PowerMaster
When connecting directly to a PowerMaster panel using a **USR-TCP232-E2** (or compatible USR-IOT) Ethernet-to-TTL/RS-232 adapter, the integration can automatically switch both the panel and the adapter from `9600` bps to `38400` bps when entering PowerLink mode (dramatically speeding up Camera PIR burst downloads):

1. **Adapter configuration (`USR-TCP232-E2` web UI → `TTL1`):**
   - `Baud Rate`: `9600` bps (initial startup speed)
   - `Data Size` / `Parity` / `Stop Bits` / `Flow Mode`: `8` / `None` / `1` / `NONE`
   - **`Sync Baudrate(RF2217 Similar)`**: **Enabled (checked)** — allows the integration to switch the adapter to `38400` bps via USR's 8-byte *Similar RFC2217* command (`55 AA 55 00 96 00 03 99`)
   - `Socket A` → `Work Mode`: `TCP Server`, `Local Port`: `5002` (matching your HA port), `TCP Server MAX Sockets`: `1` (`KICK`)
   - Click **Save**
2. **Home Assistant integration configuration:**
   - Connection type: **Ethernet** (`host` and `port`, e.g. `5002`)
   - Leave **ESPHome baudrate entity** (`esphome_entity_select`) **empty**
   - In **Configure → Panel arm/disarm settings**, enable **Direct connection to the alarm (no proxy)** (`direct_connection`)

![USR-TCP232-E2 TTL1 configuration](docs/images/usr_tcp232_e2_ttl1.jpg)

## Documentation (Wiki)
Full documentation is maintained in this repository's Wiki:
- **English:** [Wiki Home](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki)
- **Español:** [Inicio de la Wiki (ES)](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki/Home-ES)

Release history is tracked in [`CHANGELOG.md`](CHANGELOG.md).

How to verify a change (regression harness, benchmarks, quality gates and the list of known issues):
[Development & Testing](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki/Development-and-Testing).

## Configuration
Set up this integration from the **Settings → Devices & Services** page within Home Assistant (manual Ethernet/USB setup, Zeroconf auto-discovery for compatible proxies, and in-place reconfiguration are supported).
To install via Marketplace (formerly HACS), add `https://github.com/ShaneGooseman/visonic-alarm-ng` as a custom repository (category: *Integration*) in Marketplace, install it, and restart Home Assistant.

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=visonic_alarm_ng)

---

<a name="español"></a>
# Visonic Alarm NG para Home Assistant

Esta es una *integración personalizada* para [Home Assistant](https://www.home-assistant.io/), bifurcada de [davesmeghead/visonic](https://github.com/davesmeghead/visonic) y modernizada con arquitectura por capas (`core/` y `protocol/`), compatibilidad con Home Assistant Marketplace (antes HACS), entidades nativas de diagnóstico y medición por zona, endurecimiento de seguridad e interoperabilidad mejorada con `visonic_proxy` (PowerLink 3.1).

## Introducción
Esta integración permite controlar y monitorizar de forma local un sistema de alarma Visonic mediante Ethernet (TCP / ESPHome / `visonic_proxy`) o USB/RS-232.

> **Versión mínima de Home Assistant:** A partir de la versión `1.2.0`, esta integración **solo es compatible con Home Assistant `2026.12.0` o superior** (Python 3.14+). Las versiones anteriores de Home Assistant dejan de estar soportadas.

Modelos compatibles:

> **Nota sobre `visonic_proxy`:** Esta integración está específicamente diseñada para trabajar con [`ShaneGooseman/visonic_proxy`](https://github.com/ShaneGooseman/visonic_proxy) (en modo socket `5002` o WebSocket `8082`), aunque también funciona con el [`msp1974/visonic_proxy`](https://github.com/msp1974/visonic_proxy) original del que es fork.
- PowerMax+ (plus), PowerMax Express, PowerMax Pro, PowerMax Pro Plus, PowerMax Complete y PowerMax Complete Plus
- PowerMaster-10, PowerMaster-30 y PowerMaster-33
- PowerMaster-360 y PowerMaster-360R (limitado a modo Standard Plus)

Con esta integración de Home Assistant puedes:
- Armar y desarmar el panel de alarma
- Anular (*bypass*) o reactivar sensores individuales
- Usar las zonas como dispositivos y entidades nativas de Home Assistant, incluyendo sensores binarios de diagnóstico (`Tamper`, `Batería`) y sensores de medición (`Temperatura` en °C, `Iluminancia` en lx) en detectores PowerMaster compatibles
- Controlar interruptores X10 y la salida PGM (en paneles compatibles)
- En paneles PowerMaster, disparar la sirena y alarmas de Pánico, Emergencia e Incendio, además de recuperar imágenes de cámaras PIR
- Reconfigurar la conexión Ethernet/USB directamente desde la interfaz sin eliminar la integración
- Utilizar la interfaz en **español**, inglés, francés, italiano y neerlandés

### Ráfagas de Cámaras PIR y Multimedia
En paneles PowerMaster con detectores Camera PIR (p. ej. Next CAM PG2) y `direct_connection` activo:
- Cada cámara expone el botón **Download Image** y el sensor **Image Download Progress** (`0–100 %`), con un cooldown de 10 s entre peticiones para no saturar la central. Mientras haya una descarga en curso, el botón **Download Image** queda deshabilitado en todas las cámaras para evitar solapamientos.
- Las transferencias `F4` utilizan acuses CRC-16-CCITT, reparación automática de cabecera JPEG `DHT` truncada, fusión de bloques entre reintentos, umbral de calidad equilibrado (`>= 85 %` o 2 intentos) y timeout de inactividad `F4` de 45 s para cerrar descargas atascadas.
- Todos los fotogramas de la ráfaga (`img_01.jpg`..`img_10.jpg`) se guardan en `<media>/visonic/zone_<id>_<ubicacion>/<fecha_hora>/` junto con `animation.gif` (Pillow) y `video.mp4` (si `ffmpeg` está disponible), accesibles desde **Medios → Local Media → visonic**.

| Dispositivo Camera PIR y botón de descarga | Biblioteca de Medios: carpetas por zona |
| :---: | :---: |
| ![Dispositivo Camera PIR en Home Assistant](docs/images/ha_camera_pir_device.jpg) | ![Carpetas visonic por zona en Medios](docs/images/ha_media_visonic_zones.jpg) |

| Capturas ordenadas por fecha/hora | Archivos de la ráfaga (`animation.gif`, `img_01.jpg`..`img_10.jpg`, `video.mp4`) |
| :---: | :---: |
| ![Carpetas con fecha y hora de cada captura](docs/images/ha_media_zone_timestamps.jpg) | ![Archivos de la ráfaga dentro de la carpeta](docs/images/ha_media_burst_files.jpg) |

### Adaptador Ethernet-Serie directo (`USR-TCP232-E2`) y `38400` bps en PowerMaster
Al conectar directamente a un panel PowerMaster mediante un adaptador **USR-TCP232-E2** (o USR-IOT compatible), la integración puede subir automáticamente tanto el panel como el adaptador de `9600` bps a `38400` bps al entrar en modo PowerLink (acelerando enormemente la descarga de imágenes de cámaras PIR):

1. **Configuración del adaptador (web del `USR-TCP232-E2` → `TTL1`):**
   - `Baud Rate`: `9600` bps (velocidad inicial al arrancar)
   - `Data Size` / `Parity` / `Stop Bits` / `Flow Mode`: `8` / `None` / `1` / `NONE`
   - **`Sync Baudrate(RF2217 Similar)`**: **Activado (marcado)** — permite que la integración cambie la velocidad del adaptador a `38400` bps mediante la trama USR de 8 bytes *Similar RFC2217* (`55 AA 55 00 96 00 03 99`)
   - `Socket A` → `Work Mode`: `TCP Server`, `Local Port`: `5002` (el mismo puerto configurado en HA), `TCP Server MAX Sockets`: `1` (`KICK`)
   - Pulsa **Save**
2. **Configuración en Home Assistant:**
   - Tipo de conexión: **Ethernet** (`host` y `port`, p. ej. `5002`)
   - Deja vacío el campo **Entidad de baudios ESPHome** (`esphome_entity_select`)
   - En **Configurar → Ajustes de armado y desarmado del panel**, activa **Conexión directa con la alarma (sin proxy)** (`direct_connection`)

![Configuración TTL1 del USR-TCP232-E2](docs/images/usr_tcp232_e2_ttl1.jpg)

## Documentación (Wiki)
Toda la documentación actualizada está disponible en la Wiki de este repositorio:
- **Español:** [Inicio de la Wiki (ES)](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki/Home-ES)
- **English:** [Wiki Home](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki)

El historial de versiones se mantiene en [`CHANGELOG.md`](CHANGELOG.md).

Cómo verificar un cambio (arnés de regresión, benchmarks, verjas de calidad y lista de problemas conocidos):
[Desarrollo y pruebas](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki/Development-and-Testing-ES).

## Configuración
Configura esta integración desde **Ajustes → Dispositivos y servicios** en Home Assistant (compatible con configuración manual Ethernet/USB, autodescubrimiento Zeroconf para proxies compatibles y reconfiguración sin borrar la integración).
Para instalarla con Marketplace (antes HACS), añade `https://github.com/ShaneGooseman/visonic-alarm-ng` como repositorio personalizado (categoría *Integración*) en Marketplace, instálala y reinicia Home Assistant.

[![Abre tu instancia de Home Assistant y comienza a configurar una nueva integración.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=visonic_alarm_ng)
