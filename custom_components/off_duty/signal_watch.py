"""Warns when the signal of a must-stay-on device got clearly weaker, before the device drops out.

WHAT IS READ. Home Assistant keeps the mean of every hour of a sensor with a state class for good (its long-term
statistics). It keeps no medians, so the figure of a day here is the median of its hourly means. One bad hour does
not move that, and a rhythm of day and night is in every day alike. Days are those of the home time zone, and today is
left out because it is not over. A day with fewer than `MIN_HOURS` hours on record is not known. The last `WINDOW` days
count, and they are read once a day, at 10 in the morning at home, for the devices whose rule asks for it.

WHEN IT WARNS. The last `RECENT` days are held against the ones before them:

- there are `RECENT` recent days and at least `MIN_BEFORE` before them. A gap leaves days out and adds nothing;
- even the BEST of the recent days is weaker than the usual signal (the median of the days before) by what is needed.
  So one bad day never does it, nor does a weekend;
- and by `WOBBLE` times what the signal of this device changes from one day to the next anyway.

What is needed depends on what is known about the device. The diary (diary.py) has its outages, and the statistics have
the last whole hour before each of them, so nothing has to be noted from now on. An outage while the signal was as usual
had another cause and says nothing. Of those with a clearly weaker signal the median is the level where this device drops
out. With such a level, a clear fall is enough, but only when it comes near that level. Without one only a large fall
counts, and in dBm only below `STRONG`.

WHEN IT ENDS. When the median of the recent days has won back half of what was needed, measured from the signal as it
was before the warning. So it does not come and go around one level. It also ends when somebody works on the device. The
days before that do not count any more, because it may hang in another place now. Days without a reading change nothing.

WHICH SENSORS. Those of the device itself with the device class signal strength in dBm or dB, and those for the link
quality of Zigbee, which has no device class. A sensor without a state class has no statistics.

A changed unit: Home Assistant stops the statistics until somebody decides, and rows in another unit are not read. When
the old rows are only given the new unit, `_possible` leaves out what cannot be a signal in it: from dBm to link quality
all of them.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, tzinfo
from itertools import pairwise
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .charge import last_look
from .const import CONF_SIGNAL_ENTITY, NO_SIGNAL, SIGNAL_DISABLED, SIGNAL_NO_STATISTICS
from .devices import device_entities
from .diary import Diary
from .rules import to_float, with_unit

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

WINDOW = 14
# Three: a weekend has two days, and a visitor or a car in front of the house is gone by then.
RECENT = 3
# Six more, so that at least four of them are not a weekend.
MIN_BEFORE = 6
# How many whole days back the recent ones may go, so that one without a reading is no reason to wait.
RECENT_WITHIN = RECENT + 1
# Half a day: with less, a rhythm of day and night looks like a fall.
MIN_HOURS = 12
# In dB. 6 dB is a quarter of the power, or twice the distance. The signal of a device that nobody moved seldom goes that
# far for days. 12 dB is that twice, a sixteenth of the power: about a wall of concrete or a lost antenna.
CLEAR_DB, LARGE_DB = 6, 12
# Within this of the level where it dropped out before is near it: about what hourly means go up and down.
CLOSE_DB = 3
# In dBm. Wi-Fi, Zigbee, Z-Wave and Bluetooth all still work 20 dB below this, so a fall that ends above it is no news.
STRONG = -60
# Link quality goes from 0 to 255, and what a point means differs for each maker. So it is a share of the usual, and at
# least so many points, because a low one goes up and down as much as a high one.
CLEAR_LQI, LARGE_LQI = (0.25, 20), (0.5, 40)
CLOSE_LQI = 10
# Times the median change from one day to the next. For noise without a memory that change is about its standard deviation.
WOBBLE = 3
# The last whole hour before an outage may be missing, but not much more.
BEFORE_OUTAGE = 3
# Outages of longer ago may be of another place or another router.
OUTAGES_SINCE = timedelta(days=365)
# After a read that failed.
AGAIN = timedelta(hours=1)
# How long the editor gets what was read before.
FRESH = timedelta(hours=1)

_HOUR = 3600
_DB = ("dBm", "dB")
_LQI = "lqi"
_QUALITY = ("linkquality", "link_quality", _LQI)


# ------------------------------------------------------------------ the sensors


def scale_of(entity: er.RegistryEntry) -> str | None:
    """What a sensor measures the signal in: "dBm", "dB" or "lqi". None for a sensor that is about something else."""
    if entity.domain != "sensor":
        return None
    unit = entity.unit_of_measurement
    if (entity.device_class or entity.original_device_class) == "signal_strength":
        return unit if unit in _DB else None
    if unit == _LQI:
        return _LQI
    # ZHA gives it no unit. Both say in the id of their entity what it is.
    named = (str(entity.unique_id).casefold(), entity.entity_id)
    return _LQI if not unit and any(name.endswith(_QUALITY) for name in named) else None


def _sensors(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    return [entity for entity in device_entities(er.async_get(hass), device_id, True) if scale_of(entity)]


def _has_statistics(entity: er.RegistryEntry) -> bool:
    return (entity.capabilities or {}).get("state_class") == "measurement"


def signal_sensors(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    """The sensors of this device whose signal can be watched."""
    return [e for e in _sensors(hass, device_id) if e.disabled_by is None and _has_statistics(e)]


def signal_problem(hass: HomeAssistant, device_id: str) -> str | None:
    """Why the signal of this device cannot be watched, as a key, or None when it can."""
    found = _sensors(hass, device_id)
    if not found:
        return NO_SIGNAL
    if signal_sensors(hass, device_id):
        return None
    return SIGNAL_DISABLED if any(e.disabled_by and _has_statistics(e) for e in found) else SIGNAL_NO_STATISTICS


def refused_signal(hass: HomeAssistant, device_id: str, entity_id: str) -> str | None:
    """Why the signal of this device cannot be watched with this entity, as an error key, or None."""
    if any(entity.entity_id == entity_id for entity in signal_sensors(hass, device_id)):
        return None
    return signal_problem(hass, device_id) or NO_SIGNAL


# ------------------------------------------------------------------ the judgement


@dataclass(frozen=True)
class Reading:
    """What was read for one device: the median of each whole day, and the signal just before its outages."""

    scale: str
    # The last whole day. The days are ordinals.
    last: int
    days: dict[int, float]
    drops: tuple[float, ...] = ()


@dataclass(frozen=True)
class Fall:
    """The recent signal, what it was before, and the level where the device dropped out, when that is known."""

    now: float
    usual: float
    limit: float | None


def _needed(scale: str, usual: float, known: bool) -> float:
    """How much weaker than usual it has to be."""
    if scale != _LQI:
        return CLEAR_DB if known else LARGE_DB
    share, least = CLEAR_LQI if known else LARGE_LQI
    return max(share * usual, least)


def drops_out_at(scale: str, usual: float, drops: Iterable[float]) -> float | None:
    """The level where the device drops out: the median of its outages with a clearly weaker signal than usual."""
    weaker = [level for level in drops if level <= usual - _needed(scale, usual, True)]
    return median(weaker) if weaker else None


def _split(reading: Reading) -> tuple[list[float], list[float]] | None:
    """The recent days and the ones before them, or None when there are not enough recent ones."""
    known = sorted((day, level) for day, level in reading.days.items() if reading.last - WINDOW < day <= reading.last)
    if len(known) < RECENT or known[-RECENT][0] <= reading.last - RECENT_WITHIN:
        return None
    levels = [level for _, level in known]
    return levels[-RECENT:], levels[:-RECENT]


def fall_of(reading: Reading) -> Fall | None:
    """The clear and lasting fall in these days, or None when there is none."""
    split = _split(reading)
    if split is None or len(split[1]) < MIN_BEFORE:
        return None
    recent, before = split
    now, usual = median(recent), median(before)
    limit = drops_out_at(reading.scale, usual, reading.drops)
    needed = _needed(reading.scale, usual, limit is not None)
    wobble = median(abs(one - two) for one, two in pairwise(before))
    if max(recent) > usual - max(needed, WOBBLE * wobble):
        return None
    if limit is not None:
        close = CLOSE_LQI if reading.scale == _LQI else CLOSE_DB
        return Fall(now, usual, limit) if now <= limit + close else None
    return None if reading.scale == "dBm" and now > STRONG else Fall(now, usual, None)


def recent_of(reading: Reading) -> float | None:
    """The signal of the recent days, or None when nothing can be said."""
    split = _split(reading)
    return median(split[0]) if split else None


def is_back(scale: str, fall: Fall, now: float) -> bool:
    """Whether the signal won back half of the fall it was warned for."""
    return now >= fall.usual - _needed(scale, fall.usual, fall.limit is not None) / 2


# ------------------------------------------------------------------ what a device has


@dataclass
class Signal:
    """The watch over one device, as it is kept with it."""

    # The fall that was warned of. `now` follows the signal while the warning is there.
    fall: Fall | None = None
    # When its days were last judged, and the end of the last work on it: the days up to that one do not count.
    looked: datetime | None = None
    since: datetime | None = None

    def saved(self) -> dict[str, Any]:
        return {
            "looked": self.looked.isoformat() if self.looked else None,
            "since": self.since.isoformat() if self.since else None,
            **({"now": self.fall.now, "usual": self.fall.usual, "limit": self.fall.limit} if self.fall else {}),
        }

    @classmethod
    def restored(cls, saved: Any) -> Signal:
        """What `saved` returned. The store is only a file."""
        if not isinstance(saved, dict):
            return cls()
        now, usual, limit = (to_float(str(saved.get(key))) for key in ("now", "usual", "limit"))
        fall = Fall(now, usual, limit) if now is not None and usual is not None else None
        return cls(fall, _moment(saved.get("looked")), _moment(saved.get("since")))

    def shown(self, unit: str) -> dict[str, Any] | None:
        """For the panel and the sensor, in whole numbers: they are medians of means."""
        if self.fall is None:
            return None
        limit = self.fall.limit
        return {
            "now": round(self.fall.now),
            "usual": round(self.fall.usual),
            "limit": None if limit is None else round(limit),
            "unit": unit,
        }

    def texts(self, unit: str) -> dict[str, str]:
        """The numbers in words, for a message. The fall is the difference of the two that are shown."""
        shown = self.shown(unit) or {"now": 0, "usual": 0, "limit": None}
        # A difference between two levels in dBm is in dB.
        apart = "dB" if unit == "dBm" else unit
        return {
            "now": with_unit(shown["now"], unit),
            "usual": with_unit(shown["usual"], unit),
            "fall": with_unit(shown["usual"] - shown["now"], apart),
            "limit": "" if shown["limit"] is None else with_unit(shown["limit"], unit),
        }


def _moment(value: Any) -> datetime | None:
    found = dt_util.parse_datetime(value) if isinstance(value, str) else None
    return found if found and found.tzinfo else None


# ------------------------------------------------------------------ the recorder


@dataclass(frozen=True)
class Question:
    """What to read for one device."""

    entity_id: str
    unit: str | None
    scale: str
    # When its outages began, as timestamps.
    outages: tuple[float, ...] = ()


def _possible(scale: str, level: float) -> bool:
    """Not what a device sends when it does not know: 0 dBm and more is no received signal, nor is a link quality of 0."""
    return level < 0 if scale == "dBm" else level > 0 if scale == _LQI else True


def read_signals(
    hass: Any, questions: dict[str, Question], first: datetime, end: datetime, zone: tzinfo
) -> dict[str, Reading]:
    """The days from `first` until `end`, and the signal before each outage. Runs in the recorder's executor.

    For each device at most 24 rows a day, and three for each outage of its diary, all found by their key.
    """
    from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta  # noqa: PLC0415
    from homeassistant.helpers.recorder import session_scope  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    last = end.astimezone(zone).date().toordinal() - 1
    found: dict[str, Reading] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for device_id, ask in questions.items():
            query = (
                select(Statistics.start_ts, Statistics.mean)
                .join(StatisticsMeta, StatisticsMeta.id == Statistics.metadata_id)
                .where(StatisticsMeta.statistic_id == ask.entity_id, StatisticsMeta.unit_of_measurement == ask.unit)
                .where(Statistics.mean.is_not(None))
            )
            hours: dict[int, list[float]] = {}
            window = query.where(Statistics.start_ts >= first.timestamp(), Statistics.start_ts < end.timestamp())
            for at, mean in session.execute(window):
                if _possible(ask.scale, mean):
                    hours.setdefault(datetime.fromtimestamp(at, zone).date().toordinal(), []).append(mean)
            days = {day: median(means) for day, means in hours.items() if len(means) >= MIN_HOURS}
            # The last hours that were over before each outage.
            wanted = {
                began: [(began // _HOUR - n) * _HOUR for n in range(1, BEFORE_OUTAGE + 1)] for began in ask.outages
            }
            means: dict[float, float] = {}
            if wanted:
                moments = {at for hours_before in wanted.values() for at in hours_before}
                means = dict(session.execute(query.where(Statistics.start_ts.in_(moments))).tuples().all())
            drops = (next((means[at] for at in before if at in means), None) for before in wanted.values())
            known = tuple(level for level in drops if level is not None and _possible(ask.scale, level))
            found[device_id] = Reading(ask.scale, last, days, known)
    return found


# ------------------------------------------------------------------ once a day


@dataclass
class SignalWatch:
    """Reads once a day. What came of it is judged with the device, in the next pass of the manager."""

    hass: HomeAssistant
    manager: OffDutyManager
    # What was read and is still to be judged, by device.
    read: dict[str, Reading] = field(default_factory=dict)
    _again: datetime | None = None
    _reading: bool = False
    _kept: dict[str, tuple[datetime, Reading]] = field(default_factory=dict)

    @callback
    def look(self, now: datetime) -> None:
        """In each pass: read for the devices whose last look was before 10 this morning."""
        if self._reading or (self._again and now < self._again):
            return
        due = [
            state
            for state in self.manager.devices.values()
            if CONF_SIGNAL_ENTITY in state.rule
            and state.device_id not in self.read
            and not state.maintenance
            and (state.signal.looked is None or last_look(now) > state.signal.looked)
        ]
        if due:
            self._reading = True
            self.manager.entry.async_create_background_task(self.hass, self._async_look(due, now), "off_duty signal")

    async def _async_look(self, due: list[DeviceState], now: datetime) -> None:
        try:
            questions = {
                state.device_id: self._question(state.rule[CONF_SIGNAL_ENTITY], state.diary, now) for state in due
            }
            read = await self._read({key: ask for key, ask in questions.items() if ask}, now)
            self._again = now + AGAIN if read is None else None
            if read is not None:
                last = _bounds(now)[1].astimezone(dt_util.get_default_time_zone()).date().toordinal() - 1
                # One without an answer was looked at as well: there is nothing to say about it today.
                self.read |= {state.device_id: read.get(state.device_id) or Reading("", last, {}) for state in due}
        finally:
            self._reading = False
        self.manager.signal_read()

    def _question(self, entity_id: str, diary: Diary | None, now: datetime) -> Question | None:
        entity = er.async_get(self.hass).async_get(entity_id)
        if entity is None or (scale := scale_of(entity)) is None:
            return None
        # One that was switched off had its signal until the end.
        began = [
            one.start.timestamp()
            for one in (diary.outages if diary else [])
            if one.kind == "missing" and now - one.start < OUTAGES_SINCE
        ]
        return Question(entity_id, entity.unit_of_measurement, scale, tuple(began))

    async def _read(self, questions: dict[str, Question], now: datetime) -> dict[str, Reading] | None:
        """None: that did not work."""
        if not questions or "recorder" not in self.hass.config.components:
            return {}
        from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

        first, end = _bounds(now)
        try:
            return await get_instance(self.hass).async_add_executor_job(
                read_signals, self.hass, questions, first, end, dt_util.get_default_time_zone()
            )
        except Exception as err:  # noqa: BLE001 - without the history there is no warning, and nothing else is wrong
            _LOGGER.warning("Could not read the history of the signal: %s", err)
            return None

    async def async_ask(self, device_id: str, entity_id: str) -> dict[str, Any] | None:
        """For the editor: the days of one sensor, also of a device without a rule. None when there are none."""
        now = dt_util.utcnow()
        self._kept = {key: kept for key, kept in self._kept.items() if timedelta(0) <= now - kept[0] < FRESH}
        if refused_signal(self.hass, device_id, entity_id):
            return None
        if entity_id not in self._kept:
            state = self.manager.devices.get(device_id)
            ask = self._question(entity_id, state.diary if state else None, now)
            read = await self._read({device_id: ask}, now) if ask else None
            if not read:
                return None
            self._kept[entity_id] = (now, read[device_id])
        reading = self._kept[entity_id][1]
        if not reading.days:
            return None
        split = _split(reading)
        usual = median((split[1] if split else None) or list(reading.days.values()))
        limit = drops_out_at(reading.scale, usual, reading.drops)
        days = sorted(reading.days)
        return {
            "since": date.fromordinal(days[0]).isoformat(),
            # For the curve: the day, counted from the first, and the signal.
            "points": [[day - days[0], round(reading.days[day], 1)] for day in days],
            "limit": None if limit is None else round(limit),
            "needs": RECENT + MIN_BEFORE,
        }


def _bounds(now: datetime) -> tuple[datetime, datetime]:
    """From when until when is read: `WINDOW` whole days at home, without today."""
    today = dt_util.as_local(now).date()
    first = dt_util.start_of_local_day(today - timedelta(days=WINDOW))
    return dt_util.as_utc(first), dt_util.as_utc(dt_util.start_of_local_day(today))


def since_work(reading: Reading, since: datetime | None) -> Reading:
    """Without the days up to the one on which somebody last worked on the device."""
    if since is None:
        return reading
    done = dt_util.as_local(since).date().toordinal()
    return Reading(
        reading.scale, reading.last, {day: level for day, level in reading.days.items() if day > done}, reading.drops
    )
