"""The last 7 days of every watched device as a bar, for the Timeline tab of the panel.

Where it comes from: the recorder, which already has what Off Duty's own binary sensors said.
`binary_sensor.off_duty_<device>` is on while the device is off duty (for a must-stay-on device: while somebody
works on it), and `binary_sensor.off_duty_<device>_missing` is on while a must-stay-on device has an alert.
Off Duty's log is too short for a week in a busy house, and a list of its own in the store would only know
the days since it was added.

A bar never shows what nobody knows. Time is "not known" when:

- the recorder has nothing that old (it keeps 10 days unless somebody changed that, so a sensor that did not
  change for longer is only known from the last time it was written: a restart, a reload, or its last change);
- the sensor was unavailable: Off Duty was not running;
- the recorder was not running: Home Assistant was off;
- the sensor is disabled or not there.

The newest state comes from Home Assistant itself, not from the database: the recorder writes a few seconds
late, and the state knows since when it is what it is, however long ago that was.

Two things are smoothed, both too small to see in a week on a screen:

- A gap of "not known" shorter than CLOSE_SECONDS between two times the sensor said the same is closed. Every
  change of a rule reloads Off Duty, which takes its sensors away for a second.
- A bar has at most MAX_SEGMENTS stretches. With more, the shortest ones are folded into the stretch before
  them (into a "not known" neighbour when there is one, so that never shrinks), and `folded` says how many.
  The hours and the number of periods are counted before that, so they are exact.

Everything is in whole seconds from `start`, the midnight 6 days ago where Home Assistant is.
"""

from __future__ import annotations

import asyncio
import logging
import time as clock
from bisect import bisect_right
from datetime import datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_RULE, DOMAIN, RULE_SUN_DOWN
from .planned_off import clipped
from .rules import PublicDays, by_public_holidays, everything, unsure, windows
from .suggestions import Change, read_history
from .sun import SunEvents, sun_events

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

DAYS = 7
MAX_SEGMENTS = 96
MAX_HOURS = 48
CLOSE_SECONDS = 120
# For this long the database is not read again, unless a sensor changed: opening the tab twice costs one read.
CACHE_SECONDS = 90
# The recorder writes what it has every few seconds. What changed this shortly before a read may not be in it.
COMMIT_SECONDS = 10

UNKNOWN, ON, OFF, BAD = range(4)

type Steps = list[tuple[float, bool | None]]
type Runs = list[tuple[float, float | None]]


def midnights(now: datetime, zone: tzinfo) -> list[float]:
    """The midnights from 6 days ago to the one that ends today, where Home Assistant is. 8 of them.

    In a week with a clock change one of the days is 23 or 25 hours long.
    """
    today = now.astimezone(zone).date()
    return [
        datetime.combine(today + timedelta(days=back), time(0), tzinfo=zone).timestamp() for back in range(1 - DAYS, 2)
    ]


def steps(
    changes: list[Change], current: tuple[float, str] | None, runs: Runs | None, start: float, now: float
) -> Steps:
    """What a binary sensor said from `start` to `now`: (since, on or off, or None for not known), oldest first.

    `changes` is what the recorder has, with the last state from before `start` in front when it still has
    that. The recorder only gives changes: a sensor that says the same after a restart as before it has no new
    line, so what it said before the restart stands after it. Had Off Duty not come back, the sensor would
    have been written as unavailable. `current` is the state the sensor has now and since when, or None for a sensor that is not there:
    nothing is known of that one. `runs` are the times the recorder ran, or None when that is not known.
    """
    if current is None:
        return [(start, None)]

    def said(state: str) -> bool | None:
        return {"on": True, "off": False}.get(state)

    since, state = current
    points: Steps = [(c.at, said(c.state)) for c in sorted(changes, key=lambda c: c.at) if c.at < since]
    points.append((since, said(state)))
    ats = [at for at, _ in points]
    gaps = []
    for (_, end), (begin, _) in zip(runs or [], (runs or [])[1:], strict=False):
        if end is not None and begin > end:
            gaps.append((end, begin))

    def at(moment: float) -> bool | None:
        if any(low <= moment < high for low, high in gaps):
            return None
        found = bisect_right(ats, moment) - 1
        return points[found][1] if found >= 0 else None

    edges = sorted({start, *(m for m in (*ats, *(edge for gap in gaps for edge in gap)) if start < m < now)})
    found: Steps = []
    for edge in edges:
        value = at(edge)
        if not found or found[-1][1] != value:
            found.append((edge, value))
    # A moment of not known between two times it said the same.
    closed: Steps = []
    for index, (edge, value) in enumerate(found):
        after = found[index + 1] if index + 1 < len(found) else None
        if (
            value is None
            and closed
            and after
            and after[0] - edge < CLOSE_SECONDS
            and closed[-1][1] is not None
            and closed[-1][1] == after[1]
        ):
            continue
        if not closed or closed[-1][1] != value:
            closed.append((edge, value))
    return closed


def _at(some: Steps, moment: float) -> bool | None:
    found = bisect_right([at for at, _ in some], moment) - 1
    return some[found][1] if found >= 0 else None


def segments(sensor: Steps, missing: Steps | None = None) -> list[tuple[float, int]]:
    """The stretches of a bar: (since, kind), oldest first.

    For a device with a rule `sensor` is its off-duty sensor. For a must-stay-on device `missing` is the sensor
    of its alert, and `sensor` says when somebody worked on it: that time shows as off duty.
    """
    kinds = {True: OFF, False: ON, None: UNKNOWN}
    if missing is None:
        return [(at, kinds[value]) for at, value in sensor]
    found: list[tuple[float, int]] = []
    for edge in sorted({at for at, _ in (*sensor, *missing)}):
        gone, work = _at(missing, edge), _at(sensor, edge)
        kind = UNKNOWN if gone is None else OFF if work else BAD if gone else ON
        if not found or found[-1][1] != kind:
            found.append((edge, kind))
    return found


def totals(found: list[tuple[float, int]], now: float) -> dict[str, int]:
    """Seconds known, off duty and in alert, and how many times each began. Counted before anything is folded."""
    seconds = [0.0] * 4
    began = [0] * 4
    for index, (at, kind) in enumerate(found):
        end = found[index + 1][0] if index + 1 < len(found) else now
        seconds[kind] += end - at
        began[kind] += 1
    return {
        "known": round(sum(seconds) - seconds[UNKNOWN]),
        "off": round(seconds[OFF]),
        "bad": round(seconds[BAD]),
        "periods": began[OFF],
        "faults": began[BAD],
    }


def fold(found: list[tuple[float, int]], now: float, most: int = MAX_SEGMENTS) -> tuple[list[tuple[float, int]], int]:
    """At most `most` stretches: the shortest are folded into a neighbour. And how many were folded.

    A stretch that goes is taken up by a not-known neighbour when it has one, and else by the stretch before it
    (the first one by the stretch after it). So what is not known never gets shorter.
    """
    folded = 0
    while len(found) > most:
        ends = [*(at for at, _ in found[1:]), now]
        lasted = sorted(
            (end - at, index) for index, ((at, kind), end) in enumerate(zip(found, ends, strict=True)) if kind
        )
        # A stretch that goes often takes a second one with it: its neighbours become one. So half at a time.
        gone = {index for _, index in lasted[: (len(found) - most + 1) // 2]}
        if not gone:
            break
        kinds: list[int] = [kind for _, kind in found]
        for index in sorted(gone):
            before = kinds[index - 1] if index else None
            after = found[index + 1][1] if index + 1 < len(found) else None
            kinds[index] = UNKNOWN if UNKNOWN in (before, after) else before if before is not None else after or UNKNOWN
        kept: list[tuple[float, int]] = []
        for (at, _), kind in zip(found, kinds, strict=True):
            if not kept or kept[-1][1] != kind:
                kept.append((at, kind))
        folded += len(gone)
        found = kept
    return found, folded


def bar(sensor: Steps, missing: Steps | None, start: float, now: float, most: int = MAX_SEGMENTS) -> dict[str, Any]:
    """One device's bar as the panel gets it."""
    found = segments(sensor, missing)
    kept, folded = fold(found, now, most)
    return {
        "segs": [[int(at - start), kind] for at, kind in kept],
        **totals(found, now),
        **({"folded": folded} if folded else {}),
    }


def hours(
    rule: dict, start: float, end: float, zone: tzinfo, sun: SunEvents, public: PublicDays | None = None
) -> dict[str, Any]:
    """The hours of a rule on the same axis, or nothing for a rule whose hours nobody knows (a plug, a person).

    `may` says that the rest of the rule has to hold as well in those hours. At most MAX_HOURS stretches:
    the longest ones are kept. `public` tells the public holidays, and `guess` says that it does not know one of
    these days, which then counts as an ordinary day.
    """
    low, high = dt_util.utc_from_timestamp(start), dt_util.utc_from_timestamp(end)
    try:
        found = windows(rule, low, high, zone, sun, public=public)
        guess = (
            bool(public) and by_public_holidays(rule) and unsure(public, low.astimezone(zone), high.astimezone(zone))
        )
    except (ValueError, KeyError, TypeError):
        return {}
    if found is None:
        return {}
    spans, may = found
    if len(spans) > MAX_HOURS:
        keep = sorted(sorted(spans, key=lambda span: span[0] - span[1])[:MAX_HOURS])
        spans = keep
    return {
        "hours": [[int(low.timestamp() - start), int(high.timestamp() - start)] for low, high in spans],
        **({"may": True} if may else {}),
        **({"guess": True} if guess else {}),
    }


def build(
    devices: list[dict[str, Any]],
    history: dict[str, list[Change]],
    runs: Runs | None,
    now: datetime,
    zone: tzinfo,
    sun: SunEvents,
    public: PublicDays | None = None,
) -> dict[str, Any]:
    """All bars. `devices` has for each: id, rule, must (stay on), its sensors as (entity id, state now), and
    what is planned once."""
    days = midnights(now, zone)
    start, end, moment = days[0], days[-1], now.timestamp()
    bars = []
    for device in devices:
        read = [
            steps(history.get(entity_id, []) if entity_id else [], current, runs, start, moment)
            for entity_id, current in device["sensors"]
        ]
        # What is planned once and touches these days. It is gone when it is over, and the bar then has what it did.
        low, high = dt_util.utc_from_timestamp(start), dt_util.utc_from_timestamp(end)
        once = [
            [int(a.timestamp() - start), int(b.timestamp() - start)]
            for a, b in clipped(device.get("planned", ()), low, high)
        ]
        bars.append(
            {
                "id": device["id"],
                **bar(read[0], read[1] if device["must"] else None, start, moment),
                **({"planned": once} if once else {}),
                **({} if device["must"] else hours(device["rule"], start, end, zone, sun, public)),
            }
        )
    return {
        "start": int(start),
        "now": int(moment - start),
        "days": [int(day - start) for day in days],
        "most": MAX_SEGMENTS,
        "devices": bars,
    }


def read_runs(hass: Any) -> Runs:
    """When the recorder ran: (start, end), oldest first. The one that is running has no end."""
    # Not at the top: without the recorder, its requirements may be missing.
    from homeassistant.components.recorder.db_schema import RecorderRuns
    from homeassistant.components.recorder.models import process_timestamp
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import select

    with session_scope(hass=hass, read_only=True) as session:
        rows = session.execute(select(RecorderRuns.start, RecorderRuns.end).order_by(RecorderRuns.start)).all()
    return [
        (process_timestamp(low).timestamp(), process_timestamp(high).timestamp() if high else None)
        for low, high in rows
    ]


class Timeline:
    """Reads the bars, and keeps what the database said for a moment."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        self._lock = asyncio.Lock()
        self._kept: tuple[float, tuple, dict[str, list[Change]], Runs | None, float] | None = None
        # How often the database was read: for the tests.
        self.reads = 0

    @callback
    def _devices(self) -> list[dict[str, Any]]:
        registry = er.async_get(self.hass)

        def sensor(device_id: str, kind: str) -> tuple[str | None, tuple[float, str] | None]:
            entity_id = registry.async_get_entity_id("binary_sensor", DOMAIN, f"{device_id}_{kind}")
            state = self.hass.states.get(entity_id) if entity_id else None
            return entity_id, (state.last_changed.timestamp(), state.state) if state else None

        return [
            {
                "id": state.device_id,
                "rule": state.rule,
                "must": state.must_stay_on,
                "planned": list(state.planned),
                "sensors": [
                    sensor(state.device_id, "off_duty"),
                    *([sensor(state.device_id, "missing")] if state.must_stay_on else []),
                ],
            }
            for state in self.manager.devices.values()
        ]

    async def async_read(self) -> dict[str, Any]:
        """The bars of every watched device, and of nothing else."""
        async with self._lock:
            now = dt_util.utcnow()
            zone = dt_util.get_default_time_zone()
            devices = self._devices()
            start = midnights(now, zone)[0]
            entities = tuple(sorted(entity_id for device in devices for entity_id, _ in device["sensors"] if entity_id))
            recorder = "recorder" in self.hass.config.components
            kept = self._kept
            changed = max((current[0] for device in devices for _, current in device["sensors"] if current), default=0)
            if (
                kept
                and kept[1] == (start, entities)
                and 0 <= clock.monotonic() - kept[0] < CACHE_SECONDS
                # A sensor changed since: the change before it is only in the database.
                and changed < kept[4] - COMMIT_SECONDS
            ):
                history, runs = kept[2], kept[3]
            elif recorder and entities:
                from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

                def look() -> tuple[dict[str, list[Change]], Runs]:
                    return read_history(self.hass, [], list(entities), start), read_runs(self.hass)

                self.reads += 1
                try:
                    history, runs = await get_instance(self.hass).async_add_executor_job(look)
                except Exception as err:
                    _LOGGER.warning("Could not read the history for the timeline: %s", err)
                    raise HomeAssistantError(translation_domain=DOMAIN, translation_key="history_failed") from err
                self._kept = (clock.monotonic(), (start, entities), history, runs, now.timestamp())
            else:
                history, runs = {}, None
            sunny = any(
                condition.get(CONF_RULE) == RULE_SUN_DOWN
                for device in devices
                for condition in everything(device["rule"])
            )
            sun = sun_events(self.hass, dt_util.utc_from_timestamp(start), DAYS + 3) if sunny else ([], [])
            public = self.manager.public_holidays.days
            answer = await self.hass.async_add_executor_job(build, devices, history, runs, now, zone, sun, public)
            keep_days = None
            if recorder:
                from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

                keep_days = get_instance(self.hass).keep_days
            return {**answer, "recorder": recorder, "keep_days": keep_days}
