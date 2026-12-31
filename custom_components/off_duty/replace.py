"""One device takes the place of another: a plug that broke and was paired anew is another device to Home Assistant.

Everything Off Duty keeps is under the id of the device, so without this a new plug starts from nothing. What goes along
is what is about the place the device has in the house, not about the piece of hardware:

- its rule, and the earlier versions of it;
- its uptime, its outages with their notes, the days of the longer timeline, and its lines in the log;
- Off Duty's own entities, under the ids they have, so that dashboards and automations go on;
- where other rules, modes and tags name it.

What does not: that it was set by hand, woken or lent out, an alert that is open, and how long it takes to start. The new
one is there, and it is looked at as any other.

An entity of the old device that a rule or a setting uses becomes one of the new device, in EVERY rule: the printer whose
rule reads the switch of that plug has to go on as well. Which one is suggested here, and somebody looks at it before
anything is saved. An entity id that the new device took over needs nothing. When the old device is gone, nobody knows
which entities it had: then those its own rule uses that are gone too are taken for them.

There is no undo. As long as the old device is there, the same can be done the other way round.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    ATTR_DEVICE_ID,
    CONF_AUTOMATIONS,
    CONF_CONDITION,
    CONF_CONDITIONS,
    CONF_DEVICES,
    CONF_GROUPS,
    CONF_MODES,
    CONF_SAVED_CONDITIONS,
    CONF_SECOND,
    CONF_TAGS,
    CONF_UNLESS,
    SAVED_CHANGED,
    SEVERAL_GROUP_RULE,
    SEVERAL_NOT_WATCHED,
    UNDO_DEVICE_GONE,
    UNDO_OTHER_RULE,
)
from .daily import daily
from .devices import device_entities, device_name
from .manager import OffDutyManager
from .renames import ENTITY_OPTIONS, settings_renamed
from .rule_health import ENTITY_KEYS, renamed
from .tags import saved as saved_tags
from .transfer import _here
from .versions import history
from .websocket import _require_manager, _update_options, refusal, refused_rules

_ID = vol.All(str, vol.Length(min=1, max=255))
# What `DeviceState.saved` has that is about the place of the device and not about this piece of hardware, or this moment.
KEPT = (
    "uptime",
    "diary",
    "rule_since",
    "rule_since_known",
    "used_at",
    "unused_kept_at",
    "unused_kept_paused",
    "unused_paused",
    "unused_held",
    "wakes",
    "planned_off",
)


def _entities(rule: Any) -> set[str]:
    """Every entity this rule keeps the id of, in the places `renamed` rewrites."""
    if not isinstance(rule, dict):
        return set()
    found = {rule[key] for key in ENTITY_KEYS if isinstance(rule.get(key), str)}
    if isinstance(rule.get(CONF_AUTOMATIONS), list):
        found |= {one for one in rule[CONF_AUTOMATIONS] if isinstance(one, str)}
    for key in (CONF_SECOND, CONF_CONDITION):
        found |= _entities(rule.get(key))
    for key in (CONF_CONDITIONS, CONF_UNLESS):
        for item in rule.get(key) or [] if isinstance(rule.get(key), list) else []:
            found |= _entities(item)
    return found


@callback
def used(hass: HomeAssistant, manager: OffDutyManager, old: str) -> list[str]:
    """The entities of the device `old` that a rule or a setting uses."""
    registry = er.async_get(hass)
    options = manager.entry.options
    own = _entities(manager.watched.get(old))
    every = set(own)
    for rule in (*manager.watched.values(), *manager.groups):
        every |= _entities(rule)
    for one in options.get(CONF_SAVED_CONDITIONS) or []:
        every |= _entities(one)
    every |= {options[key] for key in ENTITY_OPTIONS if options.get(key)}
    there = {e for e in every if (entity := registry.async_get(e)) and entity.device_id == old}
    if dr.async_get(hass).async_get(old) is None:
        there |= {e for e in own if registry.async_get(e) is None and hass.states.get(e) is None}
    return sorted(there)


def _said(entity: er.RegistryEntry) -> str:
    return (entity.original_name or "").casefold()


def _tail(entity_id: str) -> str:
    return entity_id.rsplit("_", 1)[-1]


@callback
def choices(hass: HomeAssistant, entity_id: str, new: str) -> tuple[list[str], str | None]:
    """The entities of the device `new` that could be this one, and the one it most likely is."""
    registry = er.async_get(hass)
    domain = entity_id.partition(".")[0]
    found = [e for e in device_entities(registry, new) if e.domain == domain]
    before = registry.async_get(entity_id)
    if before is not None:
        alike = [e for e in found if e.entity_category == before.entity_category]
        same = _class(before)
        tests = [
            [e for e in alike if e.platform == before.platform and _said(e) == _said(before) and _class(e) == same],
            [e for e in alike if same and _class(e) == same],
        ]
    else:
        alike = [e for e in found if e.entity_category is None]
        tests = [[e for e in alike if domain != "switch" and _tail(e.entity_id) == _tail(entity_id)]]
    likely = next((few[0].entity_id for few in (*tests, alike) if len(few) == 1), None)
    return sorted(e.entity_id for e in found), likely


def _class(entity: er.RegistryEntry) -> str | None:
    return entity.device_class or entity.original_device_class


@callback
def _refused(hass: HomeAssistant, manager: OffDutyManager, old: str, new: str) -> tuple[str, ...] | Any:
    """Why the device `new` cannot take the place of `old`, or None."""
    registry = dr.async_get(hass)
    if old not in manager.watched:
        state = manager.devices.get(old)
        return refusal(SEVERAL_GROUP_RULE if state else SEVERAL_NOT_WATCHED, {"name": state.name if state else old})
    if (device := registry.async_get(new)) is None:
        return refusal(UNDO_DEVICE_GONE)
    if new == old or new in manager.watched or device.entry_type is dr.DeviceEntryType.SERVICE:
        return refusal(UNDO_OTHER_RULE)
    return None


def _with(options: dict[str, Any], pairs: Iterable[tuple[str, str]], old: str, new: str) -> dict[str, Any]:
    """The options with the new device and its entities wherever they had the old one."""
    ids = {old: new}
    changed = dict(options)
    for before, after in pairs:
        changed |= settings_renamed(changed, before, after)
        changed[CONF_DEVICES] = {k: renamed(rule, before, after) for k, rule in changed[CONF_DEVICES].items()}
        if changed.get(CONF_GROUPS):
            changed[CONF_GROUPS] = [renamed(group, before, after) for group in changed[CONF_GROUPS]]
    changed[CONF_DEVICES] = {ids.get(k, k): _here(rule, ids) for k, rule in changed[CONF_DEVICES].items()}
    for key in (CONF_GROUPS, CONF_SAVED_CONDITIONS):
        if changed.get(key):
            changed[key] = _here(changed[key], ids)
    if changed.get(CONF_MODES):
        changed[CONF_MODES] = [
            {**mode, "devices": list(dict.fromkeys(ids.get(one, one) for one in mode["devices"]))}
            if isinstance(mode, dict) and isinstance(mode.get("devices"), list)
            else mode
            for mode in changed[CONF_MODES]
        ]
    if changed.get(CONF_TAGS):
        changed[CONF_TAGS] = [
            {**link, "device": ids.get(link["device"], link["device"])} for link in saved_tags(changed)
        ]
    return changed


@callback
def _move_entities(hass: HomeAssistant, manager: OffDutyManager, old: str, new: str) -> None:
    """Off Duty's own entities keep their ids, and with them their history and their place on a dashboard."""
    registry = er.async_get(hass)
    mine = {e.unique_id: e for e in er.async_entries_for_config_entry(registry, manager.entry.entry_id)}
    for unique_id, entity in mine.items():
        if not unique_id.startswith(f"{old}_"):
            continue
        wanted = new + unique_id[len(old) :]
        if (taken := mine.get(wanted)) and taken.domain == entity.domain:
            # It had the rule of a label or a room until now.
            registry.async_remove(taken.entity_id)
        registry.async_update_entity(entity.entity_id, new_unique_id=wanted)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/replace/look", vol.Required(ATTR_DEVICE_ID): _ID, vol.Required("new"): _ID}
)
@callback
def ws_look(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The entities of a device that rules use, each with those of the new device that could take its place."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    old, new = msg[ATTR_DEVICE_ID], msg["new"]
    if refused := _refused(hass, manager, old, new):
        connection.send_error(msg["id"], *refused)
        return
    lines = []
    for entity_id in used(hass, manager, old):
        found, likely = choices(hass, entity_id, new)
        lines.append({"old": entity_id, "new": likely, "choices": found})
    connection.send_result(msg["id"], {"entities": lines})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/replace",
        vol.Required(ATTR_DEVICE_ID): _ID,
        vol.Required("new"): _ID,
        # For each entity `off_duty/replace/look` named: the one that takes its place.
        vol.Optional("entities", default=dict): vol.All(vol.Schema({_ID: _ID}), vol.Length(max=100)),
    }
)
@websocket_api.async_response
async def ws_replace(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Give a device the place of another one: its rule, and what Off Duty knows about it."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    old, new, chosen = msg[ATTR_DEVICE_ID], msg["new"], msg["entities"]
    if refused := _refused(hass, manager, old, new):
        connection.send_error(msg["id"], *refused)
        return
    wanted = used(hass, manager, old)
    if set(chosen) != set(wanted) or any(chosen[e] not in choices(hass, e, new)[0] for e in wanted):
        # Something changed since it was shown.
        connection.send_error(msg["id"], *refusal(SAVED_CHANGED))
        return
    before = dict(manager.entry.options)
    pairs = [(e, chosen[e]) for e in wanted]
    # With what is saved for several rules put in, as `watched` has it: _update_options takes it out again.
    after = _with({**before, CONF_DEVICES: manager.watched, CONF_GROUPS: manager.groups}, pairs, old, new)
    rule = after[CONF_DEVICES][new]
    if refused := await refused_rules(hass, manager, new, {new: rule}):
        connection.send_error(msg["id"], *refused)
        return
    # Looking at the rule takes a moment: what somebody saved meanwhile must not be lost.
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if dict(manager.entry.options) != before:
        connection.send_error(msg["id"], *refusal(SAVED_CHANGED))
        return
    state = manager.devices[old]
    known = {key: value for key, value in state.saved().items() if key in KEPT}
    known["rule"] = rule
    versions = history(hass)
    versions.put_back({new: versions.copy([old]).get(old, [])})
    versions.async_renamed(pairs)
    daily(hass).move(old, new)
    manager.device_replaced(old, new, known)
    _move_entities(hass, manager, old, new)
    device = dr.async_get(hass).async_get(new)
    manager.log_replaced(new, device_name(device) if device else new, state.name)
    if not after.get(CONF_GROUPS):
        after.pop(CONF_GROUPS, None)
    _update_options(hass, manager, after)
    connection.send_result(msg["id"])


COMMANDS = (ws_look, ws_replace)
