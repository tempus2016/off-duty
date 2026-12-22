"""Off Duty: stop Home Assistant treating devices that are off on purpose as broken."""

from __future__ import annotations

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.typing import ConfigType

from .const import (
    ATTR_DEVICE_ID,
    ATTR_UNTIL,
    ATTR_UNTIL_SEEN,
    DOMAIN,
    PLATFORMS,
    SERVICE_CLEAR,
    SERVICE_SET,
    SERVICE_WAKE,
)
from .manager import OffDutyManager, unloaded_entries

type OffDutyConfigEntry = ConfigEntry[OffDutyManager]

CONFIG_SCHEMA = cv.config_entry_only_config_schema(DOMAIN)

_DEVICES = vol.All(cv.ensure_list, [cv.string])

SET_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): _DEVICES,
        vol.Optional(ATTR_UNTIL): cv.date,
        vol.Optional(ATTR_UNTIL_SEEN, default=False): cv.boolean,
    }
)
DEVICES_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): _DEVICES})


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions once; they look up the loaded entry when called."""

    def manager() -> OffDutyManager:
        entries = hass.config_entries.async_loaded_entries(DOMAIN)
        if not entries:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="not_loaded")
        return entries[0].runtime_data

    def watched(mgr: OffDutyManager, device_ids: list[str]) -> list[str]:
        unknown = [d for d in device_ids if d not in mgr.devices]
        if unknown:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_watched",
                translation_placeholders={"devices": ", ".join(unknown)},
            )
        return device_ids

    async def handle_set(call: ServiceCall) -> None:
        mgr = manager()
        if call.data.get(ATTR_UNTIL) and call.data[ATTR_UNTIL_SEEN]:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="until_or_seen")
        await mgr.async_set(
            watched(mgr, call.data[ATTR_DEVICE_ID]), call.data.get(ATTR_UNTIL), call.data[ATTR_UNTIL_SEEN]
        )

    async def handle_clear(call: ServiceCall) -> None:
        mgr = manager()
        await mgr.async_clear(watched(mgr, call.data[ATTR_DEVICE_ID]))

    async def handle_wake(call: ServiceCall) -> None:
        mgr = manager()
        await mgr.async_wake(watched(mgr, call.data[ATTR_DEVICE_ID]))

    hass.services.async_register(DOMAIN, SERVICE_SET, handle_set, schema=SET_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_CLEAR, handle_clear, schema=DEVICES_SCHEMA)
    hass.services.async_register(DOMAIN, SERVICE_WAKE, handle_wake, schema=DEVICES_SCHEMA)
    return True


async def async_setup_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> bool:
    manager = OffDutyManager(hass, entry)
    await manager.async_start()
    entry.runtime_data = manager
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    await manager.async_evaluate()
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    # A reload after an options change keeps the entries Off Duty unloaded unloaded. Disabling
    # Off Duty sets them all up again (removal is handled in async_remove_entry).
    await entry.runtime_data.async_stop(restore=entry.disabled_by is not None)
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> None:
    for entry_id in list(unloaded_entries(hass)):
        target = hass.config_entries.async_get_entry(entry_id)
        if target is not None and target.disabled_by is None and target.state is ConfigEntryState.NOT_LOADED:
            await hass.config_entries.async_setup(entry_id)
    unloaded_entries(hass).clear()


async def _options_updated(hass: HomeAssistant, entry: OffDutyConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
