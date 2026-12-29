"""What hangs on what: every plug, hub, person, calendar, script or device that a rule uses, and which rules those are.

It answers "what happens when I remove this". Only for administrators, in Settings, when somebody asks. Nothing is
judged, changed or kept.

THINGS. An entity that belongs to a device is that device: a plug has a switch, and a sensor for its power, and it is
the plug that somebody takes away. Each line says which entity it is about. An entity without a device (a helper, a
person, a calendar, a script) is a thing of its own. A rule for an empty room hangs on that room, and on the sensors
that say so now: with one of them gone nobody may see somebody come in.

WHERE IT COMES FROM. The keys of a rule that hold an entity are `ENTITY_KEYS` of rule_health.py and the settings that do
are `ENTITY_OPTIONS` of renames.py: the lists that a rename follows. A key that is added there is in the map by itself.
A test goes through every key a rule can have, and through every kind of condition, and fails for one nobody decided on.

HUBS AND INTEGRATIONS are only what the device registry says: `via_device_id`, up to the last hub, and the config entry.
They count for a watched device, and for the plug or sensor its rule uses. An integration on which only one rule hangs
is left out: that says no more than the device itself.

NOT IN HERE: what a template reads. It is worked out again each time, and can be something else tomorrow. The answer
says how many rules have one. An entity of the watched device itself is left out too: without the device there is
nothing to watch.

PRIVATE: ids and names only, for administrators, and in no log or diagnostics.
"""

from __future__ import annotations

from collections.abc import Iterable, Iterator
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import (
    CONF_AREA,
    CONF_AUTOMATIONS,
    CONF_ENTITY,
    CONF_FOLLOWED,
    CONF_HOLIDAY_AWAY,
    CONF_HOLIDAY_PERSONS,
    CONF_LABEL,
    CONF_PERSON,
    CONF_PUBLIC_FROM,
    CONF_PUBLIC_HOLIDAYS,
    CONF_ROOM,
    CONF_RULE,
    CONF_START_AFTER,
    RULE_AWAY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_MUST_STAY_ON,
    RULE_SUN_DOWN,
    RULE_TEMPLATE,
    SUN_ENTITY,
)
from .devices import away_people
from .groups import name_of, rule_of, target
from .renames import ENTITY_OPTIONS
from .rooms import all_in, sensors_in
from .rule_health import ENTITY_KEYS, is_gone
from .rules import everything
from .websocket import _require_manager

if TYPE_CHECKING:
    from .manager import OffDutyManager

# What a thing is.
DEVICE, ENTITY, ENTRY = "device", "entity", "entry"
# What it is used for, besides the keys of a rule and of the settings: a condition (with its place in `everything`), the
# way to a device, the integration it is of, and the label or room a device has its rule from.
CONDITION, VIA, INTEGRATION, SOURCE = "condition", "via", "integration", "source"
# Who uses it, besides a device, a label and a room.
SETTING = "setting"
# A mode that starts and ends by itself, by its id (auto_modes.py).
MODE = "mode"

# The keys that hold an entity in each condition. The others belong to the rule itself.
_OF_A_CONDITION = (CONF_ENTITY, CONF_PERSON)


@dataclass(frozen=True)
class Use:
    """One line: who uses something, and for what."""

    # "device", "label", "area", SETTING or MODE.
    kind: str
    id: str
    what: str
    # Of a condition: which one, in the order of `everything`.
    index: int | None = None
    # Which entity of the thing, or the device or entity that is behind the hub or of the integration.
    entity: str = ""
    through: str = ""

    def shown(self) -> dict[str, Any]:
        return {
            "for": self.kind,
            "id": self.id,
            "use": self.what,
            **({} if self.index is None else {"index": self.index}),
            **({"entity": self.entity} if self.entity else {}),
            **({"through": self.through} if self.through else {}),
        }


@dataclass
class Map:
    """The things, by what they are and their id, each with its uses. Every use once."""

    hass: HomeAssistant
    things: dict[tuple[str, str], dict[Use, None]] = field(default_factory=dict)

    def add(self, kind: str, thing: str, use: Use) -> None:
        self.things.setdefault((kind, thing), {})[use] = None

    def entity(self, entity_id: str, kind: str, user: str, what: str, index: int | None = None) -> None:
        """Somebody uses this entity."""
        entry = er.async_get(self.hass).async_get(entity_id)
        if entry is None or not entry.device_id:
            self.add(ENTITY, entity_id, Use(kind, user, what, index))
        elif kind == DEVICE and entry.device_id == user:
            return
        else:
            self.add(DEVICE, entry.device_id, Use(kind, user, what, index, entity=entity_id))
            self._behind(entry.device_id, kind, user, entry.device_id)
        if entry is not None and entry.config_entry_id:
            self.add(ENTRY, entry.config_entry_id, Use(kind, user, INTEGRATION, through=entry.device_id or entity_id))

    def watched(self, device_id: str) -> None:
        """A device that has a rule: the hubs it is behind, and its integration."""
        self._behind(device_id, DEVICE, device_id, "")
        if device := dr.async_get(self.hass).async_get(device_id):
            self.add(ENTRY, device.config_entry_id, Use(DEVICE, device_id, INTEGRATION))

    def _behind(self, device_id: str, kind: str, user: str, through: str) -> None:
        registry = dr.async_get(self.hass)
        seen = {device_id}
        device = registry.async_get(device_id)
        while device is not None and (via := device.via_device_id) and via not in seen:
            seen.add(via)
            self.add(DEVICE, via, Use(kind, user, VIA, through=through))
            device = registry.async_get(via)


def _sensors(hass: HomeAssistant, room: str, kind: str, user: str) -> Iterable[str]:
    """The sensors a rule goes by for this room. For a label or a room all of them: each device leaves out its own."""
    return sensors_in(hass, user, room) if kind == DEVICE else sorted(entity.entity_id for entity in all_in(hass, room))


def _of_rule(hass: HomeAssistant, rule: dict, user: tuple[str, str]) -> Iterator[tuple[str, str, str, int | None]]:
    """What the rule of this user uses: a device, an entity or a room, its id, what for, and in which condition."""
    must = rule.get(CONF_RULE) == RULE_MUST_STAY_ON
    for index, condition in enumerate([] if must else everything(rule)):
        for key in _OF_A_CONDITION:
            if condition.get(key):
                yield ENTITY, condition[key], CONDITION, index
        kind = condition.get(CONF_RULE)
        if kind == RULE_SUN_DOWN:
            yield ENTITY, SUN_ENTITY, CONDITION, index
        elif kind in (RULE_FOLLOWS, RULE_GONE) and condition.get(CONF_FOLLOWED):
            yield DEVICE, condition[CONF_FOLLOWED], CONDITION, index
        elif kind == RULE_AWAY and not condition.get(CONF_PERSON):
            for person in away_people(hass, condition):
                yield ENTITY, person.entity_id, CONDITION, index
        if room := condition.get(CONF_ROOM):
            yield CONF_AREA, room, CONDITION, index
            for sensor in _sensors(hass, room, *user):
                yield ENTITY, sensor, CONDITION, index
    for key in ENTITY_KEYS:
        if (must or key not in _OF_A_CONDITION) and rule.get(key):
            yield ENTITY, rule[key], key, None
    for entity_id in rule.get(CONF_AUTOMATIONS) or []:
        yield ENTITY, entity_id, CONF_AUTOMATIONS, None
    for device_id in rule.get(CONF_START_AFTER) or []:
        yield DEVICE, device_id, CONF_START_AFTER, None


def _of_mode(hass: HomeAssistant, auto: dict[str, Any]) -> Iterator[tuple[str, str]]:
    """What a mode starts and ends by itself with: what for, and the entity."""
    if auto.get("away"):
        yield "zone", auto["zone"]
        for person in auto["persons"] or [person.entity_id for person in away_people(hass, {})]:
            yield "persons", person
    if auto.get("calendar"):
        yield "calendar", auto["calendar"]


@callback
def gather(hass: HomeAssistant, manager: OffDutyManager) -> dict[str, Any]:
    """The things, the most used first, and how many rules have a template."""
    options = manager.entry.options
    found = Map(hass)
    public = options.get(CONF_PUBLIC_FROM)
    rules = [(DEVICE, device_id, rule) for device_id, rule in manager.watched.items()]
    rules += [(*target(group), rule_of(group)) for group in manager.groups]
    templates = 0
    for kind, user, rule in rules:
        members = [] if rule.get(CONF_RULE) == RULE_MUST_STAY_ON else everything(rule)
        templates += any(condition.get(CONF_RULE) == RULE_TEMPLATE for condition in members)
        for thing, thing_id, what, index in _of_rule(hass, rule, (kind, user)):
            if thing == ENTITY:
                found.entity(thing_id, kind, user, what, index)
            else:
                found.add(thing, thing_id, Use(kind, user, what, index))
        for index, condition in enumerate(members):
            if public and condition.get(CONF_PUBLIC_HOLIDAYS):
                found.entity(public, kind, user, CONF_PUBLIC_HOLIDAYS, index)
    for state in manager.devices.values():
        found.watched(state.device_id)
        if state.source:
            found.add(state.source.kind, state.source.id, Use(DEVICE, state.device_id, SOURCE))
    for key in ENTITY_OPTIONS:
        if options.get(key):
            found.entity(options[key], SETTING, key, key)
    if options.get(CONF_HOLIDAY_AWAY):
        persons = options.get(CONF_HOLIDAY_PERSONS) or [person.entity_id for person in away_people(hass, {})]
        for person in persons:
            found.entity(person, SETTING, CONF_HOLIDAY_PERSONS, CONF_HOLIDAY_PERSONS)
    for mode in manager.modes.all:
        for what, entity_id in _of_mode(hass, mode.auto or {}):
            found.entity(entity_id, MODE, mode.id, what)
    things = [
        shown
        for (kind, thing_id), uses in found.things.items()
        if (shown := _shown(hass, kind, thing_id, list(uses))) is not None
    ]
    # By how many use it. One that uses it twice, for example a plug for its rule and to wake it, counts once.
    things.sort(key=lambda thing: -len({(use["for"], use["id"]) for use in thing["uses"]}))
    return {"things": things, "templates": templates}


def _shown(hass: HomeAssistant, kind: str, thing_id: str, uses: list[Use]) -> dict[str, Any] | None:
    """A thing for the panel, or nothing for an integration of which only one rule needs something."""
    more: dict[str, Any] = {}
    if kind == ENTRY:
        entry = hass.config_entries.async_get_entry(thing_id)
        if entry is None or len({(use.kind, use.id) for use in uses}) < 2:
            return None
        more = {"name": entry.title, "domain": entry.domain}
        gone = False
    elif kind in (CONF_LABEL, CONF_AREA):
        more = {"name": name_of(hass, kind, thing_id)}
        gone = more["name"] is None
    elif kind == DEVICE:
        gone = dr.async_get(hass).async_get(thing_id) is None
    else:
        gone = is_gone(hass, thing_id)
    return {"kind": kind, "id": thing_id, "gone": gone, **more, "uses": [use.shown() for use in uses]}


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "off_duty/dependencies"})
@callback
def ws_dependencies(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the rules hang on. Nothing is changed."""
    if (manager := _require_manager(hass, connection, msg)) is not None:
        connection.send_result(msg["id"], gather(hass, manager))


COMMANDS = (ws_dependencies,)
