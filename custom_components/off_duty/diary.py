"""The diary of a must-stay-on device: its outages, and what somebody wrote about them.

An outage is written down when its alert begins (`missing` or `switched_off`), from the moment the device went. A
shorter one, that nobody was told about, is not in here. It is over when the device is there again and its switch
is not off. So one outage stays one outage while its plug goes on first and the device follows, and while somebody
works on it. Was Home Assistant off when the device came back, then it is over when Home Assistant sees that.

At most `MAX_OUTAGES` are kept for a device. When there is one too many, the oldest one without a note goes first,
and only when all of them have one the oldest of all: a device that goes away every hour does not push out what
somebody wrote. The one that goes on is never dropped.

THE NOTES ARE PRIVATE, as the note of a rule is. They are in the store of Off Duty and in the panel of an
administrator, and nowhere else: not in an alert, an event, the log as it is kept, an export or the diagnostics.
The log of the panel gets them when an administrator reads it, see `beside_log`. A test looks for one in everything
Off Duty says or writes.

They are about the device, not about its rule, so they stay when the rule changes. They go with the rule when that
is deleted, and an undo brings them back.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import Any

from homeassistant.util import dt as dt_util

MAX_OUTAGES = 50
MAX_NOTE = 300

# What the device was at last: gone, or switched off.
KINDS = ("missing", "switched_off")
# The lines of the log that are about an outage: where one begins, and where it ends.
LOG_ACTIONS = ("missing", "switched_off", "found", "turned_on")
# A line is written a moment after the pass it is from began.
_LATER = timedelta(seconds=5)


@dataclass
class Outage:
    start: datetime
    kind: str
    # None: it goes on, or nobody saw how it ended (`lost`).
    end: datetime | None = None
    # The device got a rule that does not watch for outages while this one went on.
    lost: bool = False
    note: str = ""

    @property
    def goes_on(self) -> bool:
        return self.end is None and not self.lost

    @property
    def key(self) -> str:
        """What the panel calls it by. No two outages of a device begin at the same moment."""
        return self.start.isoformat()

    def saved(self) -> dict[str, Any]:
        return {
            "start": self.key,
            "kind": self.kind,
            "end": self.end.isoformat() if self.end else None,
            **({"lost": True} if self.lost else {}),
            **({"note": self.note} if self.note else {}),
        }

    def shown(self) -> dict[str, Any]:
        """For the panel of an administrator."""
        return {
            "start": self.key,
            "kind": self.kind,
            "end": self.end.isoformat() if self.end else None,
            "lost": self.lost,
            "note": self.note,
        }


@dataclass
class Diary:
    """The outages of one device, the oldest first."""

    outages: list[Outage] = field(default_factory=list)

    @property
    def now(self) -> Outage | None:
        """The outage that goes on."""
        return self.outages[-1] if self.outages and self.outages[-1].goes_on else None

    @property
    def notes(self) -> int:
        return sum(1 for one in self.outages if one.note)

    def look(self, now: datetime, alert: str | None, since: datetime | None, down: bool) -> bool:
        """Follow the device. `alert`: the kind of the alert that is open, `since`: from when. True when it changed."""
        current = self.now
        if alert:
            if current is None:
                self._begin(min(since or now, now), alert)
                return True
            changed, current.kind = current.kind != alert, alert
            return changed
        if current is None or down:
            return False
        current.end = max(now, current.start)
        return True

    def _begin(self, start: datetime, kind: str) -> None:
        if self.outages:
            # A clock that was put back must not make two of them one.
            last = self.outages[-1]
            start = max(start, last.end or last.start)
            if start == last.start:
                start += timedelta(microseconds=1)
        self.outages.append(Outage(start, kind))
        self._drop()

    def _drop(self) -> None:
        while len(self.outages) > MAX_OUTAGES:
            self.outages.remove(next((one for one in self.outages[:-1] if not one.note), self.outages[0]))

    def unwatched(self) -> None:
        """Nobody looks for outages of this device any more: how the one that goes on ends is not seen."""
        if current := self.now:
            current.lost = True

    def write(self, key: str, note: str) -> bool | None:
        """Write a note, or take it away with an empty one. True when that changed it, None when it is not kept."""
        found = next((one for one in self.outages if one.key == key), None)
        if found is None:
            return None
        changed, found.note = found.note != note, note
        return changed

    def brief(self) -> dict[str, Any]:
        """For the overview: how many there are, and of the one that goes on its note and the last one before it."""
        current = self.now
        last = next((one for one in reversed(self.outages) if one.note and one is not current), None)
        return {
            "count": len(self.outages),
            "now": {"start": current.key, "note": current.note} if current else None,
            "last": {"start": last.key, "note": last.note} if current and last else None,
        }

    def shown(self) -> list[dict[str, Any]]:
        """Every outage, the newest first."""
        return [one.shown() for one in reversed(self.outages)]

    def saved(self) -> list[dict[str, Any]]:
        return [one.saved() for one in self.outages]

    @classmethod
    def restored(cls, saved: Any) -> Diary:
        """What `saved` returned. The store is only a file: what is not an outage is left out."""
        found: dict[datetime, Outage] = {}
        for item in saved if isinstance(saved, list) else []:
            if not isinstance(item, dict) or item.get("kind") not in KINDS or not (start := _moment(item.get("start"))):
                continue
            note = item.get("note")
            note = note[:MAX_NOTE] if isinstance(note, str) else ""
            found[start] = Outage(start, item["kind"], _moment(item.get("end")), item.get("lost") is True, note)
        outages = [found[start] for start in sorted(found)]
        for one in outages[:-1]:
            # Only the last one can go on.
            one.lost = one.lost or one.end is None
        diary = cls(outages)
        diary._drop()
        return diary


def merged(copy: Any, diary: Diary) -> Diary:
    """The outages of a copy that was made when a rule was deleted, and those of now. For an undo.

    Of an outage that both have, the note it has now stays. When a rule in between did not look for outages, how it
    ended is as the copy has it.
    """
    then = {one.start: one for one in Diary.restored(copy).outages}
    saved = []
    for one in diary.outages:
        old = then.pop(one.start, None)
        saved.append({**(old if old and one.lost else one).saved(), "note": one.note})
    return Diary.restored([one.saved() for one in then.values()] + saved)


def _moment(value: Any) -> datetime | None:
    found = dt_util.parse_datetime(value) if isinstance(value, str) else None
    return found if found and found.tzinfo else None


def beside_log(log: Iterable[dict[str, Any]], diaries: dict[str, Diary]) -> list[dict[str, Any]]:
    """The log for an administrator: a line about an outage that is kept has its key and its note.

    Put together when the log is read. The log itself never has a note, so whoever else reads it cannot get one.
    """
    lines = []
    for line in log:
        diary = diaries.get(line.get("device_id") or "") if line.get("action") in LOG_ACTIONS else None
        at = _moment(line.get("at")) if diary else None
        found = next((o for o in reversed(diary.outages) if o.start <= at), None) if diary and at else None
        if found and not found.lost and (found.end is None or at <= found.end + _LATER):
            line = {**line, "outage": found.key, "outage_note": found.note}
        lines.append(line)
    return lines
