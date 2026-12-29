"""About how long the battery of a device lasts, worked out from how it went down so far. An estimate, and no more.

Home Assistant keeps an hourly value of every sensor with a state class for good (its long-term statistics). Of
each battery sensor of a device (`battery_sensors` in health.py) four of those hours a day are read for the last
`WINDOW` days, and the middle one is the battery of that day. Four, and not all 24: 200 devices are then some ten
thousands of rows, found by their key.

Through those days goes a straight line (least squares), and it is only believed when:

- there are `MIN_DAYS` days of the battery that is in it now. A rise of more than `JUMP` points over the lowest
  day before it is a new or charged battery, and the days before that rise do not count. A smaller rise is one that
  got warm, or a sensor that goes in steps of 10 and hesitates between two of them;
- it went down by `MIN_FALL` points or more: less can be the weather;
- the line fits (`MIN_FIT`). A sensor that made one step only (100, then 90) never gets there, whatever the size of
  the step: one step says nothing about when the next one comes. Two even steps do;
- the line is still where the battery is. One that went down fast and then stopped is not going down.

Then the line says when the battery is under the limit of its rule, or empty when there is no limit or the battery is
under it already. That is given in whole weeks, never as a date, and not at all beyond `LONGEST` days. With several
batteries the one that is there first counts.

A sensor without statistics (no state class, left out of the recorder, or new) has no days, so no forecast.

The rule editor asks for one device at a time, and what was read is kept for an hour. The notification is a setting
that is off by default: then Off Duty looks at all must-stay-on devices once a day, at 10 in the morning at home.
It tells of each battery once. What it told is kept by the id of the entity in the registry, with the lowest level
since then: a level that is more than `JUMP` over it is another battery.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass
from datetime import date, datetime, timedelta
from statistics import fmean, median
from typing import TYPE_CHECKING, Any

from homeassistant.const import PERCENTAGE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .charge import last_look
from .const import BATTERY_CLEAR_MARGIN, CONF_BATTERY_BELOW, CONF_BATTERY_FORECAST
from .health import battery_sensors
from .rules import to_float

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

# How many days are read.
WINDOW = 90
MIN_DAYS = 14
MIN_FALL = 5
# In points of the battery. More than this up is another battery, or the same one charged.
JUMP = 10
# The share of the ups and downs that the line explains (R squared). One step in the middle of all days gives 0.75.
MIN_FIT = 0.8
# Half a year. Nobody can say more than that from some weeks.
LONGEST = 182
# The notification is for a battery that has less than this.
SOON = 14
# A battery that said nothing for longer than this many days has no forecast.
SILENT = 2
# How long the editor gets what was read before.
FRESH = timedelta(hours=1)
# After a read that failed.
AGAIN = timedelta(hours=1)

_DAY = 86400
_HOURS = (0, 6, 12, 18)
_CHUNK = 200


@dataclass(frozen=True)
class Line:
    """How one battery goes down. Days are counted from 1970, in UTC."""

    # The days of this battery, and its level on each of them.
    days: tuple[int, ...]
    levels: tuple[float, ...]
    # Points a day, above 0, and where the line is on the last day.
    fall: float
    at: float

    def days_to(self, level: float) -> float:
        """From the last day on, until the line is at this level. 0 when it is there already."""
        return max(0.0, (self.at - level) / self.fall)


def fit(levels: dict[int, float], today: int) -> Line | None:
    """The line through the days of the battery that is in the device now, or None when there is none to believe."""
    known = sorted(levels.items())
    if not known or today - known[-1][0] > SILENT:
        return None
    first, lowest = 0, known[0][1]
    for index, (_, level) in enumerate(known):
        if level - lowest > JUMP:
            first, lowest = index, level
        lowest = min(lowest, level)
    known = known[first:]
    if len(known) < MIN_DAYS:
        return None
    days, values = zip(*known, strict=True)
    mid_day, mid_level = fmean(days), fmean(values)
    spread = sum((level - mid_level) ** 2 for level in values)
    if not spread:
        return None
    wide = sum((day - mid_day) ** 2 for day in days)
    both = sum((day - mid_day) * (level - mid_level) for day, level in known)
    fall = -both / wide
    if fall * (days[-1] - days[0]) < MIN_FALL or both**2 / (wide * spread) < MIN_FIT:
        return None
    at = mid_level - fall * (days[-1] - mid_day)
    # A sensor that goes in steps is up to a step away from the line.
    step = max(before - after for before, after in zip(values, values[1:], strict=False))
    if abs(at - values[-1]) > max(MIN_FALL, step):
        return None
    return Line(days, values, fall, at)


@dataclass(frozen=True)
class Forecast:
    """What is said about the battery of a device."""

    line: Line
    # The limit it gets under, or 0: empty.
    below: float
    days: float

    @property
    def weeks(self) -> int:
        """Whole weeks. Never 0: nobody knows the day."""
        return max(1, int(self.days / 7 + 0.5))

    def shown(self) -> dict[str, Any]:
        """For the panel."""
        return {
            "weeks": self.weeks,
            "below": self.below,
            "since": _date(self.line.days[0]),
            "from": round(self.line.levels[0]),
            "to": round(self.line.levels[-1]),
            # For the curve: the day, counted from the first, and the level.
            "points": [
                [day - self.line.days[0], round(level, 1)]
                for day, level in zip(self.line.days, self.line.levels, strict=True)
            ],
        }


def forecast(lines: Iterable[Line], levels: Iterable[float], below: float) -> Forecast | None:
    """The first battery of a device to get under the limit. `levels`: what all of its batteries say now."""
    if any(level < below for level in levels):
        # It is under its limit, and that is told already. What is left to say is when it is empty.
        below = 0
    found = [Forecast(line, below, line.days_to(below)) for line in lines]
    soonest = min(found, key=lambda one: one.days, default=None)
    return soonest if soonest and soonest.days <= LONGEST else None


def _date(day: int) -> str:
    return date.fromordinal(date(1970, 1, 1).toordinal() + day).isoformat()


def read_levels(hass: Any, entities: list[str], now: float) -> dict[str, dict[int, float]]:
    """The level of these battery sensors on each day, from the long-term statistics. Runs in the recorder."""
    from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta  # noqa: PLC0415
    from homeassistant.helpers.recorder import session_scope  # noqa: PLC0415
    from sqlalchemy import select  # noqa: PLC0415

    today = int(now // _DAY)
    moments = [float(day * _DAY + hour * 3600) for day in range(today - WINDOW + 1, today + 1) for hour in _HOURS]
    read: dict[str, dict[int, list[float]]] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for first in range(0, len(entities), _CHUNK):
            query = (
                select(StatisticsMeta.statistic_id, Statistics.start_ts, Statistics.mean)
                .join(StatisticsMeta, StatisticsMeta.id == Statistics.metadata_id)
                .where(StatisticsMeta.statistic_id.in_(entities[first : first + _CHUNK]))
                .where(StatisticsMeta.unit_of_measurement == PERCENTAGE)
                .where(Statistics.start_ts.in_(moments), Statistics.mean.is_not(None))
            )
            for entity_id, at, mean in session.execute(query):
                read.setdefault(entity_id, {}).setdefault(int(at // _DAY), []).append(mean)
    return {entity_id: {day: median(means) for day, means in days.items()} for entity_id, days in read.items()}


class BatteryForecast:
    """Answers the editor, and tells of the batteries that run out soon."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        # The last daily look, and the batteries that were told: the id in the registry, and the lowest level since.
        self.looked: datetime | None = None
        self.told: dict[str, float] = {}
        # What is still to be sent: the device, what is said of it, and the batteries that are told with it.
        self.waiting: dict[str, tuple[Forecast, list[er.RegistryEntry]]] = {}
        self._again: datetime | None = None
        self._reading = False
        self._kept: dict[str, tuple[datetime, dict[str, dict[int, float]]]] = {}

    @property
    def enabled(self) -> bool:
        return bool(self.manager.entry.options.get(CONF_BATTERY_FORECAST, False))

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before the forecast has nothing."""
        if not isinstance(saved, dict):
            return
        looked = saved.get("looked")
        looked = dt_util.parse_datetime(looked) if isinstance(looked, str) else None
        self.looked = looked if looked and looked.tzinfo else None
        told = saved.get("told")
        for entity, level in (told if isinstance(told, dict) else {}).items():
            if (number := to_float(str(level))) is not None:
                self.told[str(entity)] = number

    def saved(self) -> dict[str, Any]:
        # With something still to be sent it looks again after a restart, and finds the same.
        looked = None if self.waiting else self.looked
        return {"looked": looked.isoformat() if looked else None, "told": self.told}

    # ------------------------------------------------------------------ the editor

    async def async_ask(self, device_id: str, below: float) -> dict[str, Any] | None:
        """The forecast of one device, also of one without a rule. None when there is none."""
        found = (await self._async_of([device_id], below)).get(device_id)
        return found.shown() if found else None

    async def async_days(self, device_ids: list[str]) -> dict[str, float]:
        """In about how many days the batteries of these devices are empty, for those of which that can be said."""
        return {device_id: found.days for device_id, found in (await self._async_of(device_ids, 0)).items()}

    async def _async_of(self, device_ids: list[str], below: float) -> dict[str, Forecast]:
        """The forecasts there are. What was read in the last hour is not read again, and the rest at once."""
        now = dt_util.utcnow()
        self._kept = {key: kept for key, kept in self._kept.items() if timedelta(0) <= now - kept[0] < FRESH}
        sensors = {
            device_id: [entity.entity_id for entity in battery_sensors(self.hass, device_id)]
            for device_id in device_ids
        }
        ask = [device_id for device_id in device_ids if device_id not in self._kept]
        read = await self._read([one for device_id in ask for one in sensors[device_id]], now) if ask else None
        if read is not None:
            for device_id in ask:
                days = {entity_id: read[entity_id] for entity_id in sensors[device_id] if entity_id in read}
                self._kept[device_id] = (now, days)
        found = {
            device_id: self._of(sensors[device_id], self._kept[device_id][1], below, now)
            for device_id in device_ids
            if device_id in self._kept
        }
        return {device_id: one for device_id, one in found.items() if one}

    async def _read(self, sensors: list[str], now: datetime) -> dict[str, dict[int, float]] | None:
        """Read them in the recorder's executor. None: that did not work."""
        if not sensors or "recorder" not in self.hass.config.components:
            return {}
        from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

        try:
            return await get_instance(self.hass).async_add_executor_job(
                read_levels, self.hass, sorted(sensors), now.timestamp()
            )
        except Exception as err:  # noqa: BLE001 - an estimate that cannot be made is no reason to stop
            _LOGGER.warning("Could not read the history of the batteries: %s", err)
            return None

    def _of(
        self, sensors: list[str], read: dict[str, dict[int, float]], below: float, now: datetime
    ) -> Forecast | None:
        lines, levels = [], []
        for entity_id in sensors:
            days = read.get(entity_id, {})
            level = self._says(entity_id)
            if level is not None:
                levels.append(level)
            line = fit(days, int(now.timestamp() // _DAY))
            # Changed or charged since the last value of the statistics.
            if line and not (level is not None and level - line.levels[-1] > JUMP):
                lines.append(line)
        return forecast(lines, levels, below)

    def _says(self, entity_id: str) -> float | None:
        state = self.hass.states.get(entity_id)
        return to_float(state.state) if state else None

    # ------------------------------------------------------------------ the notification

    @callback
    def look(self, now: datetime) -> bool:
        """In each pass: read once a day, and send what is to be sent. Returns True when something changed."""
        if not self.enabled:
            # Turned on again, it looks at once.
            changed = self.looked is not None or bool(self.waiting)
            self.looked = None
            self.waiting.clear()
            return changed
        if not self._reading and not (self._again and now < self._again):
            if self.looked is None or last_look(now) > self.looked:
                self._reading = True
                self.manager.entry.async_create_background_task(self.hass, self._async_look(now), "off_duty batteries")
        # During Do not disturb it waits here: the first pass after the end finds it again.
        if not self.waiting or not self.manager.alerts.notify or self.manager.alerts.quiet_window:
            return False
        due = []
        for device_id, (found, batteries) in self.waiting.items():
            state = self.manager.devices.get(device_id)
            # What changed since it was read is seen on the next look.
            if state and state.must_stay_on and not state.maintenance and not state.battery_low:
                due.append((state.name, found))
                self._tell(batteries)
        self.waiting.clear()
        if due:
            self.manager.alerts.batteries(due)
        return True

    def _tell(self, batteries: list[er.RegistryEntry]) -> None:
        """These were told, at the level they have now. One that says nothing now: it was about to be empty."""
        for entity in batteries:
            self.told[entity.id] = self._says(entity.entity_id) or 0

    async def _async_look(self, now: datetime) -> None:
        try:
            sensors = {
                state.device_id: battery_sensors(self.hass, state.device_id)
                for state in self.manager.devices.values()
                if state.must_stay_on
            }
            read = await self._read([entity.entity_id for found in sensors.values() for entity in found], now)
            if read is None:
                self._again = now + AGAIN
                return
            self.looked, self._again = now, None
            self._judge(sensors, read, now)
        finally:
            self._reading = False
        self.manager.forecast_read()

    def _judge(
        self, sensors: dict[str, list[er.RegistryEntry]], read: dict[str, dict[int, float]], now: datetime
    ) -> None:
        """Which batteries are to be told."""
        registry = er.async_get(self.hass)
        self.told = {key: level for key, level in self.told.items() if registry.entities.get_entry(key)}
        self.waiting.clear()
        for device_id, entities in sensors.items():
            state = self.manager.devices.get(device_id)
            if state is None or state.maintenance:
                continue
            for entity in entities:
                level = self._says(entity.entity_id)
                if level is None or entity.id not in self.told:
                    continue
                if level - self.told[entity.id] > JUMP:
                    # Another battery.
                    del self.told[entity.id]
                else:
                    self.told[entity.id] = min(level, self.told[entity.id])
            below = float(state.rule.get(CONF_BATTERY_BELOW, 0))
            fresh = [entity for entity in entities if entity.id not in self.told]
            if state.battery_low:
                # The warning said it. Not again once the battery got a little over its limit.
                levels = [(entity, self._says(entity.entity_id)) for entity in fresh]
                self._tell([e for e, level in levels if level is not None and level < below + BATTERY_CLEAR_MARGIN])
                continue
            soon = [
                (found, entity)
                for entity in fresh
                if (found := self._of([entity.entity_id], read, below, now)) and found.days < SOON
            ]
            if soon:
                # With two cells one message is enough.
                first = min((found for found, _ in soon), key=lambda one: one.days)
                self.waiting[device_id] = (first, [entity for _, entity in soon])
