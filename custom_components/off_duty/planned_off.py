"""An off duty time that is planned once: from one moment to another, for one device, beside its rule.

Not a rule. It does what *Set off* does, later and for as long as was said, and deletes itself when it is over.
What goes first when it meets something else is in the docstring of `OffDutyManager._evaluate_device`.

It is kept with the state of the device (`DeviceState.saved`, key `planned_off`), not among the overrides: an Off
Duty from before this does not know the key and leaves the device to its rule. As an override without an end that
version could read, it would have kept the device off duty for good.

The moments are in UTC, so a change of the clock in between moves nothing. They are entered by the clock where Home
Assistant is (`moment`): a time that the clock skips in spring is the one an hour later, and of a time that comes
twice in autumn the first one is meant.

While Home Assistant is off nothing can begin. A time that is still going on when it is back begins then, because it
has not ended yet. One that is over by then is deleted, and nothing is started late.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

# How many a device can have, the one that is going on included.
MAX_PLANNED = 5
# How far ahead the end can be: two years, also when one of them is a leap year.
MAX_AHEAD = timedelta(days=731)

# Why a time cannot be planned, as the key of the text that says so.
PLAN_MUST_STAY_ON = "plan_must_stay_on"
PLAN_END_FIRST = "plan_end_first"
PLAN_PAST = "plan_past"
PLAN_TOO_FAR = "plan_too_far"
PLAN_OVERLAP = "plan_overlap"
PLAN_TOO_MANY = "plan_too_many"
PLAN_NONE = "plan_none"


@dataclass(frozen=True)
class PlannedOff:
    """Off duty from `start` until `end`, both in UTC."""

    start: datetime
    end: datetime
    # Off Duty has seen it going on. One that is over without that was missed.
    begun: bool = False

    def covers(self, now: datetime) -> bool:
        return self.start <= now < self.end

    def saved(self) -> dict[str, Any]:
        return {**self.shown(), **({"begun": True} if self.begun else {})}

    def shown(self) -> dict[str, Any]:
        return {"start": self.start.isoformat(), "until": self.end.isoformat()}


def moment(value: datetime) -> datetime:
    """What somebody entered, in UTC. Without a zone it is by the clock where Home Assistant is."""
    return dt_util.as_utc(value).replace(microsecond=0)


def restored(saved: Any) -> list[PlannedOff]:
    """What the store has, the first one first. The store is only a file: what is not a planned time is left out."""
    found: list[PlannedOff] = []
    for one in saved if isinstance(saved, list) else []:
        if not isinstance(one, dict):
            continue
        moments = [dt_util.parse_datetime(text) for key in ("start", "until") if isinstance(text := one.get(key), str)]
        if len(moments) != 2 or any(at is None or at.tzinfo is None for at in moments) or moments[0] >= moments[1]:
            continue
        found.append(PlannedOff(dt_util.as_utc(moments[0]), dt_util.as_utc(moments[1]), one.get("begun") is True))
    return sorted(found, key=lambda one: one.start)[:MAX_PLANNED]


def refused(planned: Iterable[PlannedOff], start: datetime, end: datetime, now: datetime) -> str | None:
    """Why this time cannot be planned beside the others of the same device, or None.

    One that begins in this very minute does: by the clock of who enters it that is now. Two that touch do not overlap.
    """
    planned = list(planned)
    if end <= start:
        return PLAN_END_FIRST
    if start < now.replace(second=0, microsecond=0) or end <= now:
        return PLAN_PAST
    if end > now + MAX_AHEAD:
        return PLAN_TOO_FAR
    if any(one.start < end and start < one.end for one in planned):
        return PLAN_OVERLAP
    return PLAN_TOO_MANY if len(planned) >= MAX_PLANNED else None


def next_change(planned: Iterable[PlannedOff], now: datetime) -> datetime | None:
    """When the next of them begins or ends."""
    return min((at for one in planned for at in (one.start, one.end) if at > now), default=None)


def clipped(planned: Iterable[PlannedOff], low: datetime, high: datetime) -> list[tuple[datetime, datetime]]:
    """What lies between two moments of them."""
    return [(max(one.start, low), min(one.end, high)) for one in planned if one.start < high and one.end > low]
