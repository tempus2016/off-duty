"""For other custom integrations: is this device off on purpose?

    from custom_components.off_duty import api

`docs/for-developers.md` promises that what is in `__all__` stays: the names, what goes in and what comes out. The
rest of Off Duty can change at any time, so import nothing else from it. `tests/test_api.py` holds the promise.

**When it can be called.** At any moment after the import, from the event loop only. Off Duty does not have to be set up:
while it is not, while it starts or is reloaded, and while it is turned off, every device is on duty. Nothing here
raises for a device Off Duty does not know.

**What counts as off duty.** What `binary_sensor.off_duty_<device>` of the device says:

- A device with a rule: while it is off duty, also when it is only marked. Not while its rule is on trial or Off Duty is
  paused. And not any more during its boot delay: it should be coming back, though it can still be unavailable. Who
  wants to leave those out as well needs the lists on `sensor.off_duty_devices_off_duty` (silence.py).
- A device without a rule that follows the rule of another one of its integration has no sensor. It is off duty while
  the device it follows is, or all of them when it follows more than one.
- A device that must stay on: only while somebody works on it. Never because it is missing or switched off.
"""

from __future__ import annotations

from collections.abc import Callable
from typing import Final

from homeassistant.config_entries import SIGNAL_CONFIG_ENTRY_CHANGED, ConfigEntry, ConfigEntryChange, ConfigEntryState
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.dispatcher import async_dispatcher_connect

from .const import (
    CONF_RULE,
    DOMAIN,
    RULE_ATTRIBUTE,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_COMBINED,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_NO_ANSWER,
    RULE_NOT,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SAVED,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TIMES,
    RULE_UNLESS,
    RULE_WEEKS,
    SIGNAL_DECIDED,
    SIGNAL_UPDATE,
)
from .manager import DeviceState, OffDutyManager
from .rules import conditions, holding
from .silence import followed_by

__all__ = ["REASONS", "async_listen", "is_off_duty", "why"]

# Everything `why` can give. A new one can be added, none is ever renamed or taken away. So a code says less than the
# reason on the sensor: that one can have a name or the words of a template in it.
REASONS: Final = (
    "away",
    "by_hand",
    "calendar",
    "dates",
    "entity",
    "follows",
    "gone",
    "holiday",
    "idle",
    "maintenance",
    "mode",
    "no_answer",
    "number",
    "other",
    "planned",
    "plug_off",
    "plug_power",
    "room",
    "sun_down",
    "switch",
    "template",
    "times",
)

# The code of each kind of rule. Written out: the name of a kind may change, a code may not.
_CODES: Final = {
    RULE_AWAY: "away",
    RULE_CALENDAR: "calendar",
    RULE_DATES: "dates",
    RULE_ENTITY: "entity",
    RULE_FOLLOWS: "follows",
    RULE_GONE: "gone",
    RULE_IDLE: "idle",
    RULE_MANUAL: "by_hand",
    RULE_MUST_STAY_ON: "maintenance",
    RULE_NO_ANSWER: "no_answer",
    RULE_NUMBER: "number",
    RULE_PLUG_OFF: "plug_off",
    RULE_PLUG_POWER: "plug_power",
    RULE_ROOM: "room",
    RULE_SUN_DOWN: "sun_down",
    RULE_SWITCH: "switch",
    RULE_TEMPLATE: "template",
    RULE_TIMES: "times",
    # Read as an entity or a number, and as times: `conditions` gives those.
    RULE_ATTRIBUTE: "entity",
    RULE_WEEKS: "times",
    # Only around other conditions, or broken: those never have a device off duty by themselves.
    RULE_COMBINED: "other",
    RULE_NOT: "other",
    RULE_UNLESS: "other",
    # Read as what is saved, or gone.
    RULE_SAVED: "other",
}


@callback
def is_off_duty(hass: HomeAssistant, device_id: str) -> bool:
    """True while the device is off on purpose. `device_id` is its id in the device registry.

    False for a device Off Duty does not know, and while Off Duty is not running.
    """
    return bool(_off(_manager(hass), device_id))


@callback
def why(hass: HomeAssistant, device_id: str) -> str | None:
    """Why the device is off duty, as one of `REASONS`. None while `is_off_duty` is False.

    What somebody asked for goes before the rule: "by_hand", "holiday", "planned" or "mode". Of a rule with several conditions
    it is the first one that counts now. A device that follows the rule of another one has the reason of that one.
    Treat a code you do not know as "other": a later Off Duty can have more of them.
    """
    manager = _manager(hass)
    if manager is None or not (found := _off(manager, device_id)):
        return None
    return _code(manager, found[0])


@callback
def async_listen(hass: HomeAssistant, device_id: str, changed: Callable[[bool], None]) -> CALLBACK_TYPE:
    """Call `changed` with the new answer of `is_off_duty` each time it is another one. Returns what ends that.

    It begins with what `is_off_duty` says at this moment, and does not call for that. It goes on through a reload of Off
    Duty, which it only tells of when the answer is another one afterwards. When Off Duty is turned off or removed, or
    fails to start, every device is on duty, and `changed` is called with False for one that was not. When Off Duty is
    there again, so is this: it can also be called before Off Duty is set up for the first time.

    `changed` is a plain function, not a coroutine function. It is called in the event loop and should be quick. An error
    in it is logged and stops nothing. Call what is returned when your entry is unloaded; a second time does nothing.
    """
    known = is_off_duty(hass, device_id)
    ended = False

    @callback
    def look() -> None:
        nonlocal known
        # Ended by another listener during the same signal: that one is still sent to this one.
        if ended or _reloading(hass) or (now := is_off_duty(hass, device_id)) == known:
            return
        known = now
        changed(now)

    @callback
    def entry_changed(_change: ConfigEntryChange, entry: ConfigEntry) -> None:
        if entry.domain == DOMAIN:
            look()

    unsubs = [
        # Before anything is unloaded for it, and after everything else.
        async_dispatcher_connect(hass, SIGNAL_DECIDED, look),
        async_dispatcher_connect(hass, SIGNAL_UPDATE, look),
        async_dispatcher_connect(hass, SIGNAL_CONFIG_ENTRY_CHANGED, entry_changed),
    ]

    @callback
    def end() -> None:
        nonlocal ended
        ended = True
        while unsubs:
            unsubs.pop()()

    return end


def _manager(hass: HomeAssistant) -> OffDutyManager | None:
    """Only one that runs: during a start the answers are those of before, and none is worked out yet."""
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


def _reloading(hass: HomeAssistant) -> bool:
    """Off Duty is on its way to run again: what is known stands until it does. Not when it is being turned off."""
    passing = (ConfigEntryState.UNLOAD_IN_PROGRESS, ConfigEntryState.NOT_LOADED, ConfigEntryState.SETUP_IN_PROGRESS)
    return any(
        entry.state in passing and entry.setup_lock.locked() and entry.disabled_by is None
        for entry in hass.config_entries.async_entries(DOMAIN)
    )


def _off(manager: OffDutyManager | None, device_id: str) -> list[DeviceState]:
    """The watched devices this one is off duty by: itself, or those it follows. None of them when it is on duty."""
    if manager is None:
        return []
    own = manager.devices.get(device_id)
    found = [own] if own else followed_by(manager).get(device_id, [])
    return found if all(s.maintenance if s.must_stay_on else s.off_duty for s in found) else []


def _code(manager: OffDutyManager, state: DeviceState) -> str:
    if state.must_stay_on:
        return "maintenance"
    # A loan is "by_hand": that somebody has the device is private (loans.py).
    if by_hand := manager.by_hand(state):
        return "holiday" if by_hand.get("holiday") else "planned" if by_hand.get("planned") else "by_hand"
    if manager.asked(state):
        return "mode"
    # Right after a start there can be no answers yet, only that it is off duty: then the first condition.
    found = holding(state.rule, [check.off for check in state.checks]) or conditions(state.rule)
    return _CODES.get(found[0].get(CONF_RULE), "other") if found else "other"
