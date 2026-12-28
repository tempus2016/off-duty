"""What a device can say about itself while it still shows as available: its battery, when it last spoke, a value.

The first two are for devices that must stay on and run on a battery, such as a Zigbee leak sensor. Such a device
shows as available for hours or days after it stopped: nothing in Home Assistant makes it unavailable until
its hub gives up on it, and some hubs never do.

The battery is read from the entities of the device that have the device class battery: a sensor in percent,
or a binary sensor that is on while the battery is low. With several (a lock with two cells) the lowest
counts. A battery that is unavailable or unknown says nothing, so the last answer stands.

"Last heard" is, when the device has one, what its sensor called "Last seen" says: a sensor with a moment in
it, as Zigbee2MQTT can make. That is what the hub itself says, and it survives a restart.

Without one it is the last moment an entity of the device reported, changed or not (`last_reported` of its
states). Only entities that the integration of the device made count: a helper that somebody attached to the
device writes its state by itself. Entities that are unavailable do not count either.

That second way does not work for MQTT. Home Assistant writes the state of an MQTT sensor only when the value
changed, so a leak sensor that reports "dry, 80%" every hour is not heard for weeks. For a device of MQTT,
which every Zigbee2MQTT device is, only a "Last seen" sensor counts, and without one nothing can be told:
the rule is refused when it is saved, and one that loses its sensor later says so and warns of nothing.

Home Assistant keeps none of this over a restart: every entity is written again when it starts, so after a
restart "last heard" is at best the moment of the restart, unless there is a "Last seen" sensor. That makes
the check late after a restart, never early.

The value is any number: the temperature in a freezer, the pressure of a boiler. A rule names the entity and one
or two limits. A value ON a limit is fine, one past it is wrong. An entity that gives no number now (unavailable,
unknown, gone) says nothing: no alert starts or ends by it, and the time the value has been wrong goes on.

Stuck is any entity that has said exactly the same for hours or days: a thermometer that hangs still answers, and
its value may be a good one. Since when is kept by Off Duty itself, because `last_changed` starts again when Home
Assistant starts and when the entity was unavailable for a moment. Neither is a change: the same before and after is
the same all along. Of what it said only a fingerprint is kept. That is enough to compare with, and what an entity
says can be long or private.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from decimal import Context, Decimal
from hashlib import sha256

from homeassistant.const import PERCENTAGE, STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    BATTERY_CLEAR_MARGIN,
    CHANGES_ONLY,
    CONF_STUCK_ENTITY,
    CONF_VALUE_ABOVE,
    CONF_VALUE_BELOW,
    CONF_VALUE_ENTITY,
    NO_LAST_SEEN,
)
from .devices import device_entities, unit_of
from .rules import UNSEEN, to_float, with_unit

_BATTERY = "battery"
_TIMESTAMP = "timestamp"
_LAST_SEEN = "last_seen"
# No more of what an entity says is shown than this.
_SHOWN = 50
# A state has 255 characters at most, so no digit of a number is ever rounded away.
_EXACT = Context(prec=255)


@dataclass
class Battery:
    """What the battery entities of a device say now."""

    # The device has a battery entity at all.
    found: bool = False
    # The lowest level in percent, or None when no sensor gives one now.
    level: float | None = None
    # A binary sensor says the battery is low.
    low: bool = False
    # Every battery entity has an answer: only then can the battery be called fine.
    complete: bool = False


def _device_class(entity: er.RegistryEntry) -> str | None:
    return entity.device_class or entity.original_device_class


def _entities(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    """The entities of the device that are in use. One somebody disabled has no state."""
    return [e for e in device_entities(er.async_get(hass), device_id) if e.disabled_by is None]


def _batteries(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    """What tells about the battery of a device: sensors in percent, and binary sensors that say it is low."""
    return [
        entity
        for entity in _entities(hass, device_id)
        if _device_class(entity) == _BATTERY and (entity.domain == "binary_sensor" or _in_percent(entity))
    ]


def _in_percent(entity: er.RegistryEntry) -> bool:
    return entity.domain == "sensor" and entity.unit_of_measurement == PERCENTAGE


def battery_sensors(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    """Those of them that give a level."""
    return [entity for entity in _batteries(hass, device_id) if _in_percent(entity)]


def battery(hass: HomeAssistant, device_id: str) -> Battery:
    """Read the battery of a device."""
    found = Battery(complete=True)
    for entity in _batteries(hass, device_id):
        found.found = True
        state = hass.states.get(entity.entity_id)
        if state is None or state.state.casefold() in UNSEEN:
            found.complete = False
        elif entity.domain == "binary_sensor":
            found.low = found.low or state.state == STATE_ON
        elif (level := to_float(state.state)) is None:
            found.complete = False
        else:
            found.level = level if found.level is None else min(found.level, level)
    found.complete = found.complete and found.found
    return found


def battery_low(read: Battery, below: float, was_low: bool) -> bool | None:
    """Whether the battery is low, or None when it cannot be told now and the last answer stands.

    Low under the limit. Fine again only some percent above it, so a battery that hovers around the limit
    is told once. A battery that is replaced jumps far over that.
    """
    if not read.found:
        return False
    if read.low or (read.level is not None and read.level < below):
        return True
    if not read.complete:
        return None
    return was_low and read.level is not None and read.level < min(below + BATTERY_CLEAR_MARGIN, 100)


def limit_passed(rule: dict, value: float) -> float | None:
    """The limit of the rule this value is past, or None for a value that is fine. On the limit is fine."""
    above, below = rule.get(CONF_VALUE_ABOVE), rule.get(CONF_VALUE_BELOW)
    if above is not None and value > above:
        return above
    return below if below is not None and value < below else None


def value_texts(hass: HomeAssistant, rule: dict, value: float | None) -> dict[str, str]:
    """The value a rule watches in words: the name of its entity, the value, and the limit it is past."""
    entity_id = rule[CONF_VALUE_ENTITY]
    state = hass.states.get(entity_id)
    unit = unit_of(hass, entity_id)
    limit = limit_passed(rule, value) if value is not None else None
    if limit is None:
        # The limits were changed since the value was read.
        limit = rule.get(CONF_VALUE_ABOVE, rule.get(CONF_VALUE_BELOW))
    return {
        "entity": state.name if state else entity_id,
        "value": "?" if value is None else with_unit(value, unit),
        "limit": with_unit(limit, unit),
    }


def fingerprint(said: str | None) -> str:
    """What stands for a state that is compared with a later one, or nothing for one that says nothing.

    "21" and "21.0" are the same: after a restart an integration may write the number it had in the other way.
    """
    if said is None or said.casefold() in UNSEEN:
        return ""
    try:
        number = Decimal(said)
        said = str(number.normalize(_EXACT)) if number.is_finite() else said
    except ArithmeticError:
        pass
    return sha256(said.encode()).hexdigest()[:16]


def stuck_text(hass: HomeAssistant, rule: dict, value: bool = True) -> str:
    """The entity that is watched for saying the same, with what it says now: "Loft temperature (21.3 °C)"."""
    entity_id = rule[CONF_STUCK_ENTITY]
    state = hass.states.get(entity_id)
    if state is None:
        return entity_id
    if not value or state.state.casefold() in UNSEEN:
        return state.name
    number = to_float(state.state)
    said = " ".join(state.state.split()) if number is None else with_unit(number, unit_of(hass, entity_id))
    if len(said) > _SHOWN:
        said = f"{said[: _SHOWN - 1]}…"
    return f"{state.name} ({said})" if said else state.name


def last_heard(hass: HomeAssistant, device_id: str, now: datetime) -> datetime | None:
    """When the device last sent something, or None when that cannot be told."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return None
    heard: datetime | None = None
    for entity in _entities(hass, device_id):
        if entity.config_entry_id != device.config_entry_id:
            continue
        state = hass.states.get(entity.entity_id)
        if state is None or state.state == STATE_UNAVAILABLE:
            continue
        if _is_last_seen(entity):
            if (seen := dt_util.parse_datetime(state.state)) is not None:
                # What the hub says. A clock that runs ahead must not hide a device that went quiet.
                return min(dt_util.as_utc(seen), now)
            continue
        if heard is None or state.last_reported > heard:
            heard = state.last_reported
    return None if _changes_only(hass, device) else heard


def quiet_problem(hass: HomeAssistant, device_id: str) -> str | None:
    """Why it cannot be told when this device last sent something, as a key, or None when it can."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None or not _changes_only(hass, device):
        return None
    mine = (e for e in _entities(hass, device_id) if e.config_entry_id == device.config_entry_id)
    return None if any(_is_last_seen(entity) for entity in mine) else NO_LAST_SEEN


def _changes_only(hass: HomeAssistant, device: dr.DeviceEntry) -> bool:
    """Its integration writes a state only when it changed, so the same value again is not heard."""
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
    return entry is not None and entry.domain in CHANGES_ONLY


def _is_last_seen(entity: er.RegistryEntry) -> bool:
    """A sensor with a moment in it that is called "last seen", in its id or in the id its integration gave it."""
    if entity.domain != "sensor" or _device_class(entity) != _TIMESTAMP:
        return False
    return _LAST_SEEN in entity.entity_id or _LAST_SEEN in str(entity.unique_id).casefold()
