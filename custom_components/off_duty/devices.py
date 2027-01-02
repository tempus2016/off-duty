"""Lookups in the device and entity registries that several modules share."""

from __future__ import annotations

from collections.abc import Container

from homeassistant.config_entries import ConfigEntry
from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_NOT_HOME
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    AWAY_GONE,
    AWAY_NOBODY,
    AWAY_OWN_TRACKER,
    AWAY_UNTRACKED,
    CALENDAR_GONE,
    CONF_ATTRIBUTE,
    CONF_ENTITY,
    CONF_PERSON,
    DOMAIN,
    FOLLOW_GONE,
    MQTT_DESCRIBES,
    MQTT_DOMAIN,
    NEVER_UNLOAD,
    NO_RELOAD_HUB,
    NO_RELOAD_NO_ENTRY,
    PERSON_DOMAIN,
)
from .rules import UNSEEN, Said, attribute_says, follow_problem


def device_name(device: dr.AnyDeviceEntry) -> str:
    return device.name_by_user or device.name or device.id


# A child device is a part of another one, such as a channel of a relay. Home Assistant gives it a name, a room and
# labels. What is about the hardware (make, network card, hub) is only on its parent, and asking the child for it
# stops working in Home Assistant 2027.9. So ask with the next three.


def hardware(registry: dr.DeviceRegistry, device: dr.AnyDeviceEntry | None) -> dr.DeviceEntry | None:
    """The device itself, or for a child device the one it is a part of."""
    if isinstance(device, dr.ChildDeviceEntry):
        return registry.async_get(device.parent_device_id, include_child_devices=False)
    return device


def above(device: dr.AnyDeviceEntry) -> str | None:
    """The device this one is reached through, by device id: its hub, or for a child device its parent."""
    return device.parent_device_id if isinstance(device, dr.ChildDeviceEntry) else device.via_device_id


def is_service(registry: dr.DeviceRegistry, device: dr.AnyDeviceEntry) -> bool:
    """Whether this is no thing in the house but a service."""
    found = hardware(registry, device)
    return found is not None and found.entry_type is dr.DeviceEntryType.SERVICE


def devices_of_entry(registry: dr.DeviceRegistry, entry_id: str, watched: Container[str]) -> list[dr.AnyDeviceEntry]:
    """The devices that decide together whether this config entry may be unloaded.

    `watched` are the devices with a rule. A child device with a rule of its own counts like any other device: one
    that must stay on keeps the integration loaded. One without a rule goes with its parent, so it is left out.
    """
    children = dr.async_child_entries_for_config_entry(registry, entry_id)
    return [*dr.async_entries_for_config_entry(registry, entry_id), *(d for d in children if d.id in watched)]


def unit_of(hass: HomeAssistant, entity_id: str | None) -> str:
    """The unit of an entity, or nothing. No longer than a unit is: an integration can write anything there."""
    if not entity_id:
        return ""
    state = hass.states.get(entity_id)
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
    if unit is None and (entity := er.async_get(hass).async_get(entity_id)):
        # While Home Assistant starts, an entity may have no state yet.
        unit = entity.unit_of_measurement
    return str(unit or "")[:20]


def reading(hass: HomeAssistant, condition: dict) -> Said:
    """What the entity of a condition says: its state, or the attribute the condition looks at.

    An entity that is unavailable or unknown says nothing in its attributes either.
    """
    entity_id, attribute = condition.get(CONF_ENTITY), condition.get(CONF_ATTRIBUTE)
    if (state := hass.states.get(entity_id) if entity_id else None) is None:
        return None
    if not attribute or state.state in UNSEEN:
        return state.state
    return attribute_says(state.attributes.get(attribute))


def condition_unit(hass: HomeAssistant, condition: dict) -> str:
    """The unit of the number a condition reads. An attribute has none: the unit of an entity is that of its state."""
    return "" if condition.get(CONF_ATTRIBUTE) else unit_of(hass, condition.get(CONF_ENTITY))


def siblings(hass: HomeAssistant, device_id: str) -> list[dr.DeviceEntry]:
    """The other devices of the same config entry, or none when Off Duty never unloads that entry."""
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device else None
    if entry is None or entry.domain in NEVER_UNLOAD:
        return []
    return [d for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id) if d.id != device_id]


def device_entities(ent_reg: er.EntityRegistry, device_id: str, disabled: bool = False) -> list[er.RegistryEntry]:
    """The entities of a device without those of Off Duty. `disabled`: with those that somebody has to enable first."""
    return [e for e in er.async_entries_for_device(ent_reg, device_id, disabled) if e.platform != DOMAIN]


def telling_states(hass: HomeAssistant, device_id: str) -> list[str | None]:
    """What `telling_entities` say now, to work out whether every one of them is unavailable.

    The tracker of a router never gets unavailable when a device is gone: it says "not_home". When nothing else is
    available that means the same, so it is left out then. At home it does count: a device on a cable has no
    Wi-Fi band, and is there all the same. A device with only a tracker is judged by it, as before: a phone that
    left the house is not missing. Nor is one a tracker with a place (GPS) says is somewhere else.
    """
    states = [hass.states.get(e.entity_id) for e in telling_entities(hass, device_id)]
    vouching = [state for state in states if state is None or not _off_the_network(state)]
    return [state.state if state else None for state in vouching or states]


def _off_the_network(state: State) -> bool:
    return (
        state.domain == "device_tracker"
        and state.state == STATE_NOT_HOME
        and state.attributes.get("source_type") == "router"
    )


def telling_entities(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    """The entities that tell whether the device is there. THE list for "is it gone" and "is it back".

    Not every entity on a device comes from the device. A helper, or another integration, can be linked
    to it, and over MQTT a second tool can add entities to a device of Zigbee2MQTT. Those stay available
    when the device is dead, so they would vouch for it for ever. Left out, in this order:

    - entities somebody disabled (they have no state), and Off Duty's own;
    - entities of another config entry than the device's;
    - for MQTT, entities of a source that only names the device, when another source describes it.

    Each step is skipped when it would leave nothing: a device is then judged by what it has. So the list
    only ever gets shorter than "all of them", which is towards the alert for a device that must stay on,
    and towards not seeing a device that is off duty.
    """
    entities = [e for e in device_entities(er.async_get(hass), device_id) if e.disabled_by is None]
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return entities
    # One without a config entry: nothing says whose it is, so it stays in.
    entities = [e for e in entities if e.config_entry_id in (None, device.config_entry_id)] or entities
    return _of_describing_sources(hass, entities)


def _of_describing_sources(hass: HomeAssistant, entities: list[er.RegistryEntry]) -> list[er.RegistryEntry]:
    """Leave out the MQTT entities of a source that only refers to the device.

    Every MQTT entity has the same platform and config entry, whoever announced it. What differs is the
    discovery message: the tool the device comes from describes it (manufacturer, model, the hub it is
    connected through), and a tool that adds entities to it gives only the identifiers and maybe the name.
    A source is the `origin` name of the message; details given in one message count for the whole source.
    When no source describes the device, or every one does, nothing can be told and all entities stay.

    Home Assistant keeps the messages for its MQTT debug page and offers no other way to read them. An
    entity it has no message for (from YAML, or not announced since the start) stays in, and so does
    everything when what it keeps ever looks different: that is how it was before this was looked at.
    """
    try:
        known = hass.data[MQTT_DOMAIN].debug_info_entities
        sources: dict[str, bool] = {}
        source_of: dict[str, str] = {}
        for entity in entities:
            if entity.platform != MQTT_DOMAIN or entity.entity_id not in known:
                continue
            payload = known[entity.entity_id]["discovery_data"]["discovery_payload"]
            source = str((payload.get("origin") or {}).get("name") or "")
            source_of[entity.entity_id] = source
            sources[source] = sources.get(source, False) or bool(MQTT_DESCRIBES & set(payload.get("device") or {}))
    except (KeyError, AttributeError, TypeError):
        return entities
    if not any(sources.values()):
        return entities
    return [e for e in entities if sources.get(source_of.get(e.entity_id, ""), True)] or entities


def plug_entry(hass: HomeAssistant, entity_id: str) -> tuple[ConfigEntry | None, str]:
    """The config entry Off Duty may reload to make this switch answer again, or why there is none.

    Never a hub: the entry of a Zigbee plug is the whole Zigbee network, and reloading that for one plug
    is out of proportion. Never Off Duty itself (it is in `NEVER_UNLOAD`). A switch from YAML has no entry.
    """
    entity = er.async_get(hass).async_get(entity_id)
    entry = hass.config_entries.async_get_entry(entity.config_entry_id) if entity and entity.config_entry_id else None
    if entry is None:
        return None, NO_RELOAD_NO_ENTRY
    if entry.domain in NEVER_UNLOAD:
        return None, NO_RELOAD_HUB
    return entry, ""


def refused_entity(hass: HomeAssistant, device_id: str, entity_id: str, unloads: bool = True) -> str | None:
    """Why a rule for this device cannot depend on this entity, as an error key, or None.

    A must-stay-on device is never unloaded (`unloads` is False), so its own switch is fine.
    """
    entity = er.async_get(hass).async_get(entity_id)
    if entity is not None and entity.platform == DOMAIN:
        return "off_duty_entity"
    return "own_entity" if unloads and is_own_entity(hass, device_id, entity_id) else None


def refused_follow(hass: HomeAssistant, rules: dict[str, dict], device_id: str, target: str) -> str | None:
    """Why this device cannot follow `target`, as an error key, or None. `rules` has every watched device's rule.

    A device that was removed from Home Assistant can still have a rule: it is gone all the same.
    """
    problem = follow_problem(rules, device_id, target)
    if problem is None and dr.async_get(hass).async_get(target) is None:
        return FOLLOW_GONE
    return problem


def calendar_gone(hass: HomeAssistant, entity_id: str | None) -> bool:
    """True when the calendar of a rule is not in Home Assistant: removed, disabled, or never there.

    One that only has no state yet, because its integration is still being set up, is not gone.
    """
    if not entity_id or hass.states.get(entity_id) is not None:
        return False
    entity = er.async_get(hass).async_get(entity_id)
    return entity is None or entity.disabled_by is not None


def refused_calendar(hass: HomeAssistant, device_id: str, entity_id: str) -> str | None:
    """Why a calendar rule for this device cannot use this calendar, as an error key, or None."""
    if refused := refused_entity(hass, device_id, entity_id):
        return refused
    return CALENDAR_GONE if calendar_gone(hass, entity_id) else None


def _trackers(person: State) -> list[str]:
    """The device trackers Home Assistant locates this person with."""
    return list(person.attributes.get("device_trackers") or [])


def away_people(hass: HomeAssistant, condition: dict) -> list[State]:
    """The persons an away rule waits for: the one it names, or everybody Home Assistant can locate.

    A person without a device tracker is unknown for ever, so "everybody" leaves that person out.
    """
    if person := condition.get(CONF_PERSON):
        return [state] if (state := hass.states.get(person)) else []
    return [state for state in hass.states.async_all(PERSON_DOMAIN) if _trackers(state)]


def refused_away(hass: HomeAssistant, device_id: str, condition: dict) -> str | None:
    """Why an away rule for this device cannot work, as an error key, or None.

    A tracker of the integration Off Duty would unload goes away with it: the person would be unknown from
    then on, and nobody would be seen to come home.
    """
    people = away_people(hass, condition)
    if not people:
        return AWAY_GONE if condition.get(CONF_PERSON) else AWAY_NOBODY
    if not all(_trackers(person) for person in people):
        return AWAY_UNTRACKED
    if any(is_own_entity(hass, device_id, tracker) for person in people for tracker in _trackers(person)):
        return AWAY_OWN_TRACKER
    return None


def is_own_entity(hass: HomeAssistant, device_id: str, entity_id: str) -> bool:
    """True when unloading the device's integration would take this entity down with it.

    A rule must not depend on such an entity: once unloaded, it could never say "back on".
    """
    entity = er.async_get(hass).async_get(entity_id)
    device = dr.async_get(hass).async_get(device_id)
    if entity is None or device is None or entity.config_entry_id != device.config_entry_id:
        return False
    entry = hass.config_entries.async_get_entry(device.config_entry_id)
    return entry is not None and entry.domain not in NEVER_UNLOAD
