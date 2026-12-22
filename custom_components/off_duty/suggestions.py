"""Spots devices that look like they need a rule, from what the recorder kept.

The matching is plain functions over rows. Only `read_history` touches the database, and it has to
run in the recorder's executor.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from statistics import median
from typing import Any

UNAVAILABLE = "unavailable"

HISTORY_DAYS = 14
OFFLINE_DAYS = 7
DAY = 86400

# How long after its plug a device may take to be noticed as gone. Many integrations only ask
# their device every 30 or 60 seconds, and then wait for a time-out.
MATCH_SECONDS = 120
MIN_MATCHES = 3
# The share of the plug's switch-offs that took the device down with them...
MIN_PLUG_SHARE = 0.75
# ...and the share of the device's outages that the plug explains.
MIN_OUTAGE_SHARE = 0.5

MIN_OFFLINE_SHARE = 0.5

_CHUNK = 200


@dataclass(frozen=True)
class Change:
    """A recorded state that differs from the one before it. `prev` is None for the first one."""

    at: float
    state: str
    prev: str | None


@dataclass(frozen=True)
class Span:
    """A time something was off or unavailable. `end` is None while it still is."""

    start: float
    end: float | None

    def lasted(self, now: float) -> float:
        return (now if self.end is None else self.end) - self.start


@dataclass(frozen=True)
class Pair:
    """How well a plug explains when a device goes offline."""

    entity: str
    matched: int
    total: int
    seconds: int  # the slowest of the matches
    typical: float

    @property
    def rank(self) -> tuple[float, float]:
        return (-self.matched / self.total, self.typical)


def spans(changes: Iterable[Change], state: str, after: str | None = None) -> list[Span]:
    """The times spent in `state`. With `after`, only those entered straight from that state."""
    found: list[Span] = []
    start: float | None = None
    for change in changes:
        if change.state == state:
            if start is None and (after is None or change.prev == after):
                start = change.at
        elif start is not None:
            found.append(Span(start, change.at))
            start = None
    if start is not None:
        found.append(Span(start, None))
    return found


def outages(changes: Iterable[Change], unavailable_since: float | None) -> list[Span]:
    """When an entity was unavailable. `unavailable_since` is what it is now, history or not."""
    found = spans(changes, UNAVAILABLE)
    if unavailable_since is not None and (not found or found[-1].end is not None):
        found.append(Span(unavailable_since, None))
    return found


def match_plug(entity: str, offs: list[Span], down: list[Span], now: float) -> Pair | None:
    """Check whether a device goes offline each time a plug is switched off."""
    delays: list[float] = []
    explained: set[Span] = set()
    total = 0
    for off in offs:
        if off.lasted(now) < MATCH_SECONDS:
            continue  # too short to have been noticed, or too recent to tell
        if any(d.start < off.start and (d.end is None or d.end > off.start) for d in down):
            continue  # it was offline already, so this one says nothing
        total += 1
        drop = next((d for d in down if off.start <= d.start <= off.start + MATCH_SECONDS), None)
        if drop is None:
            continue
        if drop.end is not None and (off.end is None or drop.end < off.end):
            continue  # it came back while the plug was still off: something else powers it
        delays.append(drop.start - off.start)
        explained.add(drop)
    if len(delays) < MIN_MATCHES or len(delays) / total < MIN_PLUG_SHARE:
        return None
    # Short outages the plug does not explain, such as a reload, say nothing.
    others = sum(1 for d in down if d not in explained and d.lasted(now) >= MATCH_SECONDS)
    if len(explained) / (len(explained) + others) < MIN_OUTAGE_SHARE:
        return None
    return Pair(entity, len(delays), total, max(1, round(max(delays))), median(delays))


def offline_share(down: list[Span], now: float, days: int) -> float:
    """The part of the last `days` days that was spent unavailable, from 0 to 1."""
    start = now - days * DAY
    lost = sum(max(0.0, (now if d.end is None else d.end) - max(d.start, start)) for d in down)
    return min(1.0, lost / (days * DAY))


@dataclass(frozen=True)
class Candidate:
    """A device that has no rule, and what is needed to judge it."""

    device_id: str
    entities: dict[str, float | None]  # entity id -> unavailable since, or None when it is available
    plugs: frozenset[str]  # the plugs that could power it
    judge_offline: bool


def suggest(
    candidates: Iterable[Candidate], history: dict[str, list[Change]], now: float, days: int
) -> list[dict[str, Any]]:
    """The devices worth a suggestion, each with the evidence for it."""
    offline_days = min(OFFLINE_DAYS, days)
    offs = {
        plug: spans(history[plug], "off", after="on")
        for plug in {p for c in candidates for p in c.plugs} & set(history)
    }
    found: list[dict[str, Any]] = []
    for device in candidates:
        down = [outages(history.get(entity, []), since) for entity, since in device.entities.items()]
        pairs = [
            pair
            for gone in down
            if len(gone) >= MIN_MATCHES
            for plug in device.plugs & set(offs)
            if len(offs[plug]) >= MIN_MATCHES and (pair := match_plug(plug, offs[plug], gone, now))
        ]
        if pairs:
            best = min(pairs, key=lambda p: (p.rank, p.entity))
            found.append(
                {
                    "device_id": device.device_id,
                    "kind": "plug",
                    "entity": best.entity,
                    "matched": best.matched,
                    "total": best.total,
                    "seconds": best.seconds,
                    "days": days,
                }
            )
            continue
        # One entity that still works means the device is there.
        share = min((offline_share(gone, now, offline_days) for gone in down), default=0.0)
        if device.judge_offline and share >= MIN_OFFLINE_SHARE:
            found.append(
                {
                    "device_id": device.device_id,
                    "kind": "offline",
                    "percent": round(share * 100),
                    "days": offline_days,
                }
            )
    return found


def read_history(hass: Any, devices: list[str], plugs: list[str], start: float) -> dict[str, list[Change]]:
    """State changes since `start`: in and out of unavailable for `devices`, all of them for `plugs`.

    The database does the filtering, so a sensor that changes every second costs no memory here.
    """
    # Not at the top: without the recorder, its requirements may be missing.
    from homeassistant.components.recorder.db_schema import States, StatesMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import and_, func, or_, select

    history: dict[str, list[Change]] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for entities, outages_only in ((devices, True), (plugs, False)):
            for first in range(0, len(entities), _CHUNK):
                rows = (
                    select(
                        StatesMeta.entity_id,
                        States.last_updated_ts.label("at"),
                        States.state,
                        func.lag(States.state)
                        .over(partition_by=States.metadata_id, order_by=(States.last_updated_ts, States.state_id))
                        .label("prev"),
                    )
                    .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
                    .where(StatesMeta.entity_id.in_(entities[first : first + _CHUNK]))
                    .where(States.last_updated_ts >= start)
                    # Neither says whether the device is there.
                    .where(States.state.is_not(None), States.state != "unknown")
                    .subquery()
                )
                changed = rows.c.state != rows.c.prev
                if outages_only:
                    changed = and_(changed, or_(rows.c.state == UNAVAILABLE, rows.c.prev == UNAVAILABLE))
                query = (
                    select(rows.c.entity_id, rows.c.at, rows.c.state, rows.c.prev)
                    .where(or_(rows.c.prev.is_(None), changed))
                    .order_by(rows.c.entity_id, rows.c.at)
                )
                for entity_id, at, state, prev in session.execute(query):
                    history.setdefault(entity_id, []).append(Change(at, state, prev))
    return history
