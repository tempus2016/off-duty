"""Lookups in the device and entity registries that several modules share."""

from __future__ import annotations

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import DOMAIN, NEVER_UNLOAD


def device_name(device: dr.DeviceEntry) -> str:
    return device.name_by_user or device.name or device.id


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
