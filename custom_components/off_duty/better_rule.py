"""A rule that somebody has to correct by hand every week: a better one to offer in the suggestions.

Who wakes the TV every Friday evening has a rule that is wrong on Fridays. The log cannot tell: it keeps the last lines
of the whole house, so in a busy one that is a few days. So each device has a small list of its own here (`Wakes`).

What counts is a person who woke the device while its rule had it off duty: in the panel, on a dashboard, with the
action as a user, by voice, or by asking an administrator who allowed it. Not an automation, an event, a visit at night,
the end of a wake, or a wake from a holiday, a mode, a planned time or something set by hand: those say nothing about
the rule.

A habit is at least `NEEDED` of the last `WEEKS` same weekdays, within an hour of each other by the clock at home. Two
wakes on one day are one. Weekdays with the same hour are one habit. Days from before the counting began are not looked
at, and today only counts once the hour is over, or once it was woken.

What is offered is a rule that would have had the device on duty at each of those wakes and is no more off duty than the
rule of now, both worked out with `rules.windows`. Only for a rule whose hours are known ahead (the clock, dates, the
sun): of "its plug is off" nobody can say what it should be instead. In order:

- the rule is one stretch of the clock that was woken within the hour: without those weekdays;
- it is that, and was woken later on every day it has: ending earlier;
- anything else: with an exception on those days, from before the first wake to the end of the stretch, or to the end
  of the wake when every one of them had an end.

Nothing here changes a rule. When this rule changes, the counting starts again. When somebody wakes a device says
something about that person: the moments never leave this list, except as one time of day for administrators. Who it was
is not kept at all.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, tzinfo
from itertools import pairwise
from math import ceil
from typing import Any

from homeassistant.core import Context, HomeAssistant
from homeassistant.util import dt as dt_util

from .const import CONF_DAYS, CONF_ON_DUTY, CONF_RULE, MAX_EXCEPTIONS, RULE_TIMES, WEEKDAYS
from .rules import PublicDays, conditions, exceptions, not_known_ahead, patterned, windows, with_exception
from .sun import SunEvents

NEEDED = 3
WEEKS = 4
# "Within an hour of each other", in minutes.
SPREAD = 60
# The oldest day that is looked at is 28 days ago.
KEEP = timedelta(days=29)
# Never more than the newest ones, of one device and of the whole house.
EACH = 60
ALL = 1000

_STEP = 15
_DAY = 24 * 60
_WEEK = 7 * _DAY


# When it was, and when the wake was to end, if it was.
type Wake = tuple[datetime, datetime | None]


@dataclass
class Wakes:
    """When people woke one device while its rule had it off duty. PRIVATE."""

    since: datetime
    # Each with the moment the wake was to end, or None for one without an end. The oldest first.
    at: list[Wake] = field(default_factory=list)
    # Somebody does not want to hear of a better rule for this one.
    ignored: bool = False
    # The last answer of `better`, and what it was for.
    _known: tuple[Any, dict[str, Any] | None] | None = field(default=None, repr=False)

    def add(self, now: datetime, until: datetime | None) -> None:
        self.at = [*self._new(now), (now, until)][-EACH:]

    def prolong(self, until: datetime | None) -> None:
        """The wake that goes on got another end."""
        if self.at:
            self.at[-1] = (self.at[-1][0], until)

    def _new(self, now: datetime) -> list[Wake]:
        return [one for one in self.at if now - KEEP < one[0] <= now]

    def saved(self) -> dict[str, Any]:
        """Moments in whole seconds. 0 for no end."""
        at = [[int(at.timestamp()), int(end.timestamp()) if end else 0] for at, end in self._new(dt_util.utcnow())]
        return {
            "since": self.since.isoformat(),
            **({"at": at} if at else {}),
            **({"ignored": True} if self.ignored else {}),
        }

    @classmethod
    def restored(cls, saved: Any) -> Wakes:
        """From what `saved` returned. A store from before this has nothing: the counting starts now."""
        now = dt_util.utcnow()
        saved = saved if isinstance(saved, dict) else {}
        text = saved.get("since")
        since = dt_util.parse_datetime(text) if isinstance(text, str) else None
        if since is None or since.tzinfo is None or since > now:
            return cls(now)
        lines = saved.get("at")
        found = [one for line in (lines if isinstance(lines, list) else ()) if (one := _wake(line))]
        wakes = cls(since, sorted(found, key=lambda one: one[0]), saved.get("ignored") is True)
        wakes.at = wakes._new(now)[-EACH:]
        return wakes

    def better(
        self,
        rule: dict[str, Any],
        now: datetime,
        zone: tzinfo,
        sun: Callable[[], SunEvents],
        public: PublicDays | None,
        early: float,
    ) -> dict[str, Any] | None:
        """A rule that fits better, with the habit it is for. `early`: the seconds the device needs to be back."""
        if len(self.at) < NEEDED:
            return None
        key = (int(now.timestamp()) // (_STEP * 60), tuple(self.at), rule, early)
        if self._known is None or self._known[0] != key:
            found = find(self.at, self.since, rule, now, zone, sun(), public, early)
            self._known = key, found
        return self._known[1]


def _wake(line: Any) -> Wake | None:
    if not isinstance(line, list) or len(line) != 2 or any(type(one) is not int for one in line):
        return None
    try:
        at, end = dt_util.utc_from_timestamp(line[0]), dt_util.utc_from_timestamp(line[1]) if line[1] else None
    except (ValueError, OverflowError, OSError):
        return None
    return at, end


def limit(lists: Iterable[Wakes]) -> None:
    """Forget the oldest wakes of the whole house, when there are too many of them."""
    lists = list(lists)
    if (extra := sum(len(one.at) for one in lists) - ALL) <= 0:
        return
    border = sorted(at for one in lists for at, _ in one.at)[extra - 1]
    for one in lists:
        one.at = [wake for wake in one.at if wake[0] > border]


async def async_by_person(hass: HomeAssistant, context: Context | None) -> bool:
    """Whether a user is behind this. An automation has none, and the users Home Assistant made are its apps."""
    if context is None or context.user_id is None:
        return False
    user = await hass.auth.async_get_user(context.user_id)
    return user is not None and not user.system_generated


# ---------------------------------------------------------------------- the habit


@dataclass(frozen=True)
class Habit:
    """A weekday and an hour. The minutes are those of the clock at home, from a Monday long ago on."""

    # The minute of the week the hour begins, and how many minutes after it each wake was.
    first: int
    after: tuple[int, ...]
    hits: tuple[Wake, ...]
    # How many of these days were looked at.
    of: int

    @property
    def middle(self) -> int:
        return self.first + sorted(self.after)[len(self.after) // 2]

    @property
    def clocks(self) -> list[int]:
        return [(self.first + minute) % _DAY for minute in self.after]


def _minutes(at: datetime, zone: tzinfo) -> int:
    local = at.astimezone(zone)
    return (local.toordinal() - 1) * _DAY + local.hour * 60 + local.minute


def habits(wakes: Iterable[Wake], since: datetime, now: datetime, zone: tzinfo) -> list[Habit]:
    """Every habit in these wakes, the strongest first. A wake is in one of them at most."""
    left = [(_minutes(wake[0], zone), wake) for wake in wakes]
    today, begun = _minutes(now, zone), _minutes(since, zone)
    found: list[Habit] = []
    while True:
        best: Habit | None = None
        for start, _ in left:
            first = start % _WEEK
            weeks: dict[int, tuple[int, Wake]] = {}
            for minute, wake in left:
                week, after = divmod(minute - first, _WEEK)
                if after <= SPREAD:
                    weeks.setdefault(week, (after, wake))
            last, after = divmod(today - first, _WEEK)
            if after <= SPREAD and last not in weeks:
                last -= 1
            # Not one that began before anything was counted.
            oldest = max(last - WEEKS + 1, -((first - begun) // _WEEK))
            hits = [weeks[week] for week in range(oldest, last + 1) if week in weeks]
            if len(hits) >= NEEDED and (best is None or len(hits) > len(best.hits)):
                best = Habit(
                    first, tuple(after for after, _ in hits), tuple(wake for _, wake in hits), last - oldest + 1
                )
        if best is None:
            return found
        found.append(best)
        # Everything in that hour, also a second wake on the same day.
        left = [(minute, wake) for minute, wake in left if (minute - best.first) % _WEEK > SPREAD]


def _round_the_clock(clocks: list[int]) -> tuple[int, int]:
    """The first of these times of day, and how many minutes after it the last one is, also around midnight."""
    clocks = sorted(clocks)
    gaps = [(low - high, low) for high, low in pairwise(clocks)] + [(clocks[0] + _DAY - clocks[-1], clocks[0])]
    free, first = max(gaps)
    return first, _DAY - free


def _alike(found: list[Habit]) -> list[Habit]:
    """The strongest habit with the other weekdays that have its hour: all of them within an hour of each other."""
    group = found[:1]
    for one in found[1:]:
        if _round_the_clock([clock for habit in [*group, one] for clock in habit.clocks])[1] <= SPREAD:
            group.append(one)
    return group


# ---------------------------------------------------------------------- the rule


def find(
    wakes: Iterable[Wake],
    since: datetime,
    rule: dict[str, Any],
    now: datetime,
    zone: tzinfo,
    sun: SunEvents,
    public: PublicDays | None,
    early: float,
) -> dict[str, Any] | None:
    """The better rule and the habit it is for: the weekdays, about when, on how many of how many days."""
    if not_known_ahead(rule, zone, sun):
        return None
    found = habits(wakes, since, now, zone)
    for group in [_alike(found), *([one] for one in found)]:
        if group and (better := _offer(rule, group, zone, sun, public, early)):
            first, _ = _round_the_clock([clock for one in group for clock in one.clocks])
            after = sorted((clock - first) % _DAY for one in group for clock in one.clocks)
            return {
                "rule": better,
                "days": _weekdays(one.middle // _DAY for one in group),
                "about": _clock(round((first + after[len(after) // 2]) / 5) * 5),
                "hits": sum(len(one.hits) for one in group),
                "of": sum(one.of for one in group),
                "since": since.isoformat(),
            }
    return None


def _clock(minute: int) -> str:
    return time(minute % _DAY // 60, minute % 60).strftime("%H:%M")


def _weekdays(days: Iterable[int]) -> list[str]:
    found = {day % 7 for day in days}
    return [name for number, name in enumerate(WEEKDAYS) if number in found]


def _offer(
    rule: dict[str, Any], group: list[Habit], zone: tzinfo, sun: SunEvents, public: PublicDays | None, early: float
) -> dict[str, Any] | None:
    """The rule that would have had the device on duty at every one of these wakes, or None when there is none."""
    hits = sorted(hit for one in group for hit in one.hits)
    low, high = hits[0][0] - timedelta(days=2), hits[-1][0] + timedelta(days=2)
    spans = _spans(rule, low, high, zone, sun, public)
    # The stretch of the rule each wake was in. The rule may have gone by a sun or a holiday that is known better now.
    held = [next((span for span in spans if span[0] <= at < span[1]), None) for at, _ in hits]
    if None in held:
        return None

    def minute(at: datetime) -> int:
        return _minutes(at, zone)

    # The device has to be back by the time somebody wants it.
    first, _ = _round_the_clock([minute(at) % _DAY for at, _ in hits])
    start = (first - ceil(early / 60)) // _STEP * _STEP % _DAY
    whole = all(minute(until) - minute(begin) <= _DAY for begin, until in held)
    # It begins shortly before that, or later: then all of it is not wanted.
    near = whole and all(
        minute(at) - minute(begin) - (minute(at) - start) % _DAY <= SPREAD
        for (at, _), (begin, _) in zip(hits, held, strict=True)
    )
    ends = [minute(until) for _, until in hits if until]
    better = None
    if len(ends) < len(hits):
        # Woken until the rule changed: the rest of the stretch. One of weeks or months has no such rest.
        if not whole:
            return None
        better = _other_times(rule, start, near, {minute(begin) // _DAY % 7 for begin, _ in held})
        end = _common([minute(until) for _, until in held], [minute(begin) for begin, _ in spans], 1)
    else:
        lasted = max(
            until - minute(at) + (minute(at) - start) % _DAY for (at, _), until in zip(hits, ends, strict=True)
        )
        if lasted >= _DAY:
            return None
        end = start + ceil(lasted / _STEP) * _STEP
    if better is None:
        if near:
            start = _common([minute(begin) for begin, _ in held], [minute(until) for _, until in spans], -1)
        if start is None or end is None or len(exceptions(rule)) >= MAX_EXCEPTIONS:
            return None
        days = _weekdays((minute(at) - (minute(at) - start) % _DAY) // _DAY for at, _ in hits)
        exception = {CONF_RULE: RULE_TIMES, "start": _clock(start), "end": _clock(end)}
        better = with_exception(rule, exception | ({} if len(days) == len(WEEKDAYS) else {CONF_DAYS: days}))
    after = _spans(better, low, high, zone, sun, public)
    if not after:
        # Woken every time it was off duty: there is no better rule, only none.
        return None
    covers = not any(begin <= at < until for begin, until in after for at, _ in hits)
    return better if covers and all(any(a <= b and c <= d for a, d in spans) for b, c in after) else None


def _spans(
    rule: dict[str, Any], low: datetime, high: datetime, zone: tzinfo, sun: SunEvents, public: PublicDays | None
) -> list[tuple[datetime, datetime]]:
    found = windows(rule, low, high, zone, sun, public=public)
    return found[0] if found else []


def _common(edges: list[int], others: list[int], way: int) -> int | None:
    """The one time of day a stretch ends (`way` 1) or begins (-1). With the sun that is another one every day: then it
    is noon, when the rule does not hold from there to noon. `others`: where the other stretches begin, or end."""
    if len({edge % _DAY for edge in edges}) == 1:
        return edges[0] % _DAY
    noon = _DAY // 2
    free = [(way * (noon - edge)) % _DAY for edge in edges]
    clear = not any(
        0 <= way * (other - edge) < room for edge, room in zip(edges, free, strict=True) for other in others
    )
    return noon if clear else None


def _other_times(rule: dict[str, Any], start: int, near: bool, woken: set[int]) -> dict[str, Any] | None:
    """A rule that is only "between two times of day", with other days or another end. None for any other rule."""
    if exceptions(rule) or [one[CONF_RULE] for one in conditions(rule)] != [RULE_TIMES]:
        return None
    if patterned(rule) or rule.get(CONF_RULE) != RULE_TIMES or rule.get(CONF_ON_DUTY):
        return None
    days = rule.get(CONF_DAYS) or list(WEEKDAYS)
    left = [day for day in days if WEEKDAYS.index(day) not in woken]
    if near:
        return {**rule, CONF_DAYS: left} if left else None
    return None if left else {**rule, "end": _clock(start)}
