"""How much of the time a must-stay-on device was there, over the last 30 days.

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
"""

from __future__ import annotations

from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

# How many days are kept, today included.
KEEP_DAYS = 30
WEEK_DAYS = 7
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


def percent(known: float, down: float) -> float | None:
    """The share of the known time the device was up, or None while too little is known.

    Never 100 when there was any downtime: 99.999 would round to it, and say that nothing happened.
    """
    if known < MIN_KNOWN_SECONDS:
        return None
    value = round(100 * max(0.0, known - down) / known, 2)
    return min(value, 99.99) if down >= 1 else value


class Uptime:
    """The tally of one must-stay-on device."""

    def __init__(self) -> None:
        # Local day (ISO) -> seconds known, seconds down, outages counted, seconds worked on.
        self.days: dict[str, list[float]] = {}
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
        self._save_at: datetime | None = None

    def note(self, now: datetime, down: bool, work: bool) -> bool:
        """Add the time since the last look, and remember what is seen now. True when it is worth saving."""
        today = dt_util.as_local(now).date()
        fresh = self.at is None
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
            tally = self.days.setdefault(day.isoformat(), [0.0, 0.0, 0, 0.0])
            if self.work:
                tally[_WORK] += seconds
            else:
                tally[_KNOWN] += seconds
                if self.down:
                    tally[_DOWN] += seconds
                    self.outage += seconds
                    if self.outage >= OUTAGE_SECONDS and not self.counted:
                        tally[_OUTAGES] += 1
                        self.counted = True
            start = stop

    def _forget(self, today: date) -> None:
        """Drop the days that are older than what is kept."""
        first = (today - timedelta(days=KEEP_DAYS - 1)).isoformat()
        self.days = {day: tally for day, tally in sorted(self.days.items()) if day >= first}

    def _sum(self, today: date, days: int) -> list[float]:
        first = (today - timedelta(days=days - 1)).isoformat()
        total = [0.0, 0.0, 0, 0.0]
        for day, tally in self.days.items():
            if first <= day <= today.isoformat():
                total = [a + b for a, b in zip(total, tally, strict=True)]
        return total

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
        return {
            "days": {
                day: [round(tally[_KNOWN]), round(tally[_DOWN]), int(tally[_OUTAGES]), round(tally[_WORK])]
                for day, tally in self.days.items()
            },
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
        days = saved.get("days")
        for day, tally in (days if isinstance(days, dict) else {}).items():
            try:
                date.fromisoformat(day)
                numbers = [max(0.0, float(value)) for value in tally]
            except (TypeError, ValueError):
                continue
            if len(numbers) == 4:
                uptime.days[day] = [
                    numbers[_KNOWN],
                    min(numbers[_DOWN], numbers[_KNOWN]),
                    int(numbers[_OUTAGES]),
                    numbers[_WORK],
                ]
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
