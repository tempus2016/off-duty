"""A calendar of the off duty hours and dates that are planned, for every device together.

Read-only, and worked out when somebody asks: nothing is kept. It shows what the rules will do going by the
clock, the dates, the sunsets and the calendars they read. See planned.py for what is left out and why.

Its state is on during a planned stretch, with the current or the next one in its attributes. That one is
worked out when Off Duty starts (every change of a rule starts it again), when the stretch ends, and once
an hour for what changed outside Off Duty: an event in a calendar a rule reads, the clock. And at once when
somebody plans a time or takes it back (planned_off.py).
"""

from __future__ import annotations

import logging
from dataclasses import replace
from datetime import datetime, timedelta

from homeassistant.components.calendar import CalendarEntity, CalendarEvent
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.entity_platform import AddConfigEntryEntitiesCallback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.helpers.start import async_at_started
from homeassistant.util import dt as dt_util

from . import OffDutyConfigEntry
from .calendars import async_fetch
from .devices import device_name
from .entity import OffDutyEntity
from .manager import OffDutyManager
from .planned import (
    MAX_DAYS,
    MAX_SOURCE_EVENTS,
    PAD,
    PAD_DATES,
    Device,
    Stretch,
    calendars_of,
    seasonal,
    stretches,
    sunny,
)
from .reached import gone_targets
from .rules import Planned
from .sun import SunEvents, sun_events
from .trial import on_trial

_LOGGER = logging.getLogger(__name__)

# How far the current or next stretch is looked for. A week has every weekday; only dates need the year.
NEXT_DAYS = 9
# How old the current or next stretch may get before it is worked out again.
REFRESH = timedelta(hours=1)


async def async_setup_entry(
    hass: HomeAssistant, entry: OffDutyConfigEntry, async_add_entities: AddConfigEntryEntitiesCallback
) -> None:
    async_add_entities([OffDutyCalendar(entry.runtime_data)])


def _can_be_shown(stretch: Stretch) -> bool:
    """False for one that ends as the clock goes back: from 01:30 to 01:00, half an hour later.

    Home Assistant compares what the clock says and refuses such an event, and with it the whole calendar.
    """
    return stretch.all_day or stretch.end.replace(tzinfo=None) > stretch.start.replace(tzinfo=None)


def _as_event(stretch: Stretch) -> CalendarEvent:
    return CalendarEvent(
        start=stretch.start,
        end=stretch.end,
        summary=stretch.summary,
        description=stretch.description,
        uid=stretch.uid,
    )


def _as_events(*args) -> list[CalendarEvent]:
    """In the executor: a month of 200 devices is thousands of events, each checked by Home Assistant."""
    return [_as_event(stretch) for stretch in stretches(*args) if _can_be_shown(stretch)]


class OffDutyCalendar(OffDutyEntity, CalendarEntity):
    """The planned off duty hours and dates of all devices."""

    # Named as its device: "Off Duty".
    _attr_name = None
    _attr_icon = "mdi:calendar-clock"

    def __init__(self, manager: OffDutyManager) -> None:
        super().__init__(manager)
        self._attr_unique_id = f"{manager.entry.entry_id}_calendar"
        # The same id in every language of Home Assistant, so that examples and dashboards can be shared.
        self.entity_id = "calendar.off_duty"
        self._event: CalendarEvent | None = None
        self._timer: CALLBACK_TYPE | None = None
        self._working = False
        self._gone = False
        # The times planned once that the state goes by, or None before it was first worked out.
        self._once: list[tuple] | None = None
        self._sun: tuple[tuple, SunEvents] | None = None

    @property
    def event(self) -> CalendarEvent | None:
        return self._event

    async def async_added_to_hass(self) -> None:
        await super().async_added_to_hass()
        # Not before Home Assistant has started: the calendars the rules read are not there yet.
        self.async_on_remove(async_at_started(self.hass, self._started))

    async def async_will_remove_from_hass(self) -> None:
        self._gone = True
        if self._timer:
            self._timer()
            self._timer = None
        await super().async_will_remove_from_hass()

    @callback
    def _updated(self) -> None:
        """What a device does changes nothing in what its rule plans. Somebody can plan a time, or take it back."""
        if self._once is not None and self._once != self._planned_once():
            if self._timer:
                self._timer()
            self._due(dt_util.utcnow())

    def _planned_once(self) -> list[tuple]:
        return [
            (state.device_id, one.start, one.end) for state in self.manager.devices.values() for one in state.planned
        ]

    async def _started(self, hass: HomeAssistant) -> None:
        await self._async_refresh()

    @callback
    def _due(self, now: datetime) -> None:
        self._timer = None
        self.manager.entry.async_create_background_task(self.hass, self._async_refresh(), "off_duty calendar")

    async def _async_refresh(self) -> None:
        """Work out the current or next stretch, and plan when to do so again."""
        if self._working or self._gone:
            return
        self._working = True
        now = dt_util.utcnow()
        self._once = self._planned_once()
        try:
            found = await self._async_stretches(now, now + timedelta(days=NEXT_DAYS))
            if not found:
                # A season that begins later this year, or a pattern of weeks.
                found = await self._async_stretches(now, now + PAD_DATES, seasons=True)
            if not found and self._once:
                # Only what is planned once can be further away than that.
                found = await self._async_stretches(now, now + 2 * PAD_DATES, seasons=True)
            first = next((stretch for stretch in found if stretch.high > now and _can_be_shown(stretch)), None)
            event = _as_event(first) if first else None
        except Exception:  # noqa: BLE001 - never without a next try
            _LOGGER.exception("Could not work out the next off duty time")
            first = event = None
        finally:
            self._working = False
        if self._gone:
            return
        if self._once != self._planned_once():
            # Somebody planned a time while this was worked out.
            await self._async_refresh()
            return
        self._event = event
        self.async_write_ha_state()
        again = now + REFRESH
        if first and now < first.high < again:
            again = first.high
        if self._timer:
            self._timer()
        self._timer = async_track_point_in_utc_time(self.hass, self._due, again)

    def _sun_events(self, start: datetime, days: int) -> SunEvents:
        """The sunsets and sunrises of the days asked. Asked again for the same days, they are not worked out twice."""
        config = self.hass.config
        key = (dt_util.as_local(start).date(), days, config.latitude, config.longitude, config.elevation)
        if self._sun is None or self._sun[0] != key:
            self._sun = (key, sun_events(self.hass, start, days))
        return self._sun[1]

    async def _async_prepare(self, start: datetime, end: datetime, seasons: bool = False) -> tuple | None:
        """What `stretches` needs for these days, or None when no device has a rule to look ahead for."""
        devices = [
            # A rule on trial unloads nothing. What is planned once does, also for such a device.
            Device(state.device_id, state.name, None if on_trial(state.rule) else state.rule, tuple(state.planned))
            for state in self.manager.devices.values()
            # A device that must stay on is never off duty.
            if not state.must_stay_on
        ]
        if seasons:
            devices = [d if d.rule and seasonal(d.rule) else replace(d, rule=None) for d in devices]
        devices = [d for d in devices if d.rule or d.planned]
        if not devices:
            return None
        zone = dt_util.get_default_time_zone()
        sun: SunEvents = ([], [])
        rules = [device.rule for device in devices if device.rule]
        if any(sunny(rule) for rule in rules):
            sun = self._sun_events(start - PAD, (end - start).days + 2 * PAD.days + 2)
        planned: Planned = {}
        names = {state.device_id: state.name for state in self.manager.devices.values()}
        for entity_id in sorted(set().union(*(calendars_of(rule) for rule in rules))):
            if entity_id == self.entity_id:
                # Refused when a rule is saved. From edited storage it would ask itself for ever.
                continue
            if (state := self.hass.states.get(entity_id)) is not None:
                names[entity_id] = state.name
            try:
                events = await async_fetch(self.hass, entity_id, start - PAD, end + PAD)
            except Exception as err:  # noqa: BLE001 - whatever a calendar raises: its rule is then not known ahead
                _LOGGER.debug("Could not read the events of %s: %s", entity_id, err)
                continue
            if len(events) <= MAX_SOURCE_EVENTS:
                planned[entity_id] = events
        for state in self.hass.states.async_all("person"):
            names[state.entity_id] = state.name
        registry = dr.async_get(self.hass)
        for device_id in {other for rule in rules for other in gone_targets(rule)}:
            # An access point needs no rule of its own.
            if device := registry.async_get(device_id):
                names[device_id] = device_name(device)
        for area in ar.async_get(self.hass).async_list_areas():
            names[f"room:{area.id}"] = area.name
        return devices, start, end, zone, sun, planned, names, self.manager.public_holidays.days

    async def _async_stretches(self, start: datetime, end: datetime, seasons: bool = False) -> list[Stretch]:
        args = await self._async_prepare(start, end, seasons)
        return await self.hass.async_add_executor_job(stretches, *args) if args else []

    async def async_get_events(
        self, hass: HomeAssistant, start_date: datetime, end_date: datetime
    ) -> list[CalendarEvent]:
        """The planned stretches that touch these days. More than MAX_DAYS are never looked at in one go."""
        start = dt_util.as_utc(start_date)
        end = min(dt_util.as_utc(end_date), start + timedelta(days=MAX_DAYS))
        if end <= start:
            return []
        args = await self._async_prepare(start, end)
        return await hass.async_add_executor_job(_as_events, *args) if args else []
