"""A device that has been off duty for half a year: does anybody still have it?

A rule that is never used is pointed out by unused.py. This is the other side: a device that went off duty and
never came back. After `DAYS` days without a break the overview asks, as one of its suggestions. Nothing here
removes a rule: whoever answers does.

What Off Duty knows is only what it saw itself. The days count from when it put the device off duty (`since`),
never from what the history says or from before the device had a rule. A pause is no break: the device is as off
as it was. A wake is one, also for an hour, because then somebody had the device in mind.

Never asked about:

- a device whose rule has dates in it: that is a season, and it comes back by itself;
- one that is lent out: Off Duty knows where it is, and asks on the day it should be back (loans.py);
- one that is off duty for a holiday: that is about the house;
- one that is off duty for a time that was planned once: that ends by itself (planned_off.py);
- one whose rule is the one of a label or a room, which is not its own to delete;
- one whose rule cannot work: that is pointed out already.

And nobody is asked about one device twice in a week. The reminders to charge its battery and to run it (charge.py)
go first, and pressing "Done" there says that the device is still around. A rule nobody needs (unused.py) waits after this
question.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .charge import Count
from .const import CONF_RULE, RULE_DATES
from .rules import everything

# Off duty for this many days without a break. "Ask again in 6 months" is as long.
DAYS = 180
# Between two questions about the same device, whichever they are.
APART = timedelta(days=7)

_LONG = timedelta(days=DAYS)
_DAY = timedelta(days=1)


def seasonal(rule: dict) -> bool:
    """True for a rule with dates in it, also when they are an exception: the device comes back by itself."""
    return any(condition.get(CONF_RULE) == RULE_DATES for condition in everything(rule))


def reminder_near(count: Count, days: int, now: datetime) -> bool:
    """Whether a reminder to charge the battery, or to run the device, came less than a week ago, or comes within a week.

    One that comes every two weeks or more often leaves no room for this question. It asks for the device itself.
    """
    if count.at is None:
        return True
    gone = count.off - count.told + (now - count.at)
    return gone < APART or timedelta(days=days) - gone < APART


@dataclass
class Forgotten:
    """What is known about one device."""

    # Since when it is off duty without a break. None: it is on duty.
    since: datetime | None = None
    # When somebody last said that it is still around: "ask again in 6 months", or that it was charged or run.
    answered: datetime | None = None
    # Somebody said "do not ask again".
    kept: bool = False
    # When the question was last to be seen, or answered.
    asked: datetime | None = None

    def look(self, away: bool, since: datetime | None, now: datetime) -> bool:
        """Follow the device. `since`: when it went off duty, as far as Off Duty knows. True: worth saving."""
        before = self.since
        if not away:
            self.since = None
        elif self.since is None:
            self.since = min(since or now, now)
        return self.since != before

    def due(self, now: datetime) -> bool:
        """Its days are over and nobody answered in as many days."""
        return self.since is not None and now - max(self.since, self.answered or self.since) >= _LONG

    def note(self, now: datetime) -> bool:
        """The question is there to be seen. True: worth saving."""
        stale = self.asked is None or now - self.asked >= _DAY
        self.asked = now
        return stale

    def answer(self, now: datetime, keep: bool) -> None:
        self.answered = self.asked = now
        self.kept = keep

    def just_asked(self, now: datetime) -> bool:
        return self.asked is not None and now - self.asked < APART

    def saved(self) -> dict[str, Any]:
        """For the store. Empty for a device nothing is known of: most are on duty now and then."""
        found = {
            "since": self.since.isoformat() if self.since else None,
            "answered": self.answered.isoformat() if self.answered else None,
            "kept": self.kept or None,
            "asked": self.asked.isoformat() if self.asked else None,
        }
        return {key: value for key, value in found.items() if value is not None}

    @classmethod
    def restored(cls, saved: Any) -> Forgotten:
        """From what `saved` returned. Anything else knows nothing."""
        if not isinstance(saved, dict):
            return cls()

        def moment(key: str) -> datetime | None:
            text = saved.get(key)
            at = dt_util.parse_datetime(text) if isinstance(text, str) else None
            return at if at is not None and at.tzinfo is not None else None

        return cls(moment("since"), moment("answered"), saved.get("kept") is True, moment("asked"))
