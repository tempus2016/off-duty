"""Integrations that fill the log while their device is off: a suggestion for what no other one sees.

failing.py has the integrations that are not set up because they cannot connect. Home Assistant writes one line about
those and tries on in silence. The loud ones are set up: they lost their device later and write a line at every poll.
The history (suggestions.py) only suggests them when something explains the outages.

**Where the lines come from.** Home Assistant's own list (`system_log`) keeps the last 50 different lines, throws the
rest away and fires no event unless somebody turned that on. So there is a logging handler here (`LogCounter`), one, on
the root logger, for warnings and errors. It counts lines per integration and nothing else: no text, no name of a
logger, no traceback is read into anything that stays. An integration is found by its logger: its own package, or a
library its manifest names, when no other integration here names the same one.

**What counts.** `BATCH` seconds after the first line the counts are held against what the devices are now. An
integration entry is *away* when every device on it was off duty or unavailable from before that first line on. Which
of several entries of one integration wrote a line is not known, so lines are only counted as *while away* when exactly
one of them was away. All others count against a suggestion.

**What is suggested** has, in the last `DAYS` days: `NEEDED` lines while away, those are `SHARE` of all its lines, on
`ON_DAYS` different days and in as many outages that it came back from. A device that is gone for good, one that comes
and goes all day, and errors at all hours are more likely a real fault. Never suggested, or counted: hubs, an entry with
a device that must stay on or looks as if it must, one that asks to sign in again, one whose rule is on trial or cannot
work.

A record is per entry and per day, and begins with its first outage. It begins again when a rule of the entry changes,
because the lines from before say nothing about the new one. It is written once an hour at most.
"""

from __future__ import annotations

import logging
from collections import Counter
from collections.abc import Callable, Collection
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any
from zlib import crc32

from homeassistant.config_entries import (
    SIGNAL_CONFIG_ENTRY_CHANGED,
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryChange,
    ConfigEntryState,
)
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import CALLBACK_TYPE, HassJob, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.json import json_bytes_sorted
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration
from homeassistant.util import dt as dt_util

from .const import NEVER_UNLOAD
from .devices import above, device_name, devices_of_entry, is_service, telling_entities

if TYPE_CHECKING:
    from .manager import OffDutyManager

# How long lines are gathered before they are held against the devices, in seconds.
BATCH = 60
DAYS = 7
NEEDED = 100
SHARE = 0.9
ON_DAYS = 3
# More outages than this in a day, on average, is a device that comes and goes.
MOST_A_DAY = 4
# The most entries that are kept.
MOST = 200
# An outage that begins this soon after a start is the one from before it: the states are written again.
SETTLE = 600
SAVE_EVERY = timedelta(hours=1)

_PACKAGES = (("homeassistant.components.", 2), ("custom_components.", 1))


class LogCounter(logging.Handler):
    """Counts the warnings and errors of some integrations. Works from any thread, never raises, never logs."""

    def __init__(self, wake: Callable[[], None]) -> None:
        super().__init__(logging.WARNING)
        # Called once for each batch, from whatever thread wrote its first line.
        self._wake = wake
        self._counts: Counter[str] = Counter()
        self._first = 0.0
        # Replaced as a whole, never changed: another thread may be reading them.
        self.domains: frozenset[str] = frozenset()
        self.libraries: dict[str, str] = {}

    def emit(self, record: logging.LogRecord) -> None:
        # Whatever is wrong with a line, or with the loop at a stop: the one who wrote it must not notice.
        try:
            if (domain := self._domain(record.name)) is None:
                return
            first = not self._counts
            self._counts[domain] += 1
            if first:
                self._first = record.created
                self._wake()
        except Exception:  # noqa: BLE001, S110 - and it cannot be logged from here
            pass

    def _domain(self, name: str) -> str | None:
        for package, at in _PACKAGES:
            if name.startswith(package):
                domain = name.split(".", at + 1)[at]
                return domain if domain in self.domains else None
        while name:
            if found := self.libraries.get(name):
                return found
            name = name.rpartition(".")[0]
        return None

    def take(self) -> tuple[float, dict[str, int]]:
        """The moment of the first line of this batch, and how many each integration wrote."""
        with self.lock:
            counts, self._counts = self._counts, Counter()
            return self._first, dict(counts)


@dataclass
class Record:
    """The lines of one config entry."""

    since: datetime
    # A number that is another one when a rule of its devices is.
    rules: int = 0
    # When the last outage began that was counted, in seconds since 1970.
    seen: float = 0.0
    # Day at home -> [lines while away, all lines, outages].
    days: dict[str, list[int]] = field(default_factory=dict)

    def saved(self) -> dict[str, Any]:
        return {"since": self.since.isoformat(), "rules": self.rules, "seen": self.seen, "days": self.days}

    def forget_old(self, today: date) -> None:
        first, last = (today - timedelta(days=DAYS - 1)).isoformat(), today.isoformat()
        self.days = {day: count for day, count in self.days.items() if first <= day <= last}

    def found(self, today: date) -> dict[str, Any] | None:
        """What to say about it, or None when it says too little."""
        self.forget_old(today)
        gone, every, outages = (sum(count[i] for count in self.days.values()) for i in range(3))
        on_days = sum(1 for count in self.days.values() if count[0])
        if gone < NEEDED or gone < every * SHARE or on_days < ON_DAYS:
            return None
        if not ON_DAYS <= outages <= MOST_A_DAY * DAYS:
            return None
        counted = (today - dt_util.as_local(self.since).date()).days + 1
        return {"lines": every, "gone": gone, "days": max(1, min(DAYS, counted)), "since": self.since.isoformat()}


def _number(value: Any) -> bool:
    return isinstance(value, (int, float)) and not isinstance(value, bool) and 0 <= value < 1e12


def kept(saved: Any, now: datetime) -> dict[str, Record]:
    """The records out of whatever the store has."""
    found: dict[str, Record] = {}
    for entry_id, one in list(saved.items())[:MOST] if isinstance(saved, dict) else ():
        if not isinstance(one, dict) or not isinstance(one.get("days"), dict):
            continue
        since = dt_util.parse_datetime(text) if isinstance(text := one.get("since"), str) else None
        if since is None or since.tzinfo is None or since > now:
            continue
        days = {
            day: [int(n) for n in count]
            for day, count in one["days"].items()
            if dt_util.parse_date(day) and isinstance(count, list) and len(count) == 3 and all(map(_number, count))
        }
        rules, seen = one.get("rules"), one.get("seen")
        record = Record(since, int(rules) if _number(rules) else 0, float(seen) if _number(seen) else 0.0, days)
        record.forget_old(dt_util.as_local(now).date())
        if record.days:
            found[str(entry_id)] = record
    return found


class NoisyEntries:
    """Keeps how many lines each integration wrote while its device was away, and says what to suggest."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, changed: Callable[[], None]) -> None:
        self.hass = hass
        self.manager = manager
        self.records: dict[str, Record] = {}
        # The entries somebody does not want to hear of.
        self.ignored: set[str] = set()
        self._changed = changed
        self._handler: LogCounter | None = None
        self._unsub: CALLBACK_TYPE | None = None
        self._cancel_timer: CALLBACK_TYPE | None = None
        # When this began to listen, and when each entry was set up since. In seconds since 1970.
        self._began = 0.0
        self._loaded: dict[str, float] = {}
        self._told: set[str] = set()
        self._saved_at = dt_util.utcnow()

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """A store from before this was kept has no such key."""
        saved = saved if isinstance(saved, dict) else {}
        self.records = kept(saved.get("entries"), dt_util.utcnow())
        ignored = saved.get("ignored")
        self.ignored = {e for e in ignored if isinstance(e, str)} if isinstance(ignored, list) else set()

    def saved(self) -> dict[str, Any]:
        """Empty as long as there is nothing to keep."""
        self._saved_at = dt_util.utcnow()
        entries = {entry_id: record.saved() for entry_id, record in self.records.items()}
        return {
            **({"entries": entries} if entries else {}),
            **({"ignored": sorted(self.ignored)} if self.ignored else {}),
        }

    # ------------------------------------------------------------------ lifecycle

    @callback
    def async_start(self) -> None:
        """Begin to count. Every change of a rule reloads Off Duty and comes past here."""
        # One that an earlier Off Duty left behind would count everything twice.
        for handler in [h for h in logging.root.handlers if isinstance(h, LogCounter)]:
            logging.root.removeHandler(handler)
        entries = self.hass.config_entries
        if self.hass.is_running:
            self.ignored = {e for e in self.ignored if entries.async_get_entry(e)}
            self.records = {k: r for k, r in self.records.items() if entries.async_get_entry(k)}
        if not self.manager.scanner.enabled:
            # Nothing is counted now, so what was counted has a hole in it.
            self.records = {}
            return
        for entry_id in list(self.records):
            self._same_rules(entry_id)
        self._began = dt_util.utcnow().timestamp()
        self._handler = LogCounter(self._wake)
        self._learn()
        self._unsub = async_dispatcher_connect(self.hass, SIGNAL_CONFIG_ENTRY_CHANGED, self._entry_changed)
        logging.root.addHandler(self._handler)

    @callback
    def async_stop(self) -> None:
        if self._handler:
            logging.root.removeHandler(self._handler)
            self._handler = None
        if self._unsub:
            self._unsub()
            self._unsub = None
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _entry_changed(self, change: ConfigEntryChange, entry: ConfigEntry) -> None:
        if change is ConfigEntryChange.REMOVED:
            self.records.pop(entry.entry_id, None)
            self.ignored.discard(entry.entry_id)
            self._loaded.pop(entry.entry_id, None)
        elif entry.state is ConfigEntryState.LOADED:
            self._loaded[entry.entry_id] = dt_util.utcnow().timestamp()
            if self._handler and entry.domain not in self._handler.domains:
                self._learn()

    @callback
    def _learn(self) -> None:
        """Which integrations to count, and the libraries that write for just one of them."""
        libraries: dict[str, set[str]] = {}
        domains = {entry.domain for entry in self.hass.config_entries.async_entries()}
        for domain in domains:
            try:
                loggers = async_get_loaded_integration(self.hass, domain).loggers or ()
            except IntegrationNotLoaded:
                continue
            for name in loggers:
                libraries.setdefault(name, set()).add(domain)
        assert self._handler
        self._handler.domains = frozenset(domains - NEVER_UNLOAD)
        self._handler.libraries = {
            name: domain
            for name, by in libraries.items()
            if len(by) == 1 and (domain := next(iter(by))) not in NEVER_UNLOAD
        }

    # ------------------------------------------------------------------ counting

    def _wake(self) -> None:
        """The first line of a batch, in whatever thread it was written."""
        self.hass.loop.call_soon_threadsafe(self._plan)

    @callback
    def _plan(self) -> None:
        if self._handler and self._cancel_timer is None:
            job = HassJob(self._look, "off_duty log counts", cancel_on_shutdown=True)
            self._cancel_timer = async_call_later(self.hass, BATCH, job)

    @callback
    def _look(self, now: datetime) -> None:
        """Hold what was written since the first line of this batch against the devices."""
        self._cancel_timer = None
        if self._handler is None:
            return
        first, counts = self._handler.take()
        today = dt_util.as_local(now).date()
        for domain, lines in counts.items():
            self._count(domain, lines, first, now, today)
        self._forget(today)
        if (found := {item["id"] for item in self.items()}) != self._told:
            self._told = found
            self._changed()
        elif counts and now - self._saved_at >= SAVE_EVERY:
            self.manager.save_soon()

    def _count(self, domain: str, lines: int, first: float, now: datetime, today: date) -> None:
        away: list[tuple[str, float]] = []
        here: list[str] = []
        for entry in self.hass.config_entries.async_entries(domain):
            # An entry that is not set up, because somebody or Off Duty wants that, writes nothing.
            if entry.disabled_by or entry.state is ConfigEntryState.NOT_LOADED:
                continue
            if any(entry.async_get_active_flows(self.hass, {SOURCE_REAUTH})):
                # The login was refused: a fault that a rule would hide, also what was counted before.
                self.records.pop(entry.entry_id, None)
                here.append(entry.entry_id)
            elif entry.state is ConfigEntryState.LOADED and (since := self._away(entry)) is not None and since <= first:
                away.append((entry.entry_id, since))
            else:
                here.append(entry.entry_id)
        sure = len(away) == 1
        day = today.isoformat()
        for entry_id, since in away:
            self._same_rules(entry_id)
            if (record := self.records.get(entry_id)) is None:
                record = self.records[entry_id] = Record(now, self._rules(entry_id))
            count = record.days.setdefault(day, [0, 0, 0])
            count[1] += lines
            if not sure:
                continue
            count[0] += lines
            began = max(self._began, self._loaded.get(entry_id, 0.0))
            if since > record.seen and since > began + SETTLE:
                record.seen = since
                count[2] += 1
        if away:
            # Written while another one was away: that one is the likely source.
            return
        for entry_id in here:
            if record := self.records.get(entry_id):
                record.days.setdefault(day, [0, 0, 0])[1] += lines

    def _away(self, entry: ConfigEntry) -> float | None:
        """Since when every device of this entry is off duty or unavailable, in seconds since 1970, or None."""
        moments: list[float] = []
        for device in self._devices(entry.entry_id):
            state = self.manager.devices.get(device.id)
            if state and state.off_duty and not state.must_stay_on and state.since:
                moments.append(state.since.timestamp())
                continue
            seen = [s for e in telling_entities(self.hass, device.id) if (s := self.hass.states.get(e.entity_id))]
            if not seen:
                continue
            if any(s.state != STATE_UNAVAILABLE for s in seen):
                return None
            moments.append(max(s.last_changed_timestamp for s in seen))
        return max(moments, default=None)

    def _devices(self, entry_id: str) -> list[dr.AnyDeviceEntry]:
        registry = dr.async_get(self.hass)
        return [
            d
            for d in devices_of_entry(registry, entry_id, self.manager.devices)
            if not d.disabled_by and not is_service(registry, d)
        ]

    def _rules(self, entry_id: str) -> int:
        """A number for the rules its devices have now."""
        rules = {d.id: s.rule for d in self._devices(entry_id) if (s := self.manager.devices.get(d.id))}
        return crc32(json_bytes_sorted(rules))

    def _same_rules(self, entry_id: str) -> None:
        if (record := self.records.get(entry_id)) and record.rules != self._rules(entry_id):
            del self.records[entry_id]

    def _forget(self, today: date) -> None:
        for record in self.records.values():
            record.forget_old(today)
        left = {k: r for k, r in self.records.items() if r.days}
        most = sorted(left, key=lambda k: sum(count[0] for count in left[k].days.values()), reverse=True)[:MOST]
        self.records = {k: left[k] for k in most}

    # ------------------------------------------------------------------ read side

    def _found(self, entry_id: str, today: date) -> tuple[dr.DeviceEntry, dict[str, Any]] | None:
        """The device to open for this entry, and what its lines say."""
        if (found := self.records[entry_id].found(today)) is None:
            return None
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if (
            entry is None
            or entry.domain in NEVER_UNLOAD
            or any(entry.async_get_active_flows(self.hass, {SOURCE_REAUTH}))
        ):
            return None
        scanner, devices = self.manager.scanner, self._devices(entry_id)
        free = [d for d in devices if d.id not in self.manager.devices and not self.manager.follows_a_rule(d)]
        # "It is never off", or a smoke alarm: then the integration has to stay, whatever the others do.
        if any(d.id in scanner.ignored or scanner.watch_signal(d) for d in free):
            return None
        states = [s for d in devices if (s := self.manager.devices.get(d.id))]
        if any(s.must_stay_on or s.on_trial or s.health for s in states):
            return None
        watched = [d for d in devices if d.id in self.manager.devices]
        # What keeps the integration loaded is a device without a rule. When all have one, it is a rule.
        if not (choice := free or watched):
            return None
        ids = {d.id for d in devices}
        return min(choice, key=lambda d: (above(d) in ids, device_name(d).casefold(), d.id)), found

    @callback
    def items(self, ignored: bool = False, suggested: Collection[str] = ()) -> list[dict[str, Any]]:
        """What the panel suggests, the loudest first. With `ignored` the ones somebody ignored instead.

        `suggested`: devices with a suggestion of their own, which comes with a reason that says more.
        """
        if self._handler is None:
            return []
        today = dt_util.now().date()
        items = []
        for entry_id in self.records:
            if (entry_id in self.ignored) is not ignored or (one := self._found(entry_id, today)) is None:
                continue
            device, found = one
            if any(d.id in suggested for d in self._devices(entry_id)):
                continue
            integration, _ = self.manager.integration(device.id)
            watched = device.id in self.manager.devices
            items.append(
                {"id": device.id, "name": device_name(device), "integration": integration, "watched": watched, **found}
            )
        return sorted(items, key=lambda item: (-item["gone"], item["id"]))

    @property
    def left_out(self) -> int:
        return len(self.items(ignored=True))

    # ------------------------------------------------------------------ answers

    @callback
    def async_ignore(self, device_id: str) -> None:
        """Say no more about the integration of this device. Only for one that is suggested."""
        device = dr.async_get(self.hass).async_get(device_id)
        if device and device.config_entry_id and any(item["id"] == device_id for item in self.items()):
            self.ignored.add(device.config_entry_id)
            self._changed()

    @callback
    def async_forget_ignored(self) -> None:
        self.ignored.clear()
