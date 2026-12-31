"""Suggests an alert for a must-stay-on device behind a plug that measures power: is what it feeds still running?

A plug answers, and is on, while the freezer behind it is dead. What tells is its power, but a freezer rests: it draws
next to nothing for a quarter of an hour, and once in a while for two or three hours. An alert after a fixed time would
be a false one, so the time comes from this very device: twice its longest rest in the days on record.

Nothing is suggested when the record does not say it clearly: a washing machine that rests for days, a device whose
draw is near the limit itself, or one that rests right now for longer than it ever did.
"""

from __future__ import annotations

from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from math import ceil
from typing import TYPE_CHECKING, Any

from .const import CONF_VALUE_BELOW, CONF_VALUE_ENTITY, CONF_VALUE_MINUTES, MAX_VALUE_MINUTES

if TYPE_CHECKING:
    from .suggestions import Slot

# Under this many W it rests. The electronics of a plug and of a freezer stay under it, and a compressor is far over it.
LIMIT = 5
# The statistics have one line for every 5 minutes.
SLOT = 300
# So many days must be known, without the hours nobody knows anything about.
MIN_DAYS = 7
# What rests for longer than this is not on all the time: a washing machine, a pump, a heater in summer.
MAX_REST = 12 * 3600
# A draw this near the limit is on both sides of it by chance.
NEAR = (0.7 * LIMIT, 1.6 * LIMIT)
MOST_NEAR = 0.05
# The minutes are rounded up to this, and never fewer.
STEP = 30


@dataclass(frozen=True)
class Learned:
    """The longest rest of a device, in seconds, over how many known days."""

    rest: int
    days: int

    @property
    def minutes(self) -> int:
        """After how many minutes without power something is wrong."""
        return min(MAX_VALUE_MINUTES, max(1, ceil(2 * self.rest / 60 / STEP)) * STEP)


def learn(slots: Sequence[Slot]) -> Learned | None:
    """What the 5-minute statistics of a power sensor say, oldest first. None when they do not say it clearly."""
    known = len(slots) * SLOT
    if known < MIN_DAYS * 86400:
        return None
    near = sum(1 for slot in slots if NEAR[0] <= slot.high <= NEAR[1])
    if near > MOST_NEAR * len(slots):
        return None
    # The longest rest that ended, and the one that goes on.
    longest = rest = 0.0
    before: float | None = None
    for slot in slots:
        if before is not None and slot.at - before > 1.5 * SLOT:
            # Nobody knows what it did in between. What was seen of that rest was at least this long.
            longest, rest = max(longest, rest), 0.0
        before = slot.at
        # The highest of the 5 minutes: one moment over the limit ends a rest, as it does for the alert.
        if slot.high >= LIMIT:
            longest, rest = max(longest, rest), 0.0
        else:
            rest += SLOT
    if longest > MAX_REST or rest > longest:
        # It rests for days, or it rests now for longer than it ever did: it may have stopped just now.
        return None
    # A rest begins and ends somewhere within the 5 minutes beside it.
    return Learned(int(longest + 2 * SLOT) if longest else 0, int(known // 86400))


def look(meters: Mapping[str, Sequence[str]], power: Mapping[str, Sequence[Slot]]) -> dict[str, dict[str, Any]]:
    """What was learned of each device: device id -> its sensor, its longest rest and the days that are known.

    A double socket has two sensors. When both say something, nobody knows which one the device is about.
    """
    found: dict[str, dict[str, Any]] = {}
    for device_id, entities in meters.items():
        said = [(entity, learned) for entity in entities if (learned := learn(power.get(entity, ())))]
        if len(said) == 1:
            entity, learned = said[0]
            found[device_id] = {"entity": entity, "rest": learned.rest, "days": learned.days}
    return found


def restored(saved: Any) -> dict[str, dict[str, Any]]:
    """What was saved of this, without what is not as it should be."""
    if not isinstance(saved, dict):
        return {}
    return {
        device_id: {"entity": one["entity"], "rest": one["rest"], "days": one["days"]}
        for device_id, one in saved.items()
        if isinstance(one, dict)
        and isinstance(one.get("entity"), str)
        and all(type(one.get(key)) is int and one[key] >= 0 for key in ("rest", "days"))
        and one["rest"] <= MAX_REST + 2 * SLOT
    }


def fits(rule: Mapping[str, Any]) -> bool:
    """Whether this must-stay-on rule has room for the alert: it can look at one value."""
    return CONF_VALUE_ENTITY not in rule


def suggestion(found: Mapping[str, Any], rule: Mapping[str, Any]) -> dict[str, Any]:
    """What the panel shows, with the rule as it would be."""
    minutes = Learned(found["rest"], found["days"]).minutes
    return {
        **found,
        "watts": LIMIT,
        "minutes": minutes,
        "rule": {
            **rule,
            CONF_VALUE_ENTITY: found["entity"],
            CONF_VALUE_BELOW: LIMIT,
            CONF_VALUE_MINUTES: minutes,
        },
    }
