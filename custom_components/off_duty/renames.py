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
"""

from __future__ import annotations

import logging
from datetime import datetime
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later

from .const import CONF_DEVICES, CONF_GROUPS, CONF_HOLIDAY_CALENDAR, CONF_HOLIDAY_PERSONS, DOMAIN
from .rule_health import renamed

_LOGGER = logging.getLogger(__name__)

# How long after the last rename the rules are rewritten, in seconds.
WAIT = 2.0


class Renames:
    """Collects the entities that got another id and rewrites the rules for all of them at once."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._pairs: list[tuple[str, str]] = []
        self._cancel: Any = None

    @callback
    def async_start(self) -> None:
        self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._changed)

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
        for entry in entries:
            self._rewrite(entry, pairs)

    def _rewrite(self, entry: ConfigEntry, pairs: list[tuple[str, str]]) -> None:
        """Rewrite the rules of the devices, labels and rooms for these renames, in one change of the options.

        Also when Off Duty is not loaded (it failed to start): the rules are right when it next starts.
        """
        devices: dict[str, dict] = dict(entry.options.get(CONF_DEVICES, {}))
        groups: list[dict] = list(entry.options.get(CONF_GROUPS, []))
        manager = entry.runtime_data if entry.state is ConfigEntryState.LOADED else None
        changed = False
        # The calendar and the persons of holiday mode by itself follow as well. See holidays.py.
        holiday: dict[str, Any] = {}
        for old, new in pairs:
            if entry.options.get(CONF_HOLIDAY_CALENDAR) == old:
                holiday[CONF_HOLIDAY_CALENDAR] = new
            persons = holiday.get(CONF_HOLIDAY_PERSONS, entry.options.get(CONF_HOLIDAY_PERSONS)) or []
            if old in persons:
                holiday[CONF_HOLIDAY_PERSONS] = [new if person == old else person for person in persons]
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
            return
        options = {**entry.options, **holiday, CONF_DEVICES: devices}
        if groups:
            options[CONF_GROUPS] = groups
        self.hass.config_entries.async_update_entry(entry, options=options)
