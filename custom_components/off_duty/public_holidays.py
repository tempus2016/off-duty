"""Public holidays, such as Christmas: which days they are, for times that treat those in their own way.

Nothing to do with holiday mode (holidays.py), which is about somebody being away. In the code this is always
called "public holidays".

Off Duty has no list of its own and asks nobody on the internet. One setting says where they come from:

- **A calendar**. Every event in it counts, whatever its name: a day is a public holiday when an all-day event is
  on it, or an event with hours that takes up at least half of the day (from midnight to midnight where Home
  Assistant is). Known ahead: it is read for more than a year, every 15 minutes and when it changes. What it said
  stands for 25 hours while it cannot be read, as for any calendar.
- **A sensor of the Workday integration**. It knows one day: today. Public holidays are the days it calls no workday
  although their weekday is one, so it says nothing about a public holiday at the weekend. What it said of the days
  before is kept (`days`, in the store), because times that run past midnight belong to the day they begin on, and for
  the test on the past. It says so a moment after midnight: its answer counts for the day it was given on.

What `on` says of a day is yes, no or None for not known. Not known counts as an ordinary day, but only once the
source had five minutes to answer, after a start or, for the sensor, after midnight (`waiting`). Until then the
last answer of the condition stands: a restart on Christmas Day may not wake a whole office.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import date, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .calendars import CalendarEvents
from .const import CALENDAR_DOMAIN, CONF_PUBLIC_FROM, DOMAIN, WEEKDAYS
from .rules import UNSEEN, CalendarEvent, PublicDays

WORKDAY = "workday"
# The days a calendar is read for. Back far enough for the test on the past, and ahead for a rule that is looked at
# a year ahead with the longest stretch that may begin then.
BACK = timedelta(days=20)
AHEAD = timedelta(days=400)
REFRESH = timedelta(minutes=15)
# How long the last answer of a condition stands while the source did not say anything yet.
PATIENCE = timedelta(minutes=5)
# How many days are kept of what a sensor said.
KEPT_DAYS = 20

# Why something cannot be the source, as error keys.
PUBLIC_GONE = "public_holidays_gone"
PUBLIC_OWN = "public_holidays_own"
PUBLIC_WORKDAYS = "public_holidays_workdays"
PUBLIC_SENSOR = "public_holidays_sensor"


def refused_source(hass: HomeAssistant, entity_id: str) -> str | None:
    """Why public holidays cannot come from this entity, as an error key, or None."""
    entity = er.async_get(hass).async_get(entity_id)
    if hass.states.get(entity_id) is None and (entity is None or entity.disabled_by is not None):
        return PUBLIC_GONE
    platform = entity.platform if entity else None
    if entity_id.startswith(f"{CALENDAR_DOMAIN}."):
        # Off Duty's own shows what Off Duty does, and the one of Workday has an event on every day that is worked.
        return {DOMAIN: PUBLIC_OWN, WORKDAY: PUBLIC_WORKDAYS}.get(platform)
    if platform != WORKDAY:
        return PUBLIC_SENSOR
    state = hass.states.get(entity_id)
    # One that is unavailable now cannot be judged now.
    return PUBLIC_SENSOR if state and state.state not in UNSEEN and not _tells(state.attributes) else None


def _tells(attributes: Any) -> bool:
    """Whether a sensor of Workday tells public holidays apart: it is about today, and calls those no workdays."""
    excludes, workdays = attributes.get("excludes"), attributes.get("workdays")
    if not isinstance(excludes, list | tuple) or not isinstance(workdays, list | tuple):
        return False
    return "holiday" in excludes and attributes.get("days_offset", 0) == 0


def sensor_says(state: str, attributes: Any, day: date) -> bool | None:
    """Whether the day is a public holiday, by what a sensor of Workday says of that day. None for no answer.

    It says whether the day is a workday. A public holiday is a day that is none, although its weekday is one.
    """
    if state not in ("on", "off") or not _tells(attributes):
        return None
    weekday = WEEKDAYS[day.weekday()]
    return state == "off" and weekday in attributes["workdays"] and weekday not in attributes["excludes"]


def days_of(events: list[CalendarEvent], first: date, last: date) -> frozenset[date]:
    """The days from `first` to `last` that an event takes up, or at least half of one."""
    found: set[date] = set()
    for event in events:
        start, end = event.start, event.end
        if event.all_day and end <= start:
            # Some calendars end an event of one day on that same day.
            end = dt_util.as_utc(dt_util.start_of_local_day(dt_util.as_local(start).date() + timedelta(days=1)))
        day, until = max(first, dt_util.as_local(start).date()), min(last, dt_util.as_local(end).date())
        while day <= until:
            low = dt_util.as_utc(dt_util.start_of_local_day(day))
            # Not always 24 hours: the clock may change.
            high = dt_util.as_utc(dt_util.start_of_local_day(day + timedelta(days=1)))
            if (min(end, high) - max(start, low)) * 2 >= high - low:
                found.add(day)
            day += timedelta(days=1)
    return frozenset(found)


class PublicHolidays:
    """Knows which days are public holidays, as far as the source in the settings says."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, changed: Callable[[], None]) -> None:
        self.hass = hass
        self._entry = entry
        self._events = CalendarEvents(hass, entry, changed, back=BACK, ahead=AHEAD, refresh=REFRESH)
        # What the sensor said, day by day, and which sensor that was.
        self._said: dict[date, bool] = {}
        self._said_by = ""
        # Of the calendar: its events as they were read, and the days they take up.
        self._read: tuple[list[CalendarEvent], date, date, frozenset[date]] | None = None
        # Since when an answer is waited for: the first look after Home Assistant started.
        self._since: datetime | None = None
        # Since when the source is not in Home Assistant, or disabled.
        self._gone_since: datetime | None = None

    @property
    def source(self) -> str:
        """The entity the public holidays come from, or "" for none."""
        return str(self._entry.options.get(CONF_PUBLIC_FROM) or "")

    @property
    def is_calendar(self) -> bool:
        return self.source.startswith(f"{CALENDAR_DOMAIN}.")

    # ------------------------------------------------------------------ the store

    def restore(self, saved: Any) -> None:
        saved = saved if isinstance(saved, dict) else {}
        days = saved.get("days")
        self._said_by = str(saved.get("source") or "")
        for text, said in (days if isinstance(days, dict) else {}).items():
            if (day := dt_util.parse_date(str(text))) and isinstance(said, bool):
                self._said[day] = said

    def saved(self) -> dict[str, Any] | None:
        """What to keep. Nothing for a calendar, which is read again."""
        if not self._said:
            return None
        return {"source": self._said_by, "days": {day.isoformat(): said for day, said in sorted(self._said.items())}}

    @callback
    def renamed(self, old: str, new: str) -> bool:
        """The sensor got another id: what it said stays."""
        if self._said_by != old:
            return False
        self._said_by = new
        return True

    # ------------------------------------------------------------------ looking

    @callback
    def stale(self, entity_id: str) -> None:
        if entity_id == self.source:
            self._events.stale(entity_id)

    @callback
    def look(self, now: datetime, started: bool) -> bool:
        """Read what is due. Returns True when there is something new to save."""
        source, today = self.source, dt_util.as_local(now).date()
        if started and self._since is None:
            self._since = now
        # Also before the start: a calendar that is there already is read then, and nothing is judged yet.
        self._events.refresh({source} if self.is_calendar else set(), now)
        if self.is_calendar and (events := self._events.events(source, now)) is not None:
            if self._read is None or self._read[0] is not events or self._read[1] != today - BACK:
                first, last = today - BACK, today + AHEAD - timedelta(days=1)
                self._read = (events, first, last, days_of(events, first, last))
        else:
            # Nothing was read, or that was more than a day ago.
            self._read = None
        entity = er.async_get(self.hass).async_get(source) if source else None
        state = self.hass.states.get(source) if source else None
        if source and state is None and (entity is None or entity.disabled_by is not None):
            self._gone_since = self._gone_since or now
        else:
            self._gone_since = None
        if self._is_gone(now):
            self._read = None
        before = self._said_by, dict(self._said)
        if self._said_by != source or self.is_calendar:
            self._said, self._said_by = {}, "" if self.is_calendar else source
        if state is not None and not self.is_calendar and dt_util.as_local(state.last_reported).date() == today:
            # Said on this very day. A moment after midnight it still says what yesterday was.
            if (said := sensor_says(state.state, state.attributes, today)) is not None:
                self._said[today] = said
        if self._is_gone(now):
            self._said.pop(today, None)
        self._said = {day: said for day, said in self._said.items() if today - day <= timedelta(days=KEPT_DAYS)}
        return before != (self._said_by, self._said) and bool(self._said or before[1])

    def _is_gone(self, now: datetime) -> bool:
        return self._gone_since is not None and now - self._gone_since >= PATIENCE

    # ------------------------------------------------------------------ the answers

    def on(self, day: date) -> bool | None:
        """Whether this day is a public holiday, or None when the source does not say."""
        return days(day) if (days := self.days) else None

    @property
    def days(self) -> PublicDays | None:
        """The same for the rules, as it is known at this moment, so that a thread can use it.

        None without a source: then every day is an ordinary one, and that is certain.
        """
        if not self.source:
            return None
        if self.is_calendar:
            if self._read is None:
                return lambda day: None
            _, first, last, found = self._read
            return lambda day: day in found if first <= day <= last else None
        said = dict(self._said) if self._said_by == self.source else {}
        return said.get

    def waiting(self, now: datetime) -> bool:
        """Whether the source may still say what today is: then nothing is judged yet, and the last answer stands."""
        if not self.source or self.on(dt_util.as_local(now).date()) is not None:
            return False
        if self._since is None:
            return True
        midnight = dt_util.as_utc(dt_util.start_of_local_day(dt_util.as_local(now).date()))
        return now - max(self._since, midnight) < PATIENCE

    def unknown(self, now: datetime) -> bool:
        """Whether nobody says what today is: every day is an ordinary one, and the rules that ask are pointed out."""
        return not self.waiting(now) and (not self.source or self.on(dt_util.as_local(now).date()) is None)

    def snapshot(self) -> dict[str, Any]:
        """For the settings and the rule editor. Days that nobody can tell anything about are None."""
        now = dt_util.utcnow()
        today = dt_util.as_local(now).date()
        coming = sorted(day for day in self._read[3] if day > today) if self._read else []
        return {
            "from": self.source,
            # Whether days to come are known as well.
            "ahead": self.is_calendar,
            "today": self.on(today),
            "yesterday": self.on(today - timedelta(days=1)),
            "next": coming[0].isoformat() if coming else None,
            "waiting": self.waiting(now),
        }
