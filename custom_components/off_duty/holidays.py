"""Holiday mode by itself: it starts when everybody has been away for some hours, or during the events of a
calendar, and it ends when the first person is home, or when the event is over.

Off unless somebody turns it on. It reads the persons as the away rule does (`away_people`, `is_away`) and the
calendar as the calendar rule does (`CalendarEvents`), and it puts the same devices off duty as a holiday that
is started by hand: the ones that were last chosen for a holiday, or all of them. Never one that must stay on.

A whole house is unloaded by this, so it is careful:

- What it starts and ends by, and what it never does, is in by_itself.py: a mode can start by itself in the same way.
- It tells when it starts and when it ends, where the alerts go to, and writes a line in the log.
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
from .by_itself import AWAY, CALENDAR, ByItself, moment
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
from .rules import CalendarEvent

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

TAG = "off_duty_holiday"
# Where the message about what is worth a look is: still to be made, or sent and to be taken away at the end.
LEAVING_DUE, LEAVING_TOLD = "due", "told"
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


class AutoHoliday(ByItself):
    """Starts and ends holiday mode by itself, and remembers who started the holiday that runs."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        super().__init__(hass, manager)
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

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before holiday mode could start by itself has nothing."""
        super().restore(saved)
        if not isinstance(saved, dict):
            return
        self.leaving = saved.get("leaving") if saved.get("leaving") in (LEAVING_DUE, LEAVING_TOLD) else ""
        expected = saved.get("expected")
        if isinstance(expected, dict) and isinstance(devices := expected.get("devices"), list):
            self.expected = moment(expected.get("since"))
            self.expected_devices = [str(device_id) for device_id in devices] if self.expected else []
        self.early_done = bool(saved.get("early_done"))

    def saved(self) -> dict[str, Any]:
        return {
            **super().saved(),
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
        self._not_expected()
        super().by_hand(now)

    def _not_expected(self) -> bool:
        """Nobody has to arrive any more for the holiday to stay over. Returns whether that was so."""
        was = self.expected is not None
        self.expected, self.expected_devices = None, []
        return was

    # ------------------------------------------------------------------ the pass

    @callback
    def look(self, now: datetime) -> bool:
        """Start or end a holiday when it is time. See by_itself.py."""
        if not self._running() or self.by != AWAY:
            self._coming.forget()
        return super().look(now)

    def _running(self) -> bool:
        return bool(self.manager.on_holiday)

    def _begin(self) -> bool:
        if devices := self._devices():
            self.manager.begin_holiday(devices, None, chosen=False)
        # Every one of them may be off duty by hand already: then there is no holiday to speak of.
        return bool(devices) and self._running()

    def _started(self) -> None:
        self._not_expected()
        self.leaving = LEAVING_DUE
        if self.by == AWAY:
            hours = f"{self.hours:g}"
            reason = f"Everybody away for {hours} h"
            text = ("holiday_started_away", {"hours": hours})
        else:
            reason = "An event of the calendar began"
            text = ("holiday_started_calendar", {})
        count = len(self.manager.on_holiday)
        _LOGGER.info("Holiday mode started by itself: %s (%d devices)", reason, count)
        self.manager.log_holiday("holiday_started", reason)
        self._tell("holiday_started_title", text[0], count=str(count), **text[1])

    def _goes_on(self) -> None:
        self.manager.log_holiday("holiday_started", "Everybody is still away")

    def _others(self) -> None:
        if self._not_expected():
            # Nobody of the ones before arrived: the hours of these decide, as for an absence that begins.
            self.away_done = self.early_done = False

    def _arrived(self) -> bool:
        if not self.expected and not self.early_done:
            return False
        self._not_expected()
        self.early_done = False
        return True

    def _remembers(self) -> bool:
        return super()._remembers() or bool(self.expected or self.early_done)

    def _forget(self) -> None:
        super()._forget()
        self._not_expected()
        self.early_done = False

    def _ends_early(self, known: bool, event: CalendarEvent | None, now: datetime) -> bool:
        if not self._on_the_way(known, event):
            return False
        devices = self.manager.on_holiday
        self._end("near", event, now)
        self.expected, self.expected_devices, self.early_done = now, list(devices), True
        return True

    def _goes_back(self, away: bool | None, now: datetime) -> bool:
        """Nobody arrived: the holiday goes on for the devices it had. Not for one that somebody woke in the meantime."""
        if not self.expected or away is not True or now - self.expected < ARRIVE:
            return False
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

    def _finish(self) -> int:
        count = len(self.manager.on_holiday)
        self.manager.finish_holiday()
        return count

    def _ended(self, why: str, count: int) -> None:
        reason = {
            "home": "Somebody is home",
            "near": "Somebody is on the way home",
            "event": "The event of the calendar is over",
        }[why]
        _LOGGER.info("Holiday mode ended by itself: %s (%d devices)", reason, count)
        self.manager.log_holiday("holiday_ended", reason)
        self._tell("holiday_ended_title", f"holiday_ended_{why}", count=str(count))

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
