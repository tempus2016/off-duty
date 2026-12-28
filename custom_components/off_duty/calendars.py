"""The events of calendars, for a calendar rule that only counts events with a certain word.

The state of a calendar entity says that an event is going on, but only shows one event, and events can
overlap. So for a word the events themselves are needed. They are read with the calendar's own action, kept,
and looked at against the clock: asking the calendar on every pass would be a request to somebody's server
every 15 seconds.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import CALENDAR_DOMAIN
from .rules import UNSEEN, CalendarEvent

_LOGGER = logging.getLogger(__name__)

# How old the events of a calendar may get. A change of the calendar's own state reads them again at once.
REFRESH = timedelta(minutes=5)
# How far ahead events are read, and so how long they are trusted while the calendar cannot be read.
AHEAD = timedelta(hours=25)
# What the rule editor shows the next event from.
EDITOR_DAYS = 30
EDITOR_EVENTS = 500


def _moment(value: Any) -> tuple[datetime, bool] | None:
    """A start or end as the calendar action gives it: a date and time, or only a date for an all-day event."""
    if isinstance(value, datetime):
        return dt_util.as_utc(value), False
    if isinstance(value, date):
        return dt_util.as_utc(dt_util.start_of_local_day(value)), True
    # A date first: read as a date and time, "2026-12-24" would be midnight of an event with hours.
    text = str(value)
    if "T" not in text and (day := dt_util.parse_date(text)) is not None:
        return dt_util.as_utc(dt_util.start_of_local_day(day)), True
    if (at := dt_util.parse_datetime(text)) is not None:
        return dt_util.as_utc(at), False
    return None


async def async_fetch(hass: HomeAssistant, entity_id: str, start: datetime, end: datetime) -> list[CalendarEvent]:
    """The events of a calendar that are going on at some moment from `start` up to `end`, oldest first.

    Raises whatever the calendar raises when it cannot be read.
    """
    answer = await hass.services.async_call(
        CALENDAR_DOMAIN,
        "get_events",
        {"entity_id": entity_id, "start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
        blocking=True,
        return_response=True,
    )
    events: list[CalendarEvent] = []
    for event in ((answer or {}).get(entity_id) or {}).get("events", []):
        first, last = _moment(event.get("start")), _moment(event.get("end"))
        if first and last:
            events.append(CalendarEvent(first[0], last[0], str(event.get("summary") or ""), first[1]))
    return sorted(events, key=lambda event: (event.start, event.end))


class CalendarEvents:
    """Keeps the coming events of the calendars that rules with a word look at."""

    def __init__(
        self,
        hass: HomeAssistant,
        entry: ConfigEntry,
        changed: Callable[[], None],
        *,
        back: timedelta = timedelta(0),
        ahead: timedelta = AHEAD,
        refresh: timedelta = REFRESH,
    ) -> None:
        """`back` and `ahead` are the days that are read, and `refresh` how often.

        However far ahead that is, what was read is trusted for AHEAD.
        """
        self.hass = hass
        self._span = back, ahead
        self._every = refresh
        self._entry = entry
        self._changed = changed
        self._known: dict[str, tuple[datetime, list[CalendarEvent]]] = {}  # entity id -> (read up to, events)
        self._tried: dict[str, datetime] = {}
        self._stale: set[str] = set()
        self._reading: set[str] = set()

    @callback
    def stale(self, entity_id: str) -> None:
        """The calendar changed: read its events again on the next pass."""
        self._stale.add(entity_id)

    def events(self, entity_id: str, now: datetime) -> list[CalendarEvent] | None:
        """The events of this calendar, or None while they are not known for this moment."""
        until, events = self._known.get(entity_id, (now, []))
        return events if now < until else None

    @callback
    def refresh(self, wanted: set[str], now: datetime) -> None:
        """Read the events of these calendars where that is due. Does not wait for the answer."""
        for known in (self._known, self._tried):
            for entity_id in set(known) - wanted:
                known.pop(entity_id)
        self._stale &= wanted
        for entity_id in wanted - self._reading:
            state = self.hass.states.get(entity_id)
            if state is None or state.state in UNSEEN:
                continue
            tried = self._tried.get(entity_id)
            if tried is None or entity_id in self._stale or now - tried >= self._every:
                self._tried[entity_id] = now
                self._stale.discard(entity_id)
                self._reading.add(entity_id)
                # Not awaited: a calendar that is slow to answer must not hold up the other devices.
                self._entry.async_create_background_task(
                    self.hass, self._read(entity_id, now), f"off_duty calendar {entity_id}"
                )

    async def _read(self, entity_id: str, now: datetime) -> None:
        try:
            back, ahead = self._span
            events = await async_fetch(self.hass, entity_id, now - back, now + ahead)
        except Exception as err:  # noqa: BLE001 - whatever a calendar raises: the events it gave before stand
            _LOGGER.debug("Could not read the events of %s: %s", entity_id, err)
            return
        finally:
            self._reading.discard(entity_id)
        old = self._known.get(entity_id)
        self._known[entity_id] = (now + AHEAD, events)
        if old is None or old[1] != events:
            self._changed()

    async def async_ahead(self, entity_ids: list[str], now: datetime) -> dict[str, list[dict[str, Any]]]:
        """The events of the coming weeks, for the rule editor. A calendar that cannot be read is left out."""
        found: dict[str, list[dict[str, Any]]] = {}
        for entity_id in entity_ids:
            try:
                events = await async_fetch(self.hass, entity_id, now, now + timedelta(days=EDITOR_DAYS))
            except Exception as err:  # noqa: BLE001
                _LOGGER.debug("Could not read the events of %s: %s", entity_id, err)
                continue
            found[entity_id] = [
                {
                    "start": event.start.isoformat(),
                    "end": event.end.isoformat(),
                    "summary": event.summary,
                    "all_day": event.all_day,
                }
                for event in events[:EDITOR_EVENTS]
            ]
        return found
