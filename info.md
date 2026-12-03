[![](https://img.shields.io/github/release/ShaneGooseman/visonic-alarm-ng/all.svg?style=for-the-badge)](https://github.com/ShaneGooseman/visonic-alarm-ng/releases)
[![](https://img.shields.io/badge/FORK%20MAINTAINER-%40ShaneGooseman-blue?style=for-the-badge)](https://github.com/ShaneGooseman)
[![](https://img.shields.io/badge/ORIGINAL%20AUTHOR-%40davesmeghead-green?style=for-the-badge)](https://github.com/davesmeghead/visonic)

[![Validated with HACS](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/validate.yaml/badge.svg)](https://github.com/ShaneGooseman/visonic-alarm-ng/actions/workflows/validate.yaml)
[![hacs_badge](https://img.shields.io/badge/HACS-Custom-orange.svg)](https://github.com/custom-components/hacs)

# Visonic Alarm NG for Home Assistant / Visonic Alarm NG para Home Assistant

## English
Local Home Assistant custom integration for Visonic PowerMax and PowerMaster alarm panels over Ethernet (TCP / ESPHome / `visonic_proxy`) or USB/RS-232.

> **Minimum Home Assistant version:** Only compatible with **Home Assistant `2026.12.0` and newer**.

- Arm/disarm the alarm panel and bypass/arm individual sensors
- Native zone devices and entities, including diagnostic (`Tamper`, `Battery`) and measurement (`Temperature`, `Illuminance`) sensors
- X10/PGM switches and PowerMaster Siren/Panic/Fire/Emergency triggers and Camera PIR images (with download progress sensor and full burst JPG/GIF/MP4 saving to Home Assistant Media)
- Automatic `38400` bps baud-rate switching for direct PowerMaster connections over `USR-TCP232-E2` (with *Sync Baudrate / RF2217 Similar* enabled) or ESPHome
- Supports Zeroconf auto-discovery, in-place reconfiguration, and English/Spanish/French/Italian/Dutch translations
- Specifically designed to work with [`ShaneGooseman/visonic_proxy`](https://github.com/ShaneGooseman/visonic_proxy) (socket `5002` or WebSocket `8082`), while remaining compatible with the original [`msp1974/visonic_proxy`](https://github.com/msp1974/visonic_proxy)
- Documentation: [Wiki Home (EN)](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki)

## Español
Integración personalizada local de Home Assistant para paneles de alarma Visonic PowerMax y PowerMaster por Ethernet (TCP / ESPHome / `visonic_proxy`) o USB/RS-232.

> **Versión mínima de Home Assistant:** Solo compatible con **Home Assistant `2026.12.0` o superior**.

- Arma/desarma el panel y anula (*bypass*) o reactiva sensores individuales
- Dispositivos y entidades nativas por zona, incluyendo diagnóstico (`Tamper`, `Batería`) y medición (`Temperatura`, `Iluminancia`)
- Interruptores X10/PGM, disparo de sirena/pánico/incendio/emergencia e imágenes de cámaras PIR en PowerMaster (con sensor de progreso y guardado de la ráfaga completa en JPG/GIF/MP4 en Medios de Home Assistant)
- Cambio automático a `38400` bps en conexiones directas PowerMaster mediante adaptadores `USR-TCP232-E2` (con *Sync Baudrate / RF2217 Similar* activo) o ESPHome
- Compatible con autodescubrimiento Zeroconf, reconfiguración directa e interfaz en español, inglés, francés, italiano y neerlandés
- Diseñada específicamente para trabajar con [`ShaneGooseman/visonic_proxy`](https://github.com/ShaneGooseman/visonic_proxy) (modo socket `5002` o WebSocket `8082`), siendo también compatible con el [`msp1974/visonic_proxy`](https://github.com/msp1974/visonic_proxy) original
- Documentación: [Inicio de la Wiki (ES)](https://github.com/ShaneGooseman/visonic-alarm-ng/wiki/Home-ES)

[![Open your Home Assistant instance and start setting up a new integration.](https://my.home-assistant.io/badges/config_flow_start.svg)](https://my.home-assistant.io/redirect/config_flow_start/?domain=visonic_alarm_ng)
