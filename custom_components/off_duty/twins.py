"""One device that Home Assistant has twice: a speaker in Alexa Devices and in Alexa Media Player, a TV in two integrations.

Since Home Assistant 2026.10 a device belongs to one config entry, so each integration has one of its own. A rule for
the first does nothing for the second: that one goes on retrying and fills the log. The second one then follows the first
(the kind "follows"), which needs no other plug, times or template: there is one rule to change.

They are the same thing when they have the same connection (a MAC address), or the same serial number as the identifier
of two integrations. A name says nothing: two rooms can each have an "Echo".

What is left out:

- what a router says about a device: that one is right to show it as away;
- one of an integration that is never unloaded: nothing is gained with it;
- one whose entities the rule reads, or whose being there it goes by: unloaded, it could not tell any more.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_ENTITY, CONF_FOLLOWED, CONF_RULE, DOMAIN, NEVER_UNLOAD, RULE_FOLLOWS, RULE_MUST_STAY_ON
from .devices import device_entities, is_own_entity
from .rules import everything

# A shorter identifier, or one without a digit, is a name or a number that two integrations can both give out.
MIN_SERIAL = 8
# More than this with one address is no device that is there twice, but an integration that gives all of them the same.
MOST = 4


def _keys(device: dr.DeviceEntry) -> Iterator[tuple[str, str]]:
    """What tells that another device is the same thing."""
    for kind, value in device.connections:
        yield kind, value.casefold()
    for identifier in device.identifiers:
        value = identifier[1] if len(identifier) == 2 else None
        if isinstance(value, str) and len(value) >= MIN_SERIAL and any(char.isdigit() for char in value):
            yield "serial", value.casefold()


@callback
def _open(hass: HomeAssistant, device: dr.DeviceEntry) -> bool:
    """Whether a rule for this one could do something."""
    if device.disabled_by or device.entry_type is dr.DeviceEntryType.SERVICE:
        return False
    entry = hass.config_entries.async_get_entry(device.config_entry_id)
    if entry is None or entry.domain in NEVER_UNLOAD or entry.domain == DOMAIN:
        return False
    entities = device_entities(er.async_get(hass), device.id, disabled=True)
    return bool(entities) and all(entity.domain != "device_tracker" for entity in entities)


@callback
def _reads(hass: HomeAssistant, rule: dict[str, Any], twin: str) -> bool:
    """Whether this rule could not go on without the integration of its twin."""
    for condition in everything(rule):
        if condition.get(CONF_FOLLOWED) == twin:
            return True
        if (entity_id := condition.get(CONF_ENTITY)) and is_own_entity(hass, twin, entity_id):
            return True
    return False


@callback
def index(hass: HomeAssistant) -> dict[tuple[str, str], list[dr.DeviceEntry]]:
    """The devices that share something with another one, by what they share."""
    found: dict[tuple[str, str], list[dr.DeviceEntry]] = {}
    for device in dr.async_get(hass).devices:
        for key in set(_keys(device)):
            found.setdefault(key, []).append(device)
    return {key: devices for key, devices in found.items() if 1 < len(devices) <= MOST}


@callback
def twins_of(
    hass: HomeAssistant, device_id: str, shared: dict[tuple[str, str], list[dr.DeviceEntry]] | None = None
) -> list[dr.DeviceEntry]:
    """The other devices that are this same thing, through another integration."""
    device = dr.async_get(hass).async_get(device_id)
    if not isinstance(device, dr.DeviceEntry):
        return []
    shared = index(hass) if shared is None else shared
    found = {
        other.id: other
        for key in _keys(device)
        for other in shared.get(key, ())
        if other.config_entry_id != device.config_entry_id
    }
    return [other for other in found.values() if _open(hass, other)]


def rule(device_id: str) -> dict[str, Any]:
    """The rule of a twin."""
    return {CONF_RULE: RULE_FOLLOWS, CONF_FOLLOWED: device_id}


@callback
def without_rule(hass: HomeAssistant, rules: dict[str, dict[str, Any]]) -> dict[str, str]:
    """The devices without a rule that are the same thing as one with a rule, each with that one."""
    shared = index(hass)
    found: dict[str, str] = {}
    if not shared:
        return found
    # One that follows its own twin has no rule to speak of: another one goes first.
    for device_id, its in sorted(rules.items(), key=lambda pair: pair[1].get(CONF_RULE) == RULE_FOLLOWS):
        if its.get(CONF_RULE) == RULE_MUST_STAY_ON:
            continue
        for twin in twins_of(hass, device_id, shared):
            if twin.id not in rules and twin.id not in found and not _reads(hass, its, twin.id):
                found[twin.id] = device_id
    return found
