"""Lookups in the device and entity registries that several modules share."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, FOLLOW_GONE, NEVER_UNLOAD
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
