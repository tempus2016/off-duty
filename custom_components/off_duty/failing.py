"""Integrations that cannot reach their device right now: a suggestion that needs no history.

Home Assistant says it itself when an integration cannot connect: its config entry sits in "setup retry"
and is tried again for ever. That is what Off Duty is there to prevent, and it shows at once, so a device
without a rule whose integration has been retrying for 10 minutes is suggested the same day.

Off Duty keeps its own short record for this: for each config entry, the periods in which it kept retrying
(start and end, in seconds since 1970), for the last 14 days. Home Assistant tells about every change of an
entry's state, so nothing is polled and the recorder is not read.

- A period goes on while the entry is retrying. The try itself ("setup in progress") is part of it.
- A period that ends within 10 minutes is forgotten: a device that was slow once, or a restart of Home
  Assistant during which the network was not up yet.
- A period that goes on over a restart of Home Assistant, or over a reload of the integration by hand, stays
  one period.
- An entry that failed for good ("setup error": a wrong password, a broken configuration, a bug) is not
  recorded and not suggested. Home Assistant does not retry those, and a rule would hide a real fault.
- Only entries with a device that has no rule are recorded. Once every device has one, the record is dropped.

Nothing here makes a rule: it only says what to suggest.
"""

from __future__ import annotations

from collections.abc import Callable
from datetime import UTC, datetime, timedelta, tzinfo
from statistics import median
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.util import dt as dt_util

from .const import NEVER_UNLOAD
from .suggestions import DAY, DAY_MINUTES, TIMES_STEP, Span, _clock, _minute, match_times

if TYPE_CHECKING:
    from .manager import OffDutyManager

# How long an integration has to keep retrying before its devices are suggested.
THRESHOLD = 600
KEEP_DAYS = 14
# The most periods kept for one entry. More than four a day for two weeks is not a device that is off at night.
KEEP_PERIODS = 60
# A period that begins this soon after the one before is the same one: somebody reloaded the integration.
BRIDGE = 120
# Two periods began "at about the same time" when their times of day are this many minutes apart, or less.
ABOUT_MINUTES = 30
# The times of day are only filled in after this many periods that agree. The history scan asks for 4.
MIN_NIGHTS = 3

_RETRYING = (ConfigEntryState.SETUP_RETRY, ConfigEntryState.SETUP_IN_PROGRESS)


def kept(saved: Any, now: float) -> dict[str, list[list[float | None]]]:
    """The periods out of whatever the store has, without what is too old or is not a period."""
    found: dict[str, list[list[float | None]]] = {}
    for entry_id, periods in (saved if isinstance(saved, dict) else {}).items():
        good: list[list[float | None]] = []
        for period in periods if isinstance(periods, list) else []:
            if not isinstance(period, list) or len(period) != 2:
                continue
            start, end = period
            if isinstance(start, bool) or not isinstance(start, (int, float)) or start > now:
                continue
            if end is not None and (isinstance(end, bool) or not isinstance(end, (int, float)) or end < start):
                continue
            if end is not None and end < now - KEEP_DAYS * DAY:
                continue
            good.append([start, end])
        # Only the last one can still be going on.
        good = [p for i, p in enumerate(good) if p[1] is not None or i == len(good) - 1][-KEEP_PERIODS:]
        if good:
            found[str(entry_id)] = good
    return found


def evidence(periods: list[Span], now: float, tz: tzinfo = UTC) -> dict[str, Any]:
    """What the periods of one entry say, for the panel. The last period is the one that is going on.

    `nights` is how many days in a row, today included, a period began at about the same time of day, and
    `about` is that time. `start` and `end` are only there when the periods also ended at about the same
    time often enough: the times of day a rule could have.
    """
    current = periods[-1]

    def local(at: float) -> datetime:
        return datetime.fromtimestamp(at, tz).replace(tzinfo=None)

    began = local(current.start)
    earlier = [local(p.start) for p in periods[:-1]]
    apart = [0.0]
    while True:
        want = began - timedelta(days=len(apart))
        near = [m for s in earlier if abs(m := (s - want).total_seconds() / 60) <= ABOUT_MINUTES]
        if not near:
            break
        apart.append(min(near, key=abs))
    found: dict[str, Any] = {
        "since": _iso(current.start),
        "found": _iso(periods[0].start),
        "nights": len(apart),
        "periods": [[_iso(p.start), _iso(p.end) if p.end is not None else None] for p in periods],
    }
    if len(apart) > 1:
        minute = round((_minute(began) + median(apart)) / TIMES_STEP) * TIMES_STEP % DAY_MINUTES
        found["about"] = _clock(int(minute))
    if habit := match_times(periods, now, tz, MIN_NIGHTS):
        found |= {
            "start": habit.start,
            "end": habit.end,
            "weekdays": habit.days,
            "matched": habit.matched,
            "total": habit.total,
        }
    return found


def _iso(at: float) -> str:
    return datetime.fromtimestamp(at, UTC).isoformat()


class FailingEntries:
    """Keeps the record of the config entries that cannot connect, and says which devices to suggest."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, changed: Callable[[], None]) -> None:
        self.hass = hass
        self.manager = manager
        # Config entry id -> [start, end] of each period, oldest first. The end is None while it goes on.
        self.periods: dict[str, list[list[float | None]]] = {}
        # The period of an entry that ended too soon to keep: it may turn out to go on.
        self._short: dict[str, tuple[float, float]] = {}
        self._changed = changed
        self._unsub: CALLBACK_TYPE | None = None
        self._cancel_timer: CALLBACK_TYPE | None = None

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """A store from before this was kept has no such key."""
        self.periods = kept(saved, dt_util.utcnow().timestamp())

    def saved(self) -> dict[str, list[list[float | None]]]:
        return self.periods

    # ------------------------------------------------------------------ lifecycle

    @callback
    def async_start(self) -> None:
        """Listen for entries that change. After a reload of Off Duty, also look at what they are now."""
        now = dt_util.utcnow().timestamp()
        before = {entry_id: [list(p) for p in periods] for entry_id, periods in self.periods.items()}
        for entry_id in [e for e in self.periods if not self._wanted(self.hass.config_entries.async_get_entry(e))]:
            del self.periods[entry_id]
        if not self.manager.scanner.enabled:
            for entry_id in list(self.periods):
                self._close(entry_id, now)
        if self.periods != before:
            self._changed()  # the store still has what was dropped
        if not self.manager.scanner.enabled:
            return
        self._unsub = async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed)
        if self.hass.is_running:
            self.async_look()
        self._plan()

    @callback
    def async_look(self) -> None:
        """Look at every entry now: what changed while Off Duty did not listen was missed."""
        if self._unsub is None:
            return
        now = dt_util.utcnow().timestamp()
        if [e for e in self.hass.config_entries.async_entries() if self._note(e, now)]:
            self._plan()
            self._changed()

    @callback
    def async_stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    # ------------------------------------------------------------------ record

    @callback
    def _entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        now = dt_util.utcnow().timestamp()
        if change is ConfigEntryChange.REMOVED:
            self._short.pop(entry.entry_id, None)
            if self.periods.pop(entry.entry_id, None) is None:
                return
        elif not self._note(entry, now):
            return
        self._plan()
        self._changed()

    def _note(self, entry: ConfigEntry, now: float) -> bool:
        """Begin or end a period for what this entry is now. True when the record changed."""
        periods = self.periods.get(entry.entry_id, [])
        going = bool(periods) and periods[-1][1] is None
        if going:
            if entry.state in _RETRYING:
                return False
            self._close(entry.entry_id, now)
            return True
        if entry.state is not ConfigEntryState.SETUP_RETRY or not self._wanted(entry):
            return False
        start = now
        short = self._short.pop(entry.entry_id, None)
        if periods and now - (periods[-1][1] or now) <= BRIDGE:
            start = periods.pop()[0]
        elif short and now - short[1] <= BRIDGE:
            start = short[0]
        self.periods[entry.entry_id] = [*periods, [start, None]][-KEEP_PERIODS:]
        return True

    def _close(self, entry_id: str, now: float) -> None:
        """End the period that is going on. One that was too short to say anything is not kept."""
        periods = self.periods.get(entry_id, [])
        if periods and periods[-1][1] is None:
            start = periods[-1][0]
            if now - start < THRESHOLD:
                periods.pop()
                self._short[entry_id] = (start, now)
            else:
                periods[-1][1] = now
        self.periods[entry_id] = [p for p in periods if p[1] is None or p[1] >= now - KEEP_DAYS * DAY]
        if not self.periods[entry_id]:
            del self.periods[entry_id]

    def _wanted(self, entry: ConfigEntry | None) -> bool:
        """True for an entry Off Duty could unload that has a device without a rule."""
        if entry is None or entry.domain in NEVER_UNLOAD or entry.disabled_by:
            return False
        return any(self._free(device) for device in self._devices(entry))

    def _devices(self, entry: ConfigEntry) -> list[dr.DeviceEntry]:
        return [d for d in dr.async_get(self.hass).devices if d.config_entry_id == entry.entry_id]

    def _free(self, device: dr.DeviceEntry) -> bool:
        """A device that has no rule and follows none, and that a rule could be made for."""
        return (
            device.id not in self.manager.devices
            and not device.disabled_by
            and device.entry_type is not dr.DeviceEntryType.SERVICE
            and not self.manager.follows_a_rule(device)
        )

    # ------------------------------------------------------------------ the moment a suggestion is due

    @callback
    def _plan(self) -> None:
        """Tell the panel when the next period has lasted long enough."""
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None
        now = dt_util.utcnow().timestamp()
        due = [p[-1][0] + THRESHOLD for p in self.periods.values() if p[-1][1] is None and p[-1][0] + THRESHOLD > now]
        if due and self._unsub:
            self._cancel_timer = async_call_later(self.hass, min(due) - now + 1, self._due)

    @callback
    def _due(self, _now: datetime) -> None:
        self._cancel_timer = None
        self._plan()
        self._changed()

    # ------------------------------------------------------------------ read side

    def items(self) -> list[dict[str, Any]]:
        """A suggestion for each device without a rule whose integration has kept retrying long enough."""
        if self._unsub is None:
            return []
        now = dt_util.utcnow().timestamp()
        tz = dt_util.get_default_time_zone()
        found: list[dict[str, Any]] = []
        for entry_id, periods in self.periods.items():
            if periods[-1][1] is not None or now - periods[-1][0] < THRESHOLD:
                continue
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None or entry.state not in _RETRYING or not self._wanted(entry):
                continue
            if any(entry.async_get_active_flows(self.hass, {SOURCE_REAUTH})):
                continue  # it asks to sign in again: that is the thing to do, not a rule
            seen = evidence([Span(start, end) for start, end in periods], now, tz)
            found += [
                {"device_id": device.id, "kind": "failing", **seen}
                for device in self._devices(entry)
                if self._free(device)
            ]
        return found
