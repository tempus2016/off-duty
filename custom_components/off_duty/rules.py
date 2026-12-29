"""Pure rule checks: no Home Assistant objects, no clock. The manager feeds them states and times."""

from __future__ import annotations

import re
from bisect import bisect_right
from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass, field
from datetime import UTC, date, datetime, time, timedelta, tzinfo
from enum import Enum
from functools import cached_property
from itertools import product
from math import isfinite
from typing import Any

from .const import (
    CONF_ABOVE,
    CONF_ATTRIBUTE,
    CONF_AUTOMATIONS,
    CONF_BELOW,
    CONF_BOOT_ANSWER,
    CONF_BOOT_AUTO,
    CONF_BOOT_DELAY,
    CONF_CHARGE,
    CONF_CHECKLIST,
    CONF_CONDITION,
    CONF_CONDITIONS,
    CONF_CYCLE,
    CONF_DAYS,
    CONF_END_OFFSET,
    CONF_EVENT_SWITCH,
    CONF_EXERCISE,
    CONF_FOLLOWED,
    CONF_HOST,
    CONF_HOURS,
    CONF_JOIN,
    CONF_KEEP_LOGIN,
    CONF_MARK_ONLY,
    CONF_MINUTES,
    CONF_NEGATE,
    CONF_ON_DUTY,
    CONF_PERSON,
    CONF_PUBLIC_HOLIDAYS,
    CONF_ROOM,
    CONF_RULE,
    CONF_SAVED,
    CONF_SECOND,
    CONF_START_AFTER,
    CONF_START_EARLY,
    CONF_START_OFFSET,
    CONF_STATE,
    CONF_STATES,
    CONF_STOP_APP,
    CONF_TRIAL_UNTIL,
    CONF_TRIES,
    CONF_UNLESS,
    CONF_UPDATE_CHECK,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_WAITS,
    CONF_WAKE_LAN,
    CONF_WAKE_SWITCH,
    CONF_WEEKS,
    CONF_WHOLE,
    CONF_WORD,
    CYCLE_FROM,
    CYCLE_OFF,
    CYCLE_ON,
    DEFAULT_AWAY_MINUTES,
    DEFAULT_GONE_MINUTES,
    DEFAULT_IDLE_HOURS,
    DEFAULT_MINUTES,
    DEFAULT_NUMBER_MINUTES,
    DEFAULT_ROOM_MINUTES,
    DEFAULT_TRIES,
    EXCEPTIONS,
    FOLLOW_GONE,
    FOLLOW_LOOP,
    FOLLOW_MUST_STAY_ON,
    FOLLOW_SELF,
    GONE_LOOP,
    GONE_SELF,
    JOIN_AND,
    JOIN_OR,
    MAX_CONDITIONS,
    MAX_CYCLE_DAYS,
    MAX_GROUPS,
    MAX_SAID_LENGTH,
    MAX_START_EARLY,
    MAX_TRIES,
    MAX_WAIT,
    MAX_WAITS,
    PUBLIC_AS_SUNDAY,
    PUBLIC_SKIP,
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
    RULE_SCRIPTS,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TEXTS,
    RULE_TIMES,
    RULE_UNLESS,
    RULE_WEEKS,
    SAVABLE,
    STATE_HOME,
    TRY_WAIT_SECONDS,
    TURNABLE,
    WAIT_FROM,
    WAIT_MINUTES,
    WAIT_TO,
    WEEKDAYS,
    WEEKS_EVEN,
    WEEKS_ODD,
)

UNSEEN = frozenset({"unavailable", "unknown"})

_CLOCK = re.compile(r"^(\d{2}):(\d{2})(?::\d{2})?$")
_MONTH_DAY = re.compile(r"^(\d{2})-(\d{2})$")
_DAY = re.compile(r"20[0-9]{2}-[0-9]{2}-[0-9]{2}")


def parse_month_day(text: str) -> tuple[int, int]:
    """Parse "MM-DD" into (month, day). Raises ValueError on anything else, including 02-30."""
    match = _MONTH_DAY.match(str(text).strip())
    if not match:
        raise ValueError(f"not MM-DD: {text!r}")
    month, day = int(match.group(1)), int(match.group(2))
    date(2024, month, day)  # 2024 is a leap year, so 02-29 is allowed
    return month, day


def in_date_range(today: date, start: str, end: str) -> bool:
    """True when today falls between start and end ("MM-DD"), both included, every year.

    A range whose end comes before its start wraps over the new year: 11-01 to 03-31 covers
    November to March.
    """
    now = (today.month, today.day)
    first, last = parse_month_day(start), parse_month_day(end)
    if first <= last:
        return first <= now <= last
    return now >= first or now <= last


def parse_clock(text: str) -> time:
    """Parse "HH:MM", with or without seconds, which are dropped. Raises ValueError on anything else."""
    match = _CLOCK.match(str(text).strip())
    if not match:
        raise ValueError(f"not HH:MM: {text!r}")
    return time(int(match.group(1)), int(match.group(2)))


def parse_day(text: Any) -> date:
    """Parse "YYYY-MM-DD", in the years 2000 to 2099. Raises ValueError on anything else."""
    if not isinstance(text, str) or not _DAY.fullmatch(text):
        raise ValueError(f"not a day: {text!r}")
    return date.fromisoformat(text)


def parse_cycle(cycle: Any) -> tuple[int, int, date]:
    """So many days on, so many days off, and the first day on. Raises ValueError on anything else."""
    if not isinstance(cycle, dict) or set(cycle) != {CYCLE_ON, CYCLE_OFF, CYCLE_FROM}:
        raise ValueError("not a pattern of days")
    on, off = cycle[CYCLE_ON], cycle[CYCLE_OFF]
    if any(type(days) is not int or not 1 <= days <= MAX_CYCLE_DAYS for days in (on, off)):
        raise ValueError("not a number of days")
    return on, off, parse_day(cycle[CYCLE_FROM])


# Whether a day is a public holiday, or None when nobody can tell.
type PublicDays = Callable[[date], bool | None]


def patterned(condition: dict) -> bool:
    """Whether these times are not the same every week."""
    return CONF_WEEKS in condition or CONF_CYCLE in condition or CONF_PUBLIC_HOLIDAYS in condition


def by_public_holidays(rule: dict) -> bool:
    """Whether a condition or an exception of the rule needs to know which days are public holidays."""
    return any(CONF_PUBLIC_HOLIDAYS in condition for condition in everything(rule))


def unsure(public: PublicDays, first: datetime, last: datetime) -> bool:
    """Whether nobody can tell of a day between two local moments, or of the one before, if it is a public holiday."""
    start = first.date() - timedelta(days=1)
    return any(public(start + timedelta(days=ahead)) is None for ahead in range((last.date() - start).days + 1))


def ordinary(public: PublicDays | None) -> PublicDays | None:
    """The same days, with one nobody can tell anything about as an ordinary day."""
    return public and (lambda day: bool(public(day)))


def day_begins(condition: dict, public: PublicDays | None = None) -> Callable[[date], bool]:
    """Whether the times of a condition begin on a day: by its weekday, its weeks or pattern, and the public holidays.

    A public holiday counts as a Sunday of that same week, or not at all. A day nobody can tell anything about is an
    ordinary day, and so is every day without `public`. Raises ValueError for a condition that cannot be read.
    """
    wanted, counts = condition.get(CONF_DAYS) or WEEKDAYS, day_counts(condition)
    way = condition.get(CONF_PUBLIC_HOLIDAYS)

    def begins(day: date) -> bool:
        weekday = WEEKDAYS[day.weekday()]
        if way and public and public(day):
            if way == PUBLIC_SKIP:
                return False
            weekday = WEEKDAYS[-1]
        return weekday in wanted and (counts is None or counts(day))

    return begins


def day_counts(condition: dict) -> Callable[[date], bool] | None:
    """Which days the weeks or the pattern of a condition has, or None for every week. Raises ValueError for neither.

    A week is one of the calendar: from Monday, and week 1 has the first Thursday of the year. A year of 53 weeks
    ends with an odd week, and the next begins with one. A pattern of days on and off goes on for ever, and also
    back: before its first day it counts as if it had begun long ago. So a day has one answer, whenever it is asked.
    """
    if CONF_PUBLIC_HOLIDAYS in condition and condition[CONF_PUBLIC_HOLIDAYS] not in (PUBLIC_AS_SUNDAY, PUBLIC_SKIP):
        raise ValueError("not a way to treat a public holiday")
    if CONF_WEEKS not in condition and CONF_CYCLE not in condition:
        return None
    if CONF_CYCLE in condition:
        if CONF_WEEKS in condition:
            raise ValueError("weeks or a pattern of days, not both")
        on, off, first = parse_cycle(condition[CONF_CYCLE])
        return lambda day: (day - first).days % (on + off) < on
    if condition[CONF_WEEKS] not in (WEEKS_ODD, WEEKS_EVEN):
        raise ValueError("not odd or even")
    odd = condition[CONF_WEEKS] == WEEKS_ODD
    return lambda day: day.isocalendar().week % 2 == odd


def in_time_window(
    local: datetime,
    start: str,
    end: str,
    days: list[str] | None = None,
    begins: Callable[[date], bool] | None = None,
) -> bool:
    """True from start up to end ("HH:MM") on the given weekdays, in local time.

    `begins` says of a day whether a window begins on it, instead of the weekdays: see `day_begins`.

    A window whose end is not after its start runs into the next day, and belongs to the day it
    starts on: 23:00 to 07:00 on "fri" ends on Saturday morning. Equal times make 24 hours.
    """
    first, last, clock = parse_clock(start), parse_clock(end), local.time()
    today, begins = local.date(), begins or day_begins({CONF_DAYS: days})
    if first < last:
        return first <= clock < last and begins(today)
    return (clock >= first and begins(today)) or (clock < last and begins(today - timedelta(days=1)))


def off_for_public_holiday(rule: dict, local: datetime, public: PublicDays | None) -> bool:
    """Whether hours on duty are not there now because of a public holiday: on an ordinary day they would be."""
    if not public or CONF_PUBLIC_HOLIDAYS not in rule or not rule.get(CONF_ON_DUTY):
        return False
    hours = local, rule["start"], rule["end"]
    return not in_time_window(*hours, begins=day_begins(rule, public)) and in_time_window(
        *hours, begins=day_begins(rule)
    )


type SunWindow = tuple[datetime | None, datetime | None]


def sun_windows(
    sunsets: list[datetime], sunrises: list[datetime], start_offset: float, end_offset: float
) -> list[SunWindow]:
    """The nights in a row of sunsets and sunrises, each from its sunset to the next sunrise, moved by the offsets.

    The offsets are minutes after the sunset and after the sunrise; below zero is before. A night that
    began before the first sunset has no start, and one whose sunrise comes after the last one has no
    end: near the poles that can be weeks. A night the offsets leave nothing of is left out.
    """
    start_by, end_by = timedelta(minutes=start_offset), timedelta(minutes=end_offset)
    windows: list[SunWindow] = []
    if sunrises and (not sunsets or sunrises[0] < sunsets[0]):
        windows.append((None, sunrises[0] + end_by))
    for sunset in sunsets:
        later = bisect_right(sunrises, sunset)
        sunrise = sunrises[later] if later < len(sunrises) else None
        windows.append((sunset + start_by, sunrise + end_by if sunrise else None))
    return [(start, end) for start, end in windows if start is None or end is None or start < end]


def sun_window(windows: list[SunWindow], now: datetime) -> SunWindow | None:
    """The night that `now` is in, if any."""
    for start, end in windows:
        if (start is None or start <= now) and (end is None or now < end):
            return start, end
    return None


# What a condition reads: a state, or what an attribute says. One that is a list says several things.
type Said = str | tuple[str, ...] | None


def attribute_says(value: Any) -> Said:
    """The value of an attribute as text, to hold against what a rule waits for. Written as in JSON: true, 21, TV.

    "unavailable" for one that is not there, is empty or is no text, number, yes or no, or list of those: as with an
    entity that is unavailable, the last answer stands. A list with nothing in it does say something.
    """
    if isinstance(value, list | tuple | set | frozenset):
        return tuple(said for item in value if isinstance(said := attribute_says(item), str) and said not in UNSEEN)
    if isinstance(value, Enum):
        value = value.value
    if isinstance(value, bool):
        return "true" if value else "false"
    if isinstance(value, date | time):
        return value.isoformat()
    if isinstance(value, float) and value.is_integer() and abs(value) < 1e15:
        value = int(value)
    if not isinstance(value, str | int | float) or not (said := str(value).strip()):
        return "unavailable"
    return said


def reads_of(condition: dict) -> str:
    """What a condition looks at, as reasons write it: "sensor.x", or "media_player.x (source)" for an attribute."""
    entity, attribute = condition.get("entity"), condition.get(CONF_ATTRIBUTE)
    # The panel takes it apart again, so no brackets inside the brackets.
    return f"{entity} ({attribute.replace('(', '[').replace(')', ']')})" if attribute else str(entity)


def _quoted(said: str) -> str:
    """What an attribute has to say, for a reason. Between quotes, so it can be taken out for who may not read it."""
    return "…" if len(said) > MAX_SAID_LENGTH else f"“{said.replace('“', '').replace('”', '')}”"


def to_float(state: Said) -> float | None:
    """A state as a number, or None when it is not one."""
    if state is None or state in UNSEEN:
        return None
    try:
        number = float(state)
    except (TypeError, ValueError):
        return None
    # "nan" and "inf" are numbers to Python. As a reading they say nothing.
    return number if isfinite(number) else None


@dataclass
class PowerTrack:
    """When the plug's power first went under the threshold, for the plug_power rule.

    The away rule keeps the moment somebody was first seen to be away in it too, the no_answer rule the
    moment its host first did not answer, the gone rule the moment its access point was first gone, and the
    number rule the moment its number first passed the limit.
    The idle rule and the room rule have more to remember than that: see idle.py and rooms.py.
    """

    below_since: datetime | None = None

    def reset(self) -> None:
        """Forget what was counted."""
        self.below_since = None


def power_low(value: float | None, watts: float, minutes: float, track: PowerTrack, now: datetime) -> bool:
    """True once the power has stayed under `watts` for `minutes`. Updates `track`.

    A reading that is not a number (the plug is unavailable) neither starts nor ends the
    wait: the plug's own outage says nothing about the device behind it.
    """
    if value is None:
        if track.below_since is None:
            return False
        return now - track.below_since >= timedelta(minutes=minutes)
    if value >= watts:
        track.below_since = None
        return False
    if track.below_since is None:
        track.below_since = now
    return now - track.below_since >= timedelta(minutes=minutes)


def with_unit(value: float, unit: str | None = None) -> str:
    """A number with its unit, as people write it: "5 °C", "40%", "-6°".

    With up to 12 digits, so a meter reading of 1234567.5 kWh stays what it is.
    """
    text = f"{value:.12g}"
    if not unit:
        return text
    return f"{text}{unit}" if unit in ("%", "°") else f"{text} {unit}"


def past_limit(value: float, rule: dict) -> bool:
    """Whether the number is past the limit of a number rule: under `below`, or over `above`. The limit is neither."""
    if CONF_BELOW in rule:
        return value < rule[CONF_BELOW]
    return CONF_ABOVE in rule and value > rule[CONF_ABOVE]


def past_long(value: float | None, rule: dict, minutes: float, track: PowerTrack, now: datetime) -> bool:
    """True once the number has been past the limit of its rule for `minutes`. Updates `track`.

    Without a number (the sensor is unavailable) the manager does not ask: the last answer stands, and the
    wait neither starts nor ends.
    """
    if value is None:
        return False
    if not past_limit(value, rule):
        track.below_since = None
        return False
    if track.below_since is None:
        track.below_since = now
    return now - track.below_since >= timedelta(minutes=minutes)


def states_of(rule: dict) -> list[str]:
    """The states an entity condition waits for. One is kept under "state", as ever, and several under "states"."""
    return [str(state) for state in rule.get(CONF_STATES) or [rule.get(CONF_STATE)]]


def state_among(rule: dict, state: Said) -> str | None:
    """Which of the states of an entity condition this is, as the rule writes it, or None. Capitals do not matter.

    Of an attribute that is a list, one item that is equal is enough.
    """
    if state is None:
        return None
    said = {item.casefold() for item in ((state,) if isinstance(state, str) else state)}
    return next((wanted for wanted in states_of(rule) if wanted.casefold() in said), None)


def minutes_of(rule: dict) -> float:
    """How many minutes a condition has to last before it counts. 0 for a kind that counts at once."""
    kind = rule.get(CONF_RULE)
    if kind == RULE_PLUG_POWER:
        return float(rule.get(CONF_MINUTES, 0))
    if kind == RULE_IDLE:
        return float(rule.get(CONF_HOURS, DEFAULT_IDLE_HOURS)) * 60
    usual = {
        RULE_NUMBER: DEFAULT_NUMBER_MINUTES,
        RULE_AWAY: DEFAULT_AWAY_MINUTES,
        RULE_NO_ANSWER: DEFAULT_MINUTES,
        RULE_ROOM: DEFAULT_ROOM_MINUTES,
        RULE_GONE: DEFAULT_GONE_MINUTES,
    }
    return float(rule.get(CONF_MINUTES, usual[kind])) if kind in usual else 0.0


def last_stands(rule: dict, state: Said) -> bool:
    """True when this state of the entity a condition reads is nothing to go by: the last answer stands.

    Not for the kinds that wait for some minutes with a state that is not there: `power_low` and `away_long`
    look at that themselves, because their minutes go on. Nor for a room, which has several: see rooms.py.
    """
    kind = rule.get(CONF_RULE)
    if kind == RULE_NUMBER:
        # Unavailable, or a sensor that gives a text for once.
        return to_float(state) is None
    return kind in (RULE_PLUG_OFF, RULE_ENTITY, RULE_IDLE, RULE_CALENDAR, RULE_SUN_DOWN) and (
        state is None or state in UNSEEN
    )


def not_told(
    condition: dict, off: bool, known: bool, track: PowerTrack, people: list[str | None] | None = None
) -> bool:
    """True when the answer `off` of a condition that is turned round is no answer, so the last one stands.

    Judged as it is written, a condition is not true while nobody knows where a person is, and while its minutes
    count. Turned round, both would have a device off duty for something nobody saw. So who cannot be told
    leaves the last answer, and until the condition had a first answer (`known`) its minutes are waited for: a number
    that has been past its limit for hours, but that Off Duty sees for the first time, may not unload a thing.
    """
    if not condition.get(CONF_NEGATE):
        return False
    if condition.get(CONF_RULE) == RULE_AWAY and is_away(people or []) is None:
        return True
    return off and not known and track.below_since is not None


def is_away(people: list[str | None]) -> bool | None:
    """Whether these people are all away, or None when that cannot be told. Each one is the state of a person.

    One person at home is enough for False, whatever is known about the others. A person whose state is
    unavailable or unknown could be at home: never count that as away, or a restart of Home Assistant
    would look like an empty house.
    """
    if STATE_HOME in people:
        return False
    if not people or any(state is None or state in UNSEEN for state in people):
        return None
    return True


def away_long(people: list[str | None], minutes: float, track: PowerTrack, now: datetime) -> bool:
    """True once these people have all been away for `minutes`. Updates `track`.

    While it cannot be told, the wait neither starts nor ends, as with a plug that is unavailable.
    Somebody coming home ends it at once.
    """
    away = is_away(people)
    if away is False:
        track.below_since = None
        return False
    if track.below_since is None:
        if away is None:
            return False
        track.below_since = now
    return now - track.below_since >= timedelta(minutes=minutes)


def silent_long(answers: bool | None, minutes: float, track: PowerTrack, now: datetime) -> bool:
    """True once a host has not answered for `minutes`, or an access point was gone that long. Updates `track`.

    `answers` is what the last ping said, or None while no ping could be sent: then the wait neither
    starts nor ends. One answer ends it at once.
    """
    if answers:
        track.below_since = None
        return False
    if track.below_since is None:
        if answers is None:
            return False
        track.below_since = now
    return now - track.below_since >= timedelta(minutes=minutes)


@dataclass(frozen=True)
class CalendarEvent:
    """One event of a calendar. An all-day event runs from midnight to midnight where Home Assistant is."""

    start: datetime
    end: datetime
    summary: str
    all_day: bool = False


def has_word(summary: str, word: str | None) -> bool:
    """True when the name of an event has the word in it, capitals or not. Without a word every event counts."""
    return not word or word.casefold() in summary.casefold()


def event_now(events: list[CalendarEvent], now: datetime, word: str | None = None) -> CalendarEvent | None:
    """The event with the word that is going on at `now`: of several, the one that ends last."""
    going_on = [event for event in events if event.start <= now < event.end and has_word(event.summary, word)]
    return max(going_on, key=lambda event: event.end, default=None)


# What a rule says about its device, not about when it is off duty.
_OF_THE_RULE = (
    CONF_BOOT_DELAY,
    CONF_BOOT_ANSWER,
    CONF_BOOT_AUTO,
    CONF_CHARGE,
    CONF_CHECKLIST,
    CONF_EXERCISE,
    CONF_KEEP_LOGIN,
    CONF_UPDATE_CHECK,
    CONF_WAKE_LAN,
    CONF_WHOLE,
    CONF_MARK_ONLY,
    CONF_WAIT,
    CONF_WAITS,
    CONF_WAIT_ELSE,
    CONF_TRIES,
    CONF_TRIAL_UNTIL,
    CONF_AUTOMATIONS,
    CONF_WAKE_SWITCH,
    CONF_EVENT_SWITCH,
    CONF_START_EARLY,
    CONF_START_AFTER,
    CONF_STOP_APP,
    *RULE_SCRIPTS,
    *RULE_TEXTS,
)
_NOT_OF_A_CONDITION = (CONF_JOIN, CONF_SECOND, CONF_CONDITIONS, *_OF_THE_RULE)

# How many reasons a combined rule gives by name. Of more, the first two and how many more there are.
MAX_REASONS = 3

# How its conditions are joined, and the conditions. One condition alone is a group of one.
type Group = tuple[str, list[dict]]


def parts(rule: dict) -> tuple[str, list[Group]]:
    """The rule as how its groups are joined, and the groups: the one shape every rule is evaluated in.

    A rule is kept in one of two shapes. With one or two conditions and no group, the rule is its first
    condition and has the other one under "second", as Off Duty has always kept it. With more, its "rule"
    is "combined" and its conditions and groups are under "conditions". Nothing else may tell the two apart.

    A condition that is turned round is kept as one of the kind "not", with the condition itself in it. Here
    it is that condition, with "negate": it has the kind and the settings of what it looks at. One that looks at an
    attribute is kept as one of the kind "attribute", and is an entity or a number condition here. Times that are not
    the same every week are kept as one of the kind "weeks", and are a times condition here. One that several rules use
    is kept as one of the kind "saved", and is here what is saved, so that nothing after this knows the difference.

    The exceptions of a rule are not in here, because they do the opposite: see `exceptions` and `everything`.
    """
    return _parts(rule, _opened)


def _parts(rule: dict, opened: Callable[[dict], dict]) -> tuple[str, list[Group]]:
    if rule.get(CONF_RULE) == RULE_UNLESS:
        return _parts(without_exceptions(rule), opened)
    if rule.get(CONF_RULE) == RULE_COMBINED:
        groups: list[Group] = []
        for item in rule.get(CONF_CONDITIONS) or []:
            if CONF_CONDITIONS in item:
                if members := list(item[CONF_CONDITIONS] or []):
                    join = JOIN_OR if item.get(CONF_JOIN) == JOIN_OR else JOIN_AND
                    groups.append((join, [opened(member) for member in members]))
            else:
                groups.append((JOIN_AND, [opened(item)]))
        return _join_of(rule), groups
    first = opened({key: value for key, value in rule.items() if key not in _NOT_OF_A_CONDITION})
    second = rule.get(CONF_SECOND)
    return _join_of(rule), [(JOIN_AND, [first]), (JOIN_AND, [opened(second)])] if second else [(JOIN_AND, [first])]


def _opened(condition: dict) -> dict:
    """A condition as everything reads it. One of the kind "not" that has nothing in it to turn round never holds."""
    if condition.get(CONF_RULE) == RULE_ATTRIBUTE:
        if not isinstance(condition.get(CONF_ATTRIBUTE), str) or not condition[CONF_ATTRIBUTE]:
            return {CONF_RULE: RULE_ATTRIBUTE}
        numbers = CONF_ABOVE in condition or CONF_BELOW in condition
        return {**condition, CONF_RULE: RULE_NUMBER if numbers else RULE_ENTITY}
    if condition.get(CONF_RULE) == RULE_WEEKS:
        try:
            day_counts(condition)
            broken = not patterned(condition)
        except ValueError:
            broken = True
        # Never as times of every week: those would unload the device in the wrong one.
        return {CONF_RULE: RULE_WEEKS} if broken else {**condition, CONF_RULE: RULE_TIMES}
    if condition.get(CONF_RULE) == RULE_SAVED:
        return _saved(condition)
    if condition.get(CONF_RULE) != RULE_NOT:
        return condition
    inner = condition.get(CONF_CONDITION)
    if isinstance(inner, dict) and inner.get(CONF_RULE) == RULE_SAVED:
        return _turned(_saved(inner))
    if isinstance(inner, dict) and inner.get(CONF_RULE) == RULE_ATTRIBUTE:
        inner = _opened(inner)
    if not isinstance(inner, dict) or inner.get(CONF_RULE) not in TURNABLE:
        return {CONF_RULE: RULE_NOT}
    return {**inner, CONF_NEGATE: True}


def _saved(condition: dict) -> dict:
    """The condition that is saved, as if it was written in the rule. One that is not there never holds."""
    inner = condition.get(CONF_CONDITION)
    if not isinstance(inner, dict) or is_saved(inner):
        return {CONF_RULE: RULE_SAVED}
    found = _opened(inner)
    return found if found.get(CONF_RULE) in SAVABLE else {CONF_RULE: RULE_SAVED}


def is_saved(condition: dict) -> bool:
    """Whether a condition, as it is kept, stands for a saved one, turned round or not."""
    if condition.get(CONF_RULE) == RULE_NOT:
        condition = condition.get(CONF_CONDITION)
    return isinstance(condition, dict) and condition.get(CONF_RULE) == RULE_SAVED


def _as_kept(condition: dict) -> dict:
    """A condition of a rule in the shape it is kept in. One that is saved stays what it is: never its own copy."""
    return condition if is_saved(condition) else closed(_opened(condition))


def each_saved(rule: dict, change: Callable[[dict], dict]) -> dict:
    """The rule with every condition in it that stands for a saved one changed. The same object when it has none."""
    kind = rule.get(CONF_RULE)
    out = change(rule) if kind == RULE_SAVED else rule
    for key in (CONF_SECOND, *(() if kind == RULE_SAVED else (CONF_CONDITION,))):
        if isinstance(inner := rule.get(key), dict) and (new := each_saved(inner, change)) is not inner:
            out = {**out, key: new}
    for key in (CONF_CONDITIONS, CONF_UNLESS):
        if isinstance(inner := rule.get(key), list):
            new = [each_saved(one, change) if isinstance(one, dict) else one for one in inner]
            if any(one is not old for one, old in zip(new, inner, strict=True)):
                out = {**out, key: new}
    return out


def saved_in(rule: dict) -> list[str]:
    """The ids of the saved conditions the rule uses, each once."""
    found: list[str] = []

    def note(condition: dict) -> dict:
        if isinstance(saved := condition.get(CONF_SAVED), str) and saved not in found:
            found.append(saved)
        return condition

    each_saved(rule, note)
    return found


def closed(condition: dict) -> dict:
    """The other way: a condition as it is kept. Also a rule of one condition, with what it says about its device."""
    if condition.get(CONF_ATTRIBUTE):
        condition = {**condition, CONF_RULE: RULE_ATTRIBUTE}
    elif condition.get(CONF_RULE) == RULE_TIMES and patterned(condition):
        condition = {**condition, CONF_RULE: RULE_WEEKS}
    if not condition.get(CONF_NEGATE):
        return condition
    own = {key: condition[key] for key in _OF_THE_RULE if key in condition}
    inner = {key: value for key, value in condition.items() if key != CONF_NEGATE and key not in own}
    return {CONF_RULE: RULE_NOT, CONF_CONDITION: inner, **own}


def without_exceptions(rule: dict) -> dict:
    """What a rule with exceptions says apart from those. Nothing for one that has no rule in it: that never holds."""
    inner = rule.get(CONF_CONDITION)
    return inner if isinstance(inner, dict) and inner.get(CONF_RULE) != RULE_UNLESS else {}


def each_once(lines: list[str]) -> list[str]:
    """The lines of a checklist without the space around them, none empty and none twice, whatever its capitals."""
    found: dict[str, str] = {}
    for line in lines:
        if line := " ".join(line.split()):
            found.setdefault(line.casefold(), line)
    return list(found.values())


def without_texts(rule: dict) -> dict:
    """The rule without what somebody wrote about it: two that differ only in that do the same."""
    return {key: value for key, value in rule.items() if key not in RULE_TEXTS}


def _join_of(rule: dict) -> str:
    return JOIN_AND if rule.get(CONF_JOIN) == JOIN_AND else JOIN_OR


def conditions(rule: dict) -> list[dict]:
    """Every condition of the rule, in the order they are written in. Each one has only its own settings.

    Without its exceptions. This is for who wants to know what the rule is about: its kind, its reason, its plug. Who
    wants to work the rule out, or to know what it reads, needs `everything`.
    """
    return [condition for _, members in parts(rule)[1] for condition in members]


def exceptions(rule: dict) -> list[dict]:
    """The exceptions of the rule, as they are written: while one of them holds, the device is on duty."""
    return [_opened(item) for item in _exceptions(rule)]


def _exceptions(rule: dict) -> list[dict]:
    found = rule.get(CONF_UNLESS) if rule.get(CONF_RULE) == RULE_UNLESS else None
    return [item for item in found if isinstance(item, dict)] if isinstance(found, list) else []


def with_exception(rule: dict, exception: dict) -> dict:
    """The rule with one more exception, in the shape it is kept in."""
    if rule.get(CONF_RULE) == RULE_UNLESS:
        return {**rule, CONF_UNLESS: [*rule[CONF_UNLESS], closed(exception)]}
    own = {key: value for key, value in rule.items() if key in _OF_THE_RULE}
    inner = {key: value for key, value in rule.items() if key not in own}
    return {CONF_RULE: RULE_UNLESS, CONF_CONDITION: inner, CONF_UNLESS: [closed(exception)], **own}


def everything(rule: dict) -> list[dict]:
    """Every condition that is worked out for the rule: its own, and then its exceptions, each turned round.

    So all of them say the same: true means that nothing stands in the way of going off duty. That makes an exception
    follow the same rules as any condition that is turned round. While it has nothing to go by, the last answer
    stands. Until it had a first answer, and when it cannot work, the device stays on duty. `combine` takes the
    answers in this order, and refuses a list of another length.
    """
    return [*conditions(rule), *(_turned(exception) for exception in exceptions(rule))]


def _turned(condition: dict) -> dict:
    """The condition that holds while this one does not. One that cannot be turned round never holds."""
    if condition.get(CONF_RULE) == RULE_SAVED:
        return condition
    if condition.get(CONF_RULE) not in EXCEPTIONS:
        return {CONF_RULE: RULE_NOT}
    # Outside the times instead of between them: those have a key of their own for that.
    key = CONF_ON_DUTY if condition[CONF_RULE] == RULE_TIMES else CONF_NEGATE
    if condition.get(key):
        return {name: value for name, value in condition.items() if name != key}
    return {**condition, key: True}


def exception_holds(rule: dict, offs: list[bool]) -> bool:
    """Whether an exception keeps the device on duty now, for the answers in the order of `everything`."""
    return not all(offs[len(conditions(rule)) :])


def events_of(rule: dict) -> list[tuple[int, dict]]:
    """The exceptions that hold during an event of a calendar, each with its place in the order of `everything`.

    Not one that is turned round: that one holds while there is no event.
    """
    return [
        (index, exception)
        for index, exception in enumerate(exceptions(rule), len(conditions(rule)))
        if exception.get(CONF_RULE) == RULE_CALENDAR and not exception.get(CONF_NEGATE)
    ]


def stored(rule: dict) -> dict:
    """The rule in the shape it is kept in: one or two conditions without a group exactly as ever.

    Only a rule that needs more is kept as a combined one, so nothing changes for a rule from before, and
    an older Off Duty reads it after a downgrade as it always did. A group of one is that one condition,
    and one group alone is the whole rule.
    """
    if rule.get(CONF_RULE) == RULE_UNLESS:
        return {
            CONF_RULE: RULE_UNLESS,
            CONF_CONDITION: stored(without_exceptions(rule)),
            CONF_UNLESS: [_as_kept(exception) for exception in _exceptions(rule)],
            **{key: rule[key] for key in _OF_THE_RULE if key in rule},
        }
    if rule.get(CONF_RULE) != RULE_COMBINED:
        return rule
    join, groups = _parts(rule, _as_kept)
    if len(groups) == 1:
        join, groups = groups[0][0], [(JOIN_AND, [member]) for member in groups[0][1]]
    own = {key: rule[key] for key in _OF_THE_RULE if key in rule}
    if len(groups) <= 2 and all(len(members) == 1 for _, members in groups):
        more = {CONF_JOIN: join, CONF_SECOND: groups[1][1][0]} if len(groups) == 2 else {}
        return {**(groups[0][1][0] if groups else {}), **more, **own}
    items = [
        members[0] if len(members) == 1 else {CONF_JOIN: group_join, CONF_CONDITIONS: members}
        for group_join, members in groups
    ]
    return {CONF_RULE: RULE_COMBINED, CONF_JOIN: join, CONF_CONDITIONS: items, **own}


def too_much(rule: dict) -> str | None:
    """Why the rule has more than a rule may have, or None."""
    groups = parts(rule)[1]
    if sum(len(members) for _, members in groups) > MAX_CONDITIONS:
        return f"a rule has {MAX_CONDITIONS} conditions at most"
    if sum(1 for _, members in groups if len(members) > 1) > MAX_GROUPS:
        return f"a rule has {MAX_GROUPS} groups at most"
    return None


def _named(condition: dict) -> bool:
    """A reason that starts with the name of a device, a person or a room keeps its capital."""
    if condition.get(CONF_NEGATE):
        return False
    kind = condition.get(CONF_RULE)
    return kind in (RULE_FOLLOWS, RULE_GONE, RULE_ROOM) or (kind == RULE_AWAY and bool(condition.get(CONF_PERSON)))


def _joined(join: str, answers: list[tuple[bool, list]]) -> tuple[bool, list]:
    """One answer from several. Joined by "and", the reasons of all of them; by "or", of the first that holds."""
    if join == JOIN_AND:
        if answers and all(off for off, _ in answers):
            return True, [reason for _, reasons in answers for reason in reasons]
        return False, []
    return next((answer for answer in answers if answer[0]), (False, []))


def combine(rule: dict, answers: list[tuple[bool, str]]) -> tuple[bool, str]:
    """One answer from the answers of the rule's conditions and exceptions, which come in the order of `everything`.

    A group is the "and" or the "or" of its conditions, and the rule that of its groups. The reason names
    the conditions that made it true: joined by "and" all of them, joined by "or" the first one that holds.

    An exception goes before all of that, and is no part of the reason: that it does not hold is as it always is.
    """
    join, groups = parts(rule)
    own = sum(len(members) for _, members in groups)
    if len(answers) != own + len(exceptions(rule)):
        raise ValueError("a rule needs an answer for each of its conditions and exceptions")
    if not all(off for off, _ in answers[own:]):
        return False, ""
    said: list[tuple[bool, list]] = []
    at = 0
    for group_join, members in groups:
        mine = answers[at : at + len(members)]
        at += len(members)
        said.append(
            _joined(
                group_join,
                [(off, [(condition, reason)]) for condition, (off, reason) in zip(members, mine, strict=True)],
            )
        )
    off, reasons = _joined(join, said)
    if not off:
        return False, ""
    # A reason that starts with the name of a device keeps its capital.
    texts = [
        reason if not index or _named(condition) else reason[:1].lower() + reason[1:]
        for index, (condition, reason) in enumerate(reasons)
    ]
    if len(texts) > MAX_REASONS:
        texts = [*texts[: MAX_REASONS - 1], f"{len(texts) - MAX_REASONS + 1} more"]
    return True, " and ".join(texts)


def holding(rule: dict, offs: list[bool]) -> list[dict]:
    """The conditions that hold and count towards the rule being true, for the answers in the order of `everything`.

    A condition that holds in a group that does not, says nothing about why the device is off duty. An exception
    never is in here, and while one holds nothing is.
    """
    if exception_holds(rule, offs):
        return []
    join, groups = parts(rule)
    found: list[list[dict]] = []
    at = 0
    for group_join, members in groups:
        mine = offs[at : at + len(members)]
        at += len(members)
        if all(mine) if group_join == JOIN_AND else any(mine):
            found.append([condition for condition, off in zip(members, mine, strict=True) if off])
    if join == JOIN_AND and len(found) < len(groups):
        return []
    return [condition for group in found for condition in group]


def tries_of(rule: dict) -> int:
    """How many times an integration that does not start is set up, the first try included."""
    try:
        return min(MAX_TRIES, max(1, int(rule.get(CONF_TRIES, DEFAULT_TRIES))))
    except (TypeError, ValueError):
        return DEFAULT_TRIES


def try_wait(done: int) -> timedelta:
    """How long to wait after try number `done` failed: 1 minute, then 2, then 4, and so on."""
    return timedelta(seconds=TRY_WAIT_SECONDS * 2 ** (max(1, done) - 1))


def wait_of(rule: dict) -> timedelta:
    """How long the rule has to hold before its device goes off duty: the longest of its waits, if it has several.

    Nothing for a rule that has a switch or is set by hand: what somebody does on purpose counts at once. How long a
    wait that begins at some moment lasts: `wait_at`.
    """
    if rule.get(CONF_RULE) in (RULE_SWITCH, RULE_MANUAL, RULE_MUST_STAY_ON):
        return timedelta()
    try:
        return timedelta(minutes=max(0.0, float(rule.get(CONF_WAIT) or 0)))
    except (TypeError, ValueError):
        return timedelta()


type HourlyWait = tuple[time, time, timedelta]


def parse_waits(found: Any) -> list[HourlyWait]:
    """The waits at other hours, the earliest first. Raises ValueError on what cannot be meant.

    One can go over midnight. Two may touch, and may not overlap: nobody could say which of them counts.
    """
    if not isinstance(found, list) or len(found) > MAX_WAITS:
        raise ValueError(f"not a list of {MAX_WAITS} waits at most")
    waits: list[HourlyWait] = []
    for item in found:
        if not isinstance(item, dict) or set(item) != {WAIT_FROM, WAIT_TO, WAIT_MINUTES}:
            raise ValueError("not a wait at other hours")
        first, last = parse_clock(item[WAIT_FROM]), parse_clock(item[WAIT_TO])
        try:
            minutes = float(item[WAIT_MINUTES])
        except TypeError as err:
            raise ValueError("not a number of minutes") from err
        if not 0 <= minutes <= MAX_WAIT:
            raise ValueError(f"a wait is 0 to {MAX_WAIT} minutes")
        if first == last:
            raise ValueError("these hours begin and end at the same time")
        waits.append((first, last, timedelta(minutes=minutes)))
    waits.sort(key=lambda wait: wait[0])
    for index, (first, last, _) in enumerate(waits):
        for other, until, _ in waits[index + 1 :]:
            if _in_hours(other, first, last) or _in_hours(first, other, until):
                raise ValueError("these hours overlap")
    return waits


def _in_hours(clock: time, first: time, last: time) -> bool:
    return first <= clock < last if first < last else clock >= first or clock < last


def with_waits(rule: dict) -> dict:
    """The rule with its waits as they are kept. Raises ValueError for waits that cannot be meant.

    `waits` has the hours with a wait of their own. `wait` is the longest wait of the rule at any hour, because it is
    all that 1.0.1 and older know: they wait too long at some hours, and never unload sooner than was asked. When the
    wait at the hours that are not named is a shorter one, that is `wait_else`.

    What somebody sends can have the plain wait in `wait` and nothing else: that comes out right as well.
    """
    waits = parse_waits(rule.get(CONF_WAITS) or [])
    plain = plain_wait(rule)
    if not waits:
        out = {key: value for key, value in rule.items() if key not in (CONF_WAITS, CONF_WAIT_ELSE)}
        return {**out, CONF_WAIT: plain} if CONF_WAIT_ELSE in rule else out
    longest = max(plain, *(wait.total_seconds() / 60 for _, _, wait in waits))
    out = {key: value for key, value in rule.items() if key != CONF_WAIT_ELSE}
    out[CONF_WAIT] = longest
    out[CONF_WAITS] = [
        {
            WAIT_FROM: f"{first:%H:%M}",
            WAIT_TO: f"{last:%H:%M}",
            WAIT_MINUTES: wait.total_seconds() / 60,
        }
        for first, last, wait in waits
    ]
    return {**out, CONF_WAIT_ELSE: plain} if plain < longest else out


def plain_wait(rule: dict) -> float:
    """The minutes the rule waits at the hours that have no wait of their own."""
    return float(rule.get(CONF_WAIT_ELSE, rule.get(CONF_WAIT)) or 0)


def _waits(rule: dict) -> tuple[list[HourlyWait], timedelta]:
    """The waits at other hours, and the one at all the rest. In edited storage that cannot be read: the longest."""
    longest = wait_of(rule)
    if not longest or not rule.get(CONF_WAITS):
        return [], longest
    try:
        waits, plain = parse_waits(rule[CONF_WAITS]), timedelta(minutes=plain_wait(rule))
    except (TypeError, ValueError):
        return [], longest
    # Never longer than what an older version does, and never less than nothing.
    return [(first, last, min(wait, longest)) for first, last, wait in waits], max(timedelta(), min(plain, longest))


def wait_at(rule: dict, began: datetime, zone: tzinfo) -> timedelta:
    """How long a wait lasts that begins at this moment: what the clock on the wall says then decides.

    It goes on with these minutes to its end, also when that is in hours with another wait.
    """
    waits, plain = _waits(rule)
    if not waits:
        return plain
    clock = began.astimezone(zone).time()
    return next((wait for first, last, wait in waits if _in_hours(clock, first, last)), plain)


def soonest_off(rule: dict, low: datetime, high: datetime | None, zone: tzinfo) -> tuple[datetime, timedelta] | None:
    """The first moment a device can go off duty when its rule begins to hold somewhere from `low` on, and that wait.

    None when each wait would end after `high`, where the rule stops holding.
    """
    begins = [low, *_wait_edges(rule, low, high or low + timedelta(days=2), zone)]
    found = [(begin + (wait := wait_at(rule, begin, zone)), wait) for begin in begins]
    found = [off for off in found if high is None or off[0] < high]
    return min(found, default=None)


def latest_off(rule: dict, low: datetime, high: datetime, zone: tzinfo) -> tuple[datetime, timedelta]:
    """The last moment a device goes off duty when its rule begins to hold somewhere from `low` to `high`, and that wait.

    A rule that has held since just before the hours with a short wait still waits the long one.
    """
    ends = [*_wait_edges(rule, low, high, zone), high] if low < high else []
    found = [(end + (wait := wait_at(rule, begin, zone)), wait) for begin, end in zip([low, *ends], ends, strict=False)]
    wait = wait_at(rule, high, zone)
    return max([*found, (high + wait, wait)])


def _wait_edges(rule: dict, low: datetime, high: datetime, zone: tzinfo) -> list[datetime]:
    """Every moment between these two at which another wait may count."""
    waits, _ = _waits(rule)
    return (
        _clock_edges({clock for first, last, _ in waits for clock in (first, last)}, low, high, zone) if waits else []
    )


def known_ahead(condition: dict) -> bool:
    """Whether the end of this condition can be known ahead: the clock, a date, the sunset, an event of a calendar.

    `_judge` works it out, and may still not know it: near the poles, or while a calendar was not read.
    """
    kind = condition.get(CONF_RULE)
    return kind in (RULE_TIMES, RULE_DATES, RULE_CALENDAR) or (kind == RULE_SUN_DOWN and CONF_BELOW not in condition)


def without_power(rule: dict) -> bool:
    """Whether the rule says that the device cannot be reached while it is off duty: it has no power, or is gone.

    With a switch that is turned on to wake it, or a wake over the network, it is off as well.
    """
    says = (RULE_PLUG_OFF, RULE_PLUG_POWER, RULE_NO_ANSWER, RULE_GONE)
    return bool(rule.get(CONF_WAKE_SWITCH) or rule.get(CONF_WAKE_LAN)) or any(
        condition.get(CONF_RULE) in says and not condition.get(CONF_NEGATE) for condition in everything(rule)
    )


def early_of(rule: dict) -> timedelta:
    """How long before the known end of the rule its integration is set up. Nothing without the setting.

    Nor for a rule that only marks its device, or one without anything that is known ahead.
    """
    if rule.get(CONF_MARK_ONLY) or not any(known_ahead(condition) for condition in everything(rule)):
        return timedelta()
    try:
        return timedelta(minutes=min(MAX_START_EARLY, max(0, int(rule.get(CONF_START_EARLY) or 0))))
    except (TypeError, ValueError):
        return timedelta()


def followed(rule: dict) -> list[str]:
    """The devices this rule follows, by device id."""
    return [
        condition[CONF_FOLLOWED]
        for condition in everything(rule)
        if condition.get("rule") == RULE_FOLLOWS and condition.get(CONF_FOLLOWED)
    ]


def leans_on(rule: dict) -> list[str]:
    """The devices whose answer this rule needs: those it follows, and an access point it waits for."""
    return [
        condition[CONF_FOLLOWED]
        for condition in everything(rule)
        if condition.get(CONF_RULE) in (RULE_FOLLOWS, RULE_GONE) and condition.get(CONF_FOLLOWED)
    ]


def _leads_back(rules: dict[str, dict], device_id: str, target: str) -> bool:
    """Whether the rule of `target` needs the answer of this device, however long the chain."""
    seen, waiting = {target}, [target]
    while waiting:
        for nxt in leans_on(rules.get(waiting.pop(), {})):
            if nxt == device_id:
                return True
            if nxt not in seen:
                seen.add(nxt)
                waiting.append(nxt)
    return False


def gone_problem(rules: dict[str, dict], device_id: str, target: str) -> str | None:
    """Why the device cannot wait for `target` to be gone, as an error key, or None. `target` needs no rule.

    An access point can have a rule itself, and counts as gone while that has it off duty. So the two may not wait for
    each other, as with a device that is followed.
    """
    if target == device_id:
        return GONE_SELF
    return GONE_LOOP if _leads_back(rules, device_id, target) else None


def follow_problem(rules: dict[str, dict], device_id: str, target: str) -> str | None:
    """Why the device cannot follow `target`, as an error key, or None. `rules` has the rule of every watched device.

    A loop is any way back: the target follows this device, or follows one that does, however long the chain.
    """
    if target == device_id:
        return FOLLOW_SELF
    if target not in rules:
        return FOLLOW_GONE
    if rules[target].get("rule") == RULE_MUST_STAY_ON:
        return FOLLOW_MUST_STAY_ON
    return FOLLOW_LOOP if _leads_back(rules, device_id, target) else None


def follow_order(rules: dict[str, dict]) -> list[str]:
    """Every watched device once, each after the devices it follows or waits for, so one pass settles a whole chain.

    No recursion, and a loop (which is refused when a rule is saved, but could be in edited storage) ends
    it: the devices of the loop come in some order.
    """
    done: dict[str, None] = {}
    for start in rules:
        path = [start]
        while path:
            current = path[-1]
            first = next((t for t in leans_on(rules[current]) if t in rules and t not in done and t not in path), None)
            if first is None or current in done:
                done.setdefault(path.pop())
            else:
                path.append(first)
    return list(done)


def _said(rule: dict, holds: bool, reason: str) -> tuple[bool, str]:
    """The answer of one condition, turned round when it says so. `reason` is why it holds, or would hold."""
    if rule.get(CONF_NEGATE):
        holds, reason = not holds, f"Not: {reason}"
    return holds, reason if holds else ""


def rule_says_off(
    rule: dict,
    *,
    entity_state: Said,
    sun_state: str | None,
    switch_on: bool,
    local: datetime,
    now: datetime,
    track: PowerTrack,
    followed_off: tuple[bool, str] = (False, ""),
    sun_elevation: float | None = None,
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    people: list[str | None] | None = None,
    person_name: str = "",
    events: list[CalendarEvent] | None = None,
    calendar_name: str = "",
    answers: bool | None = None,
    template_true: bool = False,
    unit: str = "",
    public: PublicDays | None = None,
    room_name: str = "",
    gone_name: str = "",
) -> tuple[bool, str]:
    """(off duty, reason) for one device's rule. The reason is shown in the log and attributes.

    `local` is `now` in Home Assistant's own time zone. Waits are measured with `now`, which is in UTC,
    because local times jump when the clocks change. `sun_events` are the sunsets and sunrises of the days
    around `now`, for a sun rule with offsets. `followed_off` is for a follows rule: whether the device it
    follows is off duty, and that device's name. `people` is for an away rule: the states of the persons it
    waits for, and `person_name` the name of the one person it names. `events` is for a calendar rule with
    a word: the events of its calendar around `now`. Without a word the state of the calendar says enough.
    `calendar_name` is the name of that calendar. `answers` is for a no_answer rule: what the last ping to
    its host said, or None while that is not known. `template_true` is for a template rule: whether its
    template gives true. The template itself is too long for a reason, and may say more than a log should.
    `unit` is for a number rule: the unit of its entity, for the reason. `entity_state` is what the condition reads:
    of one that looks at an attribute, what `attribute_says` makes of that. `public` tells the public holidays, for
    times that treat those in their own way. `room_name` is the name of the room of a room rule.
    `gone_name` is the name of the device a gone rule looks at, and `answers` whether that one is there.

    A condition that is turned round gives the opposite of this, in `_said`. Its minutes are those of the condition
    itself: "not nobody is home for 5 min" ends 5 minutes after the last one left, and holds again as
    soon as somebody is home.
    """
    kind = rule.get("rule")
    if kind == RULE_PLUG_OFF:
        if entity_state == "off":
            return True, f"Its plug is off ({rule.get('entity')})"
        return False, ""
    if kind == RULE_PLUG_POWER:
        watts = float(rule.get("watts", 0))
        minutes = minutes_of(rule)
        if power_low(to_float(entity_state), watts, minutes, track, now):
            return True, f"Its plug draws under {watts:g} W for {minutes:g} min ({rule.get('entity')})"
        return False, ""
    if kind == RULE_DATES:
        inside = in_date_range(local.date(), rule["start"], rule["end"])
        return _said(rule, inside, f"Between {rule['start']} and {rule['end']}")
    if kind == RULE_TIMES:
        inside = in_time_window(local, rule["start"], rule["end"], begins=day_begins(rule, public))
        if rule.get(CONF_ON_DUTY):
            # The times say when the device is in use: off duty at every other moment of the week.
            if not inside:
                if off_for_public_holiday(rule, local, public):
                    return True, "Public holiday"
                return True, f"Outside {rule['start']} to {rule['end']}"
            return False, ""
        if inside:
            return True, f"Between {rule['start']} and {rule['end']}"
        return False, ""
    if kind == RULE_SUN_DOWN:
        if CONF_BELOW in rule:
            low = sun_elevation is not None and sun_elevation < rule[CONF_BELOW]
            return _said(rule, low, f"The sun is below {rule[CONF_BELOW]:g}°")
        start_offset, end_offset = rule.get(CONF_START_OFFSET, 0), rule.get(CONF_END_OFFSET, 0)
        if (start_offset or end_offset) and any(sun_events):
            window = sun_window(sun_windows(*sun_events, start_offset, end_offset), now)
            if window is None or None in window:
                return _said(rule, window is not None, "The sun is down")
            start, end = (at.astimezone(local.tzinfo).strftime("%H:%M") for at in window)
            return _said(rule, True, f"Between {start} and {end}")
        # Also with offsets on a day without a sunset or sunrise: there is nothing to count from.
        return _said(rule, sun_state == "below_horizon", "The sun is down")
    if kind == RULE_ENTITY:
        wanted = state_among(rule, entity_state)
        # Turned round it is in none of them: then all of them.
        said = " / ".join(states_of(rule)) if wanted is None else wanted
        if rule.get(CONF_ATTRIBUTE):
            said = _quoted(said)
        return _said(rule, wanted is not None, f"{reads_of(rule)} is {said}")
    if kind == RULE_NUMBER:
        minutes = minutes_of(rule)
        past = past_long(to_float(entity_state), rule, minutes, track, now)
        if CONF_BELOW in rule:
            limit = with_unit(rule[CONF_BELOW], unit)
            return _said(rule, past, f"{reads_of(rule)} is under {limit} for {minutes:g} min")
        if CONF_ABOVE not in rule:
            return False, ""
        limit = with_unit(rule[CONF_ABOVE], unit)
        return _said(rule, past, f"{reads_of(rule)} is over {limit} for {minutes:g} min")
    if kind == RULE_IDLE:
        # What was counted is in `track`, and is never more than what is known. None: it is in use, or nobody knows.
        if track.below_since is None or now - track.below_since < timedelta(minutes=minutes_of(rule)):
            return False, ""
        return True, f"{rule.get('entity')} was not used for {minutes_of(rule) / 60:g} h"
    if kind == RULE_ROOM:
        # Counted as for an idle rule. None: somebody is there, or nobody knows.
        if track.below_since is None or now - track.below_since < timedelta(minutes=minutes_of(rule)):
            return False, ""
        return True, f"{room_name or rule.get(CONF_ROOM)} has been empty for {minutes_of(rule):g} min"
    if kind == RULE_FOLLOWS:
        is_off, name = followed_off
        return _said(rule, is_off, f"{name} is off duty")
    if kind == RULE_GONE:
        minutes = minutes_of(rule)
        if silent_long(answers, minutes, track, now):
            return True, f"{gone_name or rule.get(CONF_FOLLOWED)} has been gone for {minutes:g} min"
        return False, ""
    if kind == RULE_AWAY:
        minutes = minutes_of(rule)
        away = away_long(people or [], minutes, track, now)
        return _said(rule, away, f"{person_name} is away" if rule.get(CONF_PERSON) else "Nobody is home")
    if kind == RULE_CALENDAR:
        word = rule.get(CONF_WORD)
        going_on = event_now(events or [], now, word) is not None if word else entity_state == "on"
        return _said(rule, going_on, f"During an event of {calendar_name or rule.get('entity')}")
    if kind == RULE_NO_ANSWER:
        minutes = minutes_of(rule)
        if silent_long(answers, minutes, track, now):
            return True, f"{rule.get(CONF_HOST)} does not answer"
        return False, ""
    if kind == RULE_TEMPLATE:
        return _said(rule, template_true, "Its template is true")
    if kind == RULE_SWITCH:
        if switch_on:
            return True, "Its Off Duty switch is on"
        return False, ""
    if kind in (RULE_MANUAL, RULE_MUST_STAY_ON):
        return False, ""
    return False, ""


# How far ahead the editor's preview looks. A week has every weekday; only a rule with dates, or with times that do
# not count every week, needs the year.
AHEAD_DAYS = 9
AHEAD_DAYS_DATES = 372


def ahead_days(rule: dict) -> int:
    """How many days ahead `ahead` looks for this rule."""
    dated = any(condition.get(CONF_RULE) == RULE_DATES or patterned(condition) for condition in everything(rule))
    return AHEAD_DAYS_DATES if dated else AHEAD_DAYS


type Planned = dict[str, list[CalendarEvent]]


def _judge(
    condition: dict,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]],
    planned: Planned | None = None,
    public: PublicDays | None = None,
):
    """`_judge_plain`, turned round for a condition that is, and None at a moment that hangs on a day nobody knows.

    That is a day of which `public` cannot say whether it is a public holiday, when it makes a difference for the times
    of this condition. A Sunday that counts as a Sunday either way is known.
    """
    if condition.get(CONF_NEGATE):
        plain = _judge_plain({key: v for key, v in condition.items() if key != CONF_NEGATE}, zone, sun_events, planned)
        return (lambda at: not plain(at)) if plain else None
    if CONF_PUBLIC_HOLIDAYS not in condition or public is None:
        return _judge_plain(condition, zone, sun_events, planned)

    def known(day: date) -> bool:
        return public(day) is not False

    usual = _judge_plain(condition, zone, sun_events, planned, ordinary(public))
    other = _judge_plain(condition, zone, sun_events, planned, known)

    def judge(at: datetime) -> bool | None:
        said = usual(at)
        return said if said == other(at) else None

    return judge if usual and other else None


def _judge_plain(
    condition: dict,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]],
    planned: Planned | None = None,
    public: PublicDays | None = None,
):
    """What tells whether a condition holds at a moment to come, or None when nobody can know that.

    The clock, the calendar and the sunsets are known ahead. A plug, an entity, a number, a room, a person, an event, a host,
    another device, an access point and a template are not, and neither is how high the sun stands. The events of a calendar
    are only known to who has read them: `planned` has them by the entity id of the calendar, for the days
    that are asked about.
    """
    kind = condition.get(CONF_RULE)
    if kind == RULE_CALENDAR and planned is not None and condition.get("entity") in planned:
        events, word = planned[condition["entity"]], condition.get(CONF_WORD)
        return lambda at: event_now(events, at, word) is not None
    if kind in (RULE_TIMES, RULE_DATES):
        # The check the manager makes on every tick, with nothing else to look at.
        return lambda at: rule_says_off(
            condition,
            entity_state=None,
            sun_state=None,
            switch_on=False,
            local=at.astimezone(zone),
            now=at,
            track=PowerTrack(),
            public=public,
        )[0]
    if kind == RULE_SUN_DOWN and CONF_BELOW not in condition and any(sun_events):
        windows = sun_windows(*sun_events, condition.get(CONF_START_OFFSET, 0), condition.get(CONF_END_OFFSET, 0))
        # As `sun_window`, for a year of nights: they are in order, so only the first that ends after it can have it.
        starts = [start for start, _ in windows]
        ends = [end or datetime.max.replace(tzinfo=UTC) for _, end in windows]

        def dark(at: datetime) -> bool:
            night = bisect_right(ends, at)
            return night < len(ends) and (starts[night] is None or starts[night] <= at)

        return dark
    return None


def _edges(
    members: list[dict],
    start: datetime,
    end: datetime,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]],
    planned: Planned | None = None,
) -> list[datetime]:
    """Every moment between start and end at which a condition that is known ahead may change, oldest first.

    That is each midnight, each time of day a condition names, each start and end of a night or an event, and each
    moment the clocks change: a time of day that is skipped then begins at the change, and one that comes
    twice begins twice. Both are what the manager does, which only ever asks what the local time is.
    """
    clocks = {time(0)}
    found: set[datetime] = set()
    for condition in members:
        kind = condition.get(CONF_RULE)
        if kind == RULE_TIMES:
            clocks |= {parse_clock(condition["start"]), parse_clock(condition["end"])}
        elif kind == RULE_SUN_DOWN and CONF_BELOW not in condition:
            offsets = condition.get(CONF_START_OFFSET, 0), condition.get(CONF_END_OFFSET, 0)
            found.update(at for window in sun_windows(*sun_events, *offsets) for at in window if at is not None)
        elif kind == RULE_CALENDAR and planned:
            for event in planned.get(condition.get("entity"), []):
                found.update((event.start, event.end))
    return sorted({*(at for at in found if start < at < end), *_clock_edges(clocks, start, end, zone)})


def _clock_edges(clocks: set[time], start: datetime, end: datetime, zone: tzinfo) -> list[datetime]:
    """Each time it is one of these times of day between start and end, and each moment the clocks change."""
    found: set[datetime] = set()
    day, last = start.astimezone(zone).date() - timedelta(days=1), end.astimezone(zone).date() + timedelta(days=1)
    while day <= last:
        for clock in clocks:
            naive = datetime.combine(day, clock)
            found.update(naive.replace(tzinfo=zone, fold=fold).astimezone(UTC) for fold in (0, 1))
        day += timedelta(days=1)
    before = start.astimezone(UTC).replace(microsecond=0) - timedelta(days=1)
    while before < end:
        after = before + timedelta(days=1)
        if before.astimezone(zone).utcoffset() != after.astimezone(zone).utcoffset():
            low, high = before, after
            while high - low > timedelta(seconds=1):
                middle = low + timedelta(seconds=int((high - low).total_seconds()) // 2)
                if middle.astimezone(zone).utcoffset() == low.astimezone(zone).utcoffset():
                    low = middle
                else:
                    high = middle
            found.add(high)
        before = after
    return sorted(at for at in found if start < at < end)


type Span = tuple[datetime, datetime | None]


@dataclass(frozen=True)
class Hours:
    """When something is so for sure, and when it can be: a rule that holds, or a device that is off duty.

    Both are in order and do not touch. Nothing in either: it never is.
    """

    sure: list[Span] = field(default_factory=list)
    could: list[Span] = field(default_factory=list)

    @cached_property
    def _starts(self) -> tuple[list[datetime], list[datetime]]:
        return [low for low, _ in self.sure], [low for low, _ in self.could]

    def at(self, moment: datetime) -> bool | None:
        """Whether it is so at this moment. None when nobody knows."""

        def within(spans: list[Span], starts: list[datetime]) -> bool:
            last = bisect_right(starts, moment) - 1
            return last >= 0 and ((high := spans[last][1]) is None or moment < high)

        sure, could = self._starts
        return True if within(self.sure, sure) else None if within(self.could, could) else False

    def edges(self) -> set[datetime]:
        """Every moment at which the answer may change."""
        return {at for span in (*self.sure, *self.could) for at in span if at}


def _spans(holds, start: datetime, edges: list[datetime]) -> list[Span]:
    """The stretches from `start` on in which `holds` is true. One that has not ended at the last edge has no end."""
    spans: list[Span] = []
    begun: datetime | None = None
    for at in [start, *edges]:
        if holds(at):
            begun = begun or at
        elif begun is not None:
            spans.append((begun, at))
            begun = None
    if begun is not None:
        spans.append((begun, None))
    return spans


def _unknown(rule: dict, judges: list) -> list[str | None]:
    """What each condition is that nobody can know ahead: its kind, "not" for one that is turned round, or "unless"."""
    own = len(conditions(rule))
    return [
        RULE_UNLESS if index >= own else RULE_NOT if condition.get(CONF_NEGATE) else condition.get(CONF_RULE)
        for index, (condition, judge) in enumerate(zip(everything(rule), judges, strict=True))
        if not judge
    ]


def ahead(
    rule: dict,
    now: datetime,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    earliest: list[datetime | None] | None = None,
    public: PublicDays | None = None,
) -> dict | None:
    """When a device with this rule next goes off duty and comes back, for the preview in the editor.

    `zone` is Home Assistant's time zone, and `sun_events` the sunsets and sunrises from two days before
    `now` to two days after the last of `ahead_days`. None for a rule without a condition that is known
    ahead: there is nothing to say about a plug.

    A condition nobody can know ahead is counted both ways. "sure" is when the rule holds whatever those
    do, and "could" when it holds if they do. So `off_how` is "exact", "sooner" (at `off_at` for sure, and
    before it if what is in `unknown` holds) or "earliest" (not before `off_at`, and then only if it holds),
    and `on_how` is "exact", "earliest" or "latest". The rule's wait is counted in `off_at`, and `wait` is how
    long that one is: the wait at the hour the rule begins to hold. With another wait at other hours, one that has
    begun before `off_at` can end after it: then `off_latest` is there, the last moment that is possible. `off_now` is
    for a rule that holds already. Without `off_at` the rule does not hold in the days looked at, and
    without `on_at` it does not end in them.

    `earliest` has, in the order of `everything`, the moment before which a condition nobody can know ahead does not
    hold, where there is one: an entity that was used an hour ago cannot have gone unused for three. So a
    rule with such a condition has an `off_at` at the earliest, also when nothing else in it is known.

    `public` tells the public holidays. When it does not know a day in the days looked at and that makes a difference,
    the condition is counted both ways there, and `unknown` has "public_holidays" for it.

    For a rule that starts its integration early, `early_at` is when that is, or None when the end is not known.
    `early_short` is for one that goes off duty so shortly before its end that nothing is unloaded.

    `day` has the stretches of today, from midnight to midnight, for a drawing. `quiet` are the weekdays
    on which no stretch begins, unless the whole day is one: only for a rule that is all known and is the
    same every week.
    """
    members = everything(rule)
    judges = [_judge(condition, zone, sun_events, public=public) for condition in members]
    not_before = earliest or [None] * len(members)
    if not any(judges) and not any(not_before):
        return None
    unknown = list(dict.fromkeys(_unknown(rule, judges)))
    days = ahead_days(rule)
    if public and by_public_holidays(rule):
        seen = _edges(members, now, now + timedelta(days=days), zone, sun_events)
        treats = [judge for condition, judge in zip(members, judges, strict=True) if CONF_PUBLIC_HOLIDAYS in condition]
        if any(judge(at) is None for judge in treats for at in [now, *seen]):
            unknown.append(CONF_PUBLIC_HOLIDAYS)

    def holds(assume: bool):
        def may(judge, first: datetime | None, at: datetime) -> bool:
            said = judge(at) if judge else None
            return said if said is not None else assume and (first is None or first <= at)

        return lambda at: combine(rule, [(may(*one, at), "") for one in zip(judges, not_before, strict=True)])[0]

    def spans(start: datetime, end: datetime) -> tuple[list[Span], list[Span]]:
        edges = _edges(members, start, end, zone, sun_events)
        edges = sorted({*edges, *(at for at in not_before if at and start < at < end)})
        sure = _spans(holds(False), start, edges)
        return sure, _spans(holds(True), start, edges) if unknown else sure

    def local(at: datetime) -> datetime:
        return at.astimezone(zone)

    today = local(now).date()
    sure, could = spans(now, now + timedelta(days=days))

    def off_in(span: Span) -> tuple[datetime, timedelta] | None:
        # A stretch that is over before the wait is, never has the device off duty.
        waits = wait_at(rule, span[0], zone)
        return (span[0] + waits, waits) if span[1] is None or span[0] + waits < span[1] else None

    off_how = on_how = "exact"
    picked, off = next(((span, off) for span in sure if (off := off_in(span))), (None, None))
    more: dict = {}
    if picked:
        # What nobody knows can have begun a longer wait before this stretch, and that one goes on in it.
        began = next(low for low, high in could if low <= picked[0] and (high is None or picked[0] < high))
        latest = latest_off(rule, began, picked[0], zone)[0]
        if off[0] < latest and (picked[1] is None or latest < picked[1]):
            more = {"off_latest": latest, "off_latest_days": (local(latest).date() - today).days}
        if unknown and next(at for span in could if (at := soonest_off(rule, *span, zone)))[0] < off[0]:
            off_how = "sooner"
        if unknown and picked[1] and holds(True)(picked[1]):
            on_how = "earliest"
    else:
        picked, off = next(((span, off) for span in could if (off := soonest_off(rule, *span, zone))), (None, None))
        off_how, on_how = ("earliest", "latest") if picked else ("exact", "exact")
    off_at, wait = off or (None, wait_at(rule, now, zone))
    on_at = picked[1] if picked else None

    def midnight(day: date) -> datetime:
        return datetime.combine(day, time(0), tzinfo=zone).astimezone(UTC)

    quiet: list[str] = []
    if not unknown and days == AHEAD_DAYS:
        for offset in range(1, 8):
            day = today + timedelta(days=offset)
            low, high = midnight(day), midnight(day + timedelta(days=1))
            begins = any(low <= start < high for start, _ in sure)
            whole = any(start <= low and (end is None or end >= high) for start, end in sure)
            if not begins and not whole:
                quiet.append(WEEKDAYS[day.weekday()])
    low, high = midnight(today), midnight(today + timedelta(days=1))
    day_sure, day_could = spans(low, high)

    def closed(found: list[Span]) -> list[list[datetime]]:
        return [[start, end or high] for start, end in found]

    if early := early_of(rule):
        short = bool(on_at and off_at > now and off_how != "sooner" and on_at - off_at <= early)
        more |= {"early_at": on_at - early if on_at else None, "early_short": short}

    return {
        **more,
        "now": now,
        "days": days,
        "unknown": unknown,
        "off_now": off_at is not None and off_at <= now,
        "off_at": off_at,
        "off_days": (local(off_at).date() - today).days if off_at else None,
        "off_how": off_how,
        "on_at": on_at,
        "on_days": (local(on_at).date() - today).days if on_at else None,
        "on_how": on_how,
        "wait": wait.total_seconds() / 60,
        "quiet": quiet if len(quiet) < 7 else [],
        "day": {"start": low, "end": high, "sure": closed(day_sure), "could": closed(day_could) if unknown else []},
    }


def windows(
    rule: dict,
    start: datetime,
    end: datetime,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    planned: Planned | None = None,
    answers: list[bool] | None = None,
    public: PublicDays | None = None,
) -> tuple[list[tuple[datetime, datetime]], bool] | None:
    """The hours of a rule between two moments, looking back as well: for the timeline and the calendar.

    The stretches in which the rule holds going by what is known ahead of it (the clock, the calendar, the
    sunsets), found the way `ahead` finds them. When the rule holds in them whatever its other conditions
    do, or has no others, the second answer is False. When it never holds for sure, the stretches are those
    in which it holds if the others do, and the second answer is True. None when there is nothing to draw:
    a rule with nothing known ahead, or one whose known part leaves every hour open. `planned` has the events
    of calendars that were read for these days: a calendar condition with events in it is known ahead too.

    With `answers`, what each condition says now in the order of `everything`, a condition nobody can know
    ahead counts as that all along, and the stretches are those in which the rule holds then.

    `public` tells the public holidays. A day it does not know counts as an ordinary day here: whoever shows the
    stretches has to say so.
    """
    members = everything(rule)
    judges = [_judge(condition, zone, sun_events, planned, ordinary(public)) for condition in members]
    if not any(judges):
        return None
    edges = _edges(members, start, end, zone, sun_events, planned)

    def spans(assume: bool) -> list[tuple[datetime, datetime]]:
        rest = answers or [assume] * len(judges)

        def holds(at: datetime) -> bool:
            return combine(
                rule, [(judge(at) if judge else said, "") for judge, said in zip(judges, rest, strict=True)]
            )[0]

        return [(low, high or end) for low, high in _spans(holds, start, edges)]

    sure = spans(False)
    if sure or all(judges) or answers:
        return sure, False
    could = spans(True)
    return None if could == [(start, end)] else (could, True)


def both_ways(
    rule: dict,
    start: datetime,
    end: datetime,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    planned: Planned | None = None,
    public: PublicDays | None = None,
    others: Mapping[str, Hours] | None = None,
) -> tuple[list[Span], list[Span]]:
    """The stretches in which the rule holds for sure, and those in which it can hold. For what is coming up.

    What nobody can know ahead is counted both ways, and so is a day of which nobody can tell whether it is a public
    holiday. Between the two the rule does not hold, whatever happens. A stretch that goes on at `end` has no end.

    `others` has when the devices it follows are off duty, by device id. One that is not in it is not known.
    """
    members = everything(rule)
    judges = _judges(rule, zone, sun_events, planned, public, others)
    edges = _edges(members, start, end, zone, sun_events, planned)
    told = {at for target in followed(rule) if target in (others or {}) for at in others[target].edges()}
    if told:
        edges = sorted({*edges, *(at for at in told if start < at < end)})

    # With nothing unknown both are the same, and need to be worked out once.
    known = all(judges) and not told and not any(CONF_PUBLIC_HOLIDAYS in condition for condition in members)

    def spans(assume: bool) -> list[Span]:
        def holds(at: datetime) -> bool:
            said = [judge(at) if judge else None for judge in judges]
            return combine(rule, [(assume if one is None else one, "") for one in said])[0]

        return _spans(holds, start, edges)

    sure = spans(False)
    return sure, [*sure] if known else spans(True)


def _judges(
    rule: dict,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]],
    planned: Planned | None,
    public: PublicDays | None,
    others: Mapping[str, Hours] | None,
) -> list[Callable[[datetime], bool | None] | None]:
    """`_judge` for each condition of a rule, and for a device it follows what `others` says of that device."""

    def follow(condition: dict, hours: Hours) -> Callable[[datetime], bool | None]:
        if not condition.get(CONF_NEGATE):
            return hours.at
        return lambda at: None if (said := hours.at(at)) is None else not said

    return [
        follow(condition, others[condition[CONF_FOLLOWED]])
        if condition.get(CONF_RULE) == RULE_FOLLOWS and condition.get(CONF_FOLLOWED) in (others or {})
        else _judge(condition, zone, sun_events, planned, public)
        for condition in everything(rule)
    ]


def hangs_on(
    rule: dict,
    at: datetime,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    planned: Planned | None = None,
    public: PublicDays | None = None,
    others: Mapping[str, Hours] | None = None,
) -> list[int]:
    """Which conditions decide whether the rule holds at this moment, of the ones nobody knows ahead.

    As their places in `everything`. Of "between 23:00 and 07:00 and its plug is off" that is the plug at night, and
    nothing at noon: then the rule does not hold, whatever the plug says.
    """
    judges = _judges(rule, zone, sun_events, planned, public, others)
    said = [judge(at) if judge else None for judge in judges]
    unknown = [index for index, one in enumerate(said) if one is None]

    def holds(answers: tuple[bool, ...]) -> bool:
        assumed = dict(zip(unknown, answers, strict=True))
        return combine(rule, [(assumed.get(index, one), "") for index, one in enumerate(said)])[0]

    # Every way the unknown ones can turn out, and which of them would change what comes of it by saying the opposite.
    results = {answers: holds(answers) for answers in product((False, True), repeat=len(unknown))}
    return [
        index
        for place, index in enumerate(unknown)
        if any(
            result != results[(*answers[:place], not answers[place], *answers[place + 1 :])]
            for answers, result in results.items()
        )
    ]


def ends_at(
    rule: dict,
    now: datetime,
    until: datetime,
    zone: tzinfo,
    answers: list[bool],
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    planned: Planned | None = None,
    public: PublicDays | None = None,
    besides: Iterable[tuple[datetime, datetime]] = (),
) -> datetime | None:
    """When a rule that holds now stops holding, if that is before `until` and nothing changes that nobody can know.

    None when it goes on for longer, does not hold, or has nothing that is known ahead. `besides` are other stretches
    of off duty between `now` and `until`: then it is when neither the rule nor one of those holds any more.
    """
    found = windows(rule, now, until, zone, sun_events, planned, answers, public)
    if found is None:
        return None
    spans = sorted([*found[0], *besides])
    if not spans:
        return None
    start, end = spans[0]
    for low, high in spans[1:]:
        if low <= end:
            end = max(end, high)
    return end if start == now and end < until else None


def not_known_ahead(
    rule: dict,
    zone: tzinfo,
    sun_events: tuple[list[datetime], list[datetime]] = ([], []),
    planned: Planned | None = None,
) -> list[dict]:
    """The conditions of a rule that `windows` cannot look ahead for: a plug, a person, a template."""
    return [condition for condition in everything(rule) if _judge(condition, zone, sun_events, planned) is None]


def all_unavailable(states: list[str | None]) -> bool:
    """True when the device has entities and every one of them is unavailable.

    `unknown` does not count: a sensor that has not reported since a restart is not missing.
    """
    return bool(states) and all(state is None or state == "unavailable" for state in states)


def any_seen(states: list[str | None]) -> bool:
    """True when at least one entity reports a real state."""
    return any(state is not None and state not in UNSEEN for state in states)
