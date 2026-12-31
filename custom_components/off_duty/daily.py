"""How long each watched device was off duty on each day, for the longer timeline: 30 days and a year.

The recorder keeps 10 days unless somebody changed that, so Off Duty counts for itself, from the first start with this
on. Nothing is made up for the time before: a day nobody counted is not known, which is not the same as a day on which
the device was never off duty.

WHAT IS COUNTED

At the end of each pass the manager says what every device is (`look`), and that holds until the next one. The words
are those of the bars of 7 days (timeline.py): off duty, in alert (only a device that must stay on), or on duty. For
each day of the clock at home there are three numbers, in seconds:

- known: how much of the day was watched. Not while Home Assistant was off or starting, or Off Duty did not run;
- off: off duty. For a device that must stay on: somebody worked on it;
- bad: a device that must stay on had an alert.

The day that goes on has less of all three, and a day on which the clock changes has 23 or 25 hours.

WHERE IT IS KEPT

In a file of its own, `.storage/off_duty.daily`: the stored data of Off Duty is written every few seconds when much is
going on, and this once an hour, and when Home Assistant stops or makes a backup. So a crash costs an hour at most, and
that hour is not known. A file that cannot be read never keeps Off Duty from starting.

    {"devices": {"<device id>": {"from": "2026-12-29", "days": "51200 3600,86400,,86400 28800 120"}}}

One text for each device and not a line for each day: with 200 devices and 460 days that is 1 MB instead of 7. The days
follow each other from the first one: known, off and bad, without the zeros at the end. Nothing between two commas is a
day nobody knows anything about.

At most `KEEP_DAYS` of a device. The days belong to the device and not to its rule: they stay when the rule is changed,
or deleted, and are there again when the device gets a rule. So an undo has nothing to put back. They go by getting
old, and a month after Home Assistant has forgotten the device.

To read them from Python: `daily(hass).days(device_id)` gives each day something is known about.

This lives in `hass.data` for as long as Home Assistant runs: a change of a rule starts Off Duty again, and the day
goes on.
"""

from __future__ import annotations

import logging
from array import array
from collections.abc import Iterable
from datetime import date, datetime, time, timedelta, tzinfo
from typing import Any, NamedTuple

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import DOMAIN, STORAGE_KEY
from .timeline import BAD, OFF
from .uptime import MAX_GAP_SECONDS

_LOGGER = logging.getLogger(__name__)

# A year in weeks from Monday is up to 371 days. The rest is for whoever compares with the same days of last year: a
# season that began again is seen for three months after that (seasonal.py).
KEEP_DAYS = 460
# The days of a device that Home Assistant does not know any more. It gives a device that comes back its old id for
# about as long.
KEEP_GONE_DAYS = 30
SAVE_SECONDS = 3600
# After a reload most of the time another one follows. Home Assistant writes at once what waits when it stops.
SAVE_LATER = 60
# No day has more seconds than the one on which the clock goes back.
LONGEST_DAY = 25 * 3600
# A clock that says it is before this was made is wrong, as it is on a small computer that has not asked for the time.
FIRST_DAY = date(2026, 12, 1).toordinal()
# A day this far from the others is not put with them.
MAX_SPAN = 2 * KEEP_DAYS

MONTH, YEAR = "month", "year"
SPANS = (MONTH, YEAR)
MONTH_DAYS = 30
YEAR_WEEKS = 53


class Day(NamedTuple):
    """Of one day, or of several together, in seconds."""

    known: float
    off: float
    bad: float


class Totals:
    """The days of one device: three numbers for each, from the first day on. A gap has zeros."""

    __slots__ = ("first", "numbers")

    def __init__(self, first: int = 0, numbers: Iterable[float] = ()) -> None:
        # As date.toordinal gives it. With 80,000 days in a big house, this takes a tenth of a dict with lists.
        self.first = first
        self.numbers = array("d", numbers)

    def __len__(self) -> int:
        return len(self.numbers) // 3

    @property
    def last(self) -> int:
        return self.first + len(self) - 1

    def add(self, day: int, seconds: float, kind: int) -> None:
        if not self.numbers:
            self.first = day
        at = day - self.first
        if not -MAX_SPAN < at < MAX_SPAN:
            # The clock is years off now, or it was, or Off Duty was away for years. `Daily._clean` finds out within
            # the hour: a clock is soon right.
            return
        if at < 0:
            self.numbers = array("d", bytes(-at * 24)) + self.numbers
            self.first, at = day, 0
        if at >= len(self):
            self.numbers.extend([0.0] * 3 * (at + 1 - len(self)))
        seconds = min(seconds, LONGEST_DAY - self.numbers[at * 3])
        self.numbers[at * 3] += seconds
        if kind in (OFF, BAD):
            self.numbers[at * 3 + (1 if kind == OFF else 2)] += seconds

    def of(self, first: int, days: int = 1) -> Day | None:
        """These days together, or None when nothing is known about any of them."""
        low, high = max(0, first - self.first) * 3, max(0, first + days - self.first) * 3
        found = Day(*(sum(self.numbers[low + which : high : 3]) for which in range(3)))
        return found if found.known > 0 else None

    def clip(self, oldest: int) -> None:
        """Drop the days before this one, and the ones after it nobody knows anything about."""
        at = max(0, min(oldest - self.first, len(self)))
        while at < len(self) and not self.numbers[at * 3]:
            at += 1
        if at:
            self.numbers = self.numbers[at * 3 :]
            self.first += at

    def text(self) -> str:
        days = []
        for at in range(0, len(self.numbers), 3):
            known, off, bad = (round(number) for number in self.numbers[at : at + 3])
            days.append("" if not known else f"{known} {off} {bad}" if bad else f"{known} {off}" if off else str(known))
        return ",".join(days)

    @classmethod
    def read(cls, saved: Any) -> Totals | None:
        """What `text` wrote. The file is only a file: a day that cannot be read is not known."""
        try:
            first = date.fromisoformat(saved["from"]).toordinal()
            days = saved["days"].split(",")[:MAX_SPAN]
        except (AttributeError, KeyError, TypeError, ValueError):
            return None
        numbers: list[float] = []
        for day in days:
            try:
                known, off, bad = ([int(number) for number in day.split()] + [0, 0])[:3]
            except ValueError:
                known = off = bad = 0
            known = max(0, min(known, LONGEST_DAY))
            off = max(0, min(off, known))
            # Three numbers that were rounded can be a second too many together.
            numbers += (known, off, max(0, min(bad, known - off)))
        return cls(first, numbers) if any(numbers) else None


def split(start: datetime, end: datetime, zone: tzinfo) -> list[tuple[int, float]]:
    """The days the time from `start` to `end` falls on, and how many seconds on each."""
    found = []
    while start < end:
        day = start.astimezone(zone).date()
        midnight = dt_util.as_utc(datetime.combine(day + timedelta(days=1), time(0), tzinfo=zone))
        stop = min(end, midnight) if midnight > start else end
        found.append((day.toordinal(), (stop - start).total_seconds()))
        start = stop
    return found


class Daily:
    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._store: Store[dict[str, Any]] = Store(hass, 1, f"{STORAGE_KEY}.daily")
        self._forget()

    def _forget(self) -> None:
        self._loaded = False
        # The file is from a newer Off Duty, or could not be read: it stays as it is.
        self._hands_off = False
        self._totals: dict[str, Totals] = {}
        # The last look, and what each device was then.
        self._at: datetime | None = None
        self._seen: dict[str, int] = {}
        self._saved_at: datetime | None = None

    async def async_load(self) -> None:
        if self._loaded:
            return
        self._loaded = True
        try:
            data = await self._store.async_load()
        except (HomeAssistantError, OSError, ValueError, TypeError, KeyError, NotImplementedError) as err:
            _LOGGER.warning("The daily totals could not be read, so they start again: %s", type(err).__name__)
            self._hands_off = True
            return
        found = data.get("devices") if isinstance(data, dict) else None
        for device_id, saved in (found if isinstance(found, dict) else {}).items():
            if totals := Totals.read(saved):
                self._totals[device_id] = totals

    @callback
    def look(self, now: datetime, kinds: dict[str, int]) -> None:
        """Add the time since the last look, and remember what each device is now."""
        since, seen = self._at, self._seen
        self._at, self._seen = now, kinds
        zone = dt_util.get_default_time_zone()
        today = now.astimezone(zone).date().toordinal()
        if today < FIRST_DAY:
            return
        # Further apart, and nobody was looking: Home Assistant hung, the computer slept, Off Duty was disabled.
        if since is not None and 0 < (now - since).total_seconds() <= MAX_GAP_SECONDS:
            parts = split(since, now, zone)
            for device_id, kind in seen.items():
                if device_id in kinds:
                    totals = self._totals.setdefault(device_id, Totals())
                    for day, seconds in parts:
                        totals.add(day, seconds, kind)
        if self._saved_at is None:
            self._saved_at = now
        elif not 0 <= (now - self._saved_at).total_seconds() < SAVE_SECONDS:
            self._saved_at = now
            self._clean(today)
            self.async_save_later(1)

    @callback
    def move(self, old: str, new: str) -> None:
        """The device `new` takes the place of `old`: its days go on. What was counted for the new one itself goes."""
        if (totals := self._totals.pop(old, None)) is None:
            return
        self._seen.pop(old, None)
        self._totals[new] = totals
        self.async_save_later()

    def _clean(self, today: int) -> None:
        """Drop what is too old. Once an hour, so a clock that is wrong for a moment costs nothing."""
        registry = dr.async_get(self.hass)
        for device_id, totals in list(self._totals.items()):
            totals.clip(today - KEEP_DAYS + 1)
            gone = device_id not in self._seen and registry.async_get(device_id) is None
            ahead = totals.first > today + MAX_SPAN
            if not len(totals) or ahead or (gone and totals.last < today - KEEP_GONE_DAYS):
                del self._totals[device_id]

    @callback
    def async_save_later(self, seconds: float = SAVE_LATER) -> None:
        if self._loaded and not self._hands_off:
            self._store.async_delay_save(self._data, seconds)

    async def async_save(self) -> None:
        if self._loaded and not self._hands_off:
            await self._store.async_save(self._data())

    @callback
    def _data(self) -> dict[str, Any]:
        return {
            "devices": {
                device_id: {"from": date.fromordinal(totals.first).isoformat(), "days": totals.text()}
                for device_id, totals in self._totals.items()
                if len(totals)
            }
        }

    def days(self, device_id: str) -> dict[date, Day]:
        """Each day something is known about, the oldest first and today, which goes on, the last."""
        totals = self._totals.get(device_id) or Totals()
        # A clock that was ahead for a moment leaves a few seconds on a day that is still to come.
        last = min(totals.last, dt_util.now().date().toordinal())
        return {
            date.fromordinal(day): found
            for day in range(totals.first, last + 1)
            if (found := totals.of(day)) is not None
        }

    def unwatched(self, first: date, now: datetime) -> float | None:
        """The seconds from the beginning of this day until now that nobody watched: of which nothing is known about any
        device. None when nobody can tell, because the file could not be read. Not further back than what is kept."""
        if self._hands_off:
            return None
        zone = dt_util.get_default_time_zone()
        first = max(first, now.astimezone(zone).date() - timedelta(days=KEEP_DAYS - 1))
        start = dt_util.as_utc(datetime.combine(first, time(0), tzinfo=zone))
        missing = 0.0
        for day, seconds in split(start, now, zone):
            known = max((found.known for totals in self._totals.values() if (found := totals.of(day))), default=0.0)
            missing += max(0.0, seconds - known)
        return missing

    def shown(self, device_ids: Iterable[str], span: str) -> dict[str, Any]:
        """The bars of these devices for the panel: 30 days, or the weeks of a year from Monday.

        `columns` has for each bar its first day, and how many seconds it has when it is over. A device has for each
        of them the seconds known, off duty and in alert, or None when nothing is known.
        """
        zone = dt_util.get_default_time_zone()
        today = dt_util.now().date()
        if span == YEAR:
            count, step = YEAR_WEEKS, 7
            start = today - timedelta(days=today.weekday() + 7 * (YEAR_WEEKS - 1))
        else:
            count, step = MONTH_DAYS, 1
            start = today - timedelta(days=MONTH_DAYS - 1)
        edges = [start + timedelta(days=step * at) for at in range(count + 1)]
        moments = [datetime.combine(day, time(0), tzinfo=zone).timestamp() for day in edges]
        devices = []
        for device_id in device_ids:
            totals = self._totals.get(device_id) or Totals()
            whole = totals.of(start.toordinal(), count * step) or Day(0, 0, 0)
            devices.append(
                {
                    "id": device_id,
                    "from": date.fromordinal(totals.first).isoformat() if len(totals) else None,
                    **{name: round(number) for name, number in whole._asdict().items()},
                    "bars": [
                        [round(number) for number in found] if (found := totals.of(day.toordinal(), step)) else None
                        for day in edges[:-1]
                    ],
                }
            )
        return {
            "span": span,
            "today": today.isoformat(),
            "since": min((device["from"] for device in devices if device["from"]), default=None),
            "columns": [[day.isoformat(), round(moments[at + 1] - moments[at])] for at, day in enumerate(edges[:-1])],
            "devices": devices,
        }

    @property
    def counts(self) -> dict[str, int]:
        """For the diagnostics."""
        return {"devices": len(self._totals), "days": sum(map(len, self._totals.values()))}

    async def async_remove(self) -> None:
        """Off Duty is removed, and what it counted with it."""
        self._forget()
        await self._store.async_remove()


@callback
def daily(hass: HomeAssistant) -> Daily:
    data = hass.data.setdefault(DOMAIN, {})
    if "daily" not in data:
        data["daily"] = Daily(hass)
    return data["daily"]
