"""Do not disturb: the hours in which only what cannot wait is sent.

Off without the option. The two times are the clock at home, and the end may be on the next day. In between,
a message that can wait is held back, and one message tells afterwards what is still wrong and what was solved
meanwhile. What can wait is decided in `Alerts` (alerts.py), which also keeps what was held back.

Only messages wait. The Repairs issues, the events, the sensors, the panel and the log are never late.

Not to be confused with the warning that a device "has gone quiet" (`quiet_hours` in a rule, see health.py).
"""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass
from datetime import date, datetime, time, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .const import CONF_DND, CONF_DND_FROM, CONF_DND_TO, DEFAULT_DND_FROM, DEFAULT_DND_TO
from .rules import parse_clock


@dataclass(frozen=True)
class Window:
    """The hours that are going on: when they began and when they end, in UTC."""

    began: datetime
    ends: datetime


def _moment(day: date, at: time, last: bool) -> datetime:
    """This time of day on this day, in UTC.

    A time that does not exist because the clocks go forward is the hour after it. Of one that comes twice
    because they go back, the hours begin at the first and end at the `last`: whatever the clock shows, a time
    between the two is in them, and they never end twice in one night.
    """
    zone = dt_util.get_default_time_zone()
    first = dt_util.as_utc(datetime.combine(day, at, tzinfo=zone))
    return max(first, dt_util.as_utc(datetime.combine(day, at, tzinfo=zone).replace(fold=1))) if last else first


def times(options: Mapping[str, Any]) -> tuple[str, str]:
    """From when until when, as "HH:MM"."""
    return (
        str(options.get(CONF_DND_FROM, DEFAULT_DND_FROM))[:5],
        str(options.get(CONF_DND_TO, DEFAULT_DND_TO))[:5],
    )


def window(options: Mapping[str, Any], now: datetime) -> Window | None:
    """The hours that are going on at this moment, or None.

    The same time twice is no time at all, not a whole day: that would hold everything back for ever.
    """
    if not options.get(CONF_DND, False):
        return None
    start, end = (parse_clock(text) for text in times(options))
    if start == end:
        return None
    today = dt_util.as_local(now).date()
    for day in (today, today - timedelta(days=1)):
        began = _moment(day, start, last=False)
        ends = _moment(day + timedelta(days=1) if end < start else day, end, last=True)
        if began <= now < ends:
            return Window(began, ends)
    return None
