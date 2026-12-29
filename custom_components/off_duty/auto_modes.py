"""A mode that starts and ends by itself: a second home while nobody is there, a workshop during the events of a calendar.

When it starts and ends is worked out as for holiday mode, in by_itself.py. Here is what that means for a mode: its switch
goes on or off, there is a line in the log, and a message unless somebody turned that off for this mode.

- A mode that somebody turned on is theirs: only they end it. One that somebody turned off does not start again until the
  persons were there once, or with the next event.
- Its settings are in the options (`auto` of the mode), and what it remembers is in the store (key `modes_auto`, only there
  when a mode has something to remember). An Off Duty from before this leaves the mode to its switch.
- WHO IS WHERE IS PRIVATE. The log and the message have the name of the mode, and that it started or ended by itself. Not
  why, because that says where somebody is. Only an administrator sees that, in the panel.
- What says who is there must stay loaded: when Off Duty unloaded the integration of a phone or of the calendar, nobody
  would end the mode. `sources` is for that.
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback

from .alerts import async_notify, message_text
from .by_itself import ByItself
from .const import CONF_HOLIDAY_CALENDAR, CONF_HOLIDAY_PERSONS, CONF_PERSON
from .devices import away_people
from .holidays import refused_holiday
from .modes import Mode, renamed_auto

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

TAG = "off_duty_mode"

# Why a mode cannot start by itself like this, as an error key. The others are those of holiday mode.
MODE_ZONE_GONE = "mode_zone_gone"


def wanted_auto(auto: dict[str, Any] | None) -> dict[str, Any] | None:
    """What is kept of how a mode starts by itself: nothing when neither way is on."""
    return auto if auto and (auto["away"] or auto["calendar"]) else None


def refused_auto(hass: HomeAssistant, auto: dict[str, Any]) -> str | None:
    """Why a mode cannot start by itself like this, or None. What is not used is not looked at."""
    if auto["away"] and hass.states.get(auto["zone"]) is None:
        return MODE_ZONE_GONE
    persons = auto["persons"] if auto["away"] or auto["end_home"] else []
    return refused_holiday(hass, {CONF_HOLIDAY_CALENDAR: auto["calendar"], CONF_HOLIDAY_PERSONS: persons})


class AutoMode(ByItself):
    """One mode that starts and ends by itself."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, mode: Mode, auto: dict[str, Any]) -> None:
        super().__init__(hass, manager)
        self.mode = mode
        self.set(auto)

    def set(self, auto: dict[str, Any]) -> None:
        self.auto = auto
        self.away_on, self.hours, self.end_home = auto["away"], auto["hours"], auto["end_home"]
        self.persons, self.zone = auto["persons"], auto["zone"]
        self.calendar, self.word = auto["calendar"], auto["word"]

    def renamed(self, old: str, new: str) -> bool:
        """An entity got another id. The hours go on: it is the same person, and the same zone."""
        if (auto := renamed_auto(self.auto, old, new)) == self.auto:
            return False
        same = self.away_who == self._who()
        self.set(auto)
        if same:
            self.away_who = self._who()
        return True

    def _who(self) -> list[str]:
        """Away from another zone is another absence."""
        return [self.zone, *super()._who()]

    def _running(self) -> bool:
        return self.mode.id in self.manager.modes.on

    def _begin(self) -> bool:
        if not self.manager.mode_devices(self.mode):
            return False
        self.manager.mode_turned(self.mode, True, by_itself=True)
        return True

    def _finish(self) -> int:
        count = len(self.manager.mode_devices(self.mode))
        self.manager.mode_turned(self.mode, False, by_itself=True)
        return count

    def _started(self) -> None:
        _LOGGER.info("A mode started by itself")
        self._tell(True, len(self.manager.mode_devices(self.mode)))

    def _ended(self, why: str, count: int) -> None:
        _LOGGER.info("A mode ended by itself")
        self._tell(False, count)

    def _tell(self, started: bool, count: int) -> None:
        alerts = self.manager.alerts
        if self.auto["tell"] and alerts.notify and not alerts.mode_waits(self.mode.id, started):
            self.hass.async_create_task(self._send("started" if started else "ended", count), "off_duty mode")

    async def _send(self, what: str, count: int) -> None:
        try:
            title = await message_text(self.hass, f"mode_{what}_title", name=self.mode.name)
            message = await message_text(self.hass, f"mode_{what}", count=str(count))
        except Exception as err:  # noqa: BLE001 - a text that cannot be made must not stop Off Duty
            _LOGGER.warning("Could not write the notification about a mode: %s", err)
            return
        for target in self.manager.alerts.notify:
            try:
                await async_notify(self.hass, target, title, message, f"{TAG}_{self.mode.id}")
            except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
                _LOGGER.warning("Could not send the notification about a mode to %s: %s", target, err)
                self.manager.log_holiday("notify_failed", f"{target}: {err}")

    def snapshot(self) -> dict[str, Any]:
        """For an administrator: the settings, and what started it when it did so by itself."""
        return {**self.auto, "by": self.by, "since": self.since.isoformat() if self.since else None}


class AutoModes:
    """All modes that start and end by themselves, by the id of the mode."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.all = {mode.id: AutoMode(hass, manager, mode, mode.auto) for mode in manager.modes.all if mode.auto}
        # Of a deleted mode that is put back: this manager writes it to the store, and the next one has the mode.
        self._returning: dict[str, dict[str, Any]] = {}

    def restore(self, stored: Any) -> None:
        for mode_id, saved in stored.items() if isinstance(stored, dict) else ():
            if mode_id in self.all:
                self.all[mode_id].restore(saved)

    def saved(self) -> dict[str, dict[str, Any]]:
        return {mode_id: one.saved() for mode_id, one in self.all.items()} | self._returning

    def bring_back(self, mode_id: str, saved: dict[str, Any] | None) -> None:
        if saved:
            self._returning[mode_id] = saved

    @callback
    def look(self, now: datetime) -> bool:
        """Start and end them when it is time. In each pass, before the devices. True: something has to be kept."""
        # A list and not `any`: each of them has to be looked at.
        return any([one.look(now) for one in self.all.values()])

    @callback
    def by_hand(self, mode_id: str, now: datetime) -> None:
        if mode_id in self.all:
            self.all[mode_id].by_hand(now)

    def renamed(self, old: str, new: str) -> bool:
        return any([one.renamed(old, new) for one in self.all.values()])

    def entities(self) -> set[str]:
        return {entity_id for one in self.all.values() for entity_id in one.entities()}

    def calendars(self) -> set[str]:
        return {one.calendar for one in self.all.values() if one.calendar}

    def sources(self) -> set[str]:
        """The entities that say who is there: the calendars, the persons, and the trackers of these persons."""
        found = self.entities()
        for person in [entity_id for entity_id in found if entity_id not in self.calendars()]:
            for state in away_people(self.hass, {CONF_PERSON: person}):
                found.update(str(tracker) for tracker in state.attributes.get("device_trackers") or [])
        return found

    def snapshot(self, mode_id: str) -> dict[str, Any]:
        """What is added to a mode for an administrator: nothing for one that only has its switch."""
        return {"auto": self.all[mode_id].snapshot()} if mode_id in self.all else {}
