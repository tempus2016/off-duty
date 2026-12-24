"""Lookups in the device and entity registries that several modules share."""

from __future__ import annotations

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    AWAY_GONE,
    AWAY_NOBODY,
    AWAY_OWN_TRACKER,
    AWAY_UNTRACKED,
    CALENDAR_GONE,
    CONF_PERSON,
    DOMAIN,
    FOLLOW_GONE,
    NEVER_UNLOAD,
    NO_RELOAD_HUB,
    NO_RELOAD_NO_ENTRY,
    PERSON_DOMAIN,
)
from .rules import follow_problem


def device_name(device: dr.DeviceEntry) -> str:
    return device.name_by_user or device.name or device.id


def siblings(hass: HomeAssistant, device_id: str) -> list[dr.DeviceEntry]:
    """The other devices of the same config entry, or none when Off Duty never unloads that entry."""
    dev_reg = dr.async_get(hass)
    device = dev_reg.async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device else None
    if entry is None or entry.domain in NEVER_UNLOAD:
        return []
    return [d for d in dr.async_entries_for_config_entry(dev_reg, entry.entry_id) if d.id != device_id]


def device_entities(ent_reg: er.EntityRegistry, device_id: str) -> list[er.RegistryEntry]:
    return [e for e in er.async_entries_for_device(ent_reg, device_id) if e.platform != DOMAIN]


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
