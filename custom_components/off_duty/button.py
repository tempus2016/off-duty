"""A button for each device with an off-duty rule: press it to wake the device, as the panel's Wake does."""

from __future__ import annotations

from typing import Any

from homeassistant.components.button import ButtonEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from . import OffDutyConfigEntry
from .access import async_check_wake
from .better_rule import async_by_person
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    # Not for a device that must stay on: it is never off duty, so there is nothing to wake.
    async_add_entities(WakeButton(manager, state) for state in manager.devices.values() if not state.must_stay_on)


class WakeButton(OffDutyEntity, ButtonEntity):
    """Back on duty now, without the boot delay, until the rule next changes: the action `off_duty.wake`.

    A press for a device that is on duty changes nothing and is no error, so an automation can press it
    before it needs the device without asking first.
    """

    _attr_translation_key = "wake"
    _attr_icon = "mdi:gesture-tap-button"

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_wake"
        self._attr_translation_placeholders = {"device": state.name}
        # The same id in every language of Home Assistant, so that examples and dashboards can be shared.
        self.entity_id = f"button.off_duty_{slugify(state.name)}_wake"

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        return {"device_id": self._state.device_id}

    async def async_press(self) -> None:
        await async_check_wake(self.hass, self._context)
        person = await async_by_person(self.hass, self._context)
        await self.manager.async_wake([self._state.device_id], person=person)
