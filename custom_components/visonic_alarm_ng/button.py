"""Support for Visonic Camera PIR on-demand image download button."""
from __future__ import annotations

import logging
from collections.abc import Callable

from homeassistant.components.button import DOMAIN as BUTTON_DOMAIN
from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity import DeviceInfo
from homeassistant.helpers.entity_platform import AddEntitiesCallback
from homeassistant.util import slugify

from . import VisonicConfigEntry
from .const import DOMAIN, MANUFACTURER, VISONIC_TRANSLATION_KEY
from .core.client import VisonicClient
from .protocol.const import AlCommandStatus, AlPanelMode, AlSensorDevice

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(
    hass: HomeAssistant,
    entry: VisonicConfigEntry,
    async_add_entities: AddEntitiesCallback,
) -> None:
    """Set up the Visonic Camera PIR image download button."""

    @callback
    def async_add_button(device: AlSensorDevice) -> None:
        """Add Visonic Camera PIR image download button."""
        entities: list[ButtonEntity] = [
            VisonicImageButton(hass, entry.runtime_data.client, device)
        ]
        async_add_entities(entities)

    entry.runtime_data.dispatchers[BUTTON_DOMAIN] = async_dispatcher_connect(
        hass, f"{DOMAIN}_{entry.entry_id}_add_{BUTTON_DOMAIN}", async_add_button
    )


class VisonicImageButton(ButtonEntity):
    """Button entity to request a Camera PIR image on demand."""

    def __init__(
        self,
        hass: HomeAssistant,
        client: VisonicClient,
        visonic_device: AlSensorDevice,
    ) -> None:
        """Initialize the image download button."""
        self.hass = hass
        self._client: VisonicClient | None = client
        self._visonic_device: AlSensorDevice | None = visonic_device
        self._unsub_device: Callable[[], None] | None = self._visonic_device.onChange(self._on_change)
        self._unsub_client: Callable[[], None] | None = client.onChange(callback=self._on_client_change)
        self._unsub_registry: Callable[[], None] | None = client.register_sensor_entity(
            visonic_device.getDeviceID(), self
        )
        dname = visonic_device.createFriendlyName()
        pname = client.getMyString()
        self._name = str(pname + dname).lower()
        self._is_available = visonic_device.isEnrolled()
        self._attr_should_poll = False
        self._attr_has_entity_name = True
        self._attr_translation_key = VISONIC_TRANSLATION_KEY
        self._attr_unique_id = slugify(f"{self._name}_download_image")
        self._attr_name = "Download Image"
        self._attr_icon = "mdi:camera-retake"
        self._attr_device_info = DeviceInfo(
            identifiers={(DOMAIN, self._name)},
            manufacturer=MANUFACTURER,
        )

    async def async_will_remove_from_hass(self) -> None:
        """Unsubscribe when removed from Home Assistant."""
        if self._unsub_device is not None:
            self._unsub_device()
            self._unsub_device = None
        if self._unsub_client is not None:
            self._unsub_client()
            self._unsub_client = None
        if self._unsub_registry is not None:
            self._unsub_registry()
            self._unsub_registry = None
        self._visonic_device = None
        self._client = None
        self._is_available = False
        await super().async_will_remove_from_hass()

    @callback
    def _on_client_change(self) -> None:
        """Refresh availability when panel startup or mode changes."""
        if self.hass is not None and self.entity_id is not None:
            self.async_write_ha_state()

    @callback
    def _on_change(self, sensor: AlSensorDevice, _condition: object) -> None:
        """Update availability when the underlying device changes."""
        if self._visonic_device is not None:
            self._is_available = self._visonic_device.isEnrolled()
            if self.hass is not None and self.entity_id is not None:
                self.async_write_ha_state()

    def mark_disconnected(self) -> None:
        """Mark button unavailable while panel connection is down."""
        self._is_available = False
        if self.hass is not None and self.entity_id is not None:
            self.async_write_ha_state()

    def rebind_device(self, sensor: AlSensorDevice) -> None:
        """Re-bind button entity to a new AlSensorDevice instance after reconnect."""
        if self._unsub_device is not None:
            self._unsub_device()
        self._visonic_device = sensor
        self._unsub_device = self._visonic_device.onChange(self._on_change)
        self._is_available = self._visonic_device.isEnrolled()
        if self.hass is not None and self.entity_id is not None:
            self.async_write_ha_state()

    @property
    def available(self) -> bool:
        """Return True only when the integration has finished starting and the zone is enrolled."""
        return (
            self._is_available
            and self._client is not None
            and self._client.SystemStarted
            and self._client.getPanelMode()
            in (
                AlPanelMode.POWERLINK,
                AlPanelMode.POWERLINK_BRIDGED,
                AlPanelMode.STANDARD,
                AlPanelMode.STANDARD_PLUS,
            )
            and self._visonic_device is not None
            and self._visonic_device.isEnrolled()
            and not self._client.isImageDownloadInProgress()
        )

    async def async_press(self) -> None:
        """Request image download from the Camera PIR sensor."""
        if self._client is None or self._visonic_device is None:
            raise HomeAssistantError("Visonic panel is not connected")
        dev_id = self._visonic_device.getDeviceID()
        if dev_id is None:
            raise HomeAssistantError("Camera PIR sensor has no valid device ID")
        status = self._client.getJPG(dev_id, 11)
        if status != AlCommandStatus.SUCCESS:
            raise HomeAssistantError(
                f"Failed to request image for zone {dev_id}: {status}"
            )
