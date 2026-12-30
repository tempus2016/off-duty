"""Whether another device is there, for the rule "its access point is down".

An access point, a switch or a repeater: while it is gone, everything behind it is gone too, and that is no fault of
those devices. Which device that is somebody chooses. Home Assistant says of some devices which one they are reached
through (`via_device`), and that one is offered first. Nothing is guessed from names.

Home Assistant has to have a device for the access point, with something that says whether it is there. In this order:

- A device tracker on it, as the integration of a network gives its access points: gone is "not_home".
- Otherwise the entities that tell whether a device is there (`telling_entities`): gone is every one of them
  unavailable. A sensor that says whether there is a connection stays available to say "no", so that counts as gone.
- Without either, a device tracker of a router that sees it by its network card.

Left out for a device are the entities of the integration Off Duty would unload for it: they are gone while it is off
duty, and nobody would see the access point come back.

The rule may unload an integration on this, so what nobody can tell leaves the last answer:

- The integration of the access point is not running.
- What would say it is there has not reported yet. After a restart an entity can be "unknown" for a moment before the
  integration knows better.
- Everything of that integration is gone, not only the access point and what is behind it. Then it is more likely
  the integration or its bridge that is down, and the access point may be fine. Of a device behind a bridge "everything"
  is that bridge and what is behind it.

An access point whose own rule has it off duty, and whose integration Off Duty unloaded for that, counts as gone.
"""

from __future__ import annotations

from collections import Counter
from collections.abc import Collection, Iterator
from dataclasses import dataclass
from datetime import timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_NOT_HOME, STATE_OFF, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_FOLLOWED, CONF_RULE, DOMAIN, GONE_DEVICE, GONE_NOTHING, GONE_OWN, RULE_GONE
from .devices import above, device_entities, is_own_entity, refused_follow, telling_entities
from .hosts import find_trackers
from .rules import UNSEEN, everything, followed, gone_problem

_TRACKER = "device_tracker."
_CONNECTIVITY = "connectivity"
# While its integration is in one of these, its entities say what it knows. When it tries again they are unavailable,
# as for a device it cannot reach.
_RUNS = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY)
# For how long an "unknown" entity may still be about to report. One that never does, a button for example, counts after that.
_REPORTS_WITHIN = timedelta(minutes=1)


@dataclass(frozen=True)
class Seen:
    """Whether a device is there. `gone` is None when nobody can tell now."""

    gone: bool | None
    # An entity that decided it, to show.
    entity: str | None = None


def _not_its_own(hass: HomeAssistant, device_id: str, entities: list[str]) -> list[str]:
    return [entity for entity in entities if not is_own_entity(hass, device_id, entity)]


def sources(hass: HomeAssistant, device_id: str, target: str) -> tuple[str, ...]:
    """The entities that say for a rule of `device_id` whether `target` is there."""
    if dr.async_get(hass).async_get(target) is None:
        return ()
    found = _not_its_own(hass, device_id, [e.entity_id for e in telling_entities(hass, target)])
    return tuple(sorted(found or _not_its_own(hass, device_id, find_trackers(hass, target))))


def refused_gone(hass: HomeAssistant, rules: dict[str, dict], device_id: str, target: str) -> str | None:
    """Why a rule for this device cannot go by whether `target` is there, as an error key, or None.

    `rules` has the rule of every watched device. `target` needs no rule itself, and may be one that must stay on.
    """
    if problem := gone_problem(rules, device_id, target):
        return problem
    if dr.async_get(hass).async_get(target) is None:
        return GONE_DEVICE
    if sources(hass, device_id, target):
        return None
    return GONE_OWN if telling_entities(hass, target) or find_trackers(hass, target) else GONE_NOTHING


def gone_targets(rule: dict) -> list[str]:
    """The devices this rule waits for to be gone, by device id."""
    return [
        condition[CONF_FOLLOWED]
        for condition in everything(rule)
        if condition.get(CONF_RULE) == RULE_GONE and condition.get(CONF_FOLLOWED)
    ]


def refused_others(hass: HomeAssistant, rules: dict[str, dict], device_id: str, rule: dict) -> str | None:
    """Why this device cannot follow or look at the devices this rule names, as an error key, or None.

    `rules` has the rule of every watched device, with the new ones in place.
    """
    problems = [refused_follow(hass, rules, device_id, other) for other in followed(rule)]
    problems += [refused_gone(hass, rules, device_id, other) for other in gone_targets(rule)]
    return next(filter(None, problems), None)


def _said_gone(hass: HomeAssistant, entity: er.RegistryEntry) -> bool:
    state = hass.states.get(entity.entity_id)
    if state is None or state.state == STATE_UNAVAILABLE:
        return True
    kind = state.attributes.get("device_class") or entity.device_class or entity.original_device_class
    return entity.domain == "binary_sensor" and kind == _CONNECTIVITY and state.state == STATE_OFF


def _not_yet(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether this entity has only just come up, and has not reported yet."""
    state = hass.states.get(entity_id)
    return (
        state is not None and state.state == STATE_UNKNOWN and dt_util.utcnow() - state.last_changed < _REPORTS_WITHIN
    )


def _chain(registry: dr.DeviceRegistry, device_id: str) -> Iterator[str]:
    """The devices this one is reached through, the nearest first. Each once: a registry can have a circle."""
    seen, device = {device_id}, registry.async_get(device_id)
    while device is not None and (via := above(device)) and via not in seen:
        seen.add(via)
        yield via
        device = registry.async_get(via)


def _family_gone(hass: HomeAssistant, target: str) -> bool:
    """Whether everything else of the integration of this device is gone too. False when there is nothing else."""
    registry = dr.async_get(hass)
    device = registry.async_get(target)
    if device is None or not device.config_entry_id:
        return False
    mine = {d.id: d for d in dr.async_entries_for_config_entry(registry, device.config_entry_id)}
    top = next((via for via in reversed(list(_chain(registry, target))) if via in mine), None)
    ent_reg = er.async_get(hass)
    others = False
    for other in mine.values():
        through = list(_chain(registry, other.id))
        # Itself and what is behind it say nothing about the integration.
        if other.id == target or target in through or (top and other.id != top and top not in through):
            continue
        entities = [e for e in device_entities(ent_reg, other.id) if e.disabled_by is None]
        if any(not _said_gone(hass, entity) for entity in entities):
            return False
        others = others or bool(entities)
    return others


def look(
    hass: HomeAssistant, device_id: str, target: str, resting: Collection[str] = (), off_duty: bool = False
) -> Seen:
    """Whether `target` is there, for a rule of `device_id`.

    `resting` are the config entries Off Duty keeps unloaded, and `off_duty` says that `target` is watched and off duty.
    """
    ent_reg = er.async_get(hass)
    found: list[str] = []
    rests = False
    for entity_id in sources(hass, device_id, target):
        entity = ent_reg.async_get(entity_id)
        entry = hass.config_entries.async_get_entry(entity.config_entry_id or "") if entity else None
        if entry is None or entry.state in _RUNS:
            found.append(entity_id)
        else:
            rests = rests or entry.entry_id in resting
    if not found:
        return Seen(True if rests and off_duty else None)

    said = {e: state.state for e in found if e.startswith(_TRACKER) and (state := hass.states.get(e))}
    said = {entity_id: state for entity_id, state in said.items() if state not in UNSEEN}
    if said:
        # One that sees it is enough.
        at = next((entity_id for entity_id, state in said.items() if state != STATE_NOT_HOME), None)
        return Seen(at is None, at or next(iter(said)))
    if early := next((e for e in found if e.startswith(_TRACKER) and _not_yet(hass, e)), None):
        return Seen(None, early)
    own = [entity for entity_id in found if (entity := ent_reg.async_get(entity_id)) and entity.device_id == target]
    if not own:
        # The tracker of a router, which is unavailable itself: that says nothing about what it looks for.
        return Seen(None, found[0])
    if there := [entity.entity_id for entity in own if not _said_gone(hass, entity)]:
        sure = next((entity_id for entity_id in there if not _not_yet(hass, entity_id)), None)
        return Seen(False, sure) if sure else Seen(None, there[0])
    return Seen(None if _family_gone(hass, target) else True, found[0])


def choices(hass: HomeAssistant, rules: dict[str, dict], device_id: str) -> list[dict[str, Any]]:
    """The devices a rule for this device can go by. For the editor.

    `via` is how near it is of those this device is reached through, or None, and `behind` how many watched devices are
    reached through it. `hub`: any device is.
    """
    registry = dr.async_get(hass)
    ent_reg = er.async_get(hass)
    through = list(_chain(registry, device_id))
    behind = Counter(via for watched in rules for via in _chain(registry, watched))
    hubs = {device.via_device_id for device in registry.devices if device.via_device_id}
    found = []
    for device in registry.devices:
        entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
        if device.disabled_by is not None or (entry is not None and entry.domain == DOMAIN):
            continue
        if gone_problem(rules, device_id, device.id):
            continue
        # Without looking at who describes it: that only matters for the answer.
        if not (
            any(
                entity.disabled_by is None and not is_own_entity(hass, device_id, entity.entity_id)
                for entity in device_entities(ent_reg, device.id)
            )
            or sources(hass, device_id, device.id)
        ):
            continue
        found.append(
            {
                "id": device.id,
                "via": through.index(device.id) if device.id in through else None,
                "hub": device.id in hubs,
                "behind": behind[device.id],
            }
        )
    return found
