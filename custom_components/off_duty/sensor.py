"""Counts: how many devices are off duty, and how many must-stay-on devices are missing. And their uptime."""

from __future__ import annotations

from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OffDutyConfigEntry
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager
from .uptime import day_by_day


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    uptimes = [UptimeSensor(manager, state) for state in manager.devices.values() if state.must_stay_on]
    async_add_entities([OffDutyCount(manager), MissingCount(manager), *uptimes])


class OffDutyCount(OffDutyEntity, SensorEntity):
    _attr_translation_key = "devices_off_duty"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:power-sleep"

    def __init__(self, manager: OffDutyManager) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_devices_off_duty"

    @property
    def native_value(self) -> int:
        return self.manager.off_duty_count

    @property
    def extra_state_attributes(self) -> dict[str, list[str]]:
        return {"devices": sorted(s.name for s in self.manager.devices.values() if s.off_duty)}


class MissingCount(OffDutyEntity, SensorEntity):
    _attr_translation_key = "devices_missing"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_icon = "mdi:alert-circle-outline"

    def __init__(self, manager: OffDutyManager) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_devices_missing"

    @property
    def native_value(self) -> int:
        return self.manager.missing_count

    @property
    def extra_state_attributes(self) -> dict[str, list[str]]:
        return {"devices": sorted(s.name for s in self.manager.devices.values() if s.missing or s.switched_off)}


class UptimeSensor(OffDutyEntity, SensorEntity):
    """The share of the last 30 days a must-stay-on device was there. Unknown before an hour is known."""

    _attr_translation_key = "uptime"
    _attr_state_class = SensorStateClass.MEASUREMENT
    _attr_native_unit_of_measurement = PERCENTAGE
    _attr_suggested_display_precision = 2
    _attr_icon = "mdi:chart-timeline-variant"
    # For the dashboard card. In the history the state itself says it already.
    _unrecorded_attributes = frozenset({"today", "days", "outage_days"})

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_uptime"
        self._attr_translation_placeholders = {"device": state.name}

    @property
    def native_value(self) -> float | None:
        return self._state.uptime.figures.get("percent")

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        """The figures change once a minute at most, so this does not write a state on every look."""
        figures = self._state.uptime.figures
        names = ("days_7", "outages_30", "outages_7", "downtime_30", "maintenance_30", "since")
        return {
            "device_id": self._state.device_id,
            **{name: figures.get(name) for name in names},
            **day_by_day(figures),
        }
