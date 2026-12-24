"""The figures at the top of the overview that are worked out, not read from the lists.

One of them is an estimate, and this is all it is: how often Home Assistant would have tried to set up the
integrations that Off Duty kept unloaded today. Nothing can count the tries or the log lines of an
integration that does not run. What is known exactly is from when to when each integration was unloaded. And
Home Assistant tries an integration that cannot connect again after 5 seconds, then 10, 20 and so on, each wait
twice the one before, until it waits 10 minutes every time (`ConfigEntry` in `config_entries.py`). So for each
time an integration was unloaded, the tries that fit in that time are counted, and the part of them that is
in today. An integration that stays loaded and asks its device by itself makes more tries than that, or fewer:
that is why the panel says "about", and says how it is counted.

Today is the day of Home Assistant's time zone. The count of the periods that are over is kept in the store
with its day, so a reload of Off Duty or a restart keeps it. The periods that go on are in `unloaded_entries`
(`since`), which a reload keeps. A restart ends them when Home Assistant stops, and the time it is down is
not counted. After a crash the period that was going on is lost: the figure is too low then, never too high.
"""

from __future__ import annotations

from collections.abc import Iterable
from datetime import datetime
from typing import Any

from homeassistant import config_entries
from homeassistant.util import dt as dt_util

# The first wait of Home Assistant after a setup that could not connect, and the longest.
FIRST_WAIT = 5
LONGEST_WAIT = int(getattr(config_entries, "SETUP_RETRY_MAX_WAIT", 600))


def tries(seconds: float) -> int:
    """How many tries Home Assistant makes in this many seconds after a setup that could not connect."""
    count, wait = 0, FIRST_WAIT
    while wait < LONGEST_WAIT:
        if seconds < wait:
            return count
        seconds -= wait
        count, wait = count + 1, wait * 2
    return count + int(seconds // LONGEST_WAIT)


def day_start(now: datetime) -> datetime:
    """The start of the local day `now` is in. Not always 24 hours before the next one: the clocks change."""
    return dt_util.as_utc(dt_util.start_of_local_day(dt_util.as_local(now)))


def tries_today(since: datetime, until: datetime) -> int:
    """The tries of a period that are in the day `until` is in."""
    if until <= since:
        return 0
    before = (day_start(until) - since).total_seconds()
    return tries((until - since).total_seconds()) - (tries(before) if before > 0 else 0)


class Figures:
    """Keeps today's count of the tries that were not needed."""

    def __init__(self) -> None:
        # The local day the count is of, and the tries of the periods of that day that are over.
        self.day = ""
        self.tries = 0

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before the figures has nothing."""
        if not isinstance(saved, dict):
            return
        try:
            self.day, self.tries = str(saved.get("day") or ""), max(0, int(saved.get("tries") or 0))
        except (TypeError, ValueError):
            self.day, self.tries = "", 0

    def saved(self) -> dict[str, Any]:
        return {"day": self.day, "tries": self.tries}

    def _turn(self, now: datetime) -> None:
        day = dt_util.as_local(now).date().isoformat()
        if day != self.day:
            self.day, self.tries = day, 0

    def ended(self, since: datetime | None, now: datetime) -> None:
        """An integration that was unloaded since `since` runs again, or Home Assistant stops."""
        self._turn(now)
        if since is not None:
            self.tries += tries_today(since, now)

    def today(self, going_on: Iterable[datetime | None], now: datetime) -> int:
        """The tries of today so far, with the ones of the integrations that are unloaded now."""
        self._turn(now)
        return self.tries + sum(tries_today(since, now) for since in going_on if since is not None)
