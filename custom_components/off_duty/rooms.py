"""Since when a room is empty, for the rule "a room is empty".

A room is a room (area) of Home Assistant. Who is in it, its sensors say: every binary sensor there for occupancy,
presence or motion. Somebody is there while one of them is on. The room is empty while all of them are off, and the
rule holds once that lasted for its minutes.

Which sensors those are is not kept in the rule. It is looked up on every pass, so a sensor somebody puts in the room
later counts by itself, and one that moves to another room counts there. In the room is a sensor that has the room
itself, or that has none and is on a device in it: as Home Assistant shows it. A hidden sensor counts, because hiding
is about dashboards. A disabled one does not.

Left out for a device are its own sensors, and those of the integration Off Duty would unload for it: they are gone
while it is off duty, and nobody would see somebody come in. A sensor of another integration that Off Duty has unloaded
at the moment is left out for as long as that lasts. When only those are left, the last answer stands.

The rule may unload an integration on this, so the time is never longer than what is known. It is counted as for an
entity nobody uses (idle.py):

- It begins when the last of the sensors went off.
- While one of them is unavailable nobody knows whether somebody is there, unless another one is on. The time stands
  still then, and so does the answer. A restart is such a gap too.
- A sensor that is added counts from then on. That it is new is no sign of somebody.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime
from typing import Any

from homeassistant.const import STATE_ON
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_ROOM, DOMAIN, ROOM_GONE, ROOM_NO_SENSOR, ROOM_OWN_SENSOR, ROOM_SENSORS
from .devices import device_entities, is_own_entity
from .idle import IN_USE, KEPT, NOT_IN_USE, IdleTrack, lasts, same_use
from .rules import UNSEEN


def room_name(hass: HomeAssistant, room: str | None) -> str:
    """The name of a room. Of one that is gone the id: that is all there is left of it."""
    area = ar.async_get(hass).async_get_area(room) if room else None
    return area.name if area else room or ""


def all_in(hass: HomeAssistant, room: str) -> list[er.RegistryEntry]:
    """Every sensor in this room that says whether somebody is there."""
    ent_reg = er.async_get(hass)
    found = list(er.async_entries_for_area(ent_reg, room))
    for device in dr.async_entries_for_area(dr.async_get(hass), room):
        # One with a room of its own is there, not where its device is.
        found += [entity for entity in device_entities(ent_reg, device.id) if entity.area_id is None]
    return [
        entity
        for entity in found
        if entity.domain == "binary_sensor"
        and (entity.device_class or entity.original_device_class) in ROOM_SENSORS
        and entity.disabled_by is None
        and entity.platform != DOMAIN
    ]


def _not_its_own(hass: HomeAssistant, device_id: str, found: list[er.RegistryEntry]) -> list[er.RegistryEntry]:
    return [
        entity
        for entity in found
        if entity.device_id != device_id and not is_own_entity(hass, device_id, entity.entity_id)
    ]


def sensors_in(hass: HomeAssistant, device_id: str, room: str, resting: Collection[str] = ()) -> tuple[str, ...]:
    """The sensors that say for this device whether somebody is in the room.

    `resting` are the config entries Off Duty keeps unloaded: their sensors say nothing on purpose.
    """
    found = _not_its_own(hass, device_id, all_in(hass, room))
    return tuple(sorted(entity.entity_id for entity in found if entity.config_entry_id not in resting))


def refused_room(hass: HomeAssistant, device_id: str, room: str) -> str | None:
    """Why a rule for this device cannot go by this room, as an error key, or None."""
    if ar.async_get(hass).async_get_area(room) is None:
        return ROOM_GONE
    if not (found := all_in(hass, room)):
        return ROOM_NO_SENSOR
    return None if _not_its_own(hass, device_id, found) else ROOM_OWN_SENSOR


def choices(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    """The rooms a rule for this device can go by, each with its sensors. For the editor."""
    found = [
        {"id": area.id, "name": area.name, "sensors": list(sensors_in(hass, device_id, area.id))}
        for area in ar.async_get(hass).async_list_areas()
    ]
    return sorted((room for room in found if room["sensors"]), key=lambda room: room["name"].casefold())


@dataclass
class RoomTrack(IdleTrack):
    """Since when the room is empty: `below_since`, or None while somebody is there or nothing is known."""

    # The sensors that count now. The manager looks them up.
    sensors: tuple[str, ...] = ()
    # Since when the room has none, which may be only for a moment.
    without: datetime | None = None

    def look_in(self, hass: HomeAssistant, now: datetime, changed: State | None = None) -> bool:
        """What the sensors say now. False when nobody can tell: then the last answer stands.

        `changed` is a state one of them had just now, also when it has another one already.
        """
        states = [changed if changed and changed.entity_id == s else hass.states.get(s) for s in self.sensors]
        if any(state and state.state == STATE_ON for state in states):
            self.look(IN_USE, now, now)
            return True
        if not states or any(state is None or state.state in UNSEEN for state in states):
            # Always from now: when it went away says nothing about how long the others were looked at.
            self.look("", now, now)
            return False
        # After a gap from now: which of the sensors made the gap is not kept, and it may not be there any more.
        last = max(state.last_changed for state in states if state)
        self.look(NOT_IN_USE, now if self.away and self.gap else last, now)
        return True


def room_track(condition: dict) -> RoomTrack:
    """The track of a condition that was not looked at yet.

    A room that has to be empty for 2 minutes is written in the store after 2 minutes, not after the usual 10: after a
    crash its device would be on duty again until those are over.
    """
    return RoomTrack(keep=min(KEPT, lasts(condition)))


def count_for_room(
    hass: HomeAssistant, tracks: list[tuple[dict, IdleTrack]], device_id: str, condition: dict, now: datetime
) -> RoomTrack | None:
    """The count of a condition that may not be saved yet: the one Off Duty has, or what Home Assistant knows.

    None for a room nobody can tell about, because it has no sensor or is gone.
    """
    if refused_room(hass, device_id, condition[CONF_ROOM]):
        return None
    for one, track in tracks:
        if isinstance(track, RoomTrack) and track.mark and same_use(one, condition):
            return track
    track = room_track(condition)
    track.sensors = sensors_in(hass, device_id, condition[CONF_ROOM])
    track.look_in(hass, now)
    return track


def room_shown(hass: HomeAssistant, condition: dict, track: RoomTrack, now: datetime) -> dict[str, Any]:
    """What a condition reads, for the panel: whether somebody is there, which sensor decides that, since when not."""
    states = {sensor: state.state if (state := hass.states.get(sensor)) else None for sensor in track.sensors}
    on = next((sensor for sensor, said in states.items() if said == STATE_ON), None)
    lost = next((sensor for sensor, said in states.items() if said is None or said in UNSEEN), None)
    occupied = True if on else None if lost or not states else False
    since = (now - track.counted(now)).isoformat() if track.below_since is not None and not on else None
    return {
        CONF_ROOM: condition[CONF_ROOM],
        "sensors": len(states),
        "occupied": occupied,
        "entity": on or lost,
        "empty_since": since,
    }
