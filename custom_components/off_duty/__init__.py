"""Off Duty: stop Home Assistant treating devices that are off on purpose as broken."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import datetime

import voluptuous as vol
from homeassistant.auth import EVENT_USER_REMOVED, EVENT_USER_UPDATED
from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, ServiceCall
from homeassistant.exceptions import ConfigEntryError, ServiceValidationError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.storage import UnsupportedStorageVersionError
from homeassistant.helpers.typing import ConfigType
from homeassistant.util import dt as dt_util

from .access import async_any_reader, async_check_control, async_check_wake, async_clean_readers
from .asking import forget as forget_requests
from .better_rule import async_by_person
from .buttons import buttons
from .const import (
    ATTR_DEVICE_ID,
    ATTR_MINUTES,
    ATTR_START,
    ATTR_UNTIL,
    ATTR_UNTIL_SEEN,
    ATTR_UNTIL_TIME,
    CONF_RULE,
    DOMAIN,
    PLATFORMS,
    RULE_SWITCH,
    SERVICE_CANCEL_PLAN,
    SERVICE_CLEAR,
    SERVICE_END_HOLIDAY,
    SERVICE_END_MAINTENANCE,
    SERVICE_PAUSE,
    SERVICE_PLAN,
    SERVICE_RESUME,
    SERVICE_SEEN,
    SERVICE_SET,
    SERVICE_START_HOLIDAY,
    SERVICE_START_MAINTENANCE,
    SERVICE_WAKE,
    SIGNAL_UPDATE,
)
from .daily import daily
from .entries import async_in_time
from .houses import forget as forget_houses
from .known_devices import async_load
from .manager import OffDutyManager, unloaded_entries, wake_end
from .migrate import async_migrate_entry as _migrate_entry
from .panel import async_add_card, async_add_panel, async_remove_card, async_remove_panel, async_serve_panel
from .planned_off import PLAN_NONE, moment
from .renames import Renames
from .sentences import Sentences
from .tags import Tags
from .versions import history
from .watchdog import forget as forget_watchdog
from .websocket import async_register_commands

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
# By the clock where Home Assistant is, unless the time says another zone.
PLAN_SCHEMA = vol.Schema(
    {
        vol.Required(ATTR_DEVICE_ID): _DEVICES,
        vol.Required(ATTR_START): cv.datetime,
        vol.Required(ATTR_UNTIL): cv.datetime,
    }
)
CANCEL_PLAN_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): _DEVICES, vol.Optional(ATTR_START): cv.datetime})
HOLIDAY_SCHEMA = vol.Schema({vol.Optional(ATTR_DEVICE_ID): _DEVICES, vol.Optional(ATTR_UNTIL): cv.date})
DEVICES_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): _DEVICES})
_FOR_A_WHILE = {
    vol.Optional(ATTR_MINUTES): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
    vol.Optional(ATTR_UNTIL_TIME): cv.time,
}
WAKE_SCHEMA = vol.Schema({vol.Required(ATTR_DEVICE_ID): _DEVICES, **_FOR_A_WHILE})
PAUSE_SCHEMA = vol.Schema(_FOR_A_WHILE)


async def async_setup(hass: HomeAssistant, config: ConfigType) -> bool:
    """Register the actions and commands once; they look up the loaded entry when called."""
    async_register_commands(hass)
    await async_serve_panel(hass)
    await async_load(hass)
    # Once, and not by the manager: that one is gone during every reload of Off Duty.
    Renames(hass).async_start()
    # Once as well: an alert goes on through a reload of Off Duty, and so do the buttons under it.
    buttons(hass).async_start()
    # And once: somebody who scans a tag during a reload is not left standing there.
    Tags(hass).async_start()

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

    async def handle_plan(call: ServiceCall) -> None:
        mgr = manager()
        devices = list(dict.fromkeys(watched(mgr, call.data[ATTR_DEVICE_ID])))
        start, until = moment(call.data[ATTR_START]), moment(call.data[ATTR_UNTIL])
        if found := mgr.refused_plan(devices, start, until):
            raise ServiceValidationError(
                translation_domain=DOMAIN, translation_key=found[0], translation_placeholders={"name": found[1]}
            )
        await mgr.async_plan(devices, start, until)

    async def handle_cancel_plan(call: ServiceCall) -> None:
        mgr = manager()
        start = moment(call.data[ATTR_START]) if ATTR_START in call.data else None
        found = await mgr.async_cancel_plan(watched(mgr, call.data[ATTR_DEVICE_ID]), start)
        if start is not None and not found:
            # A time that was typed wrong, most likely. Without a time there is nothing to get wrong.
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key=PLAN_NONE)

    def end(call: ServiceCall) -> datetime | None:
        """When a wake or a pause ends: after some minutes, at a time, or not by itself."""
        minutes, at = call.data.get(ATTR_MINUTES), call.data.get(ATTR_UNTIL_TIME)
        if minutes is not None and at is not None:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="minutes_or_until_time")
        return wake_end(dt_util.utcnow(), minutes, at)

    async def handle_wake(call: ServiceCall) -> None:
        await async_check_wake(hass, call.context)
        mgr = manager()
        until = end(call)
        await mgr.async_wake(watched(mgr, call.data[ATTR_DEVICE_ID]), until, await async_by_person(hass, call.context))

    async def handle_pause(call: ServiceCall) -> None:
        mgr = manager()
        await mgr.async_pause(end(call))

    async def handle_resume(call: ServiceCall) -> None:
        await manager().async_resume()

    def must_stay_on(mgr: OffDutyManager, device_ids: list[str]) -> list[str]:
        others = [mgr.devices[d].name for d in watched(mgr, device_ids) if not mgr.devices[d].must_stay_on]
        if others:
            raise ServiceValidationError(
                translation_domain=DOMAIN,
                translation_key="not_must_stay_on",
                translation_placeholders={"devices": ", ".join(others)},
            )
        return device_ids

    async def handle_start_maintenance(call: ServiceCall) -> None:
        mgr = manager()
        until = end(call)
        await mgr.async_start_maintenance(must_stay_on(mgr, call.data[ATTR_DEVICE_ID]), until)

    async def handle_end_maintenance(call: ServiceCall) -> None:
        mgr = manager()
        await mgr.async_end_maintenance(must_stay_on(mgr, call.data[ATTR_DEVICE_ID]))

    async def handle_seen(call: ServiceCall) -> None:
        mgr = manager()
        mgr.async_seen(watched(mgr, call.data[ATTR_DEVICE_ID]))

    async def handle_start_holiday(call: ServiceCall) -> None:
        mgr = manager()
        if ATTR_DEVICE_ID in call.data:
            devices = watched(mgr, call.data[ATTR_DEVICE_ID])
            # A device that must stay on must do so on holiday too.
            devices = [d for d in devices if not mgr.devices[d].must_stay_on]
        else:
            devices = mgr.holiday_choice
        if not devices:
            raise ServiceValidationError(translation_domain=DOMAIN, translation_key="no_holiday_devices")
        await mgr.async_start_holiday(devices, call.data.get(ATTR_UNTIL))

    async def handle_end_holiday(call: ServiceCall) -> None:
        await manager().async_end_holiday()

    def controls(handler: Callable[[ServiceCall], Awaitable[None]]) -> Callable[[ServiceCall], Awaitable[None]]:
        """For an action that can be for administrators only: all but waking a device, which has a check of its own. See access.py."""

        async def checked(call: ServiceCall) -> None:
            await async_check_control(hass, call.context)
            await handler(call)

        return checked

    for service, handler, schema in (
        (SERVICE_START_HOLIDAY, controls(handle_start_holiday), HOLIDAY_SCHEMA),
        (SERVICE_END_HOLIDAY, controls(handle_end_holiday), vol.Schema({})),
        (SERVICE_SET, controls(handle_set), SET_SCHEMA),
        (SERVICE_PLAN, controls(handle_plan), PLAN_SCHEMA),
        (SERVICE_CANCEL_PLAN, controls(handle_cancel_plan), CANCEL_PLAN_SCHEMA),
        (SERVICE_CLEAR, controls(handle_clear), DEVICES_SCHEMA),
        (SERVICE_WAKE, handle_wake, WAKE_SCHEMA),
        (SERVICE_PAUSE, controls(handle_pause), PAUSE_SCHEMA),
        (SERVICE_RESUME, controls(handle_resume), vol.Schema({})),
        (SERVICE_START_MAINTENANCE, controls(handle_start_maintenance), WAKE_SCHEMA),
        (SERVICE_END_MAINTENANCE, controls(handle_end_maintenance), DEVICES_SCHEMA),
        (SERVICE_SEEN, controls(handle_seen), DEVICES_SCHEMA),
    ):
        hass.services.async_register(DOMAIN, service, handler, schema=schema)
    return True


async def async_migrate_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> bool:
    """Called by Home Assistant when the entry has another version than the config flow. See migrate.py."""
    return await _migrate_entry(hass, entry)


async def async_setup_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> bool:
    # Before anything listens for a change of the options: this one needs no reload, so it cannot start one.
    await async_clean_readers(hass, entry)
    manager = OffDutyManager(hass, entry)
    try:
        await manager.async_start()
    except UnsupportedStorageVersionError as err:
        # Written by a newer Off Duty, in a shape this one cannot read. The file stays as it is.
        raise ConfigEntryError(
            translation_domain=DOMAIN,
            translation_key="stored_data_newer",
            translation_placeholders={"found": str(err.found_version), "known": str(err.max_supported_version)},
        ) from err
    entry.runtime_data = manager
    _remove_old_entities(hass, entry, manager)
    await hass.config_entries.async_forward_entry_setups(entry, PLATFORMS)
    entry.async_on_unload(entry.add_update_listener(_options_updated))
    await manager.async_evaluate()
    await async_add_panel(hass, admin_only=not await async_any_reader(hass))
    await async_add_card(hass)
    entry.async_on_unload(Sentences(hass, manager).async_start())

    async def users_changed(event: Event) -> None:
        """A user was deleted, made inactive or made an administrator: that one cannot look any more.

        Taking them off the list saves the options, and the reload that follows comes past here again. When
        the list stays as it is, the sidebar entry is still put right: for administrators only when nobody
        is left who can look.
        """
        if not await async_clean_readers(hass, entry):
            await async_add_panel(hass, admin_only=not await async_any_reader(hass))

    for changed in (EVENT_USER_UPDATED, EVENT_USER_REMOVED):
        entry.async_on_unload(hass.bus.async_listen(changed, users_changed))
    return True


async def async_unload_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> bool:
    ok = await hass.config_entries.async_unload_platforms(entry, PLATFORMS)
    # A reload after an options change keeps the entries Off Duty unloaded unloaded. Disabling
    # Off Duty sets them all up again (removal is handled in async_remove_entry).
    await entry.runtime_data.async_stop(restore=entry.disabled_by is not None)
    if entry.disabled_by is not None:
        async_remove_panel(hass)
        async_remove_card(hass)
    return ok


async def async_remove_entry(hass: HomeAssistant, entry: OffDutyConfigEntry) -> None:
    async_remove_panel(hass)
    async_remove_card(hass)
    manager = OffDutyManager(hass, entry)
    await manager.async_restore_names()
    # Before the integrations that need them.
    await manager.async_restore_apps()
    for entry_id in list(unloaded_entries(hass)):
        target = hass.config_entries.async_get_entry(entry_id)
        if target is not None and target.disabled_by is None and target.state is ConfigEntryState.NOT_LOADED:
            await async_in_time(hass, entry_id, hass.config_entries.async_setup(entry_id))
    unloaded_entries(hass).clear()
    # One that runs for a visit at that moment (visits.py) goes on running.
    hass.data[DOMAIN].pop("visit", None)
    forget_requests(hass)
    forget_watchdog(hass)
    forget_houses(hass)
    # After the integrations: the automations Off Duty switched off most likely use their entities.
    await manager.async_restore_automations()
    await manager.async_remove_store()
    await history(hass).async_remove()
    await daily(hass).async_remove()
    issues = ir.async_get(hass).issues
    for issue_id in [issue_id for domain, issue_id in issues if domain == DOMAIN]:
        ir.async_delete_issue(hass, DOMAIN, issue_id)


def _remove_old_entities(hass: HomeAssistant, entry: OffDutyConfigEntry, manager: OffDutyManager) -> None:
    """Remove entities of devices that are no longer watched, or whose rule no longer has them."""
    keep = {
        f"{entry.entry_id}_devices_off_duty",
        f"{entry.entry_id}_devices_missing",
        f"{entry.entry_id}_paused",
        f"{entry.entry_id}_holiday",
        f"{entry.entry_id}_calendar",
        *(f"{entry.entry_id}_mode_{mode.id}" for mode in manager.modes.all),
    }
    for device_id, state in manager.devices.items():
        keep.add(f"{device_id}_off_duty")
        if state.must_stay_on:
            keep.add(f"{device_id}_missing")
            keep.add(f"{device_id}_uptime")
        else:
            keep.update((f"{device_id}_wake", f"{device_id}_manual"))
        if state.rule.get(CONF_RULE) == RULE_SWITCH:
            keep.add(f"{device_id}_off_duty_switch")
    registry = er.async_get(hass)
    for entity in er.async_entries_for_config_entry(registry, entry.entry_id):
        if entity.unique_id not in keep:
            registry.async_remove(entity.entity_id)


async def _options_updated(hass: HomeAssistant, entry: OffDutyConfigEntry) -> None:
    await hass.config_entries.async_reload(entry.entry_id)
    # What was sent during the reload came before Off Duty counted as loaded, so the panel missed it.
    async_dispatcher_send(hass, SIGNAL_UPDATE)
