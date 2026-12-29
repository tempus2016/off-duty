"""About how much energy the devices did not use while they were off duty this month. All of it is an estimate.

Off Duty switches nothing off: a plug does, or somebody. So nothing here is saved by Off Duty. It is what a
device did not use while it was off, and Off Duty happens to know the hours.

Only for a device whose rule has a plug that measures power: the power sensor of a "plug draws little" rule, or
the one power sensor on the device of the plug of a "plug is off" rule. For such a device:

    less  = low - off
    low   = the power in the 5 minutes that 1 in 5 of its on-duty 5 minutes stay under (LOW_SHARE)
    off   = the middle one of the power in its off-duty 5 minutes
    Wh    = less x the hours it was off duty

`low` is on purpose the low end of what the device draws while on duty, not the average: a printer that prints
for an hour a day would not have printed had it stayed on, it would have sat idle. So the figure is what the
device would have used doing nothing, and that is the least it can be.

Where the numbers come from: the plug's 5-minute statistics (`read_power`, their mean) of the last WINDOW_DAYS
days, or as many as the recorder keeps, and what Off Duty's own sensor `binary_sensor.off_duty_<device>` said
in that time (`timeline.steps`, the same as the Timeline tab). 5 minutes count as on duty or off duty when
they lie wholly in such a stretch and MARGIN away from its ends: around a change the power moves before the
sensor does. Time of which nobody knows what the sensor said counts for nothing.

No figure, and the reason why, when:

- the plug measures no power, or has more than one power sensor (which one is the device?);
- there are fewer than MIN_ON on-duty or MIN_OFF off-duty 5 minutes with a measurement, now or ever before
  (the last `low` and `off` that were measured are kept, so a device that is off for a month keeps its figure);
- the plug measures more than MAX_STANDBY while the device is off duty: it measures more than this device;
- the device draws as much while it is off duty as while it is on.

The Wh of each day (the day of Home Assistant's time zone) are kept in the store for KEEP_DAYS days, because
the recorder forgets after 10. A day that is still in the window is counted again at each look, and a day never
gets shorter that way: when the recorder has lost a part of it, what was counted before stays.

Money is the kWh times the price somebody gave in the settings. Without one there is none: never a guessed price.

The database is read once a day, and when the panel opens and the last look is more than an hour old. Never
for the snapshot the panel gets every few seconds: that one adds up what is kept.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Collection
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta, tzinfo
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import CONF_ENERGY_PRICE, CONF_ENTITY, CONF_RULE, DOMAIN, RULE_PLUG_OFF, RULE_PLUG_POWER
from .daily import split
from .devices import device_entities
from .rules import conditions
from .suggestions import MAX_STANDBY, SLOT_SECONDS, Change, Slot, _share_below, read_history, read_power
from .timeline import OFF, ON, Runs, read_runs, segments, steps

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

WINDOW_DAYS = 14
KEEP_DAYS = 62
MARGIN = 600
MIN_ON = 24  # 2 hours of 5 minutes
MIN_OFF = 6  # half an hour
LOW_SHARE = 0.2
# Less than this is no difference a plug can measure.
MIN_LESS = 0.1

LOOK_EVERY = timedelta(hours=24)
# Leaves Home Assistant alone while it is still busy starting.
FIRST_LOOK = timedelta(minutes=3)
# The panel opening does not make the database be read more often than this.
FRESH = timedelta(hours=1)

NO_METER = "no_meter"
MANY_METERS = "many_meters"
LITTLE = "little"
SHARED = "shared"
NO_LESS = "no_less"


@dataclass(frozen=True)
class Level:
    """The low power of a device while on duty and its power while off duty, in W. None: never measured."""

    low: float | None = None
    off: float | None = None

    @property
    def why_not(self) -> str | None:
        """Why this gives no figure, or None when it does."""
        if self.low is None or self.off is None:
            return LITTLE
        if self.off > MAX_STANDBY:
            return SHARED
        if self.low - self.off < MIN_LESS:
            return NO_LESS
        return None

    @property
    def less(self) -> float:
        return (self.low or 0.0) - (self.off or 0.0)


def edges(now: datetime, zone: tzinfo, days: int = WINDOW_DAYS) -> list[tuple[str, float, float]]:
    """The local days of the window, oldest first: (date, start, end). Today ends at its midnight, not now.

    A day with a clock change is 23 or 25 hours long.
    """
    today = now.astimezone(zone).date()

    def midnight(day: date) -> float:
        return datetime.combine(day, time(0), tzinfo=zone).timestamp()

    return [
        (day.isoformat(), midnight(day), midnight(day + timedelta(days=1)))
        for day in (today - timedelta(days=back) for back in range(days - 1, -1, -1))
    ]


def sort_slots(slots: list[Slot], found: list[tuple[float, int]], now: float) -> tuple[list[float], list[float]]:
    """The mean power of the 5 minutes that are wholly on duty, and of those that are wholly off duty.

    `found` is what `timeline.segments` gives. 5 minutes near a change, or in time nobody knows about, are in neither.
    """
    on: list[float] = []
    off: list[float] = []
    stretches = [
        (at + MARGIN, (found[index + 1][0] if index + 1 < len(found) else now) - MARGIN, kind)
        for index, (at, kind) in enumerate(found)
        if kind in (ON, OFF)
    ]
    index = 0
    for slot in sorted(slots, key=lambda slot: slot.at):
        if slot.mean is None:
            continue
        while index < len(stretches) and stretches[index][1] < slot.at + SLOT_SECONDS:
            index += 1
        if index == len(stretches):
            break
        low, _, kind = stretches[index]
        if slot.at >= low:
            (on if kind == ON else off).append(slot.mean)
    return on, off


def level(on: list[float], off: list[float], before: Level = Level()) -> Level:  # noqa: B008 - frozen
    """What the measurements say. Where there are too few, what was measured before stands."""
    return Level(
        round(_share_below(on, LOW_SHARE), 2) if len(on) >= MIN_ON else before.low,
        round(median(off), 2) if len(off) >= MIN_OFF else before.off,
    )


def off_seconds(found: list[tuple[float, int]], days: list[tuple[str, float, float]], now: float) -> dict[str, int]:
    """How long the device was off duty on each day, in whole seconds. Days without any are left out."""
    seconds: dict[str, float] = {}
    for index, (at, kind) in enumerate(found):
        if kind != OFF:
            continue
        end = found[index + 1][0] if index + 1 < len(found) else now
        for day, low, high in days:
            if (part := min(end, high) - max(at, low)) > 0:
                seconds[day] = seconds.get(day, 0.0) + part
    return {day: round(part) for day, part in seconds.items() if round(part) > 0}


def tally(kept: dict[str, list[float]], seconds: dict[str, int], less: float, today: str) -> dict[str, list[float]]:
    """The days that are kept, with what this look counted: day -> [seconds off duty, Wh].

    Today is always counted again. An earlier day only when this look found more of it: its figure stays
    what it was, also when the power of the device is measured differently later.
    """
    days = dict(kept)
    for day, part in seconds.items():
        if day == today or part > days.get(day, [0, 0])[0]:
            days[day] = [part, round(part / 3600 * less, 1)]
    return days


def look(
    devices: list[dict[str, Any]],
    history: dict[str, list[Change]],
    runs: Runs | None,
    power: dict[str, list[Slot]],
    now: datetime,
    zone: tzinfo,
) -> tuple[dict[str, dict[str, Any]], float | None]:
    """The new record of each device with a meter, and since when anything is known of one of them.

    `devices` has for each: id, meter, sensor (entity id, state now), record.
    """
    days = edges(now, zone)
    start, moment, today = days[0][1], now.timestamp(), days[-1][0]
    oldest = (now.astimezone(zone).date() - timedelta(days=KEEP_DAYS)).isoformat()
    records: dict[str, dict[str, Any]] = {}
    since: float | None = None
    for device in devices:
        entity_id, current = device["sensor"]
        found = segments(steps(history.get(entity_id, []) if entity_id else [], current, runs, start, moment))
        if (first := next((at for at, kind in found if kind in (ON, OFF)), None)) is not None:
            since = first if since is None else min(since, first)
        before = device["record"]
        known = level(*sort_slots(power.get(device["meter"], []), found, moment), _level(before))
        kept = {day: value for day, value in _days(before).items() if day >= oldest}
        if known.why_not is None:
            kept = tally(kept, off_seconds(found, days, moment), known.less, today)
        records[device["id"]] = {"low": known.low, "off": known.off, "days": kept}
    return records, since


def _level(record: Any) -> Level:
    def watts(value: Any) -> float | None:
        return float(value) if isinstance(value, (int, float)) and not isinstance(value, bool) else None

    return Level(watts(record.get("low")), watts(record.get("off"))) if isinstance(record, dict) else Level()


def _days(record: Any) -> dict[str, list[float]]:
    days = record.get("days") if isinstance(record, dict) else None
    if not isinstance(days, dict):
        return {}
    good: dict[str, list[float]] = {}
    for day, value in days.items():
        try:
            date.fromisoformat(day)
            seconds, wh = value
            good[day] = [max(0, int(seconds)), max(0.0, float(wh))]
        except (TypeError, ValueError):
            continue
    return good


class Energy:
    """Looks once a day, keeps what each day came to, and adds the month up for the panel."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, changed: Callable[[], None]) -> None:
        self.hass = hass
        self.manager = manager
        self.at: datetime | None = None
        # The first day of which the first look knew anything: before it nothing was counted.
        self.began: str | None = None
        # device id -> {"low", "off", "days": {day: [seconds, Wh]}}
        self.records: dict[str, dict[str, Any]] = {}
        # The devices and meters of the last look. Other ones now: look again soon.
        self.pairs: list[list[str]] = []
        self._changed = changed
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._lock = asyncio.Lock()
        self._stopped = False
        self._task: asyncio.Task[None] | None = None
        # How often the database was read: for the tests.
        self.reads = 0

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before this has nothing."""
        if not isinstance(saved, dict):
            return
        at = saved.get("at")
        self.at = dt_util.parse_datetime(at) if isinstance(at, str) else None
        began = saved.get("began")
        self.began = began if isinstance(began, str) else None
        records = saved.get("devices")
        self.records = {
            device_id: {"low": (known := _level(record)).low, "off": known.off, "days": _days(record)}
            for device_id, record in (records if isinstance(records, dict) else {}).items()
        }
        pairs = saved.get("pairs")
        self.pairs = [list(pair) for pair in pairs] if isinstance(pairs, list) else []

    def saved(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat() if self.at else None,
            "began": self.began,
            "devices": self.records,
            "pairs": self.pairs,
        }

    # ------------------------------------------------------------------ which devices

    @property
    def price(self) -> float | None:
        """What somebody pays for a kWh, in the currency of Home Assistant. None: nobody said."""
        try:
            price = float(self.manager.entry.options.get(CONF_ENERGY_PRICE) or 0)
        except (TypeError, ValueError):
            return None
        return price if price > 0 else None

    @callback
    def meter(self, rule: dict[str, Any]) -> tuple[str | None, str | None]:
        """The power sensor that measures the device of this rule, or why there is none. Neither: no plug in it."""
        registry = er.async_get(self.hass)
        why = None
        for condition in conditions(rule):
            kind, entity_id = condition.get(CONF_RULE), condition.get(CONF_ENTITY)
            if not isinstance(entity_id, str):
                continue
            if kind == RULE_PLUG_POWER:
                return entity_id, None
            if kind != RULE_PLUG_OFF:
                continue
            plug = registry.async_get(entity_id)
            meters = sorted(
                entity.entity_id
                for entity in (device_entities(registry, plug.device_id) if plug and plug.device_id else [])
                if entity.domain == "sensor"
                and entity.disabled_by is None
                and (entity.device_class or entity.original_device_class) == SensorDeviceClass.POWER
            )
            if len(meters) == 1:
                return meters[0], None
            why = why or (MANY_METERS if meters else NO_METER)
        return None, why

    @callback
    def _devices(self) -> tuple[list[dict[str, Any]], dict[str, str]]:
        """The devices with a meter, as `look` wants them, and the ones with a plug that has none: id -> why."""
        registry = er.async_get(self.hass)
        metered: list[dict[str, Any]] = []
        without: dict[str, str] = {}
        for state in self.manager.devices.values():
            if state.must_stay_on:
                continue
            meter, why = self.meter(state.rule)
            if meter is None:
                if why:
                    without[state.device_id] = why
                continue
            entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, f"{state.device_id}_off_duty")
            now = self.hass.states.get(entity_id) if entity_id else None
            metered.append(
                {
                    "id": state.device_id,
                    "meter": meter,
                    "sensor": (entity_id, (now.last_changed.timestamp(), now.state) if now else None),
                    "record": self.records.get(state.device_id),
                }
            )
        return metered, without

    # ------------------------------------------------------------------ schedule

    @callback
    def async_start(self) -> None:
        """Plan the next look. Every reload comes past here, so it counts from the last one."""
        wait = FIRST_LOOK
        if self.at and self.pairs == self._pairs(self._devices()[0]):
            wait = max(wait, self.at + LOOK_EVERY - dt_util.utcnow())
        self._plan(wait)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _plan(self, wait: timedelta) -> None:
        if self._cancel_timer:
            self._cancel_timer()
        self._cancel_timer = async_call_later(self.hass, wait, self._due)

    @callback
    def _due(self, _now: datetime) -> None:
        self._cancel_timer = None
        self._plan(LOOK_EVERY)
        self._start_look()

    @callback
    def async_wanted(self) -> None:
        """Somebody opened the panel: look now when the last look is old."""
        if self.at is None or dt_util.utcnow() - self.at >= FRESH:
            self._start_look()

    @callback
    def async_look_now(self) -> bool:
        """Somebody needs the figures up to this moment: `looking` says how long that takes. False when that cannot
        begin now, because a look goes on that began before."""
        if self._lock.locked():
            return False
        self._start_look()
        return True

    @property
    def looking(self) -> bool:
        return self._task is not None and not self._task.done()

    @callback
    def _start_look(self) -> None:
        if self._stopped or self._lock.locked():
            return
        self._task = self.manager.entry.async_create_background_task(self.hass, self._look_quietly(), "off_duty energy")

    async def _look_quietly(self) -> None:
        try:
            await self.async_look()
        except Exception as err:  # noqa: BLE001 - a figure that cannot be worked out is no reason to stop
            _LOGGER.warning("Could not work out the energy that was not used: %s", err)

    @staticmethod
    def _pairs(metered: list[dict[str, Any]]) -> list[list[str]]:
        return sorted([device["id"], device["meter"]] for device in metered)

    # ------------------------------------------------------------------ looking

    async def async_look(self) -> None:
        """Read the statistics and the history of the devices with a meter, and count."""
        async with self._lock:
            if "recorder" not in self.hass.config.components:
                return
            from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

            now = dt_util.utcnow()
            zone = dt_util.get_default_time_zone()
            metered, _ = self._devices()
            start = edges(now, zone)[0][1]
            sensors = sorted({device["sensor"][0] for device in metered if device["sensor"][0]})
            meters = sorted({device["meter"] for device in metered})
            records: dict[str, dict[str, Any]] = {}
            if metered:
                recorder = get_instance(self.hass)

                def read() -> tuple[dict[str, dict[str, Any]], float | None]:
                    history = read_history(self.hass, [], sensors, start) if sensors else {}
                    return look(metered, history, read_runs(self.hass), read_power(self.hass, meters, start), now, zone)

                self.reads += 1
                records, since = await recorder.async_add_executor_job(read)
                if self.began is None and since is not None:
                    self.began = dt_util.utc_from_timestamp(since).astimezone(zone).date().isoformat()
            if self._stopped:
                return  # Off Duty reloaded meanwhile: its new one has the say now
            # The record of a device whose rule is gone stays for this look: a rule that is put back finds it.
            watched = set(self.manager.devices)
            self.records = {
                **{device_id: record for device_id, record in self.records.items() if device_id in watched},
                **records,
            }
            self.pairs = self._pairs(metered)
            self.at = now
            self._changed()

    # ------------------------------------------------------------------ read side

    def between(self, device_ids: Collection[str], start: datetime, end: datetime, now: datetime) -> float | None:
        """About how many kWh these devices did not use between two moments in which they were off duty. An estimate, from
        what is kept. None when that does not go back so far, or none of them has a figure.

        For a holiday: on the days at both ends the device was off duty for all of the part that lies in it, so that
        part of what the day came to is in it.
        """
        zone = dt_util.get_default_time_zone()
        first = start.astimezone(zone).date()
        if self.began is None or self.began > first.isoformat():
            return None
        if first < now.astimezone(zone).date() - timedelta(days=KEEP_DAYS):
            return None
        inside = {date.fromordinal(day).isoformat(): seconds for day, seconds in split(start, end, zone)}
        # Devices behind one plug have the same power, so it counts once.
        meters: dict[str, float] = {}
        for device in self._devices()[0]:
            record = self.records.get(device["id"])
            if device["id"] not in device_ids or record is None or _level(record).why_not:
                continue
            wh = sum(
                used * min(1.0, inside[day] / part)
                for day, (part, used) in _days(record).items()
                if day in inside and part
            )
            meters[device["meter"]] = max(meters.get(device["meter"], 0.0), wh)
        return sum(meters.values()) / 1000 if meters else None

    def snapshot(self) -> dict[str, Any]:
        """What the panel shows: this month, from what is kept. Reads no database."""
        today = dt_util.now().date()
        month = today.strftime("%Y-%m")
        metered, without = self._devices()
        devices: list[dict[str, Any]] = []
        meters: dict[str, dict[str, Any]] = {}
        for device in metered:
            record = self.records.get(device["id"])
            if record is None:
                continue  # not looked at yet
            known = _level(record)
            seconds = wh = 0.0
            for day, (part, used) in _days(record).items():
                if day.startswith(month):
                    seconds, wh = seconds + part, wh + used
            if why := known.why_not:
                # Also when days were counted before: a figure nobody can stand for now is not shown.
                without[device["id"]] = why
            elif wh > 0:
                shown = {
                    "id": device["id"],
                    "kwh": round(wh / 1000, 3),
                    "hours": round(seconds / 3600, 1),
                    "watts": round(known.less, 1),
                    "low": known.low,
                    "off": known.off,
                    "counted": True,
                }
                devices.append(shown)
                # Devices behind one plug have the same power: in the total it counts once, for the one that was
                # off duty the longest.
                if (other := meters.setdefault(device["meter"], shown)) is not shown:
                    less, more = sorted((other, shown), key=lambda one: one["kwh"])
                    less["counted"], more["counted"] = False, True
                    meters[device["meter"]] = more
        return {
            "month": month,
            # Only when the count began in this month: before that day nothing is known.
            "since": self.began if self.began and self.began > f"{month}-01" else None,
            "at": self.at.isoformat() if self.at else None,
            "kwh": round(sum(device["kwh"] for device in devices if device["counted"]), 3),
            "price": self.price,
            "currency": self.hass.config.currency,
            "devices": devices,
            "none": [{"id": device_id, "why": why} for device_id, why in without.items()],
        }
