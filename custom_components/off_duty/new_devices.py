"""A device that is new in Home Assistant: the suggestions ask about it once, before there is any history.

"Is it ever off on purpose?", or "must it always be on?" for a smoke, gas or leak sensor, a fridge or a freezer: the
kinds `scanner.watch_signal` knows. Nothing here makes a rule or sends anything.

New is what the device registry says: created after `since`, the first start of an Off Duty that has this, and not
longer than `DAYS` ago. So an update never asks about the house as it is. A device that is removed and added again
within a month keeps its id and its date in Home Assistant, and a restored backup has the old dates too.

Never asked about: service and disabled devices, devices of an integration that is no real device (a helper, a
service), devices behind another device of the same integration, those Home Assistant only tracks, and those of a
hub that is never unloaded. The last ones and those behind another device are asked about when they should always be on.

`GROUP` or more new devices of one integration are one line, and so are `HOUSE` or more of all the others together:
an integration that was just added must not fill the list.

A question is gone for good once it was answered, once the device had a rule, or after `DAYS` days. "No" for one device
goes in the ignored devices of the scanner: it is the answer that list is for. What is kept here (`answered`) is only
who had a rule, or was in a line somebody said no to. That "no" is about the line, so what the history shows later may
still be suggested for them. It is kept as long as the device is new, so it never has more than `MOST` devices.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Collection
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HassJob, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration
from homeassistant.util import dt as dt_util

from .const import DOMAIN, NEVER_UNLOAD
from .devices import device_entities, device_name

if TYPE_CHECKING:
    from .manager import OffDutyManager

DAYS = 30
# From this many new devices of one integration on, they are one line.
GROUP = 5
# The same for all the devices that are left, whatever integration they are of.
HOUSE = 20
# Never more than the newest ones are looked at, or remembered.
MOST = 500
# A new device gets its entities a moment later, and an integration adds its devices one by one.
_SETTLE = timedelta(seconds=10)
# The kinds of integrations whose devices are not things somebody switches off.
_NO_DEVICE = ("entity", "helper", "service", "system", "virtual")


def _moment(text: Any) -> datetime | None:
    at = dt_util.parse_datetime(text) if isinstance(text, str) else None
    return at if at is not None and at.tzinfo is not None else None


class NewDevices:
    """Knows which devices are new, and which of them nobody has to be asked about any more."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, changed: Callable[[], None]) -> None:
        self.hass = hass
        self.manager = manager
        self.since = dt_util.utcnow()
        # Device id -> when Home Assistant made it.
        self.answered: dict[str, datetime] = {}
        self._changed = changed
        # What the panel was told after the last change.
        self._told: list[dict[str, Any]] = []
        self._unsubs: list[CALLBACK_TYPE] = []
        self._cancel_timer: CALLBACK_TYPE | None = None

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """A store from before this was kept has no such key: what is new counts from now."""
        saved = saved if isinstance(saved, dict) else {}
        now = dt_util.utcnow()
        # Never in the future: a clock that was wrong once would keep every device from being new.
        self.since = min(_moment(saved.get("since")) or now, now)
        answered = saved.get("answered")
        self.answered = {
            device_id: at
            for device_id, text in (answered.items() if isinstance(answered, dict) else ())
            if (at := _moment(text))
        }

    def saved(self) -> dict[str, Any]:
        return {
            "since": self.since.isoformat(),
            **({"answered": {k: at.isoformat() for k, at in self.answered.items()}} if self.answered else {}),
        }

    # ------------------------------------------------------------------ lifecycle

    @callback
    def async_start(self) -> None:
        """Listen for new devices. Every change of a rule reloads Off Duty and comes past here."""
        self._note()
        self._unsubs = [
            self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._registry_changed),
            self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._registry_changed),
        ]

    @callback
    def async_stop(self) -> None:
        while self._unsubs:
            self._unsubs.pop()()
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _registry_changed(self, event: Event[Any]) -> None:
        """Something was added or removed: look once it is quiet, and once for all of it."""
        if event.data["action"] == "update" and "disabled_by" not in event.data["changes"]:
            return
        if self._cancel_timer is None:
            job = HassJob(self._look, "off_duty new devices", cancel_on_shutdown=True)
            self._cancel_timer = async_call_later(self.hass, _SETTLE, job)

    @callback
    def _look(self, _now: datetime) -> None:
        self._cancel_timer = None
        lines = self.manager.scanner.snapshot()["new"]
        if lines != self._told:
            self._told = lines
            self._changed()

    # ------------------------------------------------------------------ what is new

    def _new(self) -> list[dr.DeviceEntry]:
        """The devices that are new, the newest first."""
        now = dt_util.utcnow()
        since = max(self.since, now - timedelta(days=DAYS))
        found = [d for d in dr.async_get(self.hass).devices if since < d.created_at <= now]
        return sorted(found, key=lambda d: (d.created_at, d.id), reverse=True)[:MOST]

    def _has_rule(self, device: dr.DeviceEntry) -> bool:
        return device.id in self.manager.devices or self.manager.follows_a_rule(device)

    @callback
    def _note(self) -> None:
        """Remember who has a rule, so that nobody is asked about a device whose rule is deleted. Forget the old ones."""
        found = {**self.answered, **{d.id: d.created_at for d in self._new() if self._has_rule(d)}}
        old = dt_util.utcnow() - timedelta(days=DAYS)
        newest = sorted(((at, k) for k, at in found.items() if at > old), reverse=True)[:MOST]
        self.answered = {device_id: at for at, device_id in newest}

    def _question(self, device: dr.DeviceEntry) -> dict[str, Any] | None:
        """What to ask about a new device: with a `signal` whether it must stay on, else whether it is ever off."""
        entry = self.hass.config_entries.async_get_entry(device.config_entry_id)
        if entry is None or entry.disabled_by or device.disabled_by or entry.domain == DOMAIN:
            return None
        if device.entry_type is dr.DeviceEntryType.SERVICE:
            return None
        if signal := self.manager.scanner.watch_signal(device):
            return {"signal": signal}
        if entry.domain in NEVER_UNLOAD:
            return None
        try:
            if async_get_loaded_integration(self.hass, entry.domain).integration_type in _NO_DEVICE:
                return None
        except IntegrationNotLoaded:
            return None
        dev_reg = dr.async_get(self.hass)
        above = dev_reg.async_get(device.via_device_id) if device.via_device_id else None
        if above is not None and above.config_entry_id == device.config_entry_id:
            return None
        entities = [e for e in device_entities(er.async_get(self.hass), device.id) if e.disabled_by is None]
        return {"signal": None} if any(e.domain != "device_tracker" for e in entities) else None

    def _open(self, device: dr.DeviceEntry) -> bool:
        return device.id not in self.manager.scanner.ignored and not self._has_rule(device)

    @callback
    def lines(self, suggested: Collection[str] = ()) -> list[dict[str, Any]]:
        """What the panel asks, the newest first. `suggested`: devices with a suggestion of their own, which says more.

        One device is {"id", "name", "integration", "signal"}, several are {"devices", "integration"}, with a
        "signal" when it is the same for all of them. Whether they are
        one line goes by all that were asked about, so that the rest stays one line while they are answered.
        """
        asked = [(device, found) for device in self._new() if (found := self._question(device))]
        by_entry = Counter(device.config_entry_id for device, _ in asked)
        big = {entry_id for entry_id, n in by_entry.items() if n >= GROUP}
        house = sum(n for entry_id, n in by_entry.items() if entry_id not in big) >= HOUSE
        lines: dict[str, list[tuple[dr.DeviceEntry, dict[str, Any]]]] = {}
        for device, found in asked:
            if device.id in self.answered or device.id in suggested or not self._open(device):
                continue
            key = device.config_entry_id if device.config_entry_id in big else "" if house else device.id
            lines.setdefault(key, []).append((device, found))
        return [self._line(key, line) for key, line in lines.items()]

    def _line(self, key: str, line: list[tuple[dr.DeviceEntry, dict[str, Any]]]) -> dict[str, Any]:
        device, found = line[0]
        integration, _ = self.manager.integration(device.id)
        if len(line) == 1:
            return {"id": device.id, "name": device_name(device), "integration": integration, **found}
        # All of one kind that should always be on, such as the units of a mesh: the line asks that, and not both.
        signals = {found["signal"] for _, found in line}
        signal = signals.pop() if len(signals) == 1 else None
        return {
            "devices": [d.id for d, _ in line],
            "integration": integration if key else None,
            **({"signal": signal} if signal else {}),
        }

    @property
    def offered(self) -> set[str]:
        """The devices the panel asks about right now."""
        lines = self.manager.scanner.snapshot()["new"]
        return {device_id for line in lines for device_id in line.get("devices") or [line["id"]]}

    @property
    def left_out(self) -> int:
        """How many devices would be asked about, had nobody said no to their line."""
        return sum(1 for d in self._new() if d.id in self.answered and self._open(d) and self._question(d))

    # ------------------------------------------------------------------ answers

    @callback
    def async_none(self, device_ids: list[str]) -> None:
        """None of these devices of one line. Only the ones that were asked about.

        For one that looks as if it must stay on, the history would ask the same thing again: it is ignored.
        """
        offered = self.offered
        for device in self._new():
            if device.id not in offered or device.id not in device_ids:
                continue
            if self.manager.scanner.watch_signal(device):
                self.manager.scanner.ignored.add(device.id)
            else:
                self.answered[device.id] = device.created_at
        self._changed()

    @callback
    def async_forget(self) -> None:
        """Ask again, also about devices whose rule was deleted."""
        self.answered.clear()
        self._note()
