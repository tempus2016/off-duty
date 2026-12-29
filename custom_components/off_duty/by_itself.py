"""What starts and ends by itself: when persons have been away for some hours, or during the events of a calendar.

Holiday mode does (holidays.py), and so can a mode (auto_modes.py). Here is what they have in common: the counting, and
when something begins and ends. What that means for the devices, and who is told, is in those two.

- Who started it is kept (`by`). What somebody turned on by hand is theirs: this never ends it. And when somebody ends by
  hand what started by itself, it does not start again for the same absence or the same event: the absence is over when
  somebody was there, an event is known by its start and end.
- A person whose state is unknown or unavailable could be there. That starts nothing and ends nothing, and the hours are
  counted from the moment everybody was seen to be away (`away_since`, in the store, because a restart of Home Assistant
  resets every `last_changed`). Nothing is looked at before Home Assistant has started.
- It only starts on an answer of now: everybody is away now, or the events of the calendar were read since the start and
  one is going on. While the calendar cannot be read, what runs goes on.
- Somebody who arrives ends it at once. "Arrives" needs that everybody was away while it ran: what an event started while
  somebody was still packing is not ended by that person.
- While Off Duty is paused nothing starts.

AWAY FROM WHERE. From a zone: `zone.home`, unless somebody chose another one. At home is what the state of a person says.
For another zone it is one of the zones Home Assistant has that person in, or its name as their state. A zone that is gone
says nothing, so it starts nothing and ends nothing. Neither does a router that says "not home": it knows one house, and
the person can be in the other one.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_HOME, STATE_NOT_HOME
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.util import dt as dt_util

from .const import CONF_PERSON, ZONE_HOME
from .devices import away_people
from .rules import UNSEEN, CalendarEvent, event_now, is_away

if TYPE_CHECKING:
    from .manager import OffDutyManager

AWAY, CALENDAR = "away", "calendar"
# How many events are remembered as done. Each is dropped when it is over.
EVENTS_KEPT = 20
# What a tracker says it knows a place from, when that is a place on the map.
_GPS = "gps"


def moment(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


def _key(event: CalendarEvent) -> list[str]:
    """What an event is known by: the calendar action gives no id, and its name is nobody's business."""
    return [event.start.isoformat(), event.end.isoformat()]


def _in_zone(hass: HomeAssistant, person: State | None, zone: State) -> str | None:
    """The state this person would have if `zone` were home."""
    if person is None or person.state in UNSEEN:
        return None
    zones = person.attributes.get("in_zones")
    known = [found for one in (zones if isinstance(zones, list) else []) if (found := hass.states.get(str(one)))]
    if any(found.entity_id == zone.entity_id for found in known):
        return STATE_HOME
    if person.state == zone.name and not any(found.name == zone.name for found in known):
        # The place was not given with its zones, or the zone has another id since. Not when it is a namesake.
        return STATE_HOME
    source = hass.states.get(str(person.attributes.get("source") or ""))
    if person.state == STATE_NOT_HOME and source is not None and source.attributes.get("source_type", _GPS) != _GPS:
        return None
    return STATE_NOT_HOME


def nobody_there(hass: HomeAssistant, people: list[State | None], zone_id: str) -> bool | None:
    """Whether these persons are all away from this zone, or None when that cannot be told."""
    if zone_id == ZONE_HOME:
        return is_away([person.state if person else None for person in people])
    zone = hass.states.get(zone_id)
    if zone is None or zone.state in UNSEEN:
        return None
    return is_away([_in_zone(hass, person, zone) for person in people])


class ByItself:
    """Starts and ends something by itself, and remembers who started what runs."""

    # The settings. Those who use this say where they are.
    away_on: bool
    hours: float
    persons: list[str]
    calendar: str
    word: str
    end_home: bool
    zone: str = ZONE_HOME

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        # What started what runs now: AWAY or CALENDAR. None: nothing runs, or somebody did.
        self.by: str | None = None
        # For the overview: since when everybody was away, or when the event began.
        self.since: datetime | None = None
        # Everybody was away at some moment while it ran, so somebody who is there has arrived.
        self.left = False
        # Since when everybody is seen to be away. None: somebody is there, or it was never seen.
        self.away_since: datetime | None = None
        # This absence had its turn, or somebody decided about it by hand. Until somebody was there.
        self.away_done = False
        # The persons `away_since` was counted for, as the settings had them. Other persons: another count.
        self.away_who: list[str] | None = None
        # The events that had their turn, or that somebody decided about by hand: [start, end] each.
        self.events_done: list[list[str]] = []
        # Somebody decided by hand while the calendar could not be read: the event that is going on then is done.
        self.event_next_done = False

    @property
    def enabled(self) -> bool:
        return self.away_on or bool(self.calendar)

    def entities(self) -> set[str]:
        """What has to be listened to: the persons and the calendar."""
        if not self.enabled and not self.by:
            return set()
        found = set(self.persons) or {person.entity_id for person in away_people(self.hass, {})}
        return found | ({self.calendar} if self.calendar else set())

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before this has nothing."""
        if not isinstance(saved, dict):
            return
        self.by = saved.get("by") if saved.get("by") in (AWAY, CALENDAR) else None
        self.since = moment(saved.get("since"))
        self.left = bool(saved.get("left"))
        self.away_since = moment(saved.get("away_since"))
        self.away_done = bool(saved.get("away_done"))
        who = saved.get("away_who")
        self.away_who = [str(person) for person in who] if isinstance(who, list) else None
        done = saved.get("events_done")
        self.events_done = [
            [str(part) for part in event]
            for event in (done if isinstance(done, list) else [])[-EVENTS_KEPT:]
            if isinstance(event, list) and len(event) == 2
        ]
        self.event_next_done = bool(saved.get("event_next_done"))

    def saved(self) -> dict[str, Any]:
        return {
            "by": self.by,
            "since": self.since.isoformat() if self.since else None,
            "left": self.left,
            "away_since": self.away_since.isoformat() if self.away_since else None,
            "away_done": self.away_done,
            "away_who": self.away_who,
            "events_done": self.events_done,
            "event_next_done": self.event_next_done,
        }

    # ------------------------------------------------------------------ what it reads

    def _who(self) -> list[str]:
        """Whose absence is counted."""
        return sorted(self.persons)

    def _away(self) -> bool | None:
        """Whether everybody is away now, or None when that cannot be told."""
        people: list[State | None]
        if chosen := self.persons:
            found = [away_people(self.hass, {CONF_PERSON: person}) for person in chosen]
            people = [person[0] if person else None for person in found]
        else:
            people = [*away_people(self.hass, {})]
        return nobody_there(self.hass, people, self.zone)

    def _event(self, now: datetime) -> tuple[bool, CalendarEvent | None]:
        """Whether the events of the calendar are known for this moment, and the one that is going on."""
        if not self.calendar:
            return False, None
        state = self.hass.states.get(self.calendar)
        if state is None or state.state in UNSEEN:
            # The calendar is not there now: what was read before says nothing about this moment.
            return False, None
        events = self.manager.calendars.events(self.calendar, now)
        if events is None:
            return False, None
        return True, event_now(events, now, self.word or None)

    # ------------------------------------------------------------------ by hand

    @callback
    def by_hand(self, now: datetime) -> None:
        """Somebody started, changed or ended it: it is theirs, and so is this absence and this event."""
        self.by, self.since, self.left = None, None, False
        self._done(self._away(), now)

    def _done(self, away: bool | None, now: datetime) -> bool:
        """It does not start by itself for this absence any more, nor for the event that is going on."""
        changed = False
        if (self.away_on or self.away_since) and away is not False and not self.away_done:
            self.away_done = changed = True
        if self.calendar:
            known, event = self._event(now)
            if not known:
                changed |= not self.event_next_done
                self.event_next_done = True
            elif event is not None:
                changed |= self._event_done(event)
        return changed

    def _event_done(self, event: CalendarEvent) -> bool:
        if _key(event) in self.events_done:
            return False
        self.events_done.append(_key(event))
        del self.events_done[:-EVENTS_KEPT]
        return True

    # ------------------------------------------------------------------ the pass

    @callback
    def look(self, now: datetime) -> bool:
        """Start or end it when it is time. Returns True when something changed that has to be kept.

        Called in each pass, before the devices are looked at, and only once Home Assistant has started.
        """
        if not self.enabled and not self.by:
            # Turned off: nothing is counted, and nothing is remembered for when it is turned on again.
            if not self._remembers():
                return False
            self._forget()
            return True
        changed = False
        away = self._away()
        known, event = self._event(now)

        # Since when everybody is away. Unknown keeps what was. Counted for the persons of the settings: when
        # those are changed, somebody who left an hour ago must not get the hours of the others.
        who = self._who()
        if self.away_who != who:
            if self.away_since is not None and not self.by:
                self.away_since = None
                self._others()
            self.away_who = who
            changed = True
        if away is False or not (self.away_on or self.by):
            if self.away_since is not None or self.away_done:
                self.away_since, self.away_done = None, False
                changed = True
            changed |= self._arrived()
        elif away is True and self.away_since is None:
            self.away_since = now
            changed = True

        # The events that are over are forgotten, and a decision by hand is put on the event it was about.
        kept = [done for done in self.events_done if (end := moment(done[1])) is not None and end > now]
        if not self.calendar:
            kept = []
        if kept != self.events_done:
            self.events_done = kept
            changed = True
        if self.event_next_done and (known or not self.calendar):
            self.event_next_done = False
            if event is not None:
                self._event_done(event)
            changed = True

        running = self._running()
        if self.by and not running:
            # It ended another way: every device was woken, or lost its rule. As ended by hand.
            self.by, self.since, self.left = None, None, False
            self._done(away, now)
            return True
        if self.by and not (self.away_on if self.by == AWAY else self.calendar):
            # What started it was turned off: from here it is as if somebody had started it.
            self.by, self.since, self.left = None, None, False
            changed = True
        if running and not self.by:
            # Somebody's own. Whatever it covers gets no second one by itself.
            return self._done(away, now) or changed
        if self.by:
            return self._look_at_end(away, known, event, now) or changed
        if self.manager.paused:
            return changed
        if self._goes_back(away, now):
            return True
        if self.away_on and away is True and not self.away_done and self._long_enough(now):
            return self._start(AWAY, event, now) or changed
        if known and event is not None and _key(event) not in self.events_done:
            return self._start(CALENDAR, event, now) or changed
        return changed

    def _long_enough(self, now: datetime) -> bool:
        return self.away_since is not None and now - self.away_since >= timedelta(hours=self.hours)

    def _look_at_end(self, away: bool | None, known: bool, event: CalendarEvent | None, now: datetime) -> bool:
        changed = False
        if away is True and not self.left:
            self.left = changed = True
        if self.end_home and self.left and away is False:
            return self._end("home", event, now)
        if self.by == AWAY and self._ends_early(known, event, now):
            return True
        if self.by == CALENDAR and known and event is None:
            if self.away_on and away is True and not self.away_done and self._long_enough(now):
                # The event is over and nobody arrived in all that time: it goes on for that.
                self.by, self.since = AWAY, self.away_since
                self._goes_on()
                return True
            return self._end("event", event, now)
        return changed

    def _start(self, by: str, event: CalendarEvent | None, now: datetime) -> bool:
        if not self._begin():
            return False
        self.by = by
        self.left = by == AWAY
        if by == AWAY:
            self.since = self.away_since
            self.away_done = True
        else:
            self.since = event.start if event else now
            if event:
                self._event_done(event)
        self._started()
        return True

    def _end(self, why: str, event: CalendarEvent | None, now: datetime) -> bool:
        count = self._finish()
        self.by, self.since, self.left = None, None, False
        if event is not None:
            # Somebody is there while the event still runs: not again for this event.
            self._event_done(event)
        self._ended(why, count)
        return True

    # ------------------------------------------------------------------ what it does, for those who use this

    def _running(self) -> bool:
        """Whether it is on now, whoever started it."""
        raise NotImplementedError

    def _begin(self) -> bool:
        """Put it on. False: there is nothing it would do, so it did not start."""
        raise NotImplementedError

    def _started(self) -> None:
        """It started by itself, `by` and `since` say why: log it and tell it."""
        raise NotImplementedError

    def _finish(self) -> int:
        """Turn it off. Returns how many devices it had."""
        raise NotImplementedError

    def _ended(self, why: str, count: int) -> None:
        """It ended by itself ("home", "event"): log it and tell it."""
        raise NotImplementedError

    def _goes_on(self) -> None:
        """The event is over, and it goes on because everybody is away."""

    def _ends_early(self, known: bool, event: CalendarEvent | None, now: datetime) -> bool:
        """End it before somebody is there. Returns whether it did."""
        return False

    def _goes_back(self, away: bool | None, now: datetime) -> bool:
        """Whether an end that was too early was made good now."""
        return False

    def _others(self) -> None:
        """Other persons count from now on."""

    def _arrived(self) -> bool:
        """Somebody is there, or nobody is waited for any more. Returns whether something changed."""
        return False

    def _remembers(self) -> bool:
        return self.away_since is not None or bool(self.away_done or self.events_done or self.event_next_done)

    def _forget(self) -> None:
        self.away_since, self.away_done, self.events_done, self.event_next_done = None, False, [], False
