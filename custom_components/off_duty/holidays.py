"""Holiday mode by itself: it starts when everybody has been away for some hours, or during the events of a
calendar, and it ends when the first person is home, or when the event is over.

Off unless somebody turns it on. It reads the persons as the away rule does (`away_people`, `is_away`) and the
calendar as the calendar rule does (`CalendarEvents`), and it puts the same devices off duty as a holiday that
is started by hand: the ones that were last chosen for a holiday, or all of them. Never one that must stay on.

A whole house is unloaded by this, so it is careful:

- Who started the holiday is kept (`by`). A holiday somebody started or changed by hand is theirs: this
  never ends it. And when somebody ends by hand one that started by itself, it does not start again for the
  same absence or the same event: the absence is over when somebody was home, an event is known by its
  start and end.
- A person whose state is unknown or unavailable could be at home. That starts nothing and ends nothing, and
  the hours are counted from the moment everybody was seen to be away (`away_since`, in the store, because a
  restart of Home Assistant resets every `last_changed`). Nothing is looked at before Home Assistant has started.
- A holiday only starts on an answer of now: everybody is away now, or the events of the calendar were read
  since the start and one is going on. While the calendar cannot be read, a holiday that runs goes on.
- Coming home ends it at once. "Coming home" needs that everybody was away during the holiday: a holiday
  that an event started while somebody was still packing is not ended by that person.
- It tells when it starts and when it ends, where the alerts go to, and writes a line in the log.
- While Off Duty is paused nothing starts.
- When somebody chose a distance, a holiday that started because everybody was away ends already when one of them is on
  the way home (coming_home.py). Not one of the calendar, and not while an event of it runs or it cannot be read: the
  event says they are away. When nobody arrives within `ARRIVE`, it was a mistake (they drove past, or stayed near):
  the holiday comes back for the devices it had, and from then on only somebody at home ends it. So it goes off and on
  once in an absence and not all evening. `expected` and `early_done` are in the store for that: a moment, the devices,
  and a yes. Never who it was, or where.
"""

from __future__ import annotations

import logging
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .alerts import async_notify, message_text
from .coming_home import ComingHome
from .const import (
    CONF_HOLIDAY_AWAY,
    CONF_HOLIDAY_CALENDAR,
    CONF_HOLIDAY_END_HOME,
    CONF_HOLIDAY_HOURS,
    CONF_HOLIDAY_NEAR,
    CONF_HOLIDAY_PERSONS,
    CONF_HOLIDAY_WORD,
    CONF_PERSON,
    DEFAULT_HOLIDAY_HOURS,
    DOMAIN,
)
from .devices import away_people
from .rules import UNSEEN, CalendarEvent, event_now, is_away

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

AWAY, CALENDAR = "away", "calendar"
TAG = "off_duty_holiday"
# Where the message about what is worth a look is: still to be made, or sent and to be taken away at the end.
LEAVING_DUE, LEAVING_TOLD = "due", "told"
# How many events are remembered as done. Each is dropped when it is over.
EVENTS_KEPT = 20
# How long somebody who was on the way home has to arrive.
ARRIVE = timedelta(minutes=60)

# Why a calendar cannot start a holiday, as error keys.
HOLIDAY_CALENDAR_GONE = "holiday_calendar_gone"
HOLIDAY_CALENDAR_OWN = "holiday_calendar_own"
HOLIDAY_PERSON_GONE = "holiday_person_gone"


def refused_holiday(hass: HomeAssistant, settings: dict[str, Any]) -> str | None:
    """Why these settings cannot be saved, as an error key, or None. Only what is in `settings` is checked."""
    if calendar := settings.get(CONF_HOLIDAY_CALENDAR):
        entity = er.async_get(hass).async_get(calendar)
        if entity is not None and entity.platform == DOMAIN:
            # Off Duty's own calendar shows what Off Duty does.
            return HOLIDAY_CALENDAR_OWN
        if hass.states.get(calendar) is None and (entity is None or entity.disabled_by is not None):
            return HOLIDAY_CALENDAR_GONE
    for person in settings.get(CONF_HOLIDAY_PERSONS) or []:
        if hass.states.get(person) is None:
            return HOLIDAY_PERSON_GONE
    return None


def _moment(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


def _key(event: CalendarEvent) -> list[str]:
    """What an event is known by: the calendar action gives no id, and its name is nobody's business."""
    return [event.start.isoformat(), event.end.isoformat()]


class AutoHoliday:
    """Starts and ends holiday mode by itself, and remembers who started the holiday that runs."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        # What started the holiday that runs now: AWAY or CALENDAR. None: nothing runs, or somebody did.
        self.by: str | None = None
        # For the overview: since when everybody was away, or when the event began.
        self.since: datetime | None = None
        # Everybody was away at some moment of this holiday, so somebody at home has come home.
        self.left = False
        # Since when everybody is seen to be away. None: somebody is home, or it was never seen.
        self.away_since: datetime | None = None
        # This absence had its holiday, or somebody decided about it by hand. Until somebody was home.
        self.away_done = False
        # The persons `away_since` was counted for, as the settings had them. Other persons: another count.
        self.away_who: list[str] | None = None
        # The events that had their holiday, or that somebody decided about by hand: [start, end] each.
        self.events_done: list[list[str]] = []
        # Somebody decided by hand while the calendar could not be read: the event that is going on then is done.
        self.event_next_done = False
        # The message about what is worth a look in this holiday (leaving.py): "", LEAVING_DUE or LEAVING_TOLD.
        self.leaving = ""
        # It ended because somebody was on the way home: when, and for which devices, until somebody is there.
        self.expected: datetime | None = None
        self.expected_devices: list[str] = []
        # That was done in this absence. It is not done twice.
        self.early_done = False
        self._coming = ComingHome()

    # ------------------------------------------------------------------ settings

    @property
    def _options(self) -> Any:
        return self.manager.entry.options

    @property
    def away_on(self) -> bool:
        return bool(self._options.get(CONF_HOLIDAY_AWAY, False))

    @property
    def hours(self) -> float:
        return float(self._options.get(CONF_HOLIDAY_HOURS, DEFAULT_HOLIDAY_HOURS))

    @property
    def persons(self) -> list[str]:
        return list(self._options.get(CONF_HOLIDAY_PERSONS) or [])

    @property
    def calendar(self) -> str:
        return str(self._options.get(CONF_HOLIDAY_CALENDAR) or "")

    @property
    def word(self) -> str:
        return str(self._options.get(CONF_HOLIDAY_WORD) or "")

    @property
    def end_home(self) -> bool:
        return bool(self._options.get(CONF_HOLIDAY_END_HOME, True))

    @property
    def near(self) -> float:
        """Within how many kilometres somebody on the way home ends it. 0: only somebody at home does."""
        return float(self._options.get(CONF_HOLIDAY_NEAR) or 0)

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
        """Take what a store has. One from before holiday mode could start by itself has nothing."""
        if not isinstance(saved, dict):
            return
        self.by = saved.get("by") if saved.get("by") in (AWAY, CALENDAR) else None
        self.since = _moment(saved.get("since"))
        self.left = bool(saved.get("left"))
        self.away_since = _moment(saved.get("away_since"))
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
        self.leaving = saved.get("leaving") if saved.get("leaving") in (LEAVING_DUE, LEAVING_TOLD) else ""
        expected = saved.get("expected")
        if isinstance(expected, dict) and isinstance(devices := expected.get("devices"), list):
            self.expected = _moment(expected.get("since"))
            self.expected_devices = [str(device_id) for device_id in devices] if self.expected else []
        self.early_done = bool(saved.get("early_done"))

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
            # Only in a holiday that started by itself: a store without it is one from before, or has none.
            **({"leaving": self.leaving} if self.leaving else {}),
            **(
                {"expected": {"since": self.expected.isoformat(), "devices": self.expected_devices}}
                if self.expected
                else {}
            ),
            **({"early_done": True} if self.early_done else {}),
        }

    def snapshot(self) -> dict[str, Any]:
        """For the panel: the settings, and who started the holiday that runs."""
        return {
            "away": self.away_on,
            "hours": self.hours,
            "persons": self.persons,
            "calendar": self.calendar,
            "word": self.word,
            "end_home": self.end_home,
            "near": self.near,
            "by": self.by,
            "since": self.since.isoformat() if self.since else None,
        }

    # ------------------------------------------------------------------ what it reads

    def _on_the_way(self, known: bool, event: CalendarEvent | None) -> bool:
        """Whether somebody is on the way home, in a holiday that may end by that."""
        if not (self.near and self.end_home) or self.early_done:
            self._coming.forget()
            return False
        people = (
            [person for chosen in self.persons for person in away_people(self.hass, {CONF_PERSON: chosen})]
            if self.persons
            else away_people(self.hass, {})
        )
        # Followed also while a calendar has the last word: then it is known when that is over.
        coming = self._coming.look(self.hass, people, self.near * 1000)
        return coming and (not self.calendar or (known and event is None))

    def _away(self) -> bool | None:
        """Whether everybody is away now, or None when that cannot be told."""
        if chosen := self.persons:
            found = [away_people(self.hass, {CONF_PERSON: person}) for person in chosen]
            return is_away([people[0].state if people else None for people in found])
        return is_away([person.state for person in away_people(self.hass, {})])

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

    def _devices(self) -> list[str]:
        """The devices of a holiday: the last choice, or all of them. Never one that must stay on."""
        devices = self.manager.devices
        chosen = self.manager.holiday_devices
        wanted = [d for d in chosen if d in devices] if chosen is not None else list(devices)
        return [d for d in wanted if not devices[d].must_stay_on]

    def last_day(self, now: datetime) -> date | None:
        """The last day of this holiday, when that is known: of an event of the calendar."""
        event = self._event(now)[1] if self.by == CALENDAR else None
        return dt_util.as_local(event.end - timedelta(seconds=1)).date() if event else None

    # ------------------------------------------------------------------ by hand

    @callback
    def by_hand(self, now: datetime) -> None:
        """Somebody started, changed or ended a holiday: it is theirs, and so is this absence and this event."""
        self.by, self.since, self.left = None, None, False
        self._not_expected()
        self._done(self._away(), now)

    def _not_expected(self) -> bool:
        """Nobody has to arrive any more for the holiday to stay over. Returns whether that was so."""
        was = self.expected is not None
        self.expected, self.expected_devices = None, []
        return was

    def _done(self, away: bool | None, now: datetime) -> bool:
        """No holiday by itself for this absence any more, nor for the event that is going on."""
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
        """Start or end a holiday when it is time. Returns True when something changed that has to be kept.

        Called in each pass, before the devices are looked at, and only once Home Assistant has started.
        """
        if not self.enabled and not self.by:
            # Turned off: nothing is counted, and nothing is remembered for when it is turned on again.
            if self.away_since is None and not (
                self.away_done or self.events_done or self.event_next_done or self.expected or self.early_done
            ):
                return False
            self._not_expected()
            self.early_done = False
            self.away_since, self.away_done, self.events_done, self.event_next_done = None, False, [], False
            return True
        changed = False
        away = self._away()
        known, event = self._event(now)

        # Since when everybody is away. Unknown keeps what was. Counted for the persons of the settings: when
        # those are changed, somebody who left an hour ago must not get the hours of the others.
        who = sorted(self.persons)
        if self.away_who != who:
            if self.away_since is not None and not self.by:
                self.away_since = None
                if self._not_expected():
                    # Nobody of the ones before arrived: the hours of these decide, as for an absence that begins.
                    self.away_done = self.early_done = False
            self.away_who = who
            changed = True
        if away is False or not (self.away_on or self.by):
            if self.away_since is not None or self.away_done:
                self.away_since, self.away_done = None, False
                changed = True
            if self.expected or self.early_done:
                # Somebody arrived.
                self._not_expected()
                self.early_done = False
                changed = True
        elif away is True and self.away_since is None:
            self.away_since = now
            changed = True

        # The events that are over are forgotten, and a decision by hand is put on the event it was about.
        kept = [done for done in self.events_done if (end := _moment(done[1])) is not None and end > now]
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

        running = bool(self.manager.on_holiday)
        if not running or self.by != AWAY:
            self._coming.forget()
        if self.by and not running:
            # It ended another way: every device was woken, or lost its rule. As ended by hand.
            self.by, self.since, self.left = None, None, False
            self._done(away, now)
            return True
        if self.by and not (self.away_on if self.by == AWAY else self.calendar):
            # What started it was turned off: from here it is a holiday as one started by hand.
            self.by, self.since, self.left = None, None, False
            changed = True
        if running and not self.by:
            # Somebody's own holiday. Whatever it covers gets no second one by itself.
            return self._done(away, now) or changed
        if self.by:
            return self._look_at_end(away, known, event, now) or changed
        if self.manager.paused:
            return changed
        if self.expected and away is True and now - self.expected >= ARRIVE:
            return self._back() or changed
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
        if self.by == AWAY and self._on_the_way(known, event):
            devices = self.manager.on_holiday
            self._end("near", event, now)
            self.expected, self.expected_devices, self.early_done = now, list(devices), True
            return True
        if self.by == CALENDAR and known and event is None:
            if self.away_on and away is True and not self.away_done and self._long_enough(now):
                # The event is over and nobody came home in all that time: the holiday goes on for that.
                self.by, self.since = AWAY, self.away_since
                self.manager.log_holiday("holiday_started", "Everybody is still away")
                return True
            return self._end("event", event, now)
        return changed

    def _start(self, by: str, event: CalendarEvent | None, now: datetime) -> bool:
        devices = self._devices()
        if not devices:
            return False
        self.manager.begin_holiday(devices, None, chosen=False)
        devices = self.manager.on_holiday
        if not devices:
            # Every one of them is off duty by hand already: there is no holiday to speak of.
            return False
        self.by = by
        self.left = by == AWAY
        self._not_expected()
        self.leaving = LEAVING_DUE
        if by == AWAY:
            self.since = self.away_since
            self.away_done = True
            hours = f"{self.hours:g}"
            reason = f"Everybody away for {hours} h"
            text = ("holiday_started_away", {"hours": hours})
        else:
            self.since = event.start if event else now
            if event:
                self._event_done(event)
            reason = "An event of the calendar began"
            text = ("holiday_started_calendar", {})
        _LOGGER.info("Holiday mode started by itself: %s (%d devices)", reason, len(devices))
        self.manager.log_holiday("holiday_started", reason)
        self._tell("holiday_started_title", text[0], count=str(len(devices)), **text[1])
        return True

    def _back(self) -> bool:
        """Nobody arrived: the holiday goes on for the devices it had. Not for one that somebody woke in the meantime."""
        devices = self.manager.devices
        wanted = [d for d in self.expected_devices if d in devices and not devices[d].must_stay_on]
        wanted = [d for d in wanted if not devices[d].woken]
        self._not_expected()
        if wanted:
            self.manager.begin_holiday(wanted, None, chosen=False)
        if not (count := len(self.manager.on_holiday)):
            return True
        self.by, self.since, self.left = AWAY, self.away_since, True
        reason = "Nobody came home after all"
        _LOGGER.info("Holiday mode started by itself: %s (%d devices)", reason, count)
        self.manager.log_holiday("holiday_started", reason)
        self._tell("holiday_started_title", "holiday_started_again", count=str(count))
        return True

    def _end(self, why: str, event: CalendarEvent | None, now: datetime) -> bool:
        count = len(self.manager.on_holiday)
        self.manager.finish_holiday()
        self.by, self.since, self.left = None, None, False
        if event is not None:
            # Somebody is home while the event still runs: not again for this event.
            self._event_done(event)
        reason = {
            "home": "Somebody is home",
            "near": "Somebody is on the way home",
            "event": "The event of the calendar is over",
        }[why]
        _LOGGER.info("Holiday mode ended by itself: %s (%d devices)", reason, count)
        self.manager.log_holiday("holiday_ended", reason)
        self._tell("holiday_ended_title", f"holiday_ended_{why}", count=str(count))
        return True

    # ------------------------------------------------------------------ telling

    def _tell(self, title: str, key: str, **values: str) -> None:
        """Tell it where the alerts go to. Nowhere when no place is set."""
        if self.manager.alerts.notify and not self.manager.alerts.holiday_waits(title):
            self.hass.async_create_task(self._send(title, key, values), "off_duty holiday")

    async def _send(self, title: str, key: str, values: dict[str, str]) -> None:
        try:
            title = await message_text(self.hass, title)
            message = await message_text(self.hass, key, **values)
        except Exception as err:  # noqa: BLE001 - a text that cannot be made must not stop Off Duty
            _LOGGER.warning("Could not write the notification about holiday mode: %s", err)
            return
        for target in self.manager.alerts.notify:
            try:
                await async_notify(self.hass, target, title, message, TAG)
            except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
                _LOGGER.warning("Could not send the notification about holiday mode to %s: %s", target, err)
                self.manager.log_holiday("notify_failed", f"{target}: {err}")
