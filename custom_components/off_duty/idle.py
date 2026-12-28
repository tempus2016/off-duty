"""Since when nobody used an entity, for the rule "not used for a while".

Used means: the entity says something else than before. A motion sensor that sees somebody, a player that starts, a
light that is switched. With `states` in the rule it is only in use while it is in one of those, such as a player
that is playing, and the time counts from the moment it leaves them.

The rule may unload an integration on this, so the count is never longer than what is known:

- It begins at the `last_changed` of Home Assistant, which is at the last use or later.
- While the entity is unavailable the count stands still, and so does the answer of the condition. When the entity
  comes back and says the same, the count goes on where it was. When it says something else, somebody used it at some
  moment nobody saw, and the count begins when it came back.
- A restart is such a gap: from the moment Off Duty stopped looking to the moment the entity was there again.
- Over a reload of Off Duty Home Assistant went on looking, so `last_changed` says whether anything happened.

The store keeps a run of the same only once it lasted `KEPT`: a power sensor changes every few seconds, and none of
those is worth a write. What it does keep is written again when that run ends (`unsaved`). Otherwise the store would
claim after a crash that nobody used it since.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant, State
from homeassistant.util import dt as dt_util

from .const import CONF_ENTITY, CONF_ROOM, CONF_STATES
from .health import fingerprint
from .rules import UNSEEN, PowerTrack, minutes_of, state_among

# A run of the same is kept in the store after this long, and no sooner unless Off Duty stops.
KEPT = timedelta(minutes=10)
# While it is counting, this often: what a crash or a power cut can take off the count at most.
SAVE_EVERY = timedelta(hours=1)

IN_USE = "in use"
NOT_IN_USE = "not in use"


def lasts(condition: dict) -> timedelta:
    """How long the entity has to go unused, or the room has to be empty."""
    return timedelta(minutes=minutes_of(condition))


def same_use(one: dict, other: dict) -> bool:
    """Whether two conditions look at the same use of the same entity or room.

    Then one can go on with the count of the other.
    """

    def about(condition: dict) -> tuple:
        states = {str(state).casefold() for state in condition.get(CONF_STATES) or []}
        return condition.get("rule"), condition.get(CONF_ENTITY), condition.get(CONF_ROOM), states

    return about(one) == about(other)


def mark_of(condition: dict, said: str | None) -> str:
    """What stands for a state of the entity: two with the same mark are no use. Nothing for one that says nothing.

    Not the state itself, because this is kept in the store.
    """
    if said is None or said.casefold() in UNSEEN:
        return ""
    if condition.get(CONF_STATES):
        return IN_USE if state_among(condition, said) else NOT_IN_USE
    return fingerprint(said)


@dataclass
class IdleTrack(PowerTrack):
    """Since when nobody used the entity: `below_since`, or None while it is in use or nothing is known."""

    mark: str = ""
    # Since when nothing is known about it, and whether that is a gap: the entity was unavailable, or Home Assistant
    # was off. Not a gap: Off Duty was reloaded, and Home Assistant went on looking.
    away: datetime | None = None
    gap: bool = False
    # Off Duty stops, so this is the last that is written, however short the run is.
    last: bool = False
    # The store has the run that goes on now, and when it was last written. It has one that is over.
    kept: bool = False
    saved_at: datetime | None = None
    unsaved: bool = False
    # How long a run has to be before the store has it.
    keep: timedelta = KEPT

    def reset(self) -> None:
        super().reset()
        self.unsaved |= self.kept
        self.mark, self.away, self.gap, self.kept, self.saved_at = "", None, False, False, None

    def look(self, mark: str, changed: datetime, now: datetime) -> None:
        """What the entity says now (`mark_of`), and since when Home Assistant has it say that."""
        changed = min(changed, now)
        if not mark:
            if self.mark:
                self.away = self.away or changed
                self.gap = True
            return
        away, gap, self.away, self.gap = self.away, self.gap, None, False
        if mark != self.mark:
            self._begin(mark, changed)
        elif away and changed > away and self.below_since:
            if gap:
                self.below_since += changed - away
            else:
                # It changed and changed back while Off Duty was not there.
                self._begin(mark, changed)

    def _begin(self, mark: str, changed: datetime) -> None:
        self.unsaved |= self.kept
        self.mark, self.kept, self.saved_at = mark, False, None
        self.below_since = None if mark == IN_USE else changed

    def stop(self, now: datetime) -> None:
        """Off Duty stops looking."""
        if self.mark:
            self.away = self.away or now
        self.last = True

    def counted(self, now: datetime) -> timedelta:
        """How long it was not used, as far as that is known."""
        if self.below_since is None:
            return timedelta(0)
        return max(timedelta(0), (self.away or now) - self.below_since)

    def due(self, condition: dict, now: datetime) -> datetime:
        """When it has gone unused for long enough, if nobody uses it from now on."""
        left = lasts(condition) - self.counted(now)
        return now + left if self.away or self.below_since is None else self.below_since + lasts(condition)

    def worth_saving(self, condition: dict, now: datetime) -> bool:
        """Whether the store has to be written for this: it has a run that is over, or lacks the last hour of one.

        A run that is long enough already is not written again: more hours change nothing.
        """
        if self.unsaved:
            self.unsaved = False
            return True
        if self.below_since is None or self.away:
            return False
        written = self.saved_at or self.below_since
        if now - written < SAVE_EVERY or (self.saved_at and written - self.below_since >= lasts(condition)):
            return False
        self.saved_at = now
        return True

    def saved(self, now: datetime) -> dict[str, Any] | None:
        """What the store keeps, or None for a run that has only just begun."""
        if self.below_since is None or not (self.last or self.counted(now) >= self.keep):
            return None
        self.kept, self.saved_at = True, now
        return {
            "mark": self.mark,
            "since": self.below_since.isoformat(),
            # Until when the count is known.
            "at": (self.away or now).isoformat(),
            "gap": self.gap,
        }

    def restore(self, saved: Any, reloading: bool) -> None:
        """Carry on from what `saved` returned. What is not as Off Duty wrote it is left out: then it counts from now."""
        if not isinstance(saved, dict):
            return
        mark, since, at = saved.get("mark"), _moment(saved.get("since")), _moment(saved.get("at"))
        if not isinstance(mark, str) or mark in ("", IN_USE) or since is None or at is None:
            return
        self.mark, self.below_since, self.away = mark, since, at
        self.gap = saved.get("gap") is True or not reloading
        self.kept, self.saved_at = True, at


def look_at(track: IdleTrack, condition: dict, state: State | None, now: datetime) -> None:
    """Have the track look at the entity of its condition. One without a state says as little as an unavailable one."""
    if state is None:
        track.look("", now, now)
    else:
        track.look(mark_of(condition, state.state), state.last_changed, now)


def count_for(hass: HomeAssistant, tracks: list[tuple[dict, IdleTrack]], condition: dict, now: datetime) -> IdleTrack:
    """The count of a condition that may not be saved yet: the one Off Duty has, or what Home Assistant knows."""
    if found := next((track for one, track in tracks if track.mark and same_use(one, condition)), None):
        return found
    track = IdleTrack()
    look_at(track, condition, hass.states.get(condition[CONF_ENTITY]), now)
    return track


def use_shown(condition: dict, track: IdleTrack, now: datetime) -> dict[str, Any]:
    """The count of a condition for the panel: since when nobody used its entity, or None while it is in use."""
    known = track.below_since is not None
    return {
        CONF_ENTITY: condition[CONF_ENTITY],
        CONF_STATES: condition.get(CONF_STATES) or [],
        "since": (now - track.counted(now)).isoformat() if known else None,
    }


def _moment(text: Any) -> datetime | None:
    found = dt_util.parse_datetime(text) if isinstance(text, str) else None
    return dt_util.as_utc(found) if found and found.tzinfo else None
