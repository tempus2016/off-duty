"""Lent out: a device that is off duty by hand because somebody else has it.

A loan is something set by hand without an end, with more to know about it: to whom (if somebody typed that),
and when it should be back. It is kept in the override of the device, next to `until` and `until_seen`, under
`lent`. An Off Duty from before this sees a device that was set by hand until somebody wakes it, which is right.

It is not the same as "until a date". That ends by itself after its last day, and the rule decides again. A loan
never ends by itself: nobody knows whether a friend is on time. On the day itself, at `HOUR` at home, there is
one reminder and a line in the overview. It ends when somebody says that the device is back, or wakes it. A wake
for a while only pauses it, as with everything set by hand.

THE NAME IS PRIVATE. It is about a person who does not know that it is written down here. It is in the store of
Off Duty and in the panel of an administrator, and nowhere else. So nothing outside the panel says "lent" with
more than the device: the reason stays "Set by hand", and the reminder has the name of the device only. A test
looks for it in everything Off Duty says or writes.
"""

from __future__ import annotations

from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .charge import HOUR

LENT = "lent"
MAX_NAME = 50
# The latest day it can be back.
MAX_DAYS = 730

_TO = "to"
_BACK = "back"
_SINCE = "since"
_DUE = "due"
_TOLD = "told"


def loan(override: Any) -> dict[str, Any] | None:
    """The loan in an override that can be used, or None. The store is only a file: what is not a loan is none."""
    found = override.get(LENT) if isinstance(override, dict) else None
    if not isinstance(found, dict) or back_of(found) is None:
        return None
    return found


def back_of(found: dict[str, Any]) -> date | None:
    try:
        return date.fromisoformat(found[_BACK])
    except (KeyError, TypeError, ValueError):
        return None


def lend(old: Any, to: str, back: date, now: datetime) -> dict[str, Any]:
    """The override of a device that is lent out. One that is lent already is only lent for longer."""
    before = loan(old)
    since = before.get(_SINCE) if before else None
    return {
        "until": None,
        "until_seen": False,
        LENT: {_TO: to, _BACK: back.isoformat(), _SINCE: since or now.isoformat(), _DUE: False, _TOLD: False},
    }


def fits(back: date, now: datetime) -> bool:
    """Whether a device can be back that day: today or later, and not years from now."""
    today = dt_util.as_local(now).date()
    return today <= back <= today + timedelta(days=MAX_DAYS)


def is_due(override: Any) -> bool:
    return (found := loan(override)) is not None and found.get(_DUE) is True


def to_tell(override: Any) -> bool:
    return is_due(override) and override[LENT].get(_TOLD) is not True


def look(override: Any, now: datetime) -> dict[str, Any] | None:
    """The override with its loan due, from `HOUR` at home on the day it should be back. None: nothing changed.

    A new dictionary, never the old one changed: the undo of a deleted rule compares them.
    """
    found = loan(override)
    back = back_of(found) if found else None
    if found is None or back is None or found.get(_DUE) is True:
        return None
    if now < datetime.combine(back, time(HOUR), tzinfo=dt_util.get_default_time_zone()):
        return None
    return {**override, LENT: {**found, _DUE: True}}


def told(override: dict[str, Any]) -> dict[str, Any]:
    return {**override, LENT: {**override[LENT], _TOLD: True}}


def shown(override: Any) -> dict[str, Any] | None:
    """For the panel of an administrator."""
    if (found := loan(override)) is None:
        return None
    to, since = found.get(_TO), found.get(_SINCE)
    return {
        "to": to if isinstance(to, str) else "",
        "back": found[_BACK],
        "since": since if isinstance(since, str) else None,
        "due": found.get(_DUE) is True,
    }
