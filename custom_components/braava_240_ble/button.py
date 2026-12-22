"""Button platform for the iRobot Braava 240 BLE integration.

Exposes beep, spray, reset wetness, search Bluetooth again and a power-off
button that shuts down the robot completely (after power-off the robot
must be turned on physically).
"""

import logging

from homeassistant.components.button import ButtonDeviceClass, ButtonEntity
from homeassistant.helpers.entity import EntityCategory

from .const import DOMAIN
from .helpers import device_info

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Braava 240 buttons from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        BraavaBeepButton(coordinator),
        BraavaResetWetnessButton(coordinator),
        BraavaPowerOffButton(coordinator),
        BraavaSprayButton(coordinator),
        BraavaRediscoverButton(coordinator),
    ])


class BraavaBeepButton(ButtonEntity):
    """Button that triggers an audible beep on the Braava 240 (find robot)."""

    _attr_has_entity_name = True
    _attr_translation_key = "beep"
    _attr_icon = "mdi:volume-high"

    def __init__(self, coordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.address}_beep"
        self._attr_device_info = device_info(
            coordinator.address,
            sw_version=coordinator.sw_version,
            hw_version=coordinator.hw_version,
            serial_number=coordinator.serial_number,
        )

    async def async_press(self) -> None:
        """Send beep command to the robot."""
        _LOGGER.info("Beep requested for Braava 240")
        await self._coordinator.async_beep()


class BraavaResetWetnessButton(ButtonEntity):
    """Button that resets all wetness levels to defaults (medium)."""

    _attr_has_entity_name = True
    _attr_translation_key = "reset_wetness"
    _attr_icon = "mdi:restore"

    def __init__(self, coordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.address}_reset_wetness"
        self._attr_device_info = device_info(
            coordinator.address,
            sw_version=coordinator.sw_version,
            hw_version=coordinator.hw_version,
            serial_number=coordinator.serial_number,
        )

    async def async_press(self) -> None:
        """Reset all wetness levels to defaults."""
        _LOGGER.info("Reset wetness requested for Braava 240")
        await self._coordinator.async_reset_wetness()


class BraavaPowerOffButton(ButtonEntity):
    """Button that powers off the Braava 240."""

    _attr_has_entity_name = True
    _attr_translation_key = "power_off"
    _attr_icon = "mdi:power"
    _attr_entity_registry_enabled_default = False  # disabled by default – destructive action

    def __init__(self, coordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.address}_power_off"
        self._attr_device_info = device_info(
            coordinator.address,
            sw_version=coordinator.sw_version,
            hw_version=coordinator.hw_version,
            serial_number=coordinator.serial_number,
        )

    async def async_press(self) -> None:
        """Send power-off command to the robot."""
        _LOGGER.info("Power off requested for Braava 240")
        await self._coordinator.async_power_off()


class BraavaSprayButton(ButtonEntity):
    """Button that sprays water for half a second (nozzle test, as in the app)."""

    _attr_has_entity_name = True
    _attr_translation_key = "spray"
    _attr_icon = "mdi:spray"

    def __init__(self, coordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.address}_spray"
        self._attr_device_info = device_info(
            coordinator.address,
            sw_version=coordinator.sw_version,
            hw_version=coordinator.hw_version,
            serial_number=coordinator.serial_number,
        )

    async def async_press(self) -> None:
        """Send the spray command to the robot."""
        _LOGGER.info("Spray requested for Braava 240")
        await self._coordinator.async_spray()


class BraavaRediscoverButton(ButtonEntity):
    """Search Bluetooth again: who hears the robot now? Connects at once
    instead of waiting for the reconnect back-off. Fails when no adapter or
    proxy hears the robot."""

    _attr_has_entity_name = True
    _attr_translation_key = "rediscover"
    _attr_icon = "mdi:bluetooth-audio"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        self._coordinator = coordinator
        self._attr_unique_id = f"{coordinator.address}_rediscover"
        self._attr_device_info = device_info(
            coordinator.address,
            sw_version=coordinator.sw_version,
            hw_version=coordinator.hw_version,
            serial_number=coordinator.serial_number,
        )

    async def async_press(self) -> None:
        """Look for the robot again."""
        _LOGGER.info("Bluetooth search requested for Braava 240")
        await self._coordinator.async_rediscover()
