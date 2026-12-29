"""Coming up: the next changes Off Duty knows of, for a section of the overview.

Only what is certain. What nobody knows ahead is not in it, also not as "at the earliest" or "at the latest":

- A rule with nothing that is known ahead (a plug, a person, a host, a template, another device) gives no lines.
- A rule that needs such a condition as well ("between 23:00 and 07:00 and its plug is off") gives none either: it
  is not certain that the device goes off duty at 23:00. Nor is it for one with "or": it can be off duty already.
- So is a wait that can have begun earlier, a day of which nobody can tell whether it is a public holiday, and the
  hours of a calendar that cannot be read.

What somebody did by hand is counted in, as far as its end is known: a wake for a while, off duty until a date, a
holiday, a pause, a rule on trial and what is planned once. A mode that is on ends nobody knows when: from now on only
what its rule and the mode both say is certain. When such a time ends and nobody knows what the rule says
then, the line is that the rule decides again.

`walk` follows one device through the time to come, in the order `OffDutyManager._evaluate_device` decides in, and
`changes` makes the lines of it. The hours of the rule come from `rules.both_ways`: nothing judges a rule here.
`what_if.py` uses `walk` as well.

The list is short on purpose. Of each device only the next time it goes off duty and the next time it is back are in
it, or the rest of the week would be the same two lines again and again: the calendar has all of them. What several
devices do at the same moment is one line. It names devices by their id, and nothing else: no reason, no word of a
calendar, no name of somebody who has a device.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time as clock
from collections.abc import Collection, Iterator
from dataclasses import dataclass, replace
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from heapq import heappop, heappush
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import loans, trial
from .calendars import async_fetch
from .const import CONF_RULE, DOMAIN, RULE_MANUAL, RULE_SWITCH
from .planned import MAX_SOURCE_EVENTS, calendars_of, sunny
from .planned_off import PlannedOff
from .rules import UNSEEN, CalendarEvent, Hours, PublicDays, both_ways, exceptions, latest_off, parts
from .sun import SunEvents, SunTimes

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

DAYS = 7
MAX_LINES = 8
# The events of a calendar are read again after this long: every change of a device asks for the list anew.
CALENDAR_SECONDS = 300
CALENDAR_TIMEOUT = 10
# How soon, and how late, whoever shows the list asks again when nothing changed.
SOONEST, LATEST = 30, 3600

# What a line says.
OFF, ON, PLANNED, DECIDES = "off", "on", "planned", "decides"
TRIAL, WATCHED, HOLIDAY, LOAN = "trial", "watched", "holiday", "loan"
KINDS = frozenset({OFF, ON, PLANNED, DECIDES, TRIAL, WATCHED, HOLIDAY, LOAN})


# Of a rule nobody can know ahead, and of one that cannot be read.
NOBODY_KNOWS = Hours(could=[(datetime.min.replace(tzinfo=UTC), None)])
NEVER = Hours()


@dataclass(frozen=True)
class Device:
    """What is known now of one device that can go off duty."""

    device_id: str
    rule: dict
    # None until they are worked out. See `build`.
    hours: Hours | None = None
    # Off duty now. A wait of its rule says nothing about one that is.
    off: bool = False
    # Since when its rule holds without a break, and how long the wait that began then lasts.
    held_since: datetime | None = None
    wait: timedelta = timedelta()
    # Set by hand or on holiday: until when, if that is known, and whether being seen again ends it before that.
    by_hand: bool = False
    hand_until: datetime | None = None
    until_seen: bool = False
    holiday: bool = False
    planned: tuple[PlannedOff, ...] = ()
    # A mode that is on has it off duty (True) or keeps it on duty (False). Nobody knows when that ends.
    mode: bool | None = None
    # Woken: until when (None: until its rule next changes), and what the rule said then.
    woken: bool = False
    woken_until: datetime | None = None
    woken_base: bool = False
    # Off Duty is paused, and that keeps this device on duty: until when, if that is known.
    paused: bool = False
    paused_until: datetime | None = None


@dataclass(frozen=True)
class Change:
    at: datetime
    kind: str
    until: datetime | None = None


@dataclass(frozen=True)
class Step:
    """What a device does from `at` on, until the next step. None in any of these: nobody knows."""

    at: datetime
    off: bool | None
    # The same without a pause: what a device that follows this one goes by.
    would: bool | None
    # What it comes from: its rule without the wait, a wake, what was set by hand or is planned.
    holds: bool | None
    woken: bool | None
    hand: bool | None
    planned: PlannedOff | None
    # A mode makes the difference: it says so now, or from `at` on its rule says something else than the mode does.
    mode: bool = False


def walk(device: Device, now: datetime, end: datetime, zone: tzinfo) -> Iterator[Step]:
    """Follow the device from `now` to `end`, in the order `OffDutyManager._evaluate_device` decides in."""
    hours = device.hours or NOBODY_KNOWS
    todo = hours.edges() | {at for one in device.planned for at in (one.start, one.end)}
    todo |= {at for at in (device.hand_until, device.woken_until, device.paused_until) if at}
    if device.mode is not None:
        # It says what is so now, and nothing about a moment later: also not when the rule has no edge to look at.
        todo.add(now + timedelta(seconds=1))
    # In order, and a wait that begins on the way adds the moment it is over.
    ahead = [now, *sorted(at for at in todo if now < at < end)]

    began: datetime | None = None  # the first moment the rule can have begun to hold, without a break since
    sure: datetime | None = None  # since when it holds for sure
    woken: bool | None = device.woken
    before: bool | None = device.off
    last: datetime | None = None
    while ahead:
        at = heappop(ahead)
        if at == last:
            continue
        last = at
        holds = hours.at(at)
        if holds is False:
            began = sure = None
        else:
            began = began or (device.held_since if at == now and device.held_since else at)
            sure = (sure or (began if at == now else at)) if holds else None
        rule = holds
        if holds and began and sure:
            first = sure == device.held_since
            waited = sure + device.wait if first else latest_off(device.rule, began, sure, zone)[0]
            if at < waited and before is not True:
                # Not long enough. When it can have begun earlier, or can be off duty already, nobody knows.
                rule = None if before is None or began < sure else False
                if waited < end:
                    heappush(ahead, waited)
        said = holds
        by_mode = device.mode is not None and (at == now or rule is not device.mode)
        if by_mode:
            # It decides now. Later that is only certain while its rule says the same.
            said = rule = device.mode if at == now else None
        planned = next((one for one in device.planned if one.covers(at)), None)
        by_hand = device.by_hand and (device.hand_until is None or at < device.hand_until)
        hand: bool | None = True if planned else by_hand
        if by_hand and device.until_seen and not planned:
            hand = None
        if woken is not False:
            if device.woken_until:
                if at >= device.woken_until:
                    woken = False
                elif not hand and not (device.mode is not None and at == now) and said is not device.woken_base:
                    # Its rule changed, so that is in charge again. Or it can have: then nobody knows until the end.
                    # A mode that is still on by then leaves such a wake alone.
                    woken = None if said is None or hand is None or device.mode is not None else False
            elif planned:
                woken = False
            elif said is not device.woken_base:
                woken = None if said is None else False
        off = True if hand or rule else None if hand is None or rule is None else False
        if woken:
            off = False
        elif woken is None and off:
            off = None
        would = off
        if device.paused and (device.paused_until is None or at < device.paused_until):
            off = False
        yield Step(at, off, would, holds, woken, hand, planned, by_mode)
        before = off


def changes(device: Device, now: datetime, end: datetime, zone: tzinfo) -> list[Change]:
    """What is certain to change for this device after `now` and before `end`: only the first of each kind, and every
    time that is planned once. The end of a planned time is on the line of its start, so it has none of its own then.
    """
    found: dict[Any, Change] = {}
    listed: set[datetime] = set()  # the ends of the planned times that have a line
    before: bool | None = device.off
    for step in walk(device, now, end, zone):
        at, off, planned = step.at, step.off, step.planned
        if at > now:
            hand_ends = device.by_hand and at == device.hand_until
            if planned and planned.start == at and off and (before is not True or at in listed):
                found[at] = Change(at, PLANNED, planned.end)
                listed.add(planned.end)
            elif off and before is False:
                found.setdefault(OFF, Change(at, OFF))
            elif before and not off and at not in listed and not (hand_ends and device.holiday):
                if off is False:
                    found.setdefault(ON, Change(at, ON))
                elif hand_ends or any(one.end == at for one in device.planned):
                    found.setdefault(DECIDES, Change(at, DECIDES))
        before = off
    return sorted(found.values(), key=lambda change: change.at)


def together(changed: list[tuple[str, Change]], now: datetime, zone: tzinfo) -> list[dict[str, Any]]:
    """The list as the panel gets it: the first ones, and one line for what several devices do at the same moment."""
    lines: dict[tuple, list[str]] = {}
    for device_id, change in sorted(changed, key=lambda one: one[1].at):
        lines.setdefault((change.at, change.kind, change.until), []).append(device_id)
    today = now.astimezone(zone).date()
    return [
        {
            "at": at.isoformat(),
            "days": (at.astimezone(zone).date() - today).days,
            "kind": kind,
            **({"until": until.isoformat()} if until else {}),
            "devices": devices,
        }
        for (at, kind, until), devices in list(lines.items())[:MAX_LINES]
    ]


def build(
    devices: list[Device],
    others: list[tuple[str, Change]],
    now: datetime,
    end: datetime,
    zone: tzinfo,
    sun: SunEvents,
    planned: dict[str, list[CalendarEvent]],
    public: PublicDays | None,
    kinds: Collection[str] = KINDS,
) -> list[dict[str, Any]]:
    """The list. In the executor. Devices with the same rule have the same hours, so those are worked out once."""
    same: dict[str, Hours] = {}
    changed = list(others)
    for device in devices:
        if device.hours is None:
            key = json.dumps([parts(device.rule), exceptions(device.rule)], sort_keys=True, default=str)
            if key not in same:
                try:
                    same[key] = Hours(*both_ways(device.rule, now, end, zone, sun, planned, public))
                except (KeyError, TypeError, ValueError):
                    # A rule from edited storage that cannot be read: nothing is certain about it.
                    same[key] = NOBODY_KNOWS
            device = replace(device, hours=same[key])
        changed += [(device.device_id, change) for change in changes(device, now, end, zone)]
    # Before the list is cut, so nobody can tell from a short one that something was left out.
    return together([one for one in changed if one[1].kind in kinds], now, zone)


@callback
def device_of(manager: OffDutyManager, state: DeviceState, zone: tzinfo) -> Device:
    """What is known now of this device. Not for one that must stay on."""
    kind = state.rule.get(CONF_RULE)
    override = manager.overrides.get(state.device_id) or {}
    until = override.get("until")
    hours = None
    if state.on_trial or kind == RULE_MANUAL:
        hours = NEVER
    elif state.problem or kind == RULE_SWITCH:
        # A switch is somebody's to turn, and a rule that cannot work now can again.
        hours = NOBODY_KNOWS
    return Device(
        state.device_id,
        state.rule,
        hours,
        off=state.off_duty,
        held_since=state.held_since,
        wait=state.wait,
        by_hand=bool(override),
        # Its last day is the whole day.
        hand_until=_utc(date.fromisoformat(until) + timedelta(days=1), 0, zone) if until else None,
        until_seen=bool(override.get("until_seen")),
        holiday=bool(override.get("holiday")),
        planned=tuple(state.planned),
        mode=mode.off if (mode := manager.modes.of(state.device_id)) else None,
        woken=state.woken,
        woken_until=state.woken_until,
        woken_base=state.woken_base,
        # A pause does nothing for a device whose integration is never unloaded.
        paused=manager.paused and manager.can_unload(state),
        paused_until=manager.paused_until,
    )


def _silent(hass: HomeAssistant, entity: str) -> bool:
    """Whether a calendar is not there. Home Assistant answers for such a one as if it had no events."""
    state = hass.states.get(entity)
    return state is None or state.state in UNSEEN


async def async_events(hass: HomeAssistant, entity: str, start: datetime, end: datetime) -> list[CalendarEvent] | None:
    """The events of a calendar in this time, or None when they cannot be read now, or are too many."""
    own = er.async_get(hass).async_get(entity)
    # Off Duty's own calendar is refused when a rule is saved: only edited storage can have it.
    if _silent(hass, entity) or (own is not None and own.platform == DOMAIN):
        return None
    try:
        async with asyncio.timeout(CALENDAR_TIMEOUT):
            events = await async_fetch(hass, entity, start, end)
    except Exception as err:  # noqa: BLE001 - whatever a calendar raises
        _LOGGER.debug("Could not read the events of %s: %s", entity, err)
        return None
    return events if len(events) <= MAX_SOURCE_EVENTS else None


class Coming:
    """Gathers what the list is made of, and keeps the events of the calendars for some minutes."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        self._lock = asyncio.Lock()
        self._sun = SunTimes(hass, DAYS + 2)
        self._calendars: dict[str, tuple[float, list[CalendarEvent] | None]] = {}

    async def async_read(self, kinds: Collection[str]) -> dict[str, Any]:
        """The lines of these kinds, and after how many seconds to ask again when nothing changes before that."""
        async with self._lock:
            now = dt_util.utcnow()
            end = now + timedelta(days=DAYS)
            zone = dt_util.get_default_time_zone()
            devices, others = self._gather(now, end, zone)
            rules = [device.rule for device in devices if device.hours is None]
            planned = await self._events(set().union(*(calendars_of(rule) for rule in rules)), now, end)
            sun = self._sun.events(now) if any(sunny(rule) for rule in rules) else ([], [])
            public = self.manager.public_holidays.days
            read = {entity: events for entity, events in planned.items() if events is not None}
            lines = await self.hass.async_add_executor_job(
                build, devices, others, now, end, zone, sun, read, public, kinds
            )
        return {"lines": lines, "again": self._again(lines, now, zone, None in planned.values())}

    def _again(self, lines: list[dict[str, Any]], now: datetime, zone: tzinfo, unread: bool) -> int:
        """When the first line is over, and at midnight, when tomorrow becomes today. Something outside Off Duty can
        change as well, such as an event of a calendar: once an hour, and sooner when one could not be read."""
        tomorrow = datetime.combine(now.astimezone(zone).date() + timedelta(days=1), time(0), tzinfo=zone)
        # Off Duty looks at the clock every 15 seconds. When it does what the line says, that is asked for at once.
        left = [(datetime.fromisoformat(line["at"]) - now).total_seconds() + 20 for line in lines[:1]]
        left += [(tomorrow - now).total_seconds() + 1, CALENDAR_SECONDS if unread else LATEST]
        return round(max(SOONEST, min(left)))

    @callback
    def _gather(self, now: datetime, end: datetime, zone: tzinfo) -> tuple[list[Device], list[tuple[str, Change]]]:
        """The devices that can go off duty, and the changes that have nothing to do with their rules."""
        devices: list[Device] = []
        others: list[tuple[str, Change]] = []

        def note(device_id: str, kind: str, at: datetime | None) -> None:
            if at and now < at < end:
                others.append((device_id, Change(at, kind)))

        for state in self.manager.devices.values():
            if state.must_stay_on:
                if not state.maintenance_until_back:
                    # When it is back before that, it is watched from then on.
                    note(state.device_id, WATCHED, state.maintenance_until)
                continue
            device = device_of(self.manager, state, zone)
            devices.append(device)
            if device.holiday:
                # One line for all of them: what each device does then is not said.
                note(state.device_id, HOLIDAY, device.hand_until)
            if state.on_trial:
                note(state.device_id, TRIAL, trial.until_of(state.rule))
            override = self.manager.overrides.get(state.device_id)
            if (loan := loans.loan(override)) and not loans.is_due(override) and (back := loans.back_of(loan)):
                note(state.device_id, LOAN, _utc(back, loans.HOUR, zone))
        return devices, others

    async def _events(self, wanted: set[str], now: datetime, end: datetime) -> dict[str, list[CalendarEvent] | None]:
        """The events of these calendars. None for one that cannot be read now: its rules are then not known ahead."""
        self._calendars = {entity: kept for entity, kept in self._calendars.items() if entity in wanted}
        await asyncio.gather(*(self._read(entity, now, end) for entity in wanted))
        return {entity: self._calendars[entity][1] for entity in wanted}

    async def _read(self, entity: str, now: datetime, end: datetime) -> None:
        read, events = self._calendars.get(entity, (None, None))
        # One that did not answer is asked again sooner, but not on every change of a device.
        for_now = CALENDAR_SECONDS if events is not None else SOONEST
        if not _silent(self.hass, entity) and read is not None and clock.monotonic() - read < for_now:
            return
        events = await async_events(self.hass, entity, now - timedelta(days=1), end + timedelta(days=1))
        self._calendars[entity] = clock.monotonic(), events


def _utc(day: date, hour: int, zone: tzinfo) -> datetime:
    """This hour of a day where Home Assistant is."""
    return datetime.combine(day, time(hour), tzinfo=zone).astimezone(UTC)
