"""Sunsets and sunrises for the sun rule with offsets, from Home Assistant's own sun helper."""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.const import SUN_EVENT_SUNRISE, SUN_EVENT_SUNSET
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util

type SunEvents = tuple[list[datetime], list[datetime]]


@callback
def sun_events(hass: HomeAssistant, now: datetime, ahead: int = 2, back: int = 2) -> SunEvents:
    """The sunsets and the sunrises from `back` days before `now` to `ahead` days after, in UTC, oldest first.

    A day on which the sun does not set or does not rise has none, so near the poles a list can be empty.
    """
    today = dt_util.as_local(now).date()
    days = [today + timedelta(days=offset) for offset in range(-back, ahead + 1)]

    def times(event: str) -> list[datetime]:
        return sorted({at for day in days if (at := get_astral_event_date(hass, event, day)) is not None})

    return times(SUN_EVENT_SUNSET), times(SUN_EVENT_SUNRISE)


@callback
def sun_every_day(hass: HomeAssistant, now: datetime, ahead: int, back: int) -> SunEvents:
    """The same for a long time, or nothing at all where the sun does not go down or come up on one of those days.

    What a rule with the sun does there is then not known ahead.
    """
    found = sun_events(hass, now, ahead, back)
    return ([], []) if any(len(events) != ahead + back + 1 for events in found) else found


class SunTimes:
    """Works the sunsets and sunrises out once a day, not on every tick."""

    def __init__(self, hass: HomeAssistant, ahead: int = 2) -> None:
        """`ahead`: how many days after today."""
        self.hass = hass
        self._ahead = ahead
        self._for: tuple | None = None
        self._events: SunEvents = ([], [])

    @callback
    def events(self, now: datetime) -> SunEvents:
        config = self.hass.config
        key = (dt_util.as_local(now).date(), config.latitude, config.longitude, config.elevation, config.time_zone)
        if key != self._for:
            self._for, self._events = key, sun_events(self.hass, now, self._ahead)
        return self._events
