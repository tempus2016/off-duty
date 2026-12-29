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
            entities.append(WorkedOnSensor(manager, state))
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
        until = self._state.maintenance_until
        heard = self._state.last_heard
        off_since = self._state.off_since
        past = self._state.value_since
        same = self._state.stuck_since
        return {
            "device_id": self._state.device_id,
            "rule": "must_stay_on",
            "unavailable_since": since.isoformat() if since else None,
            "switched_off": self._state.switched_off,
            # Since when its switch is off, or None.
            "off_since": off_since.isoformat() if off_since else None,
            # While it is missing with a hub or an integration, and one alert stands for all their devices:
            # {"kind", "name"}. None for a device with an alert of its own.
            "cause": self.manager.cause_of(self._state),
            # Somebody is working on it, so there are no alerts: this sensor stays off. And until when, if it
            # has an end.
            "maintenance": self._state.maintenance,
            "maintenance_until": until.isoformat() if until else None,
            # Two warnings about a device that is there. This sensor stays off for them: it is for a device
            # that is gone. The level is the last one read while the rule watches the battery, and
            # `last_heard` is only there while the device is quiet: it would change with every message.
            "battery_low": self._state.battery_low,
            "battery": self._state.battery,
            "quiet": self._state.quiet,
            "last_heard": heard.isoformat() if self._state.quiet and heard else None,
            # An alert about a device that is there: a value it reports is past its limit. The number and since
            # when are only there while it is.
            "value_wrong": self._state.value_wrong,
            "value": self._state.value if self._state.value_wrong else None,
            "value_since": past.isoformat() if self._state.value_wrong and past else None,
            # And one about an entity that has said the same for too long. What it says is left out: that can be
            # any text, and every attribute is kept in the history.
            "stuck": self._state.stuck,
            "stuck_since": same.isoformat() if self._state.stuck and same else None,
            # And a warning about its signal: {"now", "usual", "limit", "unit"} while it is there. The numbers change
            # once a day at most. `limit`: where it dropped out before, or None.
            "signal_weak": self._state.signal_weak,
            "signal": self.manager.signal_shown(self._state),
        }


class WorkedOnSensor(OffDutyEntity, BinarySensorEntity):
    """On while somebody works on a must-stay-on device: for that time it is off on purpose.

    It has the name and the attributes of the sensor of a device with an off-duty rule, so that whatever
    reads those (a dashboard, another integration) leaves the device alone for as long as the work takes.
    Nothing is unloaded for it: the integration of a must-stay-on device always runs.
    """

    _attr_translation_key = "off_duty"

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_off_duty"
        self._attr_translation_placeholders = {"device": state.name}

    @property
    def is_on(self) -> bool:
        return self._state.maintenance

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        since, until = self._state.maintenance_since, self._state.maintenance_until
        return {
            "device_id": self._state.device_id,
            # Not must_stay_on: that is the rule of the sensor that says the device is missing.
            "rule": "maintenance",
            "reason": "Being worked on" if self._state.maintenance else None,
            "since": since.isoformat() if since else None,
            "unloaded": False,
            "maintenance_until": until.isoformat() if until else None,
            "included_devices": [],
        }
