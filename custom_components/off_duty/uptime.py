"""How much of the time a must-stay-on device was there: over the last 30 days, and month by month for two years.

Off Duty looks at every must-stay-on device every few seconds and on each change of its entities. Each look
adds the time since the look before to the day it falls on, as one of three things:

- down: every entity of the device was unavailable, or the switch of its rule was off. The same things that
  raise the alert, but from the first second, not after the minutes before an alert.
- worked on: somebody marked the device as being worked on. Planned, so it is kept apart and left out of
  the percentage.
- up: everything else.

Time that nobody watched is not counted as anything: Home Assistant was off or starting, or Off Duty was not
running. The percentage is over the time that is known, so a day with Home Assistant off for an hour is not
a worse day. Days are the days of the clock at home, and a day on which the clock changes has 23 or 25 hours.

An outage is counted once it has lasted a minute. Shorter ones add their seconds, but a device that misses
one poll does not show as an outage. An outage that goes on over midnight or over a restart of Home Assistant
is still one outage.

The recorder is not read for this: it keeps 10 days unless somebody changed that, and after a restart it
has every state written again, which looks like an outage that was none. So the numbers start on the day
this is first used, and `since` says which day that was.

The months are counted here and not taken from daily.py, which has the days of the longer timeline. That one counts
from the alert on and this from the first second, so the two would give another percentage for the same month. Each
second goes to its day and to its month in the same step, so the 30 days and the months agree as well.

A rule that lets the device go off duty stops the count, and the figures stay: when the device must stay on again,
the time in between is time nobody watched. They go when the rule is deleted, and an undo brings them back.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

# How many days are kept, today included.
KEEP_DAYS = 30
WEEK_DAYS = 7
# How many months are kept, the one that goes on included. A total is over this many of them.
KEEP_MONTHS = 24
YEAR_MONTHS = 12
# A clock that says it is before this is wrong, as on a small computer that has not asked for the time yet.
_FIRST_YEAR = 2026
# An outage is counted once it has lasted this long.
OUTAGE_SECONDS = 60
# Before this much time is known there is no percentage: one minute down would read as a disaster.
MIN_KNOWN_SECONDS = 3600
# Two looks further apart than this: Off Duty was not looking in between (Home Assistant hung, or the
# computer slept), so what the device did is not known.
MAX_GAP_SECONDS = 300
# How often the figures that are shown are worked out again while nothing changes.
REFRESH_SECONDS = 60
# How often the tally asks to be written to disk while nothing changes.
SAVE_SECONDS = 3600

_KNOWN, _DOWN, _OUTAGES, _WORK = range(4)


def day_by_day(figures: dict[str, Any]) -> dict[str, Any]:
    """The 30 days of the figures for a dashboard, as attributes of the uptime sensor.

    `days` has the seconds down of each day, the oldest first: "work" for a day of which only work on the device is
    known, None for one nothing is known about. `outage_days` are the dates that are red in the panel. How much of a
    day is known is left out: that grows all the time, and each change of an attribute is a change of the state.
    """
    today = figures.get("today")
    if not today:
        return {"today": None, "days": [], "outage_days": []}
    last = date.fromisoformat(today)
    tallies = figures["days"]
    said: list[int | str | None] = []
    outages: list[str] = []
    for index, tally in enumerate(tallies):
        down, known, count, work = tally or (0, 0, 0, 0)
        said.append(down if known else "work" if work else None)
        # A minute down in all is an outage too, wherever it began. The panel draws its bars by the same rule.
        if known and (count or down >= OUTAGE_SECONDS):
            outages.append((last - timedelta(days=len(tallies) - 1 - index)).isoformat())
    return {"today": today, "days": said, "outage_days": outages}


def _month(day: date) -> str:
    return day.isoformat()[:7]


def percent(known: float, down: float) -> float | None:
    """The share of the known time the device was up, or None while too little is known.

    Never 100 when there was any downtime: 99.999 would round to it, and say that nothing happened.
    """
    if known < MIN_KNOWN_SECONDS:
        return None
    value = round(100 * max(0.0, known - down) / known, 2)
    return min(value, 99.99) if down >= 1 else value


def _tally(value: Any) -> list[float] | None:
    """The four numbers of a day or a month in the store, or None for anything else."""
    try:
        numbers = [max(0.0, float(number)) for number in value]
    except (TypeError, ValueError):
        return None
    if len(numbers) != 4:
        return None
    return [numbers[_KNOWN], min(numbers[_DOWN], numbers[_KNOWN]), int(numbers[_OUTAGES]), numbers[_WORK]]


def _read(saved: Any, read_key: Callable[[str], Any]) -> dict[str, list[float]]:
    """The tallies in the store whose key `read_key` can read."""
    found: dict[str, list[float]] = {}
    for key, value in (saved if isinstance(saved, dict) else {}).items():
        try:
            read_key(key)
        except (TypeError, ValueError):
            continue
        if tally := _tally(value):
            found[key] = tally
    return found


def _add_up(tallies: Iterable[list[float]]) -> list[float]:
    total = [0.0, 0.0, 0, 0.0]
    for tally in tallies:
        total = [a + b for a, b in zip(total, tally, strict=True)]
    return total


class Uptime:
    """The tally of one must-stay-on device."""

    def __init__(self) -> None:
        # Local day (ISO) -> seconds known, seconds down, outages counted, seconds worked on.
        self.days: dict[str, list[float]] = {}
        # The same for each local month ("2026-12"), and from when on they are counted.
        self.months: dict[str, list[float]] = {}
        self.since: datetime | None = None
        # The last look, and what was seen then: it holds until the next look.
        self.at: datetime | None = None
        self.down = False
        self.work = False
        # How long the outage that is going on has lasted, and whether it is counted already.
        self.outage = 0.0
        self.counted = False
        # What the sensor and the panel show. Worked out now and then, not on every look.
        self.figures: dict[str, Any] = {}
        self._shown_at: datetime | None = None
        # The months as they were when the figures were worked out.
        self._shown_months: dict[str, list[float]] = {}
        self._save_at: datetime | None = None

    def note(self, now: datetime, down: bool, work: bool) -> bool:
        """Add the time since the last look, and remember what is seen now. True when it is worth saving."""
        today = dt_util.as_local(now).date()
        fresh = self.at is None
        if (self.since is None or now < self.since) and today.year >= _FIRST_YEAR:
            # Later than now is what a clock that was ahead has left.
            self.since = now
        changed = (down, work) != (self.down, self.work)
        if self.at is not None and 0 < (now - self.at).total_seconds() <= MAX_GAP_SECONDS:
            self._add(self.at, now)
        self.at, self.down, self.work = now, down, work
        if work or not down:
            self.outage, self.counted = 0.0, False
        rolled = self.figures.get("today") != today.isoformat()
        if rolled:
            self._forget(today)
        if fresh or changed or rolled or self._due(self._shown_at, now, REFRESH_SECONDS):
            self.refresh(now)
        if fresh or changed or rolled or self._due(self._save_at, now, SAVE_SECONDS):
            self._save_at = now
            return True
        return False

    @staticmethod
    def _due(last: datetime | None, now: datetime, seconds: int) -> bool:
        return last is None or not 0 <= (now - last).total_seconds() < seconds

    def _add(self, start: datetime, end: datetime) -> None:
        """Add the time from `start` to `end` to the day, or the days, it falls on."""
        while start < end:
            day = dt_util.as_local(start).date()
            midnight = dt_util.as_utc(dt_util.start_of_local_day(day + timedelta(days=1)))
            stop = min(end, midnight) if midnight > start else end
            seconds = (stop - start).total_seconds()
            more = [0.0, 0.0, 0, 0.0]
            if self.work:
                more[_WORK] = seconds
            else:
                more[_KNOWN] = seconds
                if self.down:
                    more[_DOWN] = seconds
                    self.outage += seconds
                    if self.outage >= OUTAGE_SECONDS and not self.counted:
                        more[_OUTAGES] = 1
                        self.counted = True
            for tallies, key in ((self.days, day.isoformat()), (self.months, _month(day))):
                tally = tallies.setdefault(key, [0.0, 0.0, 0, 0.0])
                tally[:] = _add_up((tally, more))
            start = stop

    def _forget(self, today: date) -> None:
        """Drop the days that are older than what is kept."""
        first = (today - timedelta(days=KEEP_DAYS - 1)).isoformat()
        self.days = {day: tally for day, tally in sorted(self.days.items()) if day >= first}
        # By their number and not by the date: a clock that is years ahead for a moment must not cost them all.
        self.months = dict(sorted(self.months.items())[-KEEP_MONTHS:])

    def _begin(self, now: datetime) -> None:
        """Fill the months from the days: a store from before the months has only those."""
        if self.months or not self.days:
            return
        for day, tally in self.days.items():
            month = _month(date.fromisoformat(day))
            self.months[month] = _add_up((self.months.get(month, [0.0, 0.0, 0, 0.0]), tally))
        first = date.fromisoformat(min(self.days))
        tally = self.days[first.isoformat()]
        # The hour is not known. What is missing on the first day is taken to lie before the count began.
        end = min(now, dt_util.as_utc(dt_util.start_of_local_day(first + timedelta(days=1))))
        self.since = end - timedelta(seconds=tally[_KNOWN] + tally[_WORK])

    def stop(self) -> None:
        """Nobody looks at this device any more. What was counted stays, and an outage that went on is over."""
        self.at, self.down, self.work = None, False, False
        self.outage, self.counted = 0.0, False

    def by_month(self) -> dict[str, Any]:
        """The months since the count began, the newest first, and the totals over 12 of them. For the panel.

        `unwatched` is the time of a month since then that nobody watched: not known, and not work on the device.
        They are of the same moment as `figures`, which are worked out now and then: both are on one page, and must
        not say two things.
        """
        now = self._shown_at
        if now is None or self.since is None or self.since > now:
            return {"since": None, "months": [], "totals": []}
        begun = dt_util.as_local(self.since).date().replace(day=1)
        start = dt_util.as_local(now).date().replace(day=1)
        end = now
        rows: list[tuple[str, list[float], float]] = []
        while start >= begun and len(rows) < KEEP_MONTHS:
            opens = dt_util.as_utc(dt_util.start_of_local_day(start))
            tally = self._shown_months.get(_month(start), [0.0, 0.0, 0, 0.0])
            whole = (end - max(opens, self.since)).total_seconds()
            rows.append((_month(start), tally, max(0.0, whole - tally[_KNOWN] - tally[_WORK])))
            end, start = opens, (start - timedelta(days=1)).replace(day=1)

        def said(tally: list[float], unwatched: float) -> dict[str, Any]:
            return {
                "percent": percent(tally[_KNOWN], tally[_DOWN]),
                "down": round(tally[_DOWN]),
                "outages": int(tally[_OUTAGES]),
                "work": round(tally[_WORK]),
                "unwatched": round(unwatched),
            }

        years = [rows[n : n + YEAR_MONTHS] for n in range(0, len(rows), YEAR_MONTHS)]
        return {
            "since": self.since.isoformat(),
            "months": [{"month": month, **said(tally, unwatched)} for month, tally, unwatched in rows],
            "totals": [said(_add_up(row[1] for row in year), sum(row[2] for row in year)) for year in years],
        }

    def _sum(self, today: date, days: int) -> list[float]:
        first = (today - timedelta(days=days - 1)).isoformat()
        return _add_up(tally for day, tally in self.days.items() if first <= day <= today.isoformat())

    def refresh(self, now: datetime) -> None:
        """Work out what is shown."""
        today = dt_util.as_local(now).date()
        month, week = self._sum(today, KEEP_DAYS), self._sum(today, WEEK_DAYS)
        shown: list[list[int] | None] = []
        for back in range(KEEP_DAYS - 1, -1, -1):
            tally = self.days.get((today - timedelta(days=back)).isoformat())
            shown.append(
                [round(tally[_DOWN]), round(tally[_KNOWN]), int(tally[_OUTAGES]), round(tally[_WORK])]
                if tally
                else None
            )
        self._shown_at = now
        self._shown_months = {month: list(tally) for month, tally in self.months.items()}
        self.figures = {
            "percent": percent(month[_KNOWN], month[_DOWN]),
            "days_7": percent(week[_KNOWN], week[_DOWN]),
            "outages_30": int(month[_OUTAGES]),
            "outages_7": int(week[_OUTAGES]),
            "downtime_30": round(month[_DOWN]),
            "maintenance_30": round(month[_WORK]),
            # The first day there is anything about, or None before the first look.
            "since": min(self.days) if self.days else None,
            "today": today.isoformat(),
            # One for each of the 30 days, the oldest first: seconds down, seconds known, outages, seconds
            # worked on. None for a day nothing is known about.
            "days": shown,
        }

    def saved(self) -> dict[str, Any]:
        def whole(tallies: dict[str, list[float]]) -> dict[str, list[int]]:
            return {
                key: [round(tally[_KNOWN]), round(tally[_DOWN]), int(tally[_OUTAGES]), round(tally[_WORK])]
                for key, tally in tallies.items()
            }

        return {
            "days": whole(self.days),
            "months": whole(self.months),
            "since": self.since.isoformat() if self.since else None,
            "at": self.at.isoformat() if self.at else None,
            "down": self.down,
            "work": self.work,
            "outage": round(self.outage),
            "counted": self.counted,
        }

    @classmethod
    def restored(cls, saved: Any, reloading: bool, now: datetime) -> Uptime:
        """Carry on from what `saved` returned. A store from before this has nothing, and starts empty.

        After a restart of Home Assistant the time since the last look is not known, so it is not counted.
        An outage that was going on is the same outage when the device is still down at the first look.
        """
        uptime = cls()
        if not isinstance(saved, dict):
            saved = {}
        uptime.days = _read(saved.get("days"), date.fromisoformat)
        uptime.months = _read(saved.get("months"), lambda month: date.fromisoformat(f"{month}-01"))
        since = saved.get("since")
        found = dt_util.parse_datetime(since) if isinstance(since, str) else None
        uptime.since = found if found and found.tzinfo else None
        if uptime.since is None:
            uptime.months = {}
        uptime._begin(now)
        uptime.down, uptime.work = bool(saved.get("down")), bool(saved.get("work"))
        try:
            uptime.outage = max(0.0, float(saved.get("outage") or 0))
        except (TypeError, ValueError):
            uptime.outage = 0.0
        uptime.counted = bool(saved.get("counted"))
        at = saved.get("at")
        if reloading and isinstance(at, str):
            uptime.at = dt_util.parse_datetime(at)
        uptime._forget(dt_util.as_local(now).date())
        uptime.refresh(now)
        # Nothing here is new: the next change, or the next hour, writes it.
        uptime._save_at = now
        return uptime
