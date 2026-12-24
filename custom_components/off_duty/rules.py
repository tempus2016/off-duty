"""Pure rule checks: no Home Assistant objects, no clock. The manager feeds them states and times."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .const import (
    CONF_BELOW,
    CONF_DAYS,
    CONF_END_OFFSET,
    CONF_FOLLOWED,
    CONF_HOST,
    CONF_JOIN,
    CONF_MINUTES,
    CONF_ON_DUTY,
    CONF_PERSON,
    CONF_SECOND,
    CONF_START_OFFSET,
    CONF_WORD,
    DEFAULT_AWAY_MINUTES,
    DEFAULT_MINUTES,
    FOLLOW_GONE,
    FOLLOW_LOOP,
    FOLLOW_MUST_STAY_ON,
    FOLLOW_SELF,
    JOIN_AND,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_NO_ANSWER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TIMES,
    STATE_HOME,
    WEEKDAYS,
)

UNSEEN = frozenset({"unavailable", "unknown"})

_CLOCK = re.compile(r"^(\d{2}):(\d{2})(?::\d{2})?$")
_MONTH_DAY = re.compile(r"^(\d{2})-(\d{2})$")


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


def in_time_window(local: datetime, start: str, end: str, days: list[str] | None = None) -> bool:
    """True from start up to end ("HH:MM") on the given weekdays, in local time.

    A window whose end is not after its start runs into the next day, and belongs to the day it
    starts on: 23:00 to 07:00 on "fri" ends on Saturday morning. Equal times make 24 hours.
    """
    first, last, clock = parse_clock(start), parse_clock(end), local.time()
    wanted = days or WEEKDAYS
    today, yesterday = WEEKDAYS[local.weekday()], WEEKDAYS[local.weekday() - 1]
    if first < last:
        return today in wanted and first <= clock < last
    return (today in wanted and clock >= first) or (yesterday in wanted and clock < last)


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
        sunrise = next((rise for rise in sunrises if rise > sunset), None)
        windows.append((sunset + start_by, sunrise + end_by if sunrise else None))
    return [(start, end) for start, end in windows if start is None or end is None or start < end]


def sun_window(windows: list[SunWindow], now: datetime) -> SunWindow | None:
    """The night that `now` is in, if any."""
    for start, end in windows:
        if (start is None or start <= now) and (end is None or now < end):
            return start, end
    return None


def to_float(state: str | None) -> float | None:
    """A state as a number, or None when it is not one."""
    if state is None or state in UNSEEN:
        return None
    try:
        return float(state)
    except (TypeError, ValueError):
        return None


@dataclass
class PowerTrack:
    """When the plug's power first went under the threshold, for the plug_power rule.

    The away rule keeps the moment somebody was first seen to be away in it too, and the no_answer rule
    the moment its host first did not answer.
    """

    below_since: datetime | None = None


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
    """True once a host has not answered for `minutes`. Updates `track`.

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


def conditions(rule: dict) -> list[dict]:
    """The rule's own condition, and the second one when it has one."""
    second = rule.get(CONF_SECOND)
    return [rule, second] if second else [rule]


def combine(rule: dict, answers: list[tuple[bool, str]]) -> tuple[bool, str]:
    """One answer from the answers of the rule's conditions."""
    if len(answers) > 1 and rule.get(CONF_JOIN) == JOIN_AND:
        if not all(off for off, _ in answers):
            return False, ""
        first, second = (reason for _, reason in answers)
        # A reason that starts with the name of a device keeps its capital.
        last = rule[CONF_SECOND]
        named = last.get("rule") == RULE_FOLLOWS or (last.get("rule") == RULE_AWAY and bool(last.get(CONF_PERSON)))
        return True, f"{first} and {second if named else second[:1].lower() + second[1:]}"
    return next((answer for answer in answers if answer[0]), (False, ""))


def followed(rule: dict) -> list[str]:
    """The devices this rule follows, by device id."""
    return [
        condition[CONF_FOLLOWED]
        for condition in conditions(rule)
        if condition.get("rule") == RULE_FOLLOWS and condition.get(CONF_FOLLOWED)
    ]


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
    seen, waiting = {target}, [target]
    while waiting:
        for nxt in followed(rules.get(waiting.pop(), {})):
            if nxt == device_id:
                return FOLLOW_LOOP
            if nxt not in seen:
                seen.add(nxt)
                waiting.append(nxt)
    return None


def follow_order(rules: dict[str, dict]) -> list[str]:
    """Every watched device once, each after the devices it follows, so one pass settles a whole chain.

    No recursion, and a loop (which is refused when a rule is saved, but could be in edited storage) ends
    it: the devices of the loop come in some order.
    """
    done: dict[str, None] = {}
    for start in rules:
        path = [start]
        while path:
            current = path[-1]
            first = next((t for t in followed(rules[current]) if t in rules and t not in done and t not in path), None)
            if first is None or current in done:
                done.setdefault(path.pop())
            else:
                path.append(first)
    return list(done)


def rule_says_off(
    rule: dict,
    *,
    entity_state: str | None,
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
    """
    kind = rule.get("rule")
    if kind == RULE_PLUG_OFF:
        if entity_state == "off":
            return True, f"Its plug is off ({rule.get('entity')})"
        return False, ""
    if kind == RULE_PLUG_POWER:
        watts = float(rule.get("watts", 0))
        minutes = float(rule.get("minutes", 0))
        if power_low(to_float(entity_state), watts, minutes, track, now):
            return True, f"Its plug draws under {watts:g} W for {minutes:g} min ({rule.get('entity')})"
        return False, ""
    if kind == RULE_DATES:
        if in_date_range(local.date(), rule["start"], rule["end"]):
            return True, f"Between {rule['start']} and {rule['end']}"
        return False, ""
    if kind == RULE_TIMES:
        inside = in_time_window(local, rule["start"], rule["end"], rule.get(CONF_DAYS))
        if rule.get(CONF_ON_DUTY):
            # The times say when the device is in use: off duty at every other moment of the week.
            if not inside:
                return True, f"Outside {rule['start']} to {rule['end']}"
            return False, ""
        if inside:
            return True, f"Between {rule['start']} and {rule['end']}"
        return False, ""
    if kind == RULE_SUN_DOWN:
        if CONF_BELOW in rule:
            if sun_elevation is not None and sun_elevation < rule[CONF_BELOW]:
                return True, f"The sun is below {rule[CONF_BELOW]:g}°"
            return False, ""
        start_offset, end_offset = rule.get(CONF_START_OFFSET, 0), rule.get(CONF_END_OFFSET, 0)
        if (start_offset or end_offset) and any(sun_events):
            window = sun_window(sun_windows(*sun_events, start_offset, end_offset), now)
            if window is None:
                return False, ""
            if None in window:
                return True, "The sun is down"
            start, end = (at.astimezone(local.tzinfo).strftime("%H:%M") for at in window)
            return True, f"Between {start} and {end}"
        # Also with offsets on a day without a sunset or sunrise: there is nothing to count from.
        if sun_state == "below_horizon":
            return True, "The sun is down"
        return False, ""
    if kind == RULE_ENTITY:
        wanted = str(rule.get("state"))
        if entity_state is not None and entity_state.casefold() == wanted.casefold():
            return True, f"{rule.get('entity')} is {wanted}"
        return False, ""
    if kind == RULE_FOLLOWS:
        is_off, name = followed_off
        if is_off:
            return True, f"{name} is off duty"
        return False, ""
    if kind == RULE_AWAY:
        minutes = float(rule.get(CONF_MINUTES, DEFAULT_AWAY_MINUTES))
        if away_long(people or [], minutes, track, now):
            return True, f"{person_name} is away" if rule.get(CONF_PERSON) else "Nobody is home"
        return False, ""
    if kind == RULE_CALENDAR:
        word = rule.get(CONF_WORD)
        if event_now(events or [], now, word) if word else entity_state == "on":
            return True, f"During an event of {calendar_name or rule.get('entity')}"
        return False, ""
    if kind == RULE_NO_ANSWER:
        minutes = float(rule.get(CONF_MINUTES, DEFAULT_MINUTES))
        if silent_long(answers, minutes, track, now):
            return True, f"{rule.get(CONF_HOST)} does not answer"
        return False, ""
    if kind == RULE_TEMPLATE:
        if template_true:
            return True, "Its template is true"
        return False, ""
    if kind == RULE_SWITCH:
        if switch_on:
            return True, "Its Off Duty switch is on"
        return False, ""
    if kind in (RULE_MANUAL, RULE_MUST_STAY_ON):
        return False, ""
    return False, ""


def all_unavailable(states: list[str | None]) -> bool:
    """True when the device has entities and every one of them is unavailable.

    `unknown` does not count: a sensor that has not reported since a restart is not missing.
    """
    return bool(states) and all(state is None or state == "unavailable" for state in states)


def any_seen(states: list[str | None]) -> bool:
    """True when at least one entity reports a real state."""
    return any(state is not None and state not in UNSEEN for state in states)
