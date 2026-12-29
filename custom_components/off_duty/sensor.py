"""Counts: how many devices are off duty, and how many must-stay-on devices are missing. And their uptime."""

from __future__ import annotations

import asyncio
from typing import Any

from homeassistant.components.sensor import SensorEntity, SensorStateClass
from homeassistant.const import PERCENTAGE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OffDutyConfigEntry
from .const import SIGNAL_DECIDED
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager
from .silence import SilentEntities, silent_devices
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
    # For alerts of others, about now. In a large house they are long: the history could not even keep them.
    _unrecorded_attributes = frozenset({"entities", "device_ids"})

    def __init__(self, manager: OffDutyManager) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_devices_off_duty"
        self._silent = SilentEntities(manager.hass)
        self._writes_soon: asyncio.Handle | None = None

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        self.async_on_remove(async_dispatcher_connect(self.hass, SIGNAL_DECIDED, self._updated))
        self.async_on_remove(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed))
        self.async_on_remove(self._not_soon)

    @callback
    def _registry_changed(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """Once for all changes of this moment: an integration that is removed takes its entities one by one."""
        if self._silent.registry_changed(event.data) and self._writes_soon is None:
            self._writes_soon = self.hass.loop.call_soon(self._write_now)

    @callback
    def _write_now(self) -> None:
        self._writes_soon = None
        self.async_write_ha_state()

    @callback
    def _not_soon(self) -> None:
        if self._writes_soon is not None:
            self._writes_soon.cancel()
            self._writes_soon = None

    @property
    def native_value(self) -> int:
        return self.manager.off_duty_count

    @property
    def extra_state_attributes(self) -> dict[str, list[str]]:
        silent = silent_devices(self.manager)
        return {
            "devices": sorted(s.name for s in self.manager.devices.values() if s.off_duty),
            # What is off on purpose, for alerts of others. Not the same devices as above: see silence.py.
            "entities": self._silent.of(silent),
            "device_ids": silent,
        }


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
