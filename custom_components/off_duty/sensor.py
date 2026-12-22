"""Counts: how many devices are off duty, and how many must-stay-on devices are missing."""

from __future__ import annotations

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OffDutyConfigEntry
from .entity import OffDutyEntity
from .manager import OffDutyManager


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    async_add_entities([OffDutyCount(manager), MissingCount(manager)])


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
