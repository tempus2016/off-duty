"""The devices and entities that are off on purpose right now, for alerts that are not Off Duty's own.

People have automations, templates and other tools that report whatever is unavailable. These lists are attributes of
the sensor that counts the devices off duty, so that anything that can read a state can leave them out.

A device that is left out here by mistake costs a needless alert. One that is in here by mistake hides a fault. So:

- In it: a device that is off duty, also when it is only marked, and the devices without a rule that follow it. And one
  that is on duty again while its integration is still unloaded: Off Duty itself is why it is unavailable then. That
  ends with the first try to start it, however that goes.
- Not in it: a device that must stay on, also while somebody works on it. One that should be back and is not. One with
  a rule on trial, or while Off Duty is paused: the sensor of the device says "on duty" then as well.
- A device that follows several others is only in it while all of those are.

Of a device: every entity that has a state, hidden ones too. Not a disabled one, which has none, and not Off Duty's own.
Only ids: whoever may read a state sees these, so no reason and no time.
"""

from __future__ import annotations

from typing import TYPE_CHECKING

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .devices import device_entities

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

# What of an entity in the registry decides whether it is in the list, and under which id.
_MATTERS = {"entity_id", "device_id", "disabled_by"}


def _is_silent(manager: OffDutyManager, state: DeviceState, device: dr.DeviceEntry) -> bool:
    if state.must_stay_on or state.not_back:
        return False
    # Not `state.unloaded`: right after a reload of Off Duty that is not known yet.
    return state.off_duty or device.config_entry_id in manager.unloaded


def followed_by(manager: OffDutyManager) -> dict[str, list[DeviceState]]:
    """The devices without a rule that follow others, by id, each with the watched devices it follows."""
    found: dict[str, list[DeviceState]] = {}
    for state in manager.devices.values():
        for device_id in manager.included(state):
            found.setdefault(device_id, []).append(state)
    return found


def silent_devices(manager: OffDutyManager) -> list[str]:
    """The ids of the devices that are off on purpose."""
    dev_reg = dr.async_get(manager.hass)
    silent = {
        state.device_id
        for state in manager.devices.values()
        if (device := dev_reg.async_get(state.device_id)) and _is_silent(manager, state, device)
    }
    following = {
        device_id
        for device_id, followed in followed_by(manager).items()
        if all(state.device_id in silent for state in followed)
    }
    return sorted(silent | following)


class SilentEntities:
    """The entities of those devices. Worked out again only when the devices or their entities changed."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._devices: list[str] | None = None
        self._entities: list[str] = []

    @callback
    def of(self, devices: list[str]) -> list[str]:
        if devices != self._devices:
            ent_reg = er.async_get(self._hass)
            self._entities = sorted(
                entity.entity_id for device_id in devices for entity in device_entities(ent_reg, device_id)
            )
            self._devices = devices
        return self._entities

    @callback
    def registry_changed(self, data: er.EventEntityRegistryUpdatedData) -> bool:
        """An entity was added, removed or changed. True when the list may be another one now."""
        if data["action"] == "update" and not _MATTERS & set(data["changes"]):
            return False
        self._devices = None
        return True
