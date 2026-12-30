"""What the outages of a must-stay-on device have in common: the hours, the days, the devices that went with it.

Worked out from the diary (diary.py) when an administrator reads it. Nothing is stored and nobody is alerted.

With 5 to 10 outages some hour or some weekday always looks special. So each thing looked for is held against
chance: how likely would so many outages at that hour be if they came at any moment? It is only told when that is
rarer than `FALSE_ALARM` for everything looked for together, so also when hundreds of windows were tried. Otherwise
the answer is that there is no pattern. For the same reason the panel shows no chart without one: people see a
pattern in every chart.

- **Outages that belong together count once.** A device that goes six times in one evening says nothing about
  evenings. What begins within `APART` of the one before is the same incident, a day counts once for its weekday,
  and Saturday and Sunday count once for their weekend.
- **Time nobody watched** (daily.py). Home Assistant that is off every night sees no outage at night. Which hours
  were missed is not known, so the worst is taken: all of them outside the hours that look special. Days are
  weighed by how much of them was watched.
- **Going together** is within two minutes, as for a shared alert (causes.py). It is weighed by how often the other
  device goes at that time of the day anyway. Two devices of which Home Assistant knows already why they go
  together (one plug, one hub, one integration, both through the internet) are never named: that is no news.
- **How long** is a fact here and not a pattern: how lengths spread by chance is not known, because only an outage
  that was long enough for an alert is written down.

Hours and days are those of the clock at home.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass
from datetime import date, datetime, timedelta, tzinfo
from math import comb
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CAUSE_WINDOW_SECONDS, CONF_ENTITY
from .daily import Day, daily
from .devices import above, hardware
from .diary import MAX_OUTAGES, Diary, Outage
from .internet import needs_internet
from .reached import gone_targets
from .rules import followed

if TYPE_CHECKING:
    from .manager import DeviceState

# Below this many there is nothing to say, not even that there is no pattern.
MIN_OUTAGES = 5
# How often chance alone may give a pattern, over all that is looked for in one diary. Each of the three kinds
# gets a third of it, and within a kind it is shared by everything that is tried.
FALSE_ALARM = 0.002
_EACH = FALSE_ALARM / 3
# A pattern is about most of the outages, however unlikely it is.
MOST = 0.5
# An outage that begins within this time of the one before is the same trouble.
APART = timedelta(hours=6)
# The hours that are tried: every whole hour of the day, with each of these lengths.
WIDTHS = (1, 2, 3, 4, 6)
WEEKEND = "weekend"
# Every weekday, and the weekend.
_DAYS = 8
# Older outages say little about the device as it is now.
LOOK_BACK = timedelta(days=365)

_WINDOW = timedelta(seconds=CAUSE_WINDOW_SECONDS)
# Around a time of day: how often the other device goes about then.
_ABOUT = timedelta(minutes=30)
_DAY_SECONDS = 86400


@dataclass(frozen=True)
class Watched:
    """How much was watched since the first outage: the share of all the time, and of each weekday in it."""

    share: float
    weekdays: tuple[float, ...]


def at_least(hits: int, chances: Sequence[float]) -> float:
    """How likely `hits` or more of these are, when each happens by itself with its own chance."""
    spread = [1.0]
    for chance in chances:
        spread = [
            (spread[k] * (1 - chance) if k < len(spread) else 0.0) + (spread[k - 1] * chance if k else 0.0)
            for k in range(len(spread) + 1)
        ]
    return sum(spread[hits:])


def _binomial(hits: int, tries: int, chance: float) -> float:
    return sum(comb(tries, k) * chance**k * (1 - chance) ** (tries - k) for k in range(hits, tries + 1))


def complete(diary: Diary, now: datetime) -> list[Outage]:
    """The outages to judge: those of the last year, and from a full diary only the part without holes.

    When it is full, the oldest without a note goes. What is older than the oldest one that is left without a note
    was kept because somebody wrote about it, and that is no fair sample.
    """
    kept = diary.outages
    if len(kept) >= MAX_OUTAGES:
        kept = kept[next((i for i, one in enumerate(kept) if not one.note), 0) :]
    return [one for one in kept if now - LOOK_BACK <= one.start <= now]


def incidents(starts: Iterable[datetime]) -> list[datetime]:
    """When each trouble began: a start soon after the one before belongs to that one."""
    found: list[datetime] = []
    last: datetime | None = None
    for start in starts:
        if last is None or start - last >= APART:
            found.append(start)
        last = start
    return found


def watched(days: Mapping[date, Day], first: date, today: date) -> Watched:
    """What is known about the days from `first` to `today`.

    Days from before Off Duty kept them are taken as watched. A day without a figure after that was not.
    """
    begin = min(days, default=today)
    seconds = [0.0] * 7
    count = (today - first).days + 1
    for day in (first + timedelta(days=n) for n in range(count)):
        known = days[day].known if day in days else _DAY_SECONDS if day < begin else 0
        seconds[day.weekday()] += min(known, _DAY_SECONDS)
    total = sum(seconds)
    if not total:
        return Watched(1.0, (1 / 7,) * 7)
    # Today is not over: that is no time that was missed.
    whole = max(total, (count - 1) * _DAY_SECONDS)
    return Watched(total / whole, tuple(one / total for one in seconds))


def hours(starts: Sequence[datetime], share: float) -> dict[str, int] | None:
    """The hours of the day in which most of them began, or None. `starts`: in local time."""
    troubles = [one.hour for one in incidents(starts)]
    every = [one.hour for one in starts]
    if len(troubles) < MIN_OUTAGES:
        return None
    best: tuple[float, int, int] | None = None
    for width in WIDTHS:
        chance = min(1.0, width / 24 / max(share, 0.01))
        for begin in range(24):
            hits = sum((hour - begin) % 24 < width for hour in troubles)
            if hits <= MOST * len(troubles):
                continue
            unlikely = _binomial(hits, len(troubles), chance)
            if best is None or unlikely < best[0]:
                best = unlikely, begin, width
    if best is None or best[0] * len(WIDTHS) * 24 > _EACH:
        return None
    _, begin, width = best
    count = sum((hour - begin) % 24 < width for hour in every)
    return {"from": begin, "to": (begin + width) % 24, "count": count} if count > MOST * len(every) else None


def weekdays(starts: Sequence[datetime], seen: Watched) -> dict[str, Any] | None:
    """The weekday, or the weekend, on which most of them began, or None. `starts`: in local time."""
    dates = sorted({one.date() for one in incidents(starts)})
    if len(dates) < MIN_OUTAGES:
        return None
    # A weekend is one chance, with whichever of its days came first.
    weekends = [day for day in dates if not (day.weekday() == 6 and day - timedelta(days=1) in dates)]
    best: tuple[float, int | str, frozenset[int]] | None = None
    for name, those in (*((n, frozenset({n})) for n in range(7)), (WEEKEND, frozenset({5, 6}))):
        tried = weekends if name == WEEKEND else dates
        hits = sum(day.weekday() in those for day in tried)
        if len(tried) < MIN_OUTAGES or hits <= MOST * len(tried):
            continue
        # Never less than its part of a week: a day that was hardly watched does not make an outage on it special.
        chance = max(sum(seen.weekdays[n] for n in those), len(those) / 7)
        unlikely = _binomial(hits, len(tried), min(1.0, chance))
        if best is None or unlikely < best[0]:
            best = unlikely, name, those
    if best is None or best[0] * _DAYS > _EACH:
        return None
    _, name, those = best
    count = sum(one.weekday() in those for one in starts)
    return {"day": name, "count": count} if count > MOST * len(starts) else None


def _near(at: datetime, others: Iterable[datetime]) -> bool:
    return any(abs(at - other) <= _WINDOW for other in others)


def _apart_on_the_clock(one: datetime, other: datetime) -> float:
    gap = abs((one - other).total_seconds()) % _DAY_SECONDS
    return min(gap, _DAY_SECONDS - gap)


def together(
    starts: Sequence[datetime], other: Sequence[datetime], now: datetime, tried: int, share: float = 1.0
) -> int | None:
    """In how many of these outages another device went with it, or None when chance would do. `tried`: of how many."""
    troubles = incidents(starts)
    if len(troubles) < MIN_OUTAGES:
        return None
    hits = sum(_near(one, other) for one in troubles)
    count = sum(_near(one, other) for one in starts)
    if hits <= MOST * len(troubles) or count <= MOST * len(starts):
        return None
    theirs = [one for one in other if one >= starts[0] - _WINDOW]
    days = max((now - starts[0]).total_seconds() / _DAY_SECONDS, 1.0) * max(share, 0.01)
    window = 2 * CAUSE_WINDOW_SECONDS
    anyway = len(theirs) * window / (days * _DAY_SECONDS)
    chances = [
        min(
            1.0,
            max(
                anyway,
                sum(_apart_on_the_clock(at, one) <= _ABOUT.total_seconds() for one in theirs)
                / days
                * (window / (2 * _ABOUT.total_seconds())),
            ),
        )
        for at in troubles
    ]
    return count if at_least(hits, chances) * max(tried, 1) <= _EACH else None


def ties(hass: HomeAssistant, device_id: str, rule: Mapping[str, Any]) -> set[Any]:
    """What a device hangs on as far as Home Assistant knows. Two that share one of these go together: no news."""
    dev_reg = dr.async_get(hass)
    found: set[Any] = {device_id}
    if plug := rule.get(CONF_ENTITY):
        found.add(plug)
        if (entity := er.async_get(hass).async_get(plug)) and entity.device_id:
            found.add(entity.device_id)
    # A device of which somebody said in a rule that this one goes with it, such as its access point.
    found |= {*followed(rule), *gone_targets(rule)}
    device = dev_reg.async_get(device_id)
    if device is None:
        return found
    if device.config_entry_id:
        found.add(("entry", device.config_entry_id))
    # The same thing, known to two integrations.
    found |= set(thing.connections if (thing := hardware(dev_reg, device)) else ())
    if needs_internet(hass, device_id):
        found.add("internet")
    via = above(device)
    while via and via not in found:
        found.add(via)
        via = above(hub) if (hub := dev_reg.async_get(via)) else None
    return found


def judge(
    outages: Sequence[Outage],
    others: Mapping[str, Sequence[datetime]],
    days: Mapping[date, Day],
    now: datetime,
    zone: tzinfo,
) -> dict[str, Any] | None:
    """What stands out in these outages. None for too few of them. `others`: when each other device went."""
    if len(outages) < MIN_OUTAGES:
        return None
    starts = [one.start for one in outages]
    local = [one.astimezone(zone) for one in starts]
    seen = watched(days, local[0].date(), now.astimezone(zone).date())
    lengths = [(one.end - one.start).total_seconds() for one in outages if one.end]
    at = hours(local, seen.share)
    went = {key: together(starts, theirs, now, len(others), seen.share) for key, theirs in others.items()}
    per_hour = Counter(one.hour for one in local)
    return {
        "count": len(outages),
        "since": outages[0].key,
        "hours": {**at, "bars": [per_hour[hour] for hour in range(24)]} if at else None,
        "weekday": weekdays(local, seen),
        "with": sorted(({"id": key, "count": n} for key, n in went.items() if n), key=lambda o: (-o["count"], o["id"])),
        "length": {"half": round(median(lengths)), "longest": round(max(lengths))}
        if len(lengths) >= MIN_OUTAGES
        else None,
    }


def weak_spots(
    hass: HomeAssistant, devices: Mapping[str, DeviceState], device_id: str, now: datetime | None = None
) -> dict[str, Any] | None:
    """What stands out in the outages of a device, for the panel of an administrator. None for too few of them."""
    now = now or dt_util.utcnow()
    state = devices[device_id]
    outages = complete(state.diary, now)
    if len(outages) < MIN_OUTAGES:
        return None
    mine = ties(hass, device_id, state.rule)
    others = {
        key: [one.start for one in other.diary.outages]
        for key, other in devices.items()
        if key != device_id and other.diary.outages and mine.isdisjoint(ties(hass, key, other.rule))
    }
    return judge(outages, others, daily(hass).days(device_id), now, dt_util.get_default_time_zone())
