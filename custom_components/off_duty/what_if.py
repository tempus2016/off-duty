"""What if it were another time: which devices would be off duty at a moment somebody chooses, up to a year ahead.

Three answers, and nothing in between:

- **Off duty** and **on duty** are certain, as far as anything is that is asked now: from the clock, the dates, the sun,
  the events a calendar has now, what was set by hand or planned with the end that was given, and the wait of a rule.
- **It depends** is everything else, with what it hangs on. A rule that reads a plug, a person, a number or anything
  else that nobody knows ahead is only here when that decides: "between 23:00 and 07:00 and its plug is off" depends on
  the plug at night, and is on duty for certain at noon. A kind of condition this module never heard of is not known.

A device that follows another one gets the answer of that device. That is why they are worked out in an order.

`coming.walk` follows each device from now to that moment, as it does for what is coming up, because a wake, a wait and
a time that was set by hand hang on what happens in between. Nothing is judged here.

NOT COUNTED, and the panel says so: what somebody does until then, a rule or an event that is changed, a holiday that
starts by itself, a mode that is turned on, an outage, and the boot delay. Devices that must stay on are left out: they
are never off duty.

Somebody who only looks may ask this too. An answer has device ids, one word of why, and the places of the conditions
it hangs on in a rule they see anyway: no reason, no event, no template, no address and no borrower. A device that is
lent out is "set by hand", as everywhere for them. `test_what_if.py` looks for what may not be in it.
"""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import UTC, datetime, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .access import require_read
from .coming import NOBODY_KNOWS, Device, Step, async_events, device_of, walk
from .const import CONF_RULE, RULE_SWITCH
from .past import Deadline, PastError, async_alone
from .planned import calendars_of, sunny
from .rules import (
    CalendarEvent,
    Hours,
    PublicDays,
    Span,
    _clock_edges,
    both_ways,
    exceptions,
    follow_order,
    followed,
    hangs_on,
    parts,
)
from .sun import SunEvents, sun_every_day
from .trial import on_trial
from .websocket import _require_manager

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

# How far ahead somebody can ask.
AHEAD = timedelta(days=366)
# How long one question may take, in seconds.
LIMIT = 20

# Why there is no answer.
OVER, TOO_FAR, NO_TIME, FAILED = "what_if_past", "what_if_far", "what_if_time", "what_if_failed"
# What the clocks do with the time that was asked for: it is not there on that day, or it is there twice.
SKIPPED, FIRST, SECOND = "skipped", "first", "second"
# What the answer for a device comes from.
RULE, HAND, SEEN, HOLIDAY, PLANNED, MODE = "rule", "hand", "seen", "holiday", "planned", "mode"
WOKEN, PAUSED, TRIAL, WAIT, PROBLEM = "woken", "paused", "trial", "wait", "problem"
WHY = frozenset({RULE, HAND, SEEN, HOLIDAY, PLANNED, MODE, WOKEN, PAUSED, TRIAL, WAIT, PROBLEM})


class NoAnswer(Exception):
    """The time that was asked for has no answer. `code` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


@dataclass(frozen=True)
class Question:
    """Everything that is needed from Home Assistant, taken in the event loop. The rest is done in a thread."""

    now: datetime
    at: datetime
    zone: tzinfo
    devices: tuple[Device, ...]
    sun: SunEvents = ([], [])
    planned: dict[str, list[CalendarEvent]] | None = None
    public: PublicDays | None = None


def moment(text: str, second: bool, zone: tzinfo) -> tuple[datetime, str | None]:
    """The moment it is this time where Home Assistant is, and what the clocks do with it.

    A time that is skipped that day is the moment the clocks change, because that is when a rule with that time begins.
    One that comes twice is the first of the two, or the second when that was asked for. Raises ValueError.
    """
    asked = datetime.strptime(text, "%Y-%m-%dT%H:%M")
    first, last = (asked.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))
    if first.astimezone(zone).replace(tzinfo=None) != asked:
        return _clock_edges(set(), last - timedelta(hours=3), first + timedelta(hours=3), zone)[0], SKIPPED
    if first == last:
        return first, None
    return (last, SECOND) if second else (first, FIRST)


def answer(question: Question, deadline: Deadline) -> list[dict[str, Any]]:
    """What each device does at that moment, in the order of the devices. In the executor."""
    now, at, zone = question.now, question.at, question.zone
    end = at + timedelta(seconds=1)
    by_id = {device.device_id: device for device in question.devices}
    needed = {target for device in question.devices for target in followed(device.rule)}
    others: dict[str, Hours] = {}
    # Devices with the same rule have the same hours: those are worked out once.
    same: dict[str, Hours] = {}
    found: dict[str, dict[str, Any]] = {}
    for device_id in follow_order({key: device.rule for key, device in by_id.items()}):
        deadline.look()
        device = by_id[device_id]
        known = question.sun, question.planned, question.public, others
        if device.hours is None:
            key = json.dumps([parts(device.rule), exceptions(device.rule)], sort_keys=True, default=str)
            if key not in same:
                try:
                    same[key] = Hours(*both_ways(device.rule, now, end, zone, *known))
                except (KeyError, TypeError, ValueError):
                    # A rule from edited storage that cannot be read: nothing is certain about it.
                    same[key] = NOBODY_KNOWS
            device = replace(device, hours=same[key])
        steps = list(walk(device, now, end, zone))
        if device_id in needed:
            others[device_id] = _off(steps)
        then = next(step for step in reversed(steps) if step.at <= at)
        why = _why(device, then)
        hangs: list[int] = []
        if why == RULE and then.off is None:
            if device.rule.get(CONF_RULE) == RULE_SWITCH:
                hangs = [0]
            elif device.hours is not NOBODY_KNOWS:
                hangs = hangs_on(device.rule, at, zone, *known)
            if not hangs:
                why = PROBLEM
        found[device_id] = {"id": device_id, "off": then.off, "why": why, "hangs_on": hangs}
    return [found[device.device_id] for device in question.devices]


def _off(steps: list[Step]) -> Hours:
    """When a device is off duty, for the ones that follow it. A pause changes nothing for those."""

    def spans(counts: Callable[[bool | None], bool]) -> list[Span]:
        listed: list[Span] = []
        begun: datetime | None = None
        for step in steps:
            if counts(step.would):
                begun = begun or step.at
            elif begun:
                listed.append((begun, step.at))
                begun = None
        return [*listed, (begun, None)] if begun else listed

    return Hours(spans(lambda would: would is True), spans(lambda would: would is not False))


def _why(device: Device, then: Step) -> str:
    """What decides at that moment, in the order of `OffDutyManager._evaluate_device`."""
    by_hand = device.by_hand and (device.hand_until is None or then.at < device.hand_until)
    if then.off:
        if then.planned and (not by_hand or device.until_seen):
            return PLANNED
        if then.hand:
            return HOLIDAY if device.holiday else HAND
        return MODE if then.mode else RULE
    if then.off is False:
        if then.would is not False:
            return PAUSED
        if then.woken:
            return WOKEN
        if then.mode:
            return MODE
        if on_trial(device.rule):
            return TRIAL
        return WAIT if then.holds else RULE
    if then.hand is None:
        return HOLIDAY if device.holiday else SEEN
    if then.mode:
        return MODE
    if then.holds is None:
        return RULE
    return WOKEN if then.woken is None else WAIT


@callback
def _gather(manager: OffDutyManager, zone: tzinfo) -> tuple[Device, ...]:
    """The devices that can go off duty."""
    devices = [device_of(manager, state, zone) for state in manager.devices.values() if not state.must_stay_on]
    if manager.holiday.by:
        # A holiday that started by itself also ends by itself: when somebody is home, or with the event.
        devices = [
            replace(device, until_seen=True) if device.holiday and not device.hand_until else device
            for device in devices
        ]
    return tuple(devices)


async def async_answer(hass: HomeAssistant, manager: OffDutyManager, text: str, second: bool) -> dict[str, Any]:
    """What the devices do at this time, as it is where Home Assistant is. Raises NoAnswer."""
    zone = dt_util.get_default_time_zone()
    now = dt_util.utcnow()
    try:
        at, clocks = moment(text, second, zone)
    except (ValueError, OverflowError) as err:
        raise NoAnswer(NO_TIME) from err
    if at <= now - timedelta(minutes=1):
        raise NoAnswer(OVER)
    if at > now + AHEAD:
        raise NoAnswer(TOO_FAR)
    # Within this minute is now.
    at = max(at, now)

    async def prepare() -> Callable[[], list[dict[str, Any]]]:
        devices = _gather(manager, zone)
        rules = [device.rule for device in devices if device.hours is None]
        wanted = sorted(set().union(*(calendars_of(rule) for rule in rules)))
        day = timedelta(days=1)
        read = await asyncio.gather(*(async_events(hass, entity, now - day, at + day) for entity in wanted))
        planned = {entity: events for entity, events in zip(wanted, read, strict=True) if events is not None}
        sun: SunEvents = ([], [])
        if any(sunny(rule) for rule in rules):
            sun = sun_every_day(hass, now, (at - now).days + 3, 2)
        question = Question(now, at, zone, devices, sun, planned, manager.public_holidays.days)
        return lambda: answer(question, Deadline(LIMIT))

    devices = await async_alone(hass, "what_if", prepare)
    return {
        "at": at.isoformat(),
        "days": (at.astimezone(zone).date() - now.astimezone(zone).date()).days,
        "clocks": clocks,
        "devices": devices,
    }


@require_read
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/what_if",
        # The time where Home Assistant is, without a zone: "2026-12-31T23:30".
        vol.Required("at"): vol.All(str, vol.Length(max=16)),
        # Of a time that comes twice when the clocks go back: the second.
        vol.Optional("second", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_what_if(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Which devices would be off duty at another time. Nothing is changed."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    try:
        found = await async_answer(hass, manager, msg["at"], msg["second"])
    except PastError as err:
        connection.send_error(msg["id"], err.code, str(err))
    except NoAnswer as err:
        connection.send_error(msg["id"], err.code, "There is no answer for that time.")
    except Exception as err:  # noqa: BLE001
        # Rules in edited storage can be anything. Not what is in them: that is private.
        _LOGGER.warning("What the devices do at another time could not be worked out: %s", type(err).__name__)
        connection.send_error(msg["id"], FAILED, "That could not be worked out.")
    else:
        connection.send_result(msg["id"], found)


COMMANDS = (ws_what_if,)
