"""Updates of the devices Off Duty watches: what waits for one that is loaded, and leaving one alone that is being installed.

WHAT WAITS

`waiting_now` reads the `update` entities of a device as they are now, for its row and its page. One that is unavailable
says nothing. What a visit at night found while the integration was unloaded is another thing, and comes with its day:
see visits.py. Off Duty never installs, skips or hides an update.

WHILE ONE IS BEING INSTALLED

A device can go off duty in the middle of it: its rule begins to hold, a mode or a holiday starts, or its plug draws
little because the device restarts. Unloading its integration then can break off the installation. So the device is off
duty as always, and its integration stays loaded until the installation is done (`UpdateGuard.holds`). For the same
reason the script that runs before the device goes off duty waits, as it may cut the power, and an integration of a
switch that hangs is not reloaded.

- An entity that becomes unavailable in the middle counts as installing for another `SILENT`: many devices restart.
- Never longer than `LIMIT` after it was first seen: a value that hangs must not keep an integration loaded for ever.

Nothing of this is stored. After a restart of Home Assistant an installation that still goes on is seen again.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN
from .devices import device_entities
from .visits import MAX_UPDATES, MAX_VERSION, update_entities

LIMIT = timedelta(hours=2)
SILENT = timedelta(minutes=10)


@dataclass
class Installing:
    """An update entity that said that it installs: since when, and when it last did."""

    since: datetime
    last: datetime


def waiting_now(hass: HomeAssistant, device_ids: list[str]) -> list[dict[str, str]]:
    """The updates that wait for these devices now, and the entity of each. Not one that is being installed."""
    found = []
    for entity_id in update_entities(hass, device_ids):
        state = hass.states.get(entity_id)
        if state is None or state.state != STATE_ON or state.attributes.get("in_progress"):
            continue
        version = str(state.attributes.get("latest_version") or "?")
        found.append({"entity": entity_id, "version": version[:MAX_VERSION]})
    return found[:MAX_UPDATES]


class UpdateGuard:
    """Knows which updates are being installed. The manager asks it to look on every pass."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass

    @property
    def _seen(self) -> dict[str, Installing]:
        """By entity. In `hass.data`: a change of a rule in the middle starts Off Duty again, and the limit goes on."""
        return self.hass.data.setdefault(DOMAIN, {}).setdefault("installing", {})

    @callback
    def look(self, now: datetime) -> None:
        seen = self._seen
        busy = {
            state.entity_id
            for state in self.hass.states.async_all("update")
            if state.state != STATE_UNAVAILABLE and state.attributes.get("in_progress")
        }
        for entity_id in busy:
            seen.setdefault(entity_id, Installing(now, now)).last = now
        for entity_id, one in list(seen.items()):
            # The clock may have been set back.
            one.since, one.last = min(one.since, now), min(one.last, now)
            state = self.hass.states.get(entity_id)
            silent = state is not None and state.state == STATE_UNAVAILABLE and now - one.last < SILENT
            if entity_id not in busy and not silent:
                del seen[entity_id]

    def _installs(self, entity_id: str) -> bool:
        one = self._seen.get(entity_id)
        return one is not None and one.last - one.since < LIMIT

    def holds(self, entry_id: str | None) -> bool:
        """Whether this integration runs and must not be unloaded now, because one of its devices installs an update."""
        entry = self.hass.config_entries.async_get_entry(entry_id) if entry_id else None
        if entry is None or entry.state is not ConfigEntryState.LOADED or not self._seen:
            return False
        entities = er.async_entries_for_config_entry(er.async_get(self.hass), entry.entry_id)
        return any(self._installs(entity.entity_id) for entity in entities)

    def holds_device(self, device_id: str) -> bool:
        """The same for one device, also of an integration that is never unloaded."""
        if not self._seen:
            return False
        return any(self._installs(e.entity_id) for e in device_entities(er.async_get(self.hass), device_id))
