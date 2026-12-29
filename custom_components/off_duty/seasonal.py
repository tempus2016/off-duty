"""A device that is away for a season every year: a rule with dates to offer in the suggestions.

A pool pump, a garden fountain, a string of lights. Nobody can see a season in the 10 days the recorder keeps, but there
are two things that go back further:

- FOR A DEVICE WITHOUT A RULE, the long-term statistics of Home Assistant. Each sensor with a state class gets a line
  there for every hour in which it had a number, and those lines are kept for ever. A device that is unavailable leaves
  no lines. So a day without a line from any of its sensors is a day on which it said nothing. That is what a device in
  the shed looks like, and also what one with a fault looks like: the panel says so. It cannot see a device without
  such a sensor, one whose integration keeps the last number while the device is off, or anything about the time before
  the first line. Only devices that are unavailable now are looked at, and never a hub or a device of one, which Off
  Duty does not unload.
- FOR A DEVICE WITH A RULE, the daily totals of daily.py: how much of each day it was off duty. Only for one that
  somebody sets off duty by hand: a rule that sees the season by itself, such as a plug, needs no dates.

A day is one of three things. Away: no line at all, or off duty for `MOSTLY` of what was watched, so that a device that
is off duty at night has no season. Here. Or NOT KNOWN, which is never taken for one of the other two: Off Duty was not
watching, or nothing in the house left a line, because Home Assistant was off.

A season is `LASTS` (checklist.py) days or more. A day or two in the middle on which it was here (`LOOK`) is somebody who
tried it, and no end. It is only a season when nearly everything in it is known, and it only has a beginning or an end
that is seen: a day here and a day away with at most `EDGE` days between them.

TWO YEARS HAVE TO AGREE. What is compared is the season of a year ago with the one of now: they have to begin within
`APART` days of each other. Or, for a device set by hand that is back, to end within as many. In between, the device was
here nearly all the time: one that is away every few weeks has no season. One year alone never says anything.

THE DATES ARE DAYS THAT WERE SEEN: the later of the two beginnings, and the earlier of the ends that are known. A device
that is unloaded while somebody uses it is worse than one that goes off duty a few days late.

Nothing here changes a rule. When a house is empty is private: this is for administrators, and the log and the
diagnostics never have the dates.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any, NamedTuple

from .checklist import LASTS
from .const import (
    CONF_JOIN,
    CONF_RULE,
    CONF_SECOND,
    JOIN_OR,
    RULE_COMBINED,
    RULE_DATES,
    RULE_MANUAL,
    RULE_SWITCH,
    RULE_UNLESS,
)
from .daily import Day
from .rules import conditions
from .suggestions import Span, chart

SEASON_DAYS = LASTS.days + (LASTS.seconds > 0)
# "Within three weeks of each other".
APART = 21
# Here for this many days in the middle of a season is somebody who tried the device.
LOOK = 2
# A beginning or an end is only known when at most this many days nobody knows anything about are around it.
EDGE = 3
# Of a season, and of the time between two of them, this much has to be known.
KNOWN = 0.8
# And of the days that are known, the device was away on this much of a season, and here on this much of the time between.
NEARLY = 0.9
# A day is one off duty when this much of it was.
MOSTLY = 0.9
# With less of a day than this nobody knows what it was, in seconds.
LEAST = 6 * 3600
# For a device that is back nobody can tell a season from a holiday of the house: this is longer than those.
HOLIDAY = 35

# Not more devices than this in one look, the ones that went last first, and so many sensors of each.
MOST = 25
SENSORS = 4
# The sensors that tell whether Home Assistant was running: the ones with the oldest statistics, out of so many.
WITNESSES = 8
POOL = 200
# How far back of the last line of a device its statistics are read: a year, the three weeks, and the time before that.
BACK = 365 + APART + 14
# Away for longer than this is not a season of this year any more.
LONGEST = 340

_DAY = 86400
_CHUNK = 200


class Season(NamedTuple):
    """The first and the last whole day of a time away, as `date.toordinal` gives it. None for an edge nobody saw."""

    first: int | None
    last: int | None
    # The first and the last day that are known to be in it.
    since: int
    until: int

    @property
    def days(self) -> int:
        return self.until - self.since + 1


# ---------------------------------------------------------------------- the seasons


def seasons(days: Mapping[int, bool]) -> list[Season]:
    """The times away in these days, the oldest first. `days` has True for away and False for here; the rest is unknown."""
    runs: list[list[int]] = []  # [away, first, last, how many are known, how many it was away]
    for day in sorted(days):
        away = int(days[day])
        if runs and runs[-1][0] == away:
            runs[-1][2] = day
            runs[-1][3] += 1
            runs[-1][4] += away
        else:
            runs.append([away, day, day, 1, away])
    # A day or two here in the middle: somebody tried it.
    joined: list[list[int]] = []
    for at, run in enumerate(runs):
        look = not run[0] and 0 < at < len(runs) - 1 and run[2] - run[1] < LOOK
        if joined and joined[-1][0] and (run[0] or look):
            joined[-1][2] = run[2]
            joined[-1][3] += run[3]
            joined[-1][4] += run[4]
        else:
            joined.append(list(run))
    found = []
    for at, (away, first, last, known, gone) in enumerate(joined):
        if not away or last - first + 1 < SEASON_DAYS or known < KNOWN * (last - first + 1):
            continue
        if gone < NEARLY * known:
            # Here every few days: that is somebody who uses it now and then.
            continue
        before = first - joined[at - 1][2] - 1 if at else None
        after = joined[at + 1][1] - last - 1 if at + 1 < len(joined) else None
        seen = [gap is not None and gap <= EDGE for gap in (before, after)]
        found.append(Season(first if seen[0] else None, last if seen[1] else None, first, last))
    return found


def year_on(day: int) -> int:
    """The same date a year later. For 29 February that is the 28th."""
    at = date.fromordinal(day)
    try:
        return at.replace(year=at.year + 1).toordinal()
    except ValueError:
        return date(at.year + 1, 2, 28).toordinal()


def _here_between(days: Mapping[int, bool], first: int, last: int) -> bool:
    """Whether the device was there nearly all the time from the first to the last of these days."""
    known = [days[day] for day in range(first, last + 1) if day in days]
    return len(known) >= max(1, KNOWN * (last - first + 1)) and known.count(False) >= NEARLY * len(known)


def habit(days: Mapping[int, bool], today: int, back: bool = False) -> dict[str, Any] | None:
    """The season these days have every year, with the dates for a rule, or None.

    `back`: the device is here again, so it is the end of the last season that is compared. Without it the device is away
    now, and it is the beginning.
    """
    found = seasons(days)
    if len(found) < 2:
        return None
    now = found[-1]
    # The device was not away again for a day or two only, and nothing else is newer than what is compared.
    if now.first is None or (now.last is None or today - now.last <= SEASON_DAYS if back else now.until < today - 1):
        return None
    for last in found[-2::-1]:
        if last.last is None or not _here_between(days, last.last + 1, now.first - 1):
            continue
        if last.first is None and not back:
            continue
        if last.first is not None and abs(now.first - year_on(last.first)) > APART:
            continue
        end = year_on(last.last)
        if back:
            if now.last is None or abs(now.last - end) > APART or now.days <= HOLIDAY:
                continue
            end = min(end, now.last)
        elif end < today:
            # Last year it was back by now. Whatever this is, those dates say that the device is here.
            continue
        start = now.first if last.first is None else max(now.first, year_on(last.first))
        if not SEASON_DAYS <= end - start + 1 <= LONGEST:
            continue
        return {
            "start": date.fromordinal(start).strftime("%m-%d"),
            "end": date.fromordinal(end).strftime("%m-%d"),
            "last": _shown(last),
            "now": _shown(now if back else now._replace(last=None)),
        }
    return None


def _shown(season: Season) -> list[str | None]:
    return [None if day is None else date.fromordinal(day).isoformat() for day in season[:2]]


def with_chart(found: dict[str, Any], now: float, zone: tzinfo) -> dict[str, Any]:
    """The same with what the panel draws: both seasons, from a month before the first one."""

    def moment(text: str, after: int = 0) -> float:
        return datetime.combine(date.fromisoformat(text) + timedelta(days=after), time(0), tzinfo=zone).timestamp()

    # A beginning nobody saw is where the chart begins.
    known = found["last"][0]
    start = moment(known, -30) if known else moment(found["last"][1], -30)
    spans = [
        Span(moment(first) if first else start, moment(last, 1) if last else None)
        for first, last in (found["last"], found["now"])
    ]
    return {**found, "chart": chart(start, now, spans)}


# ---------------------------------------------------------------------- a device with a rule


def counted(days: Mapping[date, Day]) -> dict[int, bool]:
    """From the daily totals of a device: whether it was off duty for nearly all of the day."""
    return {day.toordinal(): one.off >= MOSTLY * one.known for day, one in days.items() if one.known >= LEAST}


def fits(rule: dict[str, Any]) -> bool:
    """Whether dates can be put in this rule: one condition, which is no date, and no exceptions.

    Not the switch: whatever turns that may know the season already, and it can have no other condition beside it.
    """
    return (
        rule.get(CONF_RULE) not in (RULE_COMBINED, RULE_UNLESS, RULE_SWITCH)
        and CONF_SECOND not in rule
        and all(condition.get(CONF_RULE) != RULE_DATES for condition in conditions(rule))
    )


def with_dates(rule: dict[str, Any], start: str, end: str) -> dict[str, Any]:
    """This rule with the dates: instead of "by hand", which says nothing itself, or beside what it goes by."""
    dates = {CONF_RULE: RULE_DATES, "start": start, "end": end}
    if rule.get(CONF_RULE) == RULE_MANUAL:
        return {**rule, **dates}
    return {**rule, CONF_JOIN: JOIN_OR, CONF_SECOND: dates}


# ---------------------------------------------------------------------- a device without a rule


@dataclass(frozen=True)
class Quiet:
    """The days on which a few sensors together have a line in the statistics, of the days that were read."""

    first: int
    last: int
    silent: frozenset[int]


# Of one sensor: its first line, its last one, and the times of a day or more without one, from line to line.
type Lines = tuple[float, float, list[tuple[float, float]]]


def quiet(lines: Iterable[Lines], zone: tzinfo) -> Quiet | None:
    """The days on which none of these sensors has a line, from the first to the last one any of them has."""

    def day(at: float) -> int:
        return datetime.fromtimestamp(at, zone).date().toordinal()

    each = [
        (day(first), day(last), {one for low, high in gaps for one in range(day(low) + 1, day(high))})
        for first, last, gaps in lines
    ]
    if not each:
        return None
    first, last = min(one[0] for one in each), max(one[1] for one in each)
    silent = {
        at for at in range(first, last + 1) if all(at < begin or at > end or at in gaps for begin, end, gaps in each)
    }
    return Quiet(first, last, frozenset(silent))


def silences(device: Quiet, house: Quiet, today: int) -> dict[int, bool]:
    """Whether the device was away on each day since its first line, as far as the house says that somebody was counting."""
    found = {}
    for at in range(device.first, today + 1):
        away = at > device.last or at in device.silent
        # A line of its own says enough, also when nothing else has one.
        if not away or (house.first <= at <= house.last and at not in house.silent):
            found[at] = away
    return found


def look(
    hass: Any, devices: Mapping[str, list[str]], witnesses: Iterable[str], now: float, zone: tzinfo
) -> list[dict[str, Any]]:
    """The devices that are away for a season every year, each as a suggestion. `devices`: the sensors of each.

    Runs in the recorder's executor. First only the first and the last line of each sensor: most devices end there.
    """
    pool = list(witnesses)[:POOL]
    asked = sorted({entity for sensors in devices.values() for entity in sensors})
    if not asked or not pool:
        return []
    ends = _ends(hass, asked)
    chosen: list[tuple[float, str, list[str]]] = []
    for device_id, sensors in devices.items():
        known = [entity for entity in sensors if entity in ends]
        if not known:
            continue
        last = max(ends[entity][1] for entity in known)
        # Not away for long enough, for too long, or not known for a year.
        if not SEASON_DAYS * _DAY <= now - last <= LONGEST * _DAY:
            continue
        if min(ends[entity][0] for entity in known) > last - (365 - APART) * _DAY:
            continue
        chosen.append((last, device_id, sorted(known, key=lambda entity: ends[entity][0])[:SENSORS]))
    if not chosen:
        return []
    chosen = sorted(chosen, reverse=True)[:MOST]
    others = _ends(hass, pool)
    # Something in the house has a line until now, or nobody can tell that Home Assistant was running.
    running = sorted((entity for entity in others if now - others[entity][1] < _DAY), key=lambda entity: others[entity])
    if not running:
        return []
    start = chosen[-1][0] - BACK * _DAY
    lines = _lines(hass, sorted({*running[:WITNESSES], *(entity for one in chosen for entity in one[2])}), start)
    house = quiet((lines[entity] for entity in running[:WITNESSES] if entity in lines), zone)
    today = datetime.fromtimestamp(now, zone).date().toordinal()
    found = []
    for _, device_id, sensors in chosen:
        device = quiet((lines[entity] for entity in sensors if entity in lines), zone)
        if device and house and (dates := habit(silences(device, house, today), today)):
            found.append({"device_id": device_id, "kind": "season", **with_chart(dates, now, zone)})
    return found


def _ends(hass: Any, entities: list[str]) -> dict[str, tuple[float, float]]:
    """The first and the last hour each of these sensors has in the long-term statistics. The index has the answer."""
    from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import func, select

    def edge(which: Any) -> Any:
        return (
            select(which(Statistics.start_ts))
            .where(Statistics.metadata_id == StatisticsMeta.id)
            .correlate(StatisticsMeta)
            .scalar_subquery()
        )

    found: dict[str, tuple[float, float]] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for first in range(0, len(entities), _CHUNK):
            query = (
                select(StatisticsMeta.statistic_id, edge(func.min), edge(func.max))
                .where(StatisticsMeta.statistic_id.in_(entities[first : first + _CHUNK]))
                # What another integration put there may be about hours in which Home Assistant was off.
                .where(StatisticsMeta.source == "recorder")
            )
            for entity, low, high in session.execute(query):
                if low is not None and high is not None:
                    found[entity] = low, high
    return found


def _lines(hass: Any, entities: list[str], start: float) -> dict[str, Lines]:
    """Of each of these sensors since `start`: its first and last hour, and the times of a day or more without one."""
    from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import func, or_, select

    found: dict[str, Lines] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for entity in entities:
            number = select(StatisticsMeta.id).where(
                StatisticsMeta.statistic_id == entity, StatisticsMeta.source == "recorder"
            )
            if (metadata_id := session.execute(number).scalar()) is None:
                continue
            order = Statistics.start_ts
            hours = (
                select(
                    order.label("at"),
                    func.lag(order).over(order_by=order).label("before"),
                    func.lead(order).over(order_by=order).label("after"),
                )
                .where(Statistics.metadata_id == metadata_id, Statistics.start_ts >= start)
                .subquery()
            )
            # The first line, the last one, and each one after a day without. A day of 23 hours is one too.
            query = (
                select(hours.c.at, hours.c.before)
                .where(or_(hours.c.before.is_(None), hours.c.after.is_(None), hours.c.at - hours.c.before >= _DAY))
                .order_by(hours.c.at)
            )
            if rows := session.execute(query).all():
                gaps = [(before, at) for at, before in rows if before is not None and at - before >= _DAY]
                found[entity] = rows[0][0], rows[-1][0], gaps
    return found
