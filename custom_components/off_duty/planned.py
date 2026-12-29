"""The off duty hours and dates that are planned, for the calendar entity. No Home Assistant objects.

Only what is known ahead: the clock, the dates, the sunsets, and the events of a calendar that was read for
the days asked. `rules.windows` works that out, the same way as for the timeline and for the preview in the
editor: nothing here judges a rule itself.

What nobody knows ahead is never promised:

- A rule that only has such conditions (a plug, a person, a host, a template, another device) gives nothing.
- A rule that needs such a condition as well ("between 23:00 and 07:00 and its plug is off") gives its hours
  with the condition in the name: "TV · if its plug is off".
- A rule that holds in its hours whatever the rest does ("between 23:00 and 07:00, or its plug is off") gives
  those hours. That the device can be off duty at other times too is in the description.

What somebody does by hand is not in it either: a holiday, a pause, a wake, off duty by hand. But a time that
somebody planned once is (planned_off.py), whatever the rule of its device is: it has a beginning and an end.
"""

from __future__ import annotations

import json
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo

from .const import (
    CONF_ABOVE,
    CONF_ATTRIBUTE,
    CONF_BELOW,
    CONF_CYCLE,
    CONF_DAYS,
    CONF_END_OFFSET,
    CONF_FOLLOWED,
    CONF_HOURS,
    CONF_MINUTES,
    CONF_NEGATE,
    CONF_ON_DUTY,
    CONF_PERSON,
    CONF_PUBLIC_HOLIDAYS,
    CONF_ROOM,
    CONF_RULE,
    CONF_START_OFFSET,
    CONF_WAIT_ELSE,
    CONF_WAITS,
    CONF_WEEKS,
    DEFAULT_AWAY_MINUTES,
    DEFAULT_IDLE_HOURS,
    DEFAULT_NUMBER_MINUTES,
    JOIN_AND,
    PUBLIC_AS_SUNDAY,
    PUBLIC_SKIP,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_NO_ANSWER,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SUN_DOWN,
    RULE_TEMPLATE,
    RULE_TIMES,
    WEEKDAYS,
)
from .planned_off import PlannedOff
from .rules import (
    Planned,
    PublicDays,
    by_public_holidays,
    conditions,
    everything,
    exceptions,
    minutes_of,
    not_known_ahead,
    parse_cycle,
    parse_month_day,
    parse_waits,
    parts,
    patterned,
    plain_wait,
    reads_of,
    soonest_off,
    states_of,
    unsure,
    wait_at,
    wait_of,
    windows,
    with_unit,
)

# How many days one question may cover. Home Assistant asks for what its calendar shows: a month at most.
MAX_DAYS = 100
# How many events one answer has at most: the first ones.
MAX_EVENTS = 10000
# A calendar a rule reads is only looked ahead in when it has no more events than this in the days asked.
MAX_SOURCE_EVENTS = 500
# Looked at around the days asked, so that a night that began before them has its real start. The longest
# stretch of a rule with times is a week less its hours on duty.
PAD = timedelta(days=8)
# The same for a rule with only dates: a season can last almost a year. So can the weeks a pattern leaves out.
PAD_DATES = timedelta(days=372)

_DAY_NAMES = {"mon": "Mon", "tue": "Tue", "wed": "Wed", "thu": "Thu", "fri": "Fri", "sat": "Sat", "sun": "Sun"}
_MONTHS = ("Jan", "Feb", "Mar", "Apr", "May", "Jun", "Jul", "Aug", "Sep", "Oct", "Nov", "Dec")
_IF = {RULE_PLUG_OFF: "if its plug is off", RULE_PLUG_POWER: "if its plug draws little"}
IF_THE_REST = "if the rest of its rule holds"
IF_NO_EXCEPTION = "if no exception holds"
ONCE = "Off duty, planned once by hand."
NOT_KNOWN = "It is not known yet which of these days are public holidays, so they count as ordinary days."


@dataclass(frozen=True)
class Device:
    """A watched device whose rule may unload it."""

    device_id: str
    name: str
    # None when its rule plans nothing: one on trial.
    rule: dict | None
    planned: tuple[PlannedOff, ...] = ()


@dataclass(frozen=True)
class Stretch:
    """One planned stretch of off duty of one device. An all-day one has dates: its end is the day after the last."""

    uid: str
    start: datetime | date
    end: datetime | date
    summary: str
    description: str
    # The moments themselves, in UTC, also for an all-day one: from midnight to midnight where Home Assistant is.
    low: datetime
    high: datetime

    @property
    def all_day(self) -> bool:
        return not isinstance(self.start, datetime)


def _month_day(text: str) -> str:
    month, day = parse_month_day(text)
    return f"{day} {_MONTHS[month - 1]}"


def _offset(minutes: float, event: str) -> str:
    if not minutes:
        return event
    return f"{abs(minutes):g} min {'after' if minutes > 0 else 'before'} {event}"


def _pattern(condition: dict) -> str:
    """Which weeks the times of a condition count in, and what a public holiday is to them. Nothing for every week."""
    besides = {PUBLIC_AS_SUNDAY: ", public holidays as a Sunday", PUBLIC_SKIP: ", not on public holidays"}
    return _weeks(condition) + besides.get(condition.get(CONF_PUBLIC_HOLIDAYS), "")


def _weeks(condition: dict) -> str:
    if CONF_CYCLE in condition:
        on, off, first = parse_cycle(condition[CONF_CYCLE])
        return f", {on} days on and {off} days off from {first.day} {_MONTHS[first.month - 1]} {first.year}"
    return f" in {condition[CONF_WEEKS]} weeks" if CONF_WEEKS in condition else ""


def _words(condition: dict, names: dict[str, str]) -> str:
    """One condition in words, for the description of an event."""
    if condition.get(CONF_NEGATE):
        return f"not {_words({key: value for key, value in condition.items() if key != CONF_NEGATE}, names)}"
    kind = condition.get(CONF_RULE)
    entity = condition.get("entity")
    if kind == RULE_TIMES:
        days = condition.get(CONF_DAYS) or []
        on = f" on {', '.join(_DAY_NAMES[day] for day in WEEKDAYS if day in days)}" if 0 < len(days) < 7 else ""
        on += _pattern(condition)
        if condition.get(CONF_ON_DUTY):
            return f"outside {condition['start']} to {condition['end']}{on}"
        return f"between {condition['start']} and {condition['end']}{on}"
    if kind == RULE_DATES:
        return f"from {_month_day(condition['start'])} to {_month_day(condition['end'])}, every year"
    if kind == RULE_SUN_DOWN:
        if CONF_BELOW in condition:
            return f"the sun is below {condition[CONF_BELOW]:g}°"
        first, last = condition.get(CONF_START_OFFSET, 0), condition.get(CONF_END_OFFSET, 0)
        if first or last:
            return f"from {_offset(first, 'sunset')} to {_offset(last, 'sunrise')}"
        return "the sun is down"
    if kind == RULE_CALENDAR:
        # Never the word of the rule or the name of an event: those are private.
        return f"during an event of {names.get(entity) or entity}"
    if kind == RULE_PLUG_OFF:
        return f"its plug is off ({entity})"
    if kind == RULE_PLUG_POWER:
        return f"its plug draws under {float(condition.get('watts', 0)):g} W ({entity})"
    if kind == RULE_ENTITY:
        if condition.get(CONF_ATTRIBUTE):
            # Every user can read this calendar, so not what an attribute has to say.
            return f"{reads_of(condition)} is as asked"
        *first, last = states_of(condition)
        return f"{entity} is {', '.join(first)} or {last}" if first else f"{entity} is {last}"
    if kind == RULE_NUMBER:
        # Without its unit: this is worked out away from the states.
        minutes = float(condition.get(CONF_MINUTES, DEFAULT_NUMBER_MINUTES))
        side, limit = ("under", CONF_BELOW) if CONF_BELOW in condition else ("over", CONF_ABOVE)
        return f"{reads_of(condition)} is {side} {with_unit(condition[limit])} for {minutes:g} min"
    if kind == RULE_IDLE:
        return f"{entity} was not used for {float(condition.get(CONF_HOURS, DEFAULT_IDLE_HOURS)):g} h"
    if kind == RULE_ROOM:
        room = names.get(f"room:{condition.get(CONF_ROOM)}") or "its room"
        return f"{room} has been empty for {minutes_of(condition):g} min"
    if kind == RULE_FOLLOWS:
        return f"{names.get(condition.get(CONF_FOLLOWED)) or 'the device it follows'} is off duty"
    if kind == RULE_GONE:
        other = names.get(condition.get(CONF_FOLLOWED)) or "its access point"
        return f"{other} has been gone for {minutes_of(condition):g} min"
    if kind == RULE_AWAY:
        minutes = float(condition.get(CONF_MINUTES, DEFAULT_AWAY_MINUTES))
        who = condition.get(CONF_PERSON)
        return f"{(names.get(who) or who) + ' is away' if who else 'nobody is home'} for {minutes:g} min"
    if kind == RULE_NO_ANSWER:
        # Never its address: every user can read this calendar.
        return "its address does not answer"
    if kind == RULE_TEMPLATE:
        return "its template is true"
    return "its rule says so"


def describe(rule: dict, names: dict[str, str]) -> str:
    """The rule in words: "Off duty between 23:00 and 07:00 on Sat, Sun and its plug is off (switch.tv_plug)."."""
    join, groups = parts(rule)
    texts = []
    for group_join, members in groups:
        text = f" {group_join} ".join(_words(member, names) for member in members)
        texts.append(f"({text})" if len(members) > 1 and len(groups) > 1 else text)
    sentence = f"Off duty {(' and ' if join == JOIN_AND else ', or ').join(texts)}."
    if besides := exceptions(rule):
        sentence += f" Not while {', or '.join(_words(exception, names) for exception in besides)}."
    if wait_of(rule):
        sentence += f" After a wait of {_waits_said(rule)}."
    return sentence


def _waits_said(rule: dict) -> str:
    """ "10 min", or "10 min (0 min from 23:00 to 07:00)" for a rule with another wait at some hours."""
    if CONF_WAITS not in rule:
        return f"{wait_of(rule).total_seconds() / 60:g} min"
    others = [
        f"{wait.total_seconds() / 60:g} min from {first:%H:%M} to {last:%H:%M}"
        for first, last, wait in parse_waits(rule[CONF_WAITS])
    ]
    return f"{plain_wait(rule):g} min ({', '.join(others)})"


def _spans(
    rule: dict,
    start: datetime,
    end: datetime,
    zone: tzinfo,
    sun: tuple[list[datetime], list[datetime]],
    planned: Planned,
    public: PublicDays | None = None,
) -> tuple[list[tuple[datetime, datetime]], bool, bool] | None:
    """The stretches of a rule that touch the days asked, whether the rest of the rule has to hold, and all-day."""
    dated = all(condition.get(CONF_RULE) == RULE_DATES for condition in everything(rule))
    found = windows(rule, start - PAD, end + PAD, zone, sun, planned, public=public)
    if found is None:
        return None
    spans, may = found
    if (
        (dated or any(patterned(condition) for condition in everything(rule)))
        and spans
        and (spans[0][0] <= start - PAD or spans[-1][1] >= end + PAD)
    ):
        # A season or a pattern of weeks that is going on: where it really begins and ends.
        spans, may = windows(rule, start - PAD_DATES, end + PAD_DATES, zone, sun, planned, public=public)

    def begins(low: datetime, high: datetime) -> datetime | None:
        # In hours that count only if the rest of the rule holds, that can come true later, in hours with a shorter wait.
        if may:
            return (found := soonest_off(rule, low, high, zone)) and found[0]
        return low + wait_at(rule, low, zone)

    # A stretch that is over before the wait is, never has the device off duty.
    waited = [(off, high) for low, high in spans if (off := begins(low, high)) and off < high]
    return [(low, high) for low, high in waited if low < end and high > start], may, dated and not wait_of(rule)


def _suffix(rule: dict, zone: tzinfo, sun, planned: Planned) -> str:
    known = not_known_ahead(rule, zone, sun, planned)
    if known and all(condition not in conditions(rule) for condition in known):
        return IF_NO_EXCEPTION
    kinds = {condition.get(CONF_RULE) for condition in known}
    return _IF.get(next(iter(kinds)), IF_THE_REST) if len(kinds) == 1 else IF_THE_REST


def once(device: Device, one: PlannedOff, zone: tzinfo) -> Stretch:
    """A time that is planned once. Its rule can have hours at the same time: those have an event of their own."""
    uid = f"{device.device_id}-once-{int(one.start.timestamp())}"
    return Stretch(uid, one.start.astimezone(zone), one.end.astimezone(zone), device.name, ONCE, one.start, one.end)


def stretches(
    devices: list[Device],
    start: datetime,
    end: datetime,
    zone: tzinfo,
    sun: tuple[list[datetime], list[datetime]],
    planned: Planned,
    names: dict[str, str],
    public: PublicDays | None = None,
) -> list[Stretch]:
    """Every planned stretch of off duty that touches the time from `start` to `end`, oldest first.

    `sun` has the sunsets and sunrises from before `start - PAD` to after `end + PAD`, `planned` the events
    of the calendars that rules read for the same days, and `names` the names of those calendars, of persons
    and of devices by their id. `public` tells the public holidays; a stretch that touches a day it does not know,
    counts that as an ordinary day and says so. Devices with the same rule are worked out once.
    """
    same: dict[str, tuple | None] = {}
    found: list[Stretch] = []
    for device in devices:
        found += [once(device, one, zone) for one in device.planned if one.start < end and one.end > start]
        if device.rule is None:
            continue
        # Only what says when: two rules that differ in their boot delay have the same hours.
        key = json.dumps(
            [
                parts(device.rule),
                exceptions(device.rule),
                wait_of(device.rule).total_seconds(),
                device.rule.get(CONF_WAITS),
                device.rule.get(CONF_WAIT_ELSE),
            ],
            sort_keys=True,
            default=str,
        )
        if key not in same:
            try:
                spans = _spans(device.rule, start, end, zone, sun, planned, public)
            except (KeyError, TypeError, ValueError):
                # A rule from edited storage that cannot be read: the manager says so, the calendar leaves it out.
                spans = None
            if spans is None or not spans[0]:
                same[key] = None
            else:
                calendars = [
                    names.get(condition.get("entity")) or ""
                    for condition in conditions(device.rule)
                    if condition.get(CONF_RULE) == RULE_CALENDAR and condition.get("entity") in planned
                ]
                more = [*dict.fromkeys(name for name in calendars if name)]
                if spans[1]:
                    more.append(_suffix(device.rule, zone, sun, planned))
                same[key] = (*spans, more, describe(device.rule, names))
        if same[key] is None:
            continue
        spans, _, all_day, more, _ = same[key]
        summary = " · ".join([device.name, *more])
        about = public if by_public_holidays(device.rule) else None
        for low, high in spans:
            description = same[key][-1]
            if about and unsure(about, low.astimezone(zone), high.astimezone(zone)):
                description += f" {NOT_KNOWN}"
            if all_day:
                first, last = low.astimezone(zone).date(), high.astimezone(zone).date()
                found.append(
                    Stretch(f"{device.device_id}-{first.isoformat()}", first, last, summary, description, low, high)
                )
            else:
                found.append(
                    Stretch(
                        f"{device.device_id}-{int(low.timestamp())}",
                        low.astimezone(zone),
                        high.astimezone(zone),
                        summary,
                        description,
                        low,
                        high,
                    )
                )
    found.sort(key=lambda stretch: (stretch.low, stretch.high, stretch.summary))
    return found[:MAX_EVENTS]


def seasonal(rule: dict) -> bool:
    """True for a rule whose next stretch can be months away: only dates, or times that do not count every week.

    Nothing else may be in it: the sun and the events of a calendar are not read that far ahead.
    """
    kinds = {condition.get(CONF_RULE) for condition in everything(rule)}
    weekly = not any(patterned(condition) for condition in everything(rule))
    return kinds == {RULE_DATES} or (kinds <= {RULE_DATES, RULE_TIMES} and not weekly)


def sunny(rule: dict) -> bool:
    """True for a rule with a sunset or sunrise in it: the sun's times are needed to look ahead."""
    return any(c.get(CONF_RULE) == RULE_SUN_DOWN and CONF_BELOW not in c for c in everything(rule))


def calendars_of(rule: dict) -> set[str]:
    """The calendars the rule and its exceptions read."""
    return {c["entity"] for c in everything(rule) if c.get(CONF_RULE) == RULE_CALENDAR and c.get("entity")}
