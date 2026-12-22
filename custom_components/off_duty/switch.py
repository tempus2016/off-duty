"""A switch for each device whose rule is "a switch says so": on means off duty."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback

from . import OffDutyConfigEntry
from .const import CONF_RULE, RULE_SWITCH
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    async_add_entities(
        OffDutySwitch(manager, state) for state in manager.devices.values() if state.rule.get(CONF_RULE) == RULE_SWITCH
    )


class OffDutySwitch(OffDutyEntity, SwitchEntity):
    """Turn on to put the device off duty. Its state is kept by Off Duty across restarts."""

    _attr_translation_key = "off_duty_switch"
    _attr_icon = "mdi:power-sleep"

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_off_duty_switch"
        self._attr_translation_placeholders = {"device": state.name}

    @property
    def is_on(self) -> bool:
        return self._state.switch_on

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.manager.async_set_switch(self._state.device_id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.manager.async_set_switch(self._state.device_id, False)
