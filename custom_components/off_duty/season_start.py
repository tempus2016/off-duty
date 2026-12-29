"""A look ahead before a season ends: will the device start when it comes back?

A device that was off duty all winter comes back on 1 April, and only then it shows that its login has expired. Some
days before that (`season_check` in the settings, 7 unless somebody changes it, 0 turns it off) Off Duty looks at what
it knows, and says what needs a look. When nothing does, it says nothing.

ONLY A SEASON THAT ENDS FOR SURE. A season is what it is for the checklist: `LASTS` in checklist.py, ten days or more,
and a wake for a look is no end of it (`Season`). Its end has to be certain: by the dates, the clock and the calendars
of the rule, or because somebody set the device off duty until a date. Nobody knows when a plug goes on again, or when a
device that is lent out comes home. The same parts as for "Coming up" say so: `rules.both_ways` and `coming.walk`.

ONLY WHAT IS KNOWN. The integration is not loaded for this, and nobody is asked anything. So there are few things it can
say, each kept from before or plain to see now (`look`):

- The integration asked to sign in again when it was last loaded, or it asks now. Kept at each unload (`noted`), because
  Home Assistant forgets such a question when it restarts. An integration that did not start says nothing about that: a
  device without power looks the same.
- Somebody disabled the integration.
- The battery was at `LOW` percent or less when the device was unloaded, or a sensor said that it was low. And when the
  rule reminds of the battery (charge.py) and that reminder is open.
- An entity of the rule is gone, disabled, or unavailable for a day: `health` of the device. And the switch a wake turns
  on (`wake_switch`), which nothing else tells of.

ONCE. One message for all devices of that moment, at `HOUR` at home or later, and only one for each season of a device.
What comes up after that is only in the overview. Whoever presses "Done" there does not see it again this season.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .charge import CHARGE, HOUR
from .checklist import LASTS, Season, async_ahead
from .coming import device_of, walk
from .const import CONF_WAKE_SWITCH
from .health import battery
from .rule_health import ENTITY_DISABLED, ENTITY_GONE, ENTITY_UNAVAILABLE

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

DEFAULT_DAYS = 7
MAX_DAYS = 30
# A battery at this many percent or less is one to look at.
LOW = 20.0
# Not right after it went: whoever put it away knows how it was.
AWAY_FOR = timedelta(days=1)
# How often it is worked out again when the device is back.
ASK_EVERY = timedelta(hours=1)

# What needs a look, beside the problems of an entity (rule_health.py), which have the entity with them.
LOGIN, OFF, BATTERY, BATTERY_LOW, CHARGING = "login", "disabled", "battery", "battery_low", "charge"
ENTITY_KINDS = (ENTITY_GONE, ENTITY_DISABLED, ENTITY_UNAVAILABLE)


@dataclass
class SeasonStart:
    """What is known about the next start of one device."""

    # Its integration asked to sign in again when it was last loaded.
    login: bool = False
    # Its battery when it was last unloaded: the level, and whether a sensor said that it is low.
    battery: float | None = None
    low: bool = False
    # There was something to look at, it was in a message, and somebody said "Done". Until the season ends.
    found: bool = False
    told: bool = False
    done: bool = False
    # When it comes back, if that is certain. Worked out once an hour, and never stored.
    back: datetime | None = None
    asked: datetime | None = None
    asked_for: Any = field(default=None, repr=False)

    def noted(self, hass: HomeAssistant, entry: ConfigEntry, device_id: str, first: bool) -> None:
        """Its integration is about to be unloaded: keep what cannot be read after that.

        `first`: for the first time in this season. Later, such as after a restart, a battery that says nothing yet does
        not take away what it said before.
        """
        if asks_to_sign_in(hass, entry):
            self.login = True
        elif entry.state is ConfigEntryState.LOADED:
            self.login = False
        read = battery(hass, device_id)
        if first or read.level is not None or read.low or read.complete:
            self.battery, self.low = read.level, read.low

    def over(self) -> bool:
        """The season is over: the next one begins without what was said in this one. True when that changed something."""
        changed = self.found or self.told or self.done
        self.found = self.told = self.done = False
        self.back = self.asked = self.asked_for = None
        return changed

    def saved(self) -> dict[str, Any]:
        """For the store. Empty for most devices."""
        found = {
            "login": self.login,
            "battery": self.battery,
            "low": self.low,
            "found": self.found,
            "told": self.told,
            "done": self.done,
        }
        return {key: value for key, value in found.items() if value is not None and value is not False}

    @classmethod
    def restored(cls, saved: Any) -> SeasonStart:
        """From what `saved` returned. Anything else knows nothing."""
        if not isinstance(saved, dict):
            return cls()
        level = saved.get("battery")
        fits = isinstance(level, int | float) and not isinstance(level, bool) and 0 <= level <= 100
        yes = {key: saved.get(key) is True for key in ("login", "low", "found", "told", "done")}
        return cls(battery=float(level) if fits else None, **yes)


def asks_to_sign_in(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    return any(entry.async_get_active_flows(hass, {SOURCE_REAUTH}))


async def async_back(
    hass: HomeAssistant, manager: OffDutyManager, state: DeviceState, now: datetime, days: int
) -> datetime | None:
    """When this device comes back, if that is certain and within these days. None: later, or nobody knows."""
    zone = dt_util.get_default_time_zone()
    # The whole of the last day: the message comes at an hour of its own, not at the hour the device is back.
    end = datetime.combine(dt_util.as_local(now).date() + timedelta(days=days + 1), time(0), tzinfo=zone)
    until = dt_util.as_utc(end) + timedelta(seconds=1)
    device = await async_ahead(hass, manager, device_of(manager, state, zone), now, until)
    if device is None:
        return None
    # As it would be without a pause: the device is as off as it was.
    step = next((step for step in walk(device, now, until, zone) if step.would is not True), None)
    return step.at if step and step.would is False and step.at > now else None


def is_time(season: Season, back: datetime | None, now: datetime, days: int) -> bool:
    """Whether to look at a device that comes back then: its season is long enough, and the days before it have come."""
    if back is None or season.since is None or back - season.since < LASTS or now - season.since < AWAY_FOR:
        return False
    day = dt_util.as_local(back).date() - timedelta(days=days)
    return now >= datetime.combine(day, time(HOUR), tzinfo=dt_util.get_default_time_zone())


def look(hass: HomeAssistant, manager: OffDutyManager, state: DeviceState, now: datetime) -> list[dict[str, Any]]:
    """What needs a look before this device is back: each a kind, with the entity or the level it is about."""
    found: list[dict[str, Any]] = []
    start = state.season_start
    entry = hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
    if entry and entry.disabled_by is not None:
        found.append({"key": OFF})
    if start.login or (entry and asks_to_sign_in(hass, entry)):
        found.append({"key": LOGIN})
    wrong = [(problem.key, problem.entity) for problem in state.health if problem.key in ENTITY_KINDS]
    if (switch := state.rule.get(CONF_WAKE_SWITCH)) and (problem := manager.entity_problem(state, switch, now)):
        wrong.append((problem[0], switch))
    found += [{"key": key, "entity": entity} for key, entity in dict.fromkeys(wrong)]
    read = battery(hass, state.device_id)
    # One that is only marked can still say how it is.
    live = read.level is not None or read.low or read.complete
    level, low = (read.level, read.low) if live else (start.battery, start.low)
    charge = state.reminders.get(CHARGE)
    if level is not None and level <= LOW:
        found.append({"key": BATTERY, "level": round(level)})
    elif low:
        found.append({"key": BATTERY_LOW})
    elif charge is not None and charge.due:
        found.append({"key": CHARGING})
    return found
