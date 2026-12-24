"""Switches: off duty by hand for each device, the rule "a switch says so", and one that pauses Off Duty."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.core import HomeAssistant
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from . import OffDutyConfigEntry
from .const import CONF_RULE, RULE_SWITCH
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    async_add_entities(
        [
            PausedSwitch(manager),
            *(
                OffDutySwitch(manager, state)
                for state in manager.devices.values()
                if state.rule.get(CONF_RULE) == RULE_SWITCH
            ),
            # Not for a device that must stay on: it cannot be set off duty.
            *(ByHandSwitch(manager, state) for state in manager.devices.values() if not state.must_stay_on),
        ]
    )


class PausedSwitch(OffDutyEntity, SwitchEntity):
    """On while Off Duty is paused: nothing is unloaded. Turning it on pauses until it is turned off."""

    _attr_translation_key = "paused"
    _attr_icon = "mdi:pause-circle-outline"

    def __init__(self, manager: OffDutyManager) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_paused"

    @property
    def is_on(self) -> bool:
        return self.manager.paused

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        until = self.manager.paused_until
        return {
            # When the pause ends by itself, or None.
            "until": until.isoformat() if until else None,
            # How many devices would be off duty now.
            "devices": self.manager.paused_count,
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await self.manager.async_pause()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await self.manager.async_resume()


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


class ByHandSwitch(OffDutyEntity, SwitchEntity):
    """On while the device is set off duty by hand: the panel's Set off duty, the action `off_duty.set`.

    Only what was set by hand. A device that is off duty by its rule, or for a holiday, has this switch off:
    its binary sensor tells that. Turning it off gives the device back to its rule (`off_duty.clear`).
    """

    _attr_translation_key = "by_hand"

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_manual"
        self._attr_translation_placeholders = {"device": state.name}
        # The same id in every language of Home Assistant, so that examples and dashboards can be shared.
        self.entity_id = f"switch.off_duty_{slugify(state.name)}_manual"

    @property
    def _override(self) -> dict[str, Any] | None:
        override = self.manager.overrides.get(self._state.device_id)
        return override if override and not override.get("holiday") else None

    @property
    def is_on(self) -> bool:
        return self._override is not None

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        override = self._override or {}
        return {
            "device_id": self._state.device_id,
            # The last day of something set by hand with an end (a date), or None.
            "until": override.get("until"),
            # True when it ends by itself once the device is seen again.
            "until_seen": bool(override.get("until_seen")),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        # Already set by hand, maybe with an end from the panel or an action: that stays as it is.
        if self._override is None:
            await self.manager.async_set([self._state.device_id], None, False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        # A holiday is not ended from here: it has its own switch in the panel and its own action.
        if self._override is not None:
            await self.manager.async_clear([self._state.device_id])
