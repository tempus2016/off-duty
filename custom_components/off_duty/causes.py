"""One alert for one cause: must-stay-on devices that went missing for the same reason share an alert.

Only causes that Home Assistant's own data proves:

- the internet: the sensor somebody chose for it says that it is down, and the integration of the device works
  through the cloud (internet.py). No matter when it went, and one device is enough;
- a hub: the device registry says a device is reached through another one (a Zigbee bridge, a Bluetooth
  proxy), and that one is gone;
- an integration: every must-stay-on device of one config entry went missing within two minutes;
- everything: every must-stay-on device went missing within two minutes, at least three of them from at
  least two integrations.

Nothing is guessed from the network: Home Assistant does not know which device hangs on which router.
Each device stays missing for itself everywhere else (its sensor, its event, its uptime). Only the alert
is shared.
"""

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration
from homeassistant.util import dt as dt_util

from .const import CAUSE_EVERYTHING_DEVICES, CAUSE_WINDOW_SECONDS, CONF_ENTITY
from .devices import device_name, telling_entities
from .escalation import Step
from .internet import needs_internet
from .rules import all_unavailable

if TYPE_CHECKING:
    from .manager import DeviceState

HUB = "hub"
INTEGRATION = "integration"
EVERYTHING = "everything"
INTERNET = "internet"
KINDS = (HUB, INTEGRATION, EVERYTHING, INTERNET)
_CONNECTIVITY = "connectivity"


@dataclass(frozen=True)
class Cause:
    """Why several devices are gone: the hub by its name, the integration by its name, everything, or the internet."""

    kind: str
    id: str
    name: str

    @property
    def key(self) -> str:
        return f"{self.kind}_{self.id}"

    @property
    def shown(self) -> dict[str, str]:
        """What an event and a sensor say about it."""
        return {"kind": self.kind, "name": self.name}


@dataclass(frozen=True)
class Found:
    """A cause as it is now: the must-stay-on devices that are gone with it, and of a hub all that are."""

    cause: Cause
    members: tuple[str, ...]
    behind: int = 0


@dataclass
class Group:
    """An alert about a cause that was sent, and is not over."""

    cause: Cause
    # Every device the alert has named: those that were gone when it was sent, and those that joined later.
    members: list[str]
    behind: int = 0
    notified_at: datetime | None = None
    # The cause is back since then. The devices get a while to follow before the alert ends.
    over_at: datetime | None = None
    # Somebody said "I am on it": since when, and the devices that were gone with it then. It holds for those
    # only. See `OffDutyManager.async_seen_cause`.
    seen_at: datetime | None = None
    seen_for: list[str] = field(default_factory=list)
    # A message about it waits for the end of Do not disturb: which, or "". See `Alerts.release`.
    held: str = ""
    # Whether it was sent on, because nobody reacted. See escalation.py.
    step: Step | None = None

    def end_seen(self) -> None:
        self.seen_at, self.seen_for = None, []

    def saved(self) -> dict[str, Any]:
        return {
            "kind": self.cause.kind,
            "id": self.cause.id,
            "name": self.cause.name,
            "members": self.members,
            "behind": self.behind,
            "notified_at": self.notified_at.isoformat() if self.notified_at else None,
            "over_at": self.over_at.isoformat() if self.over_at else None,
            # Only when it is so: a store without it is one from before, or of an alert nobody has seen.
            **({"seen": {"at": self.seen_at.isoformat(), "for": self.seen_for}} if self.seen_at else {}),
            **({"held": self.held} if self.held else {}),
            **({"step": self.step.saved()} if self.step and self.step != Step() else {}),
        }

    @classmethod
    def restored(cls, saved: Any) -> Group | None:
        """The alert a store has, or None for anything else."""
        if not isinstance(saved, dict) or saved.get("kind") not in KINDS or not isinstance(saved.get("id"), str):
            return None
        members = [m for m in saved.get("members") or [] if isinstance(m, str)]
        behind = saved.get("behind")
        seen = saved.get("seen")
        seen = seen if isinstance(seen, dict) else {}
        seen_for = seen.get("for") if isinstance(seen.get("for"), list) else []
        return cls(
            cause=Cause(saved["kind"], saved["id"], str(saved.get("name") or "")),
            members=members,
            behind=behind if isinstance(behind, int) else 0,
            notified_at=_parse(saved.get("notified_at")),
            over_at=_parse(saved.get("over_at")),
            seen_at=_parse(seen.get("at")),
            seen_for=[m for m in seen_for if isinstance(m, str)],
            held=held if isinstance(held := saved.get("held"), str) else "",
            step=Step.restored(saved.get("step")),
        )


def _parse(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


def _states(hass: HomeAssistant, device_id: str) -> list[tuple[er.RegistryEntry, Any]]:
    """The entities that tell whether a device is there, each with its state."""
    return [(e, hass.states.get(e.entity_id)) for e in telling_entities(hass, device_id)]


def is_gone(hass: HomeAssistant, device_id: str) -> bool:
    """True when the device has entities and every one of them is unavailable, as for the missing alert."""
    found = _states(hass, device_id)
    return all_unavailable([state.state if state else None for _, state in found])


def hub_gone(hass: HomeAssistant, device_id: str) -> bool:
    """True when a hub is not there: its integration is not running, or none of its entities is available.

    A sensor that says whether the hub is connected stays available to say "no": that counts as gone too.
    A hub without entities cannot be judged, so it is never the cause.
    """
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return False
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
    if entry is not None and entry.state is not ConfigEntryState.LOADED:
        return True
    found = _states(hass, device_id)

    def gone(entity: er.RegistryEntry, state: Any) -> bool:
        if state is None or state.state == "unavailable":
            return True
        kind = state.attributes.get("device_class") or entity.device_class or entity.original_device_class
        return entity.domain == "binary_sensor" and kind == _CONNECTIVITY and state.state == "off"

    return bool(found) and all(gone(entity, state) for entity, state in found)


def _integration_name(hass: HomeAssistant, entry: ConfigEntry) -> str:
    """ "Shelly (Kitchen)", or the title alone when that says which integration it is."""
    try:
        name = async_get_loaded_integration(hass, entry.domain).name
    except IntegrationNotLoaded:
        name = entry.domain
    if not entry.title or entry.title.casefold() == name.casefold():
        return name
    return entry.title if name.casefold() in entry.title.casefold() else f"{name} ({entry.title})"


def find(
    hass: HomeAssistant,
    devices: dict[str, DeviceState],
    now: datetime,
    again: frozenset[str] = frozenset(),
    offline: bool = False,
) -> dict[str, Found]:
    """The cause of each must-stay-on device that is gone and shares one, by device id.

    A device somebody works on is left out, and so is one whose switch is off: that is its own cause. A
    device that already has an alert of its own keeps it, unless it is in `again`.

    `offline`: the internet is down. Then that explains every device that needs it, whatever else they share,
    and the other causes are looked for among the devices at home alone.
    """
    dev_reg = dr.async_get(hass)
    watched: dict[str, DeviceState] = {}
    for device_id, state in devices.items():
        if not state.must_stay_on or state.maintenance:
            continue
        plug = hass.states.get(state.rule[CONF_ENTITY]) if state.rule.get(CONF_ENTITY) else None
        if plug is None or plug.state != "off":
            watched[device_id] = state
    down = {device_id for device_id in watched if is_gone(hass, device_id)}
    free = [d for d in down if d in again or not (watched[d].missing and watched[d].cause is None)]
    if not free:
        return {}

    def entry_of(device_id: str) -> str | None:
        device = dev_reg.async_get(device_id)
        return device.config_entry_id if device else None

    def together(ids: list[str]) -> bool:
        since = [watched[d].unavailable_since or now for d in ids]
        return max(since) - min(since) <= timedelta(seconds=CAUSE_WINDOW_SECONDS)

    def ordered(ids: list[str]) -> tuple[str, ...]:
        return tuple(sorted(ids, key=lambda d: (watched[d].name.casefold(), d)))

    needing: dict[str, Found] = {}
    if offline:
        cloud = {device_id for device_id in watched if needs_internet(hass, device_id)}
        if members := [d for d in free if d in cloud]:
            needing = dict.fromkeys(members, Found(Cause(INTERNET, "down", ""), ordered(members)))
        # Only now: `ordered` reads the names of all.
        watched = {device_id: state for device_id, state in watched.items() if device_id not in cloud}
        down -= cloud
        free = [d for d in free if d not in cloud]

    found: dict[str, Found] = {}
    # A hub: the one highest up that is gone.
    gone_hubs: dict[str, bool] = {}
    behind_hub: dict[str, list[str]] = defaultdict(list)
    for device_id in free:
        device, top, seen = dev_reg.async_get(device_id), None, {device_id}
        while device is not None and (via := device.via_device_id) and via not in seen:
            seen.add(via)
            if via not in gone_hubs:
                gone_hubs[via] = hub_gone(hass, via)
            if not gone_hubs[via]:
                break
            top = via
            device = dev_reg.async_get(via)
        if top:
            behind_hub[top].append(device_id)
    children: dict[str, list[str]] = defaultdict(list)
    for device in dev_reg.devices if behind_hub else ():
        if device.via_device_id and device.disabled_by is None:
            children[device.via_device_id].append(device.id)
    for hub_id, ids in behind_hub.items():
        hub = dev_reg.async_get(hub_id)
        # The hub may have a rule itself: then it is one of them.
        members = [*ids, *([hub_id] if hub_id in free and hub_id not in ids else [])]
        todo, below = list(children[hub_id]), set()
        while todo:
            if (child := todo.pop()) not in below and child != hub_id:
                below.add(child)
                todo.extend(children[child])
        cause = Cause(HUB, hub_id, device_name(hub) if hub else hub_id)
        group = Found(cause, ordered(members), sum(1 for d in below if is_gone(hass, d)))
        found.update(dict.fromkeys(members, group))

    # An integration: all its must-stay-on devices, and at least two of them.
    by_entry: dict[str, list[str]] = defaultdict(list)
    for device_id in watched:
        if entry_id := entry_of(device_id):
            by_entry[entry_id].append(device_id)
    for entry_id, ids in by_entry.items():
        members = [d for d in ids if d in free and d not in found]
        entry = hass.config_entries.async_get_entry(entry_id)
        if entry is None or len(members) < 2 or not set(ids) <= down or not together(members):
            continue
        group = Found(Cause(INTEGRATION, entry_id, _integration_name(hass, entry)), ordered(members))
        found.update(dict.fromkeys(members, group))

    # Everything, unless one hub or one integration explains it all: that says more.
    explained = {found[d].cause.key if d in found else None for d in free}
    if (
        len(free) >= CAUSE_EVERYTHING_DEVICES
        and down == set(watched)
        and len({entry_of(d) for d in free}) >= 2
        and together(free)
        and (None in explained or len(explained) > 1)
    ):
        return needing | dict.fromkeys(free, Found(Cause(EVERYTHING, "all", ""), ordered(free)))
    return needing | found
