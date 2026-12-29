"""The reminders about a device that has been off duty for a long time.

There are two, and a rule can have both: to charge its battery (`charge_reminder`), and to run it, because a printer
dries out and a pump gets stuck (`exercise_reminder`). They are the same count with other days and other words. Each
is counted, told and done for itself, but whatever is due is in one message. Neither turns anything on.

Nobody knows how full the battery of a device is that does not answer, so Off Duty does not say anything about
that. It counts one thing: how long the device has been off duty. When that is as many days as the rule says, it
asks to charge it, or to run it, and "Done" starts that count again.

What counts:

- Off duty, whatever the reason: its rule, by hand, a holiday. A pause of Off Duty does not stop the count, because
  the device is as off as it was. The time Home Assistant itself was off counts as what it was before.
- On duty and back: that stops the count, and does not start it again. Waking a device for an hour to look at
  something charges nothing, and to lose months of counting for that would leave the battery empty. Nor does Off
  Duty know whether it ran in that hour: whoever ran it says "Done".
- But once it was back for `USED` in all since the count began, it is in use, and the count starts again. So a
  device that is off every night never gets to its days.
- On duty and not back yet (its integration does not run, or it does not answer): neither. Nobody knows.

Off Duty looks once a day, at `HOUR` at home. So nothing is sent at night, and all devices whose days are over by
then are in one message.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, time, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

from .const import CONF_CHARGE, CONF_EXERCISE

# The reminders, and the key of a rule that has the days of each. Also the name of its count in the store, in what the
# panel gets, of its attribute of a device (`DeviceState.charge`), and of the kind of its button.
CHARGE = "charge"
EXERCISE = "exercise"
REMINDERS = {CHARGE: CONF_CHARGE, EXERCISE: CONF_EXERCISE}

# When Off Duty looks, on the clock at home.
HOUR = 10

# On duty for this long in all, and the device is in use.
USED = timedelta(hours=24)

_DAY = timedelta(days=1)
_NONE = timedelta(0)

# What `look` and `add` find.
DUE = "due"
IN_USE = "in_use"


def last_look(now: datetime) -> datetime:
    """The last time it was `HOUR` at home."""
    local = dt_util.as_local(now)
    day = local.date() if local.time() >= time(HOUR) else local.date() - _DAY
    return dt_util.as_utc(datetime.combine(day, time(HOUR), tzinfo=dt_util.get_default_time_zone()))


@dataclass
class Count:
    """The count of one reminder of one device."""

    # How long it was off duty and on duty since the count began, up to `at`. None: the count did not begin yet.
    off: timedelta = _NONE
    on: timedelta = _NONE
    at: datetime | None = None
    # The last look that was done.
    looked: datetime | None = None
    # Its days are over and nobody said "Done", and what `off` was when that was last told.
    due: bool = False
    told: timedelta = _NONE
    # A message about it is still to be sent.
    to_tell: bool = False

    @property
    def days(self) -> int:
        """The whole days it was off duty."""
        return self.off // _DAY

    def add(self, now: datetime, away: bool | None, since: datetime | None) -> str:
        """Count the time since the last pass. `away`: off duty in it (True), back (False) or neither (None).

        `since`: when it went off duty, for a count that begins while it is. Returns IN_USE when that ended a
        reminder.
        """
        if self.at is None:
            self.off = max(_NONE, now - since) if away and since else _NONE
            # Nothing is said before the next look, also when the days are over already.
            self.at, self.looked = now, last_look(now)
            return ""
        # A clock that was put back takes nothing away.
        passed = max(_NONE, now - self.at)
        self.at = now
        if away:
            self.off += passed
        elif away is False:
            self.on += passed
            if self.on >= USED:
                was_due = self.due
                self.again()
                return IN_USE if was_due else ""
        return ""

    def look(self, now: datetime, days: int) -> str:
        """Once a day: whether its days are over. Returns DUE when they are, and that is to be told."""
        look = last_look(now)
        if self.looked and look <= self.looked:
            return ""
        self.looked = look
        # Again after as many days, when nobody said "Done".
        if self.off - self.told < timedelta(days=days):
            return ""
        self.due, self.told, self.to_tell = True, self.off, True
        return DUE

    def again(self) -> None:
        """Start the count again, from now."""
        self.off = self.on = self.told = _NONE
        self.due = self.to_tell = False

    def saved(self) -> dict[str, Any]:
        """For the store. The time that passes until the next pass is added then, also over a restart."""
        return {
            "off": self.off.total_seconds(),
            "on": self.on.total_seconds(),
            "at": self.at.isoformat() if self.at else None,
            "looked": self.looked.isoformat() if self.looked else None,
            "due": self.due,
            "told": self.told.total_seconds(),
            "to_tell": self.to_tell,
        }

    @classmethod
    def restored(cls, saved: Any) -> Count:
        """From what `saved` returned. Anything else begins a new count."""
        try:
            at, looked = (dt_util.parse_datetime(saved[key], raise_on_error=True) for key in ("at", "looked"))
            if at.tzinfo is None or looked.tzinfo is None:
                return cls()
            off, on, told = (max(_NONE, timedelta(seconds=float(saved[key]))) for key in ("off", "on", "told"))
            due = saved["due"] is True
            return cls(off, on, at, looked, due, told, due and saved["to_tell"] is True)
        except (KeyError, TypeError, ValueError, OverflowError):
            return cls()
