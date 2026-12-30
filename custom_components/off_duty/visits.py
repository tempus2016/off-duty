"""A short visit to an integration that is unloaded: loaded for a minute at night, and unloaded again.

This is the only time Off Duty loads something by itself for a device that stays off duty. A rule asks for it, for two
reasons that share everything here:

- `keep_login`: many cloud integrations have a login that expires when nobody uses it for some weeks. So after that many
  days the integration is loaded, which renews the login. One that has expired is found now, and not on the first day
  the device is needed again.
- `update_check`: once a month (`UPDATE_DAYS`), and at each visit for the other reason, the `update` entities of the
  device are read. What waits is shown on its row. Nothing is ever installed.

WHO GETS ONE

Every device on the integration has to ask for a visit itself (`asks`), because all of them are loaded. A device without
a rule goes with the one whose rule includes it (`whole_integration`), as it does everywhere.

A device without power cannot be reached, so its rule cannot ask (`without_power`), unless the integration works through
the cloud (`iot_class`): that one can sign in without the device. It does not say anything about the updates of a device
that is off, so for those there is no exception.

Never one whose entities something else in Off Duty reads (`read_elsewhere`): a rule that goes by one of them would get
another answer for a minute, and send another device back on duty in the middle of the night.

WHEN

At night (`NIGHT` at home), one at a time, and only while everything rests: its devices are off duty and nothing is
going on with them (`_rests`), no other integration waits for its start, Off Duty is not paused, and Home Assistant has
been up for a while. The days count from when the integration was last seen loaded, whatever loaded it: with a restart of
Home Assistant every week there are no visits at all. Not after it asked to sign in again: each try would be one more
login with a password that is wrong.

A visit is written down before it begins, as one that failed, and only its end changes that. So a crash in the middle
costs a visit and never repeats one right after the start. One that failed is tried again after 1 day, then after 2, 4,
and then every 7.

THE DEVICE STAYS OFF DUTY

For everybody. The entry stays in `unloaded_entries` all the while, with everything that is kept there, so its sensor, the
figures, the summary, the reminders and the scripts see nothing. The name of the entry gets the added reason back on the
pass after the visit (names.py). Only its own entities say something for that minute.

HOW IT ENDS

- After `STAY`, or at once when the integration cannot start or asks to sign in: what was found is noted, and it is
  unloaded.
- One of its devices is on duty, or the rule ends soon and it starts early: the visit is over at that moment. An
  integration that runs stays loaded, any other goes the normal way from the beginning (`give_way`).
- Off Duty itself was started again, because of a change of a rule or a setting: the new one unloads it at once. The visit
  is kept in `hass.data`, so it knows. Turned off, Off Duty leaves it loaded, as all the others.
- Home Assistant stops or crashes: at the next start it loads everything itself, and Off Duty unloads as always.

Everything here happens in a pass of the manager, under its lock, and through `async_in_time`: an integration that hangs
is left alone after 30 seconds, and is unloaded when it is done.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.const import STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import scripts
from .charge import HOUR
from .const import CONF_KEEP_LOGIN, CONF_UPDATE_CHECK, DOMAIN
from .devices import device_entities, device_name, devices_of_entry
from .entries import busy_entries
from .internet import needs_internet
from .reached import gone_targets, sources
from .rules import without_power
from .season_start import asks_to_sign_in

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

# The hours for it, on the clock at home: from the first one until the second.
NIGHT = (time(2), time(5))
# How long an integration stays loaded.
STAY = timedelta(seconds=60)
# One that failed has this long to say that it is about its login: the question comes a moment after the error.
ASKING = timedelta(seconds=5)
UPDATE_DAYS = 30
# The longest wait after visits that failed, in days. Not longer than the shortest `keep_login`.
LONGEST_WAIT = 7
# No visit when the rule ends within this time.
AHEAD = timedelta(minutes=10)
# A version is a text of another integration, and a row or a line of the log has little room.
MAX_VERSION = 40
MAX_UPDATES = 5


@dataclass
class Visited:
    """What is known about the visits of one device. Kept only while its rule asks for them."""

    # When its integration was last seen loaded without a question to sign in, and its updates were last read.
    loaded: datetime | None = None
    looked: datetime | None = None
    # The last visit, and how many failed since the last one that did not. One that goes on counts as failed.
    tried: datetime | None = None
    failed: int = 0
    # The versions that wait to be installed, as of `looked`.
    updates: list[str] = field(default_factory=list)
    # A visit found that its login has expired: that is to be told, or it was.
    to_tell: bool = False
    told: bool = False

    def saved(self) -> dict[str, Any]:
        """For the store. Empty for most devices."""
        found = {
            "loaded": self.loaded.isoformat() if self.loaded else None,
            "looked": self.looked.isoformat() if self.looked else None,
            "tried": self.tried.isoformat() if self.tried else None,
            "failed": self.failed,
            "updates": self.updates,
            "to_tell": self.to_tell,
            "told": self.told,
        }
        return {key: value for key, value in found.items() if value}

    @classmethod
    def restored(cls, saved: Any) -> Visited:
        """From what `saved` returned. Anything else knows nothing."""
        if not isinstance(saved, dict):
            return cls()

        def moment(key: str) -> datetime | None:
            found = dt_util.parse_datetime(text) if isinstance(text := saved.get(key), str) else None
            return found if found and found.tzinfo else None

        failed, updates = saved.get("failed"), saved.get("updates")
        return cls(
            loaded=moment("loaded"),
            looked=moment("looked"),
            tried=moment("tried"),
            failed=failed if isinstance(failed, int) and not isinstance(failed, bool) and failed > 0 else 0,
            updates=_versions(updates if isinstance(updates, list) else []),
            to_tell=saved.get("to_tell") is True,
            told=saved.get("told") is True,
        )


@dataclass
class Visit:
    """The visit that goes on. In `hass.data`: it has to be ended when Off Duty starts again in the middle."""

    entry_id: str
    manager: OffDutyManager
    # When its integration was done with starting, whatever came of it. None: it is still starting.
    began: datetime | None = None
    # What was found is noted. What is left is to unload it.
    noted: bool = False


def _versions(found: list[Any]) -> list[str]:
    return [text[:MAX_VERSION] for text in found if isinstance(text, str) and text][:MAX_UPDATES]


def _day(moment: datetime) -> date:
    return dt_util.as_local(moment).date()


def _over(since: datetime | None, days: int, now: datetime) -> bool:
    """Whether that is so many days ago, by the calendar. Also when it never was, or a clock was wrong and it is ahead."""
    return since is None or since > now or (_day(now) - _day(since)).days >= days


def asks(hass: HomeAssistant, device_id: str, rule: dict[str, Any]) -> tuple[int, bool]:
    """What the rule of this device asks a visit for: the days for its login (0: not), and whether to look for updates."""
    powered = not without_power(rule)
    days = int(rule.get(CONF_KEEP_LOGIN) or 0)
    return days if powered or needs_internet(hass, device_id) else 0, powered and bool(rule.get(CONF_UPDATE_CHECK))


def wants_visits(rule: dict[str, Any]) -> bool:
    """Whether somebody chose one of the two for this rule, also when it cannot be done right now."""
    return bool(rule.get(CONF_KEEP_LOGIN) or rule.get(CONF_UPDATE_CHECK))


def update_entities(hass: HomeAssistant, device_ids: list[str]) -> list[str]:
    """The entities in use that tell of updates for these devices."""
    registry = er.async_get(hass)
    return [
        entity.entity_id
        for device_id in device_ids
        for entity in device_entities(registry, device_id)
        if entity.domain == "update" and entity.disabled_by is None
    ]


def waiting(hass: HomeAssistant, device_ids: list[str]) -> list[str] | None:
    """The versions that wait for these devices. None when nothing says whether there is any."""
    states = [state for entity in update_entities(hass, device_ids) if (state := hass.states.get(entity))]
    said = [state for state in states if state.state in (STATE_ON, STATE_OFF)]
    if not said:
        return None
    return _versions([str(s.attributes.get("latest_version") or "?") for s in said if s.state == STATE_ON])


class Visits:
    """Begins and ends the visits. The manager asks on every pass."""

    def __init__(self, manager: OffDutyManager) -> None:
        self.manager = manager
        self.hass = manager.hass
        # A message about an expired login is out.
        self.out = False

    # ------------------------------------------------------------------ the one that goes on

    @property
    def now(self) -> Visit | None:
        return self.hass.data.get(DOMAIN, {}).get("visit")

    def on(self, entry_id: str) -> bool:
        return (visit := self.now) is not None and visit.entry_id == entry_id

    @callback
    def forget(self, entry_id: str) -> None:
        if self.on(entry_id):
            del self.hass.data[DOMAIN]["visit"]

    @property
    def look_at(self) -> datetime | None:
        """When the one that goes on is over."""
        if (visit := self.now) is None or visit.began is None:
            return None
        entry = self.hass.config_entries.async_get_entry(visit.entry_id)
        failed = entry is not None and entry.state is ConfigEntryState.SETUP_ERROR
        return visit.began + (ASKING if failed else STAY)

    async def go_on(self, entry: ConfigEntry, states: list[DeviceState]) -> bool:
        """The devices are off duty as before: go on with the visit, or end it. True when something changed."""
        if (visit := self.now) is None or self.manager._stopping:
            return False
        now = dt_util.utcnow()
        if visit.began is None:
            visit.began = now
        if entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
            # A next try of Home Assistant at this very moment.
            return False
        # Off Duty was started again since: a rule or a setting is another one now.
        ours = visit.manager is self.manager
        done = entry.state is ConfigEntryState.NOT_LOADED or self._asks(entry)
        if ours and not visit.noted and not done and visit.began <= now < self.look_at:
            return False
        if ours and not visit.noted and entry.disabled_by is None:
            self._note(entry, states, now - visit.began)
        visit.noted = True
        if self.manager.updating.holds(entry.entry_id):
            # Somebody installs one of its updates right now: looked at again after another while.
            visit.began = now
            return False
        await self._unload(entry)
        if entry.state in (ConfigEntryState.NOT_LOADED, ConfigEntryState.FAILED_UNLOAD):
            if entry.state is ConfigEntryState.FAILED_UNLOAD:
                # As after any unloading that failed: it stays as it is until Home Assistant starts again.
                for state in states:
                    self.manager.log_action(state, "unload_failed", "All its devices are off duty")
                self.manager._runs_again(entry.entry_id)
            self.forget(entry.entry_id)
        # Otherwise it still stops, or could not be asked to: looked at again on the next pass.
        return True

    async def give_way(self, entry: ConfigEntry, states: list[DeviceState]) -> bool:
        """One of its devices is wanted in the middle of a visit. False when that has to wait for a moment."""
        if entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
            self.manager.look_soon()
            return False
        self.forget(entry.entry_id)
        if entry.state is not ConfigEntryState.LOADED:
            # Then it starts as any other, with its boot delay and all its tries.
            await self._unload(entry)
            return entry.entry_id not in busy_entries(self.hass)
        self.manager.taken_over(entry, states)
        return True

    async def _unload(self, entry: ConfigEntry) -> None:
        """Unload it without a word: for everybody it was unloaded all the time."""
        if entry.state.recoverable and entry.state is not ConfigEntryState.NOT_LOADED:
            try:
                await self.manager.take_down(entry)
            except Exception as err:  # noqa: BLE001 - any failure is logged, and the next pass looks again
                _LOGGER.warning("Could not unload %s (%s): %s", entry.title, entry.domain, err)

    def _asks(self, entry: ConfigEntry) -> bool:
        return asks_to_sign_in(self.hass, entry)

    def _note(self, entry: ConfigEntry, states: list[DeviceState], lasted: timedelta) -> None:
        """What this visit found, in the log and for the row of each device."""
        now = dt_util.utcnow()
        for state in states:
            login, updates = asks(self.hass, state.device_id, state.rule)
            # The question to sign in and the battery are what the look before a season ends goes by as well.
            state.season_start.noted(self.hass, entry, state.device_id, False)
            if self._asks(entry):
                state.visited.to_tell = not state.visited.told
                self.manager.log_action(state, "login_expired", "It asks to sign in again")
                continue
            if entry.state is not ConfigEntryState.LOADED:
                self.manager.log_action(state, "visit_failed", "Its integration did not start")
                continue
            tries, state.visited.failed = state.visited.failed, 0
            state.visited.loaded = now
            if login:
                self.manager.log_action(
                    state, "login_kept", f"Its integration ran for {round(lasted.total_seconds())} s"
                )
            if not updates:
                continue
            if self._read_updates(state, now):
                found = ", ".join(state.visited.updates)
                self.manager.log_action(
                    state, "updates_read", f"Update waiting: {found}" if found else "No update is waiting"
                )
            else:
                state.visited.failed = tries
                self.manager.log_action(state, "visit_failed", "The device did not say whether there is an update")

    def _read_updates(self, state: DeviceState, now: datetime) -> bool:
        """Read what waits for this device and the ones its rule includes. False when nothing tells."""
        if (found := waiting(self.hass, [state.device_id, *self.manager.included(state)])) is None:
            return False
        state.visited.updates, state.visited.looked = found, now
        return True

    def leaving(self, entry: ConfigEntry, states: list[DeviceState]) -> None:
        """An integration that ran is about to be unloaded, as always: that renewed its login too, and its updates are there."""
        if entry.state is not ConfigEntryState.LOADED or self._asks(entry):
            return
        now = dt_util.utcnow()
        for state in states:
            login, updates = asks(self.hass, state.device_id, state.rule)
            if login or updates:
                state.visited.loaded, state.visited.failed = now, 0
            if updates:
                self._read_updates(state, now)

    # ------------------------------------------------------------------ the next one

    async def look(self, by_entry: dict[str, list[DeviceState]]) -> bool:
        """Begin the next visit when it is time for one. True when something changed."""
        manager, now = self.manager, dt_util.utcnow()
        if visit := self.now:
            if visit.entry_id in manager.unloaded and self.hass.config_entries.async_get_entry(visit.entry_id):
                return False
            # Deleted in the middle.
            self.forget(visit.entry_id)
        if not NIGHT[0] <= dt_util.as_local(now).time() < NIGHT[1]:
            return False
        if manager._stopping or manager._closed or manager.paused or not manager.settled(now):
            return False
        if any(info.get("setup_at") for info in manager.unloaded.values()) or any(
            state.try_at or state.switching for state in manager.devices.values()
        ):
            # What somebody waits for goes first.
            return False
        due = [
            (entry_id, states)
            for entry_id, states in by_entry.items()
            if entry_id in manager.unloaded and self._due(states, now) and self._may(entry_id, states, now)
        ]
        if not due:
            return False

        # The one that waits longest, and those that failed before after all the others.
        def place(item: tuple[str, list[DeviceState]]) -> tuple[int, float]:
            seen = [state.visited.loaded for state in item[1]]
            oldest = min((at.timestamp() for at in seen if at), default=0) if all(seen) else 0
            return max(state.visited.failed for state in item[1]), oldest

        entry_id, states = min(due, key=place)
        return await self._begin(entry_id, states, now)

    def _due(self, states: list[DeviceState], now: datetime) -> bool:
        """Whether one of the devices of an integration waits for a visit, and all of them allow it."""
        wanted = [asks(self.hass, state.device_id, state.rule) for state in states]
        if not wanted or not all(days or updates for days, updates in wanted):
            return False
        for state in states:
            seen = state.visited
            if state.season_start.login:
                return False
            if seen.failed and not _over(seen.tried, min(2 ** min(seen.failed - 1, 9), LONGEST_WAIT), now):
                return False
        return any(
            (days and _over(state.visited.loaded, days, now))
            or (
                updates
                and _over(state.visited.looked, UPDATE_DAYS, now)
                and update_entities(self.hass, [state.device_id, *self.manager.included(state)])
            )
            for state, (days, updates) in zip(states, wanted, strict=True)
        )

    def _may(self, entry_id: str, states: list[DeviceState], now: datetime) -> bool:
        entry = self.hass.config_entries.async_get_entry(entry_id)
        return (
            entry is not None
            and entry.disabled_by is None
            and entry.state is ConfigEntryState.NOT_LOADED
            and entry_id not in busy_entries(self.hass)
            and entry_id in self.manager.unloaded
            and not self.manager.unloaded[entry_id].get("setup_at")
            and not self.manager.in_use(entry_id)
            and not self._asks(entry)
            # Without its app it could not do anything.
            and not self.manager.apps.stopped_for(entry_id)
            and all(self._rests(state, now) for state in states)
            and not self.read_elsewhere(entry_id)
        )

    def _rests(self, state: DeviceState, now: datetime) -> bool:
        """Nothing is going on with this device: it is off duty, and will be for a while."""
        busy = (
            state.woken
            or state.switching
            or state.on_trial
            or state.early_until
            or state.early_started
            or state.event_due
            or state.tries
            or state.device_id in scripts.held(self.hass)
        )
        if not state.off_duty or busy or state.turn != scripts.AWAY:
            return False
        if self.manager.asked(state) is not None:
            return True
        return self.manager._rule_end(state, now, now + AHEAD)[1] is None

    def read_elsewhere(self, entry_id: str) -> bool:
        """Whether a rule or a setting of Off Duty goes by an entity of this integration."""
        manager, registry = self.manager, er.async_get(self.hass)
        read = manager._read_entities() | set(manager.holiday.entities()) | manager.auto_modes.sources()
        read |= {manager.internet, manager.public_holidays.source}
        for device_id, rule in manager.rules.items():
            for other in gone_targets(rule):
                read.update(sources(self.hass, device_id, other))
        return any(
            (entity := registry.async_get(entity_id)) is not None and entity.config_entry_id == entry_id
            for entity_id in read
            if entity_id
        )

    async def _begin(self, entry_id: str, states: list[DeviceState], now: datetime) -> bool:
        manager = self.manager
        if not manager.order.may_start(entry_id, states):
            # Another integration was started a moment ago.
            return False
        for state in states:
            state.visited.tried = now
            state.visited.failed += 1
        # Before anything is loaded: a crash must not begin it again and again.
        await manager._save_now()
        if manager.paused or not self._may(entry_id, states, dt_util.utcnow()):
            # Somebody woke it in that moment.
            return True
        self.hass.data.setdefault(DOMAIN, {})["visit"] = visit = Visit(entry_id, manager)
        if not await manager._start(entry_id):
            self.forget(entry_id)
            return True
        if entry_id not in busy_entries(self.hass) and not any(not state.off_duty or state.woken for state in states):
            visit.began = dt_util.utcnow()
        return True

    # ------------------------------------------------------------------ a login that has expired

    def tell(self, now: datetime) -> bool:
        """Tell of the logins that visits found expired: once, by day, and in one message. True when something changed."""
        manager, changed = self.manager, False
        for state in manager.devices.values():
            seen = state.visited
            if (seen.to_tell or seen.told) and not self.expired(state):
                seen.to_tell = seen.told = False
                changed = True
        if not manager.settled(now):
            return changed
        due = [state for state in manager.devices.values() if state.visited.to_tell]
        if due and dt_util.as_local(now).hour >= HOUR and manager.alerts.quiet_window is None:
            for state in due:
                state.visited.to_tell, state.visited.told = False, True
            manager.alerts.sign_in([state.name for state in due])
            self.out = changed = True
        if self.out and not any(state.visited.told for state in manager.devices.values()):
            self.out = False
            manager.alerts.sign_in_over()
        return changed

    @staticmethod
    def expired(state: DeviceState) -> bool:
        """A visit found that its login has expired, and nobody signed in since."""
        return state.off_duty and state.season_start.login and (state.visited.to_tell or state.visited.told)

    # ------------------------------------------------------------------ for the editor

    def about(self, device_id: str) -> dict[str, Any]:
        """What the editor needs to offer visits for this device, and to say why there are none."""
        device = dr.async_get(self.hass).async_get(device_id)
        entry_id = device.config_entry_id if device else ""
        rules = self.manager.rules
        mine = [d for d in devices_of_entry(dr.async_get(self.hass), entry_id, rules) if d.id != device_id]
        watched = [d for d in mine if d.id in rules]
        return {
            "cloud": needs_internet(self.hass, device_id),
            # Also of the ones a rule could include: whether it does is not known here.
            "updates": bool(update_entities(self.hass, [device_id, *(d.id for d in mine if d.id not in rules)])),
            "not_yet": sorted(
                (device_name(d) for d in watched if not any(asks(self.hass, d.id, rules[d.id]))), key=str.casefold
            ),
            "read": self.read_elsewhere(entry_id),
        }
