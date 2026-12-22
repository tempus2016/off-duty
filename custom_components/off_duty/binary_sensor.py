"""One binary sensor per watched device: off duty, or missing for a must-stay-on device."""

from __future__ import annotations

from typing import Any

from homeassistant.components.binary_sensor import BinarySensorDeviceClass, BinarySensorEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OffDutyConfigEntry
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    entities: list[BinarySensorEntity] = []
    for state in manager.devices.values():
        if state.must_stay_on:
            entities.append(MissingSensor(manager, state))
        else:
            entities.append(OffDutySensor(manager, state))
    async_add_entities(entities)


class OffDutySensor(OffDutyEntity, BinarySensorEntity):
    """On while the device is off on purpose."""

    _attr_translation_key = "off_duty"

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_off_duty"
        self._attr_translation_placeholders = {"device": state.name}

    @property
    def is_on(self) -> bool:
        return self._state.off_duty

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return self.manager.attributes(self._state)


class MissingSensor(OffDutyEntity, BinarySensorEntity):
    """On while a must-stay-on device has been unavailable, or switched off, for longer than allowed."""

    _attr_translation_key = "missing"
    _attr_device_class = BinarySensorDeviceClass.PROBLEM

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_missing"
        self._attr_translation_placeholders = {"device": state.name}

    @property
    def is_on(self) -> bool:
        return self._state.missing or self._state.switched_off

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        since = self._state.unavailable_since
        return {
            "device_id": self._state.device_id,
            "rule": "must_stay_on",
            "unavailable_since": since.isoformat() if since else None,
            "switched_off": self._state.switched_off,
        }
