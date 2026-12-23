"""Pure rule checks: no Home Assistant objects, no clock. The manager feeds them states and times."""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta

from .const import (
    CONF_DAYS,
    CONF_JOIN,
    CONF_ON_DUTY,
    CONF_SECOND,
    JOIN_AND,
    RULE_DATES,
    RULE_ENTITY,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TIMES,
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
    """When the plug's power first went under the threshold, for the plug_power rule."""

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
        return True, f"{first} and {second[:1].lower()}{second[1:]}"
    return next((answer for answer in answers if answer[0]), (False, ""))


def rule_says_off(
    rule: dict,
    *,
    entity_state: str | None,
    sun_state: str | None,
    switch_on: bool,
    local: datetime,
    now: datetime,
    track: PowerTrack,
) -> tuple[bool, str]:
    """(off duty, reason) for one device's rule. The reason is shown in the log and attributes.

    `local` is `now` in Home Assistant's own time zone. Waits are measured with `now`, which is in UTC,
    because local times jump when the clocks change.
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
        if sun_state == "below_horizon":
            return True, "The sun is down"
        return False, ""
    if kind == RULE_ENTITY:
        wanted = str(rule.get("state"))
        if entity_state is not None and entity_state.casefold() == wanted.casefold():
            return True, f"{rule.get('entity')} is {wanted}"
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
