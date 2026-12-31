"""Follow an entity that gets another id: the rules that read it are rewritten to the new one.

That is what Home Assistant does for its own helpers, and the change somebody would make by hand anyway.
What is rewritten, and what is not (the text of a template), is in `renamed` of rule_health.py.

This listens for as long as Home Assistant runs, not for as long as a manager lives. Every change of the
options starts Off Duty again, and renames come in bursts: a device that is renamed with "also rename the
entities" gives its plug's switch and its power sensor a new id one after the other. A listener of the
manager would rewrite the options for the first, start again for it, and miss the second.

So the renames of a moment are collected, and written in ONE change of the options, read from the options
as they are then. While Off Duty is being set up or unloaded nothing is written: an options change in the
middle of that is not seen by the manager that is being made. It waits until that is over.

A watched device that gets another name is followed the same way. Its name is part of the names of Off Duty's
own entities, and Home Assistant works those out once, when an entity is made. So Off Duty starts again, once
for all the names of a moment, and not at all when a change of the options does that already.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import CoreState, Event, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import async_call_later

from .const import (
    CONF_DEVICES,
    CONF_GROUPS,
    CONF_HOLIDAY_CALENDAR,
    CONF_HOLIDAY_PERSONS,
    CONF_INTERNET,
    CONF_MODES,
    CONF_PUBLIC_FROM,
    CONF_SAVED_CONDITIONS,
    DOMAIN,
    SIGNAL_UPDATE,
)
from .modes import renamed as renamed_modes
from .rule_health import renamed
from .saved_conditions import bare_options, filled
from .saved_conditions import renamed as renamed_saved
from .versions import history

_LOGGER = logging.getLogger(__name__)

# The settings that hold one entity. `holiday_persons` is a list of them. For dependencies.py too.
ENTITY_OPTIONS = (CONF_HOLIDAY_CALENDAR, CONF_PUBLIC_FROM, CONF_INTERNET)

# How long after the last rename the rules are rewritten, in seconds.
WAIT = 2.0


def settings_renamed(options: Mapping[str, Any], old: str, new: str) -> dict[str, Any]:
    """The settings, the modes and the saved conditions that change when the entity `old` becomes `new`. Not the rules."""
    changed: dict[str, Any] = {key: new for key in ENTITY_OPTIONS if options.get(key) == old}
    if old in (persons := options.get(CONF_HOLIDAY_PERSONS) or []):
        changed[CONF_HOLIDAY_PERSONS] = [new if person == old else person for person in persons]
    # What a mode starts and ends by: its persons, its zone and its calendar (auto_modes.py).
    modes = options.get(CONF_MODES)
    if (now_modes := renamed_modes(modes, old, new)) is not modes:
        changed[CONF_MODES] = now_modes
    # A condition that is saved for several rules, also when none of them uses it yet.
    kept = options.get(CONF_SAVED_CONDITIONS)
    if (now_kept := renamed_saved(kept, old, new)) is not kept:
        changed[CONF_SAVED_CONDITIONS] = now_kept
    return changed


class Renames:
    """Collects the entities that got another id and rewrites the rules for all of them at once."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._pairs: list[tuple[str, str]] = []
        # A device got another name: maybe one that is watched.
        self._names = False
        self._cancel: Any = None

    @callback
    def async_start(self) -> None:
        self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._changed)
        self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._device_changed)

    @callback
    def _changed(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        old, new = event.data.get("old_entity_id"), event.data["entity_id"]
        if event.data["action"] != "update" or not old or old == new:
            return
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            if entry.state is ConfigEntryState.LOADED:
                # In memory at once: nothing is judged gone, and no wait is lost, before the options follow.
                entry.runtime_data.entity_renamed(old, new)
        self._pairs.append((old, new))
        self._plan()

    @callback
    def _device_changed(self, event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        if event.data["action"] != "update" or not {"name", "name_by_user"} & set(event.data["changes"]):
            return
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            loaded = entry.state is ConfigEntryState.LOADED
            # While Off Duty starts, nobody can tell yet which name it took.
            if entry.setup_lock.locked() or (loaded and entry.runtime_data.names_changed()):
                self._names = True
                self._plan()
                return

    def _plan(self) -> None:
        if self._cancel is not None:
            self._cancel()
        self._cancel = async_call_later(self.hass, WAIT, self._apply)

    @callback
    def _apply(self, _now: datetime) -> None:
        self._cancel = None
        entries = self.hass.config_entries.async_entries(DOMAIN)
        if any(entry.setup_lock.locked() for entry in entries):
            # Off Duty is starting or stopping: afterwards.
            self._plan()
            return
        pairs, self._pairs = self._pairs, []
        if pairs:
            # The earlier versions of the rules as well, so that somebody can still go back to them.
            history(self.hass).async_renamed(pairs)
        # While Home Assistant starts, integrations put their names right one after the other: once, afterwards.
        starting = self.hass.state in (CoreState.not_running, CoreState.starting)
        names, self._names = self._names, self._names and starting
        for entry in entries:
            if self._rewrite(entry, pairs) or not names or starting:
                continue
            if entry.state is ConfigEntryState.LOADED and entry.runtime_data.names_changed():
                self.hass.async_create_task(self._async_reload(entry), "off_duty device renamed")
        if self._names:
            self._plan()

    async def _async_reload(self, entry: ConfigEntry) -> None:
        try:
            await self.hass.config_entries.async_reload(entry.entry_id)
        except HomeAssistantError:
            # Off Duty was disabled or removed meanwhile.
            return
        # What was sent during the reload came before Off Duty counted as loaded, so the panel missed it.
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _rewrite(self, entry: ConfigEntry, pairs: list[tuple[str, str]]) -> bool:
        """Rewrite the rules of the devices, labels and rooms for these renames, in one change of the options.

        True when the options changed: Off Duty starts again for that by itself. Also when Off Duty is not loaded (it failed to start): the rules are right when it next starts.
        """
        # With what is saved put in them, so that the log names every rule it is about.
        devices, groups = filled(entry.options)
        manager = entry.runtime_data if entry.state is ConfigEntryState.LOADED else None
        changed = False
        # The calendar and the persons of holiday mode by itself follow as well (holidays.py), and so do what
        # tells the public holidays (public_holidays.py) and what tells whether the internet is there (internet.py).
        holiday: dict[str, Any] = {}
        for old, new in pairs:
            holiday |= settings_renamed({**entry.options, **holiday}, old, new)
        changed = bool(holiday)
        for old, new in pairs:
            if manager is not None:
                # Again, for a manager that was not there yet when the entity got its new id: the state it
                # saves on the way to the reload must be of the rule as it will be, or it counts as another rule.
                manager.entity_renamed(old, new)
            now_devices = {device_id: renamed(rule, old, new) for device_id, rule in devices.items()}
            now_groups = [renamed(group, old, new) for group in groups]
            if now_devices == devices and now_groups == groups:
                continue
            changed = True
            _LOGGER.info("Rule updated: %s is now %s", old, new)
            if manager is not None:
                manager.log_rename(
                    old,
                    new,
                    [device_id for device_id, rule in now_devices.items() if rule != devices[device_id]],
                    [group for before, group in zip(groups, now_groups, strict=True) if group != before],
                )
            devices, groups = now_devices, now_groups
        if not changed:
            return False
        options = {**entry.options, **holiday, CONF_DEVICES: devices}
        if groups:
            options[CONF_GROUPS] = groups
        return self.hass.config_entries.async_update_entry(entry, options=bare_options(options))
