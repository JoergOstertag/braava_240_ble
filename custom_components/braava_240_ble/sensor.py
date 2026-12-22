"""Sensor platform for the iRobot Braava 240 BLE integration.

Exposes:
  - Battery percentage sensor
  - Robot state sensor (idle / cleaning / error)
  - Pad type sensor (which cleaning pad is attached)
  - Mission status and the iRobot app's message for it
  - Battery voltage, last mission
  - Lifetime statistics (missions, cleaning and on time, sensor events)
"""

import logging

from homeassistant.components import bluetooth
from homeassistant.components.sensor import (
    SensorDeviceClass,
    SensorEntity,
    SensorStateClass,
)
from homeassistant.const import PERCENTAGE, UnitOfElectricPotential, UnitOfTime
from homeassistant.helpers.entity import EntityCategory
from homeassistant.helpers.update_coordinator import CoordinatorEntity

from .const import DOMAIN, MESSAGE_NONE, MESSAGE_OPTIONS, MISSION_STATUS_MAP, PAD_TYPE_MAP
from .connection_path import paths_text
from .helpers import device_info

_LOGGER = logging.getLogger(__name__)


async def async_setup_entry(hass, entry, async_add_entities):
    """Set up Braava 240 sensors from a config entry."""
    coordinator = hass.data[DOMAIN][entry.entry_id]
    async_add_entities([
        BraavaStateSensor(coordinator),
        BraavaBatterySensor(coordinator),
        BraavaPadTypeSensor(coordinator),
        BraavaTotalMissionsSensor(coordinator),
        BraavaSuccessfulMissionsSensor(coordinator),
        BraavaFailedMissionsSensor(coordinator),
        BraavaTotalCleaningTimeSensor(coordinator),
        BraavaAverageMissionTimeSensor(coordinator),
        BraavaMissionStatusSensor(coordinator),
        BraavaMessageSensor(coordinator),
        BraavaLastErrorSensor(coordinator),
        BraavaBatteryVoltageSensor(coordinator),
        BraavaLastMissionSensor(coordinator),
        BraavaTotalOnTimeSensor(coordinator),
        *(
            BraavaCounterSensor(coordinator, key, icon)
            for key, icon in _COUNTERS
        ),
    ])


# Lifetime counters (GET_BBK_DATA): data key = translation key, icon
_COUNTERS = (
    ("wet_missions", "mdi:water"),
    ("damp_missions", "mdi:water-outline"),
    ("dry_missions", "mdi:broom"),
    ("reusable_missions", "mdi:recycle"),
    ("kidnaps", "mdi:hand-back-left"),
    ("wheel_drops", "mdi:tire"),
    ("front_cliffs", "mdi:stairs-down"),
    ("rear_cliffs", "mdi:stairs-down"),
    ("battery_overtemps", "mdi:thermometer-alert"),
    ("overcurrents", "mdi:flash-alert"),
    ("ble_connections", "mdi:bluetooth-connect"),
)


# ── Base ───────────────────────────────────────────────────────────────────────

class _BraavaSensorBase(CoordinatorEntity, SensorEntity):
    """Base class for Braava 240 sensors."""

    _attr_has_entity_name = True

    def __init__(self, coordinator, translation_key: str, data_key: str) -> None:
        super().__init__(coordinator)
        self._data_key = data_key
        self._attr_unique_id = f"{coordinator.address}_{data_key}"
        self._attr_translation_key = translation_key
        self._attr_device_info = device_info(
            coordinator.address,
            sw_version=coordinator.sw_version,
            hw_version=coordinator.hw_version,
            serial_number=coordinator.serial_number,
        )

    @property
    def available(self) -> bool:
        """Available once a value is known, live or stored.

        The robot is off between missions (its battery is charged outside
        the robot), so the last known value stays on show then, like core
        does for sleepy Bluetooth devices. Live connectivity has its own
        binary sensor.
        """
        if self.native_value is not None:
            return True
        return self._reachable()

    def _reachable(self) -> bool:
        """True while connected or in BLE range (advertising).

        The robot stops advertising while a GATT connection is up, so HA
        drops its last advertisement after a few minutes – checking only
        the advertisement would mark every sensor unavailable mid-mission.
        """
        if self.coordinator._connected:
            return True
        svc = bluetooth.async_last_service_info(
            self.hass, self.coordinator.address, connectable=True
        )
        return svc is not None

    @property
    def native_value(self):
        if self.coordinator.data:
            return self.coordinator.data.get(self._data_key)
        return None


# ── Concrete sensors ───────────────────────────────────────────────────────────

class BraavaStateSensor(_BraavaSensorBase):
    """Enum sensor showing the robot cleaning state."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = ["idle", "cleaning", "error"]
    _attr_icon = "mdi:robot-vacuum"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "robot_state", "robot_state_str")

    @property
    def available(self) -> bool:
        """Live state: only known while connected, like the vacuum entity."""
        return self.coordinator._connected

    @property
    def icon(self) -> str:
        state = self.native_value
        if state == "cleaning":
            return "mdi:robot-vacuum"
        if state == "error":
            return "mdi:robot-vacuum-alert"
        return "mdi:robot-vacuum-off"


class BraavaBatterySensor(_BraavaSensorBase):
    """Battery percentage sensor."""

    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_device_class = SensorDeviceClass.BATTERY
    _attr_state_class = SensorStateClass.MEASUREMENT

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "battery", "battery_level")


class BraavaPadTypeSensor(_BraavaSensorBase):
    """Enum sensor showing the attached cleaning pad type."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(dict.fromkeys(PAD_TYPE_MAP.values()))
    _attr_icon = "mdi:spray-bottle"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "pad_type", "pad_type_str")

    @property
    def icon(self) -> str:
        pad = self.native_value
        if pad and "wet" in pad:
            return "mdi:water"
        if pad and "dry" in pad:
            return "mdi:broom"
        if pad == "no_pad":
            return "mdi:close-circle-outline"
        return "mdi:spray-bottle"


# ── Lifetime statistics (from GET_BBK_DATA) ──────────────────────────────────

class BraavaTotalMissionsSensor(_BraavaSensorBase):
    """Total number of missions started."""

    _attr_icon = "mdi:counter"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "total_missions", "total_missions")


class BraavaSuccessfulMissionsSensor(_BraavaSensorBase):
    """Total number of successfully completed missions."""

    _attr_icon = "mdi:check-circle"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "successful_missions", "successful_missions")


class BraavaFailedMissionsSensor(_BraavaSensorBase):
    """Total number of failed missions."""

    _attr_icon = "mdi:alert-circle"
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "failed_missions", "failed_missions")


class BraavaTotalCleaningTimeSensor(_BraavaSensorBase):
    """Total cleaning time in hours."""

    _attr_icon = "mdi:clock-outline"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "total_cleaning_time", "total_cleaning_hours")


class BraavaAverageMissionTimeSensor(_BraavaSensorBase):
    """Average mission duration in minutes."""

    _attr_icon = "mdi:timer-outline"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "average_mission_time", "average_mission_minutes")


class BraavaTotalOnTimeSensor(_BraavaSensorBase):
    """Total time the robot was switched on, in hours."""

    _attr_icon = "mdi:power-settings"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_native_unit_of_measurement = UnitOfTime.HOURS
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "total_on_time", "total_ontime_hours")


class BraavaCounterSensor(_BraavaSensorBase):
    """A lifetime counter of the robot (missions per pad kind, events)."""

    _attr_state_class = SensorStateClass.TOTAL_INCREASING
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator, key: str, icon: str) -> None:
        super().__init__(coordinator, key, key)
        self._attr_icon = icon


# ── Mission, message, battery voltage, last mission ─────────────────────────

class BraavaMissionStatusSensor(_BraavaSensorBase):
    """Enum sensor with the mission status (result or error of the job)."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = list(dict.fromkeys(MISSION_STATUS_MAP.values()))
    _attr_icon = "mdi:clipboard-text-outline"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "mission_status", "mission_status")

    @property
    def available(self) -> bool:
        """Live state: only known while connected."""
        return self.coordinator._connected

    @property
    def native_value(self):
        status = (self.coordinator.data or {}).get("mission_status")
        return MISSION_STATUS_MAP.get(status) if status is not None else None

    @property
    def extra_state_attributes(self) -> dict:
        return {"raw": (self.coordinator.data or {}).get("mission_status")}


class BraavaMessageSensor(_BraavaSensorBase):
    """The iRobot app's message for the mission status, e.g. "Please charge
    the battery." (state text in the translations)."""

    _attr_device_class = SensorDeviceClass.ENUM
    _attr_options = MESSAGE_OPTIONS
    _attr_icon = "mdi:message-alert-outline"

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "message", "message")

    @property
    def available(self) -> bool:
        """Live state: only known while connected."""
        return self.coordinator._connected

    @property
    def native_value(self):
        data = self.coordinator.data or {}
        if data.get("mission_status") is None:
            return None
        return self.coordinator.message_key(data) or MESSAGE_NONE

class BraavaBatteryVoltageSensor(_BraavaSensorBase):
    """Battery voltage (diagnostic)."""

    _attr_device_class = SensorDeviceClass.VOLTAGE
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = UnitOfElectricPotential.VOLT
    _attr_suggested_display_precision = 2
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "battery_voltage", "current_voltage")


class BraavaLastMissionSensor(_BraavaSensorBase):
    """Duration of the last mission (GET_APP_DATA). The unit minutes is
    assumed; the other fields are raw values whose meaning is not verified."""

    _attr_icon = "mdi:history"
    _attr_device_class = SensorDeviceClass.DURATION
    _attr_native_unit_of_measurement = UnitOfTime.MINUTES
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "last_mission_duration", "last_mission_minutes")

    @property
    def extra_state_attributes(self) -> dict:
        data = self.coordinator.data or {}
        return {
            "mission_number": data.get("last_mission_number"),
            "room_size_raw": data.get("last_mission_room_size"),
            "ending_reason_raw": data.get("last_mission_ending_reason"),
            "pad_spot_virtual_wall_bits": data.get("last_mission_bits"),
        }


class BraavaLastErrorSensor(_BraavaSensorBase):
    """Last failed connection or command with time and cause. Always
    available: errors happen mostly while the robot is unreachable."""

    _attr_icon = "mdi:alert-outline"
    _attr_entity_category = EntityCategory.DIAGNOSTIC

    def __init__(self, coordinator) -> None:
        super().__init__(coordinator, "last_error", "last_error")

    @property
    def available(self) -> bool:
        return True

    @property
    def native_value(self):
        error = self.coordinator.last_error
        return error[:255] if error else None

    @property
    def extra_state_attributes(self) -> dict:
        return {
            "bluetooth_path": self.coordinator.connection_path,
            "bluetooth_heard_by": paths_text(self.coordinator.heard_by),
        }
