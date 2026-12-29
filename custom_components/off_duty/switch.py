"""Switches: off duty by hand for each device, the rule "a switch says so", one that pauses Off Duty and one
for holiday mode, and one for each mode somebody made."""

from __future__ import annotations

from typing import Any

from homeassistant.components.switch import SwitchEntity
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.util import slugify

from . import OffDutyConfigEntry
from .access import admins_control, async_check_control
from .const import CONF_RULE, DOMAIN, RULE_SWITCH
from .entity import OffDutyEntity
from .manager import DeviceState, OffDutyManager
from .modes import Mode


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    manager = entry.runtime_data
    async_add_entities(
        [
            PausedSwitch(manager),
            HolidaySwitch(manager),
            *(ModeSwitch(manager, mode) for mode in manager.modes.all),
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
        await async_check_control(self.hass, self._context)
        await self.manager.async_pause()

    async def async_turn_off(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        await self.manager.async_resume()


class HolidaySwitch(OffDutyEntity, SwitchEntity):
    """On while a holiday runs. Turning it on starts one for the devices that were last chosen for a holiday.

    As the action `off_duty.start_holiday` without devices, and it counts as started by hand: holiday mode by
    itself does not end it. Before somebody chose devices in the panel it starts nothing and says so, and a
    device that must stay on is never part of it. Turning it off ends the holiday, whoever started it.
    """

    _attr_translation_key = "holiday"
    # Home Assistant exposes new switches to voice assistants by itself, but not one with a category.
    _attr_entity_category = EntityCategory.CONFIG
    _attr_icon = "mdi:beach"

    def __init__(self, manager: OffDutyManager) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_holiday"
        # The same id in every language of Home Assistant, so that examples and dashboards can be shared.
        self.entity_id = "switch.off_duty_holiday"

    @property
    def is_on(self) -> bool:
        return bool(self.manager.on_holiday)

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        on_holiday = self.manager.on_holiday
        return {
            # The devices that are off duty for the holiday, by device id.
            "devices": on_holiday,
            # Its last day (a date), or None: until somebody ends it.
            "until": next((self.manager.overrides[d]["until"] for d in on_holiday), None),
            # What started it: "away" or "calendar" for one that started by itself, None for by hand.
            "by": self.manager.holiday.by if on_holiday else None,
            # How many devices turning this on would put off duty: the last choice. 0 before the first one.
            "chosen": len(self.manager.holiday_choice),
            # Whether only administrators may turn it on or off: the dashboard card shows that.
            "admins_only": admins_control(self.hass),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        # One that runs stays as it is, with its devices and its end.
        if self.manager.on_holiday:
            return
        if not (devices := self.manager.holiday_choice):
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_holiday_choice")
        await self.manager.async_start_holiday(devices, None)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        if self.manager.on_holiday:
            await self.manager.async_end_holiday()


class ModeSwitch(OffDutyEntity, SwitchEntity):
    """On while this mode is on: it has its devices off duty, or keeps them on duty, whatever their rules say.

    Its name and icon are the ones somebody gave the mode. Its state is kept by Off Duty across restarts.
    """

    # Home Assistant exposes new switches to voice assistants by itself, but not one with a category.
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: OffDutyManager, mode: Mode) -> None:
        super().__init__(manager)
        self._mode = mode
        self._attr_unique_id = f"{manager.entry.entry_id}_mode_{mode.id}"
        self._attr_name = mode.name
        self._attr_icon = mode.icon
        self.entity_id = f"switch.off_duty_mode_{slugify(mode.name)}"

    @property
    def is_on(self) -> bool:
        return self._mode.id in self.manager.modes.on

    @property
    def extra_state_attributes(self) -> dict[str, Any]:
        since = self.manager.modes.on.get(self._mode.id)
        return {
            # What it does with its devices while it is on: "off_duty" or "on_duty".
            "does": self._mode.does,
            # Its devices, by device id. Without those that must stay on: a mode does nothing with them.
            "devices": self.manager.mode_devices(self._mode),
            "since": since.isoformat() if since else None,
            # Whether only administrators may turn it on or off.
            "admins_only": admins_control(self.hass),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        await self.manager.async_turn_mode(self._mode.id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        await self.manager.async_turn_mode(self._mode.id, False)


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
        await async_check_control(self.hass, self._context)
        await self.manager.async_set_switch(self._state.device_id, True)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        await self.manager.async_set_switch(self._state.device_id, False)


class ByHandSwitch(OffDutyEntity, SwitchEntity):
    """On while the device is set off duty by hand: the panel's Set off duty, the action `off_duty.set`, or a time
    that was planned once and is going on.

    Only what was set by hand. A device that is off duty by its rule, or for a holiday, has this switch off:
    its binary sensor tells that. Turning it off gives the device back to its rule (`off_duty.clear`).
    """

    _attr_translation_key = "by_hand"
    # Home Assistant exposes new switches to voice assistants by itself, but not one with a category.
    _attr_entity_category = EntityCategory.CONFIG

    def __init__(self, manager: OffDutyManager, state: DeviceState) -> None:
        super().__init__(manager)
        self._state = state
        self._attr_unique_id = f"{state.device_id}_manual"
        self._attr_translation_placeholders = {"device": state.name}
        # The same id in every language of Home Assistant, so that examples and dashboards can be shared.
        self.entity_id = f"switch.off_duty_{slugify(state.name)}_manual"

    @property
    def _override(self) -> dict[str, Any] | None:
        override = self.manager.by_hand(self._state)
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
            # The moment a planned time that is going on ends, or None.
            "planned_until": override.get("planned"),
        }

    async def async_turn_on(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        # Already set by hand, maybe with an end from the panel or an action: that stays as it is.
        if self._override is None:
            await self.manager.async_set([self._state.device_id], None, False)

    async def async_turn_off(self, **kwargs: Any) -> None:
        await async_check_control(self.hass, self._context)
        # A holiday is not ended from here: it has its own switch in the panel and its own action.
        if self._override is not None:
            await self.manager.async_clear([self._state.device_id])
