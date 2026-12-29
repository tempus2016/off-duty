"""What is worth a look before everybody is gone: the list in the dialog that starts holiday mode, and one message
for a holiday that started by itself.

ONLY A LIST. It is worked out when somebody asks, from what Off Duty and Home Assistant know at that moment. Nothing is
switched, no integration is loaded, and a holiday starts whatever is on it.

WHAT IS ON IT, the most serious first (`ORDER`):

- Off Duty is paused without an end: then a holiday unloads nothing. A pause with an end is over by itself.
- Something must stay on and its alerts go nowhere: no place was chosen, or none of them is there any more.
- A device that must stay on has an open alert or warning, or somebody works on it without an end: until they say that
  it is done, it is not watched. Its battery is at `LOW` percent or less, for a rule that has no limit of its own. Or
  the battery will probably be empty before the holiday ends, when that end is known.
- The plug of a device that will be off duty is on. That is the switch a wake turns on, or the one whose "off" is in
  its rule. Not one that also feeds a device that must stay on, nor one a device needs that stays on duty.

WHAT IS NOT, because it changes nothing while nobody is home: a rule on trial (a holiday unloads for real), a device that
did not come back (it goes off duty with the holiday, or its alert is open anyway), work that ends by the clock, and an
alert that has not lasted long enough yet.

THE MESSAGE. Once for each holiday that started by itself, and only when there is something. The turn is in the store
(`AutoHoliday.leaving`) and is over before the message is sent, so a restart never sends it twice. During Do not disturb
and in the first minutes after a start it waits, and is worked out when it goes. A holiday that is over by then has none.
A holiday by an action or the switch has none either: an automation started it, or somebody who sees the panel.
The forecast is only in it when somebody turned on that Off Duty tells of batteries.
"""

from __future__ import annotations

from collections.abc import Collection
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import (
    CONF_BATTERY_BELOW,
    CONF_ENTITY,
    CONF_NEGATE,
    CONF_RULE,
    CONF_SPARE,
    CONF_STATE,
    CONF_STATES,
    CONF_WAKE_SWITCH,
    RULE_ENTITY,
    RULE_PLUG_OFF,
)
from .health import battery
from .rules import conditions
from .season_start import LOW

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

PAUSED, NOWHERE = "paused", "nowhere"
WORK, BATTERY_LOW, EMPTY, PLUG = "work", "battery_low", "battery_empty", "plug_on"
ORDER = (
    PAUSED,
    NOWHERE,
    "missing",
    "switched_off",
    "value_wrong",
    "stuck",
    WORK,
    BATTERY_LOW,
    "quiet",
    "signal_weak",
    EMPTY,
    PLUG,
)
_ALERTS = ("missing", "switched_off", "value_wrong", "stuck", "quiet", "signal_weak")

# One thing on the list: its `key`, and what it is about. `id` is the device; the first two have none. `entity` is the
# plug, and `needed` the devices that need it. `level` is of the battery, `date` the day it is probably empty.
type Item = dict[str, Any]


def _plugs(rule: dict) -> set[str]:
    """The switches that give a device with this rule its power, as far as the rule says so."""
    found = {rule[CONF_WAKE_SWITCH]} if rule.get(CONF_WAKE_SWITCH) else set()
    for condition in conditions(rule):
        kind, entity = condition.get(CONF_RULE), condition.get(CONF_ENTITY)
        if not entity or condition.get(CONF_NEGATE):
            continue
        says = condition.get(CONF_STATES) or [condition.get(CONF_STATE)]
        if kind == RULE_PLUG_OFF or (kind == RULE_ENTITY and STATE_OFF in says and entity.startswith("switch.")):
            found.add(entity)
    return found


def _must_stay_on(hass: HomeAssistant, state: DeviceState) -> list[Item]:
    """What there is to know about one device that must stay on."""
    about = {"id": state.device_id}
    if state.maintenance:
        # Its alerts ended when the work began.
        return [{"key": WORK, **about}] if state.maintenance_until is None else []
    found: list[Item] = [{"key": key, **about} for key in _ALERTS if getattr(state, key)]
    if state.battery_low:
        found.append({"key": BATTERY_LOW, **about, "level": state.battery})
    elif CONF_BATTERY_BELOW not in state.rule:
        read = battery(hass, state.device_id)
        if read.low or (read.level is not None and read.level <= LOW):
            found.append({"key": BATTERY_LOW, **about, "level": read.level})
    return found


@callback
def look(hass: HomeAssistant, manager: OffDutyManager) -> list[Item]:
    """Everything that is known now, for every device. `fitting` leaves out what does not matter for one holiday."""
    devices = manager.devices.values()
    must = [state for state in devices if state.must_stay_on]
    found: list[Item] = []
    if manager.paused and manager.paused_until is None:
        found.append({"key": PAUSED})
    if must and not manager.alerts.reaches_somebody:
        found.append({"key": NOWHERE})
    for state in must:
        found += _must_stay_on(hass, state)
    feeds = {state.rule.get(key) for state in must for key in (CONF_ENTITY, CONF_SPARE)}
    needed: dict[str, list[str]] = {}
    for state in devices:
        if not state.must_stay_on:
            for plug in _plugs(state.rule) - feeds:
                needed.setdefault(plug, []).append(state.device_id)
    for plug, ids in needed.items():
        if (now := hass.states.get(plug)) and now.state == STATE_ON:
            found += [{"key": PLUG, "id": device_id, "entity": plug, "needed": ids} for device_id in ids]
    return found


async def async_batteries(manager: OffDutyManager, found: list[Item], now: datetime) -> list[Item]:
    """The batteries that will probably be empty some day, of devices of which nothing else is said about theirs."""
    said = {item["id"] for item in found if item["key"] in (BATTERY_LOW, WORK)}
    ids = [
        state.device_id
        for state in manager.devices.values()
        if state.must_stay_on and not state.maintenance and state.device_id not in said
    ]
    today = dt_util.as_local(now).date()
    return [
        {"key": EMPTY, "id": device_id, "date": (today + timedelta(days=int(days))).isoformat()}
        for device_id, days in (await manager.forecast.async_days(ids)).items()
    ]


def fitting(found: list[Item], chosen: Collection[str], until: date | None) -> list[Item]:
    """What matters for a holiday of these devices until this day, the most serious first. The panel does the same
    (`_leavingFor`), because there both can change while the dialog is open."""

    def fits(item: Item) -> bool:
        if item["key"] == PLUG:
            return all(device_id in chosen for device_id in item["needed"])
        if item["key"] == EMPTY:
            return until is not None and item["date"] <= until.isoformat()
        return True

    return sorted(filter(fits, found), key=lambda item: ORDER.index(item["key"]))
