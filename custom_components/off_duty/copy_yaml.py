"""A rule as an automation somebody can copy: to read, to take further, or to go on with when Off Duty is gone.

Home Assistant has no action that unloads an integration, so no automation can take the place of Off Duty. What it can
do is the "when": that is what this makes.

ON ITS OWN. An automation of Home Assistant's own triggers and conditions, which keeps a toggle helper on for as long as
the rule holds. Somebody makes that helper, and hangs on it whatever they want. It only has what does the same as the
rule. For anything else there is a reason and no automation (`Refused`): half a rule would switch at the wrong moment.
A kind of rule, or a key of a condition, that nobody decided on here is refused by itself.

BESIDE OFF DUTY. Two triggers of Off Duty's own (trigger.py), for what goes off duty and comes back. That works for every
rule, and only while Off Duty is there.

THE SAME AS THE RULE, so:

- While an entity is unavailable the last answer stands: then a run of the automation stops at once and the helper
  stays as it is. With several conditions Off Duty only keeps the answer of that one: `several` says so.
- Minutes something has to last are counted with a wait, which is only possible for a rule of one condition.
- It looks when Home Assistant starts and when automations are loaded as well: what changed before that has no trigger.
- Whatever is left out (the wait of the rule, what it switches, and so on) is a note, which the panel writes above it.

PRIVATE: the names of entities are the rule itself, and are in it. No note, place, address, template or word of a
calendar. Only for administrators.
"""

from __future__ import annotations

import json
import re
from dataclasses import dataclass, field
from datetime import timedelta
from math import isfinite
from typing import TYPE_CHECKING, Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback, valid_entity_id
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.sun import get_astral_event_date
from homeassistant.util import dt as dt_util
from homeassistant.util import slugify
from homeassistant.util.yaml import dump

from .const import (
    CONF_ABOVE,
    CONF_ATTRIBUTE,
    CONF_AUTOMATIONS,
    CONF_BELOW,
    CONF_CHECKLIST,
    CONF_DAYS,
    CONF_END_OFFSET,
    CONF_ENTITY,
    CONF_MINUTES,
    CONF_NEGATE,
    CONF_ON_DUTY,
    CONF_PERSON,
    CONF_PUBLIC_HOLIDAYS,
    CONF_RULE,
    CONF_START_OFFSET,
    CONF_STATE,
    CONF_STATES,
    CONF_STOP_APP,
    CONF_TRIAL_UNTIL,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_WAITS,
    CONF_WATTS,
    CONF_WORD,
    DOMAIN,
    JOIN_OR,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_NO_ANSWER,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SCRIPTS,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TIMES,
    STATE_HOME,
    SUN_ENTITY,
    WEEKDAYS,
)
from .devices import away_people, device_name
from .go_back import _TARGET, _target
from .groups import name_of, rule_of, target
from .rules import UNSEEN, everything, minutes_of, parse_clock, parse_month_day, parts, patterned, states_of
from .websocket import _require_manager

if TYPE_CHECKING:
    from .manager import OffDutyManager

# Why there is no automation. The panel has a sentence for each.
KIND, BY_HAND, STAYS_ON, FOLLOWS, IDLE, NO_ANSWER = "kind", "by_hand", "stays_on", "follows", "idle", "no_answer"
TEMPLATE, WEEKS, WORD, ATTRIBUTE, MINUTES, SUN, TEXT = (
    "template",
    "weeks",
    "word",
    "attribute",
    "minutes",
    "sun",
    "text",
)
NOBODY, PUBLIC, ROOM, GONE = "nobody", "public_holidays", "room", "gone"
REASONS = (
    *(KIND, BY_HAND, STAYS_ON, FOLLOWS, IDLE, NO_ANSWER, TEMPLATE, WEEKS, WORD, ATTRIBUTE, MINUTES, SUN, TEXT),
    *(NOBODY, PUBLIC, ROOM, GONE),
)
# What is not in it, or is different. The panel writes a line about each above the automation.
WAIT, WAITS, ACTS, TRIAL, SEVERAL, CAPITALS, PERSONS = (
    "wait",
    "waits",
    "acts",
    "trial",
    "several",
    "capitals",
    "persons",
)
NOTES = (WAIT, WAITS, ACTS, TRIAL, SEVERAL, CAPITALS, PERSONS)

# The kinds that are never told, each with its reason.
NEVER = {
    RULE_SWITCH: BY_HAND,
    RULE_MANUAL: BY_HAND,
    RULE_MUST_STAY_ON: STAYS_ON,
    RULE_FOLLOWS: FOLLOWS,
    # What says whether it is there is looked up on every pass, and an automation cannot tell it from its integration.
    RULE_GONE: GONE,
    RULE_IDLE: IDLE,
    RULE_NO_ANSWER: NO_ANSWER,
    # Its sensors are looked up on every pass, and its minutes stand still while one of them is unavailable.
    RULE_ROOM: ROOM,
    RULE_TEMPLATE: TEMPLATE,
}
# A text that Home Assistant's state condition would take for the name of a helper to read.
_HELPER = re.compile(r"^input_(?:select|text|number|boolean|datetime)\.(?!_)[\da-z_]+(?<!_)$")
# The name of an attribute that can be put between quotes in a template as it is.
_PLAIN = re.compile(r"^[^'\"\\{}%\x00-\x1f\x7f-\x9f\u2028\u2029]+$")
# How far apart the days are at which the sun is looked at for a rule with offsets.
_SUN_STEP = 5


class Refused(Exception):
    """The rule cannot be told as an automation that does the same."""

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


@dataclass
class Told:
    """One condition in Home Assistant's words."""

    condition: dict[str, Any]
    # What makes it worth looking again.
    triggers: list[dict[str, Any]]
    # What has to be true before it says anything at all. Without it the last answer stands.
    known: dict[str, Any] | None = None
    # Of one that has to last some minutes: the template that is true once it does not hold any more.
    over: str = ""
    minutes: float = 0
    notes: set[str] = field(default_factory=set)


def _entity(condition: dict) -> str:
    if not isinstance(entity_id := condition.get(CONF_ENTITY), str) or not valid_entity_id(entity_id):
        raise Refused(KIND)
    return entity_id


def _changes(entities: str | list[str]) -> dict[str, Any]:
    """Another state, and not only another attribute."""
    return {"trigger": "state", "entity_id": entities, "to": None}


def _says(entities: str | list[str]) -> dict[str, Any]:
    return _not({"condition": "state", "entity_id": entities, "match": "any", "state": sorted(UNSEEN)})


def _not(condition: dict[str, Any]) -> dict[str, Any]:
    return {"condition": "not", "conditions": [condition]}


def _joined(join: str, members: list[dict[str, Any]]) -> dict[str, Any]:
    return members[0] if len(members) == 1 else {"condition": join, "conditions": members}


def _number(value: Any) -> int | float:
    number = float(value)
    if not isfinite(number):
        raise Refused(KIND)
    return int(number) if number.is_integer() and abs(number) < 1e15 else number


def _states(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    entity = _entity(condition)
    if condition.get(CONF_ATTRIBUTE):
        # Home Assistant holds the value itself against a text: true, 21 and a list are none.
        raise Refused(ATTRIBUTE)
    if condition[CONF_RULE] == RULE_PLUG_OFF:
        return Told({"condition": "state", "entity_id": entity, "state": "off"}, [_changes(entity)], _says(entity))
    now = hass.states.get(entity)
    wanted: list[str] = []
    for state in states_of(condition):
        # Off Duty does not mind capitals and an automation does: as it was written, in small letters, and as it is now.
        same = [now.state] if now and now.state.casefold() == state.casefold() else []
        wanted += [state, state.lower(), *same]
    wanted = list(dict.fromkeys(wanted))
    if any(_HELPER.match(state) for state in wanted):
        raise Refused(TEXT)
    said = wanted[0] if len(wanted) == 1 else wanted
    return Told(
        {"condition": "state", "entity_id": entity, "state": said}, [_changes(entity)], _says(entity), notes={CAPITALS}
    )


def _limit(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    entity, attribute = _entity(condition), condition.get(CONF_ATTRIBUTE)
    if attribute and not _PLAIN.match(attribute):
        raise Refused(ATTRIBUTE)
    if condition[CONF_RULE] == RULE_PLUG_POWER:
        key, limit = CONF_BELOW, _number(condition[CONF_WATTS])
    else:
        key = CONF_BELOW if CONF_BELOW in condition else CONF_ABOVE
        limit = _number(condition[key])
    of = {"entity_id": entity, **({"attribute": attribute} if attribute else {})}
    value = f"state_attr('{entity}', '{attribute}')" if attribute else f"states('{entity}')"
    past = ">=" if key == CONF_BELOW else "<="
    return Told(
        {"condition": "numeric_state", **of, key: limit},
        [{"trigger": "state", **of, **({} if attribute else {"to": None})}],
        {"condition": "template", "value_template": f"{{{{ is_number({value}) }}}}"},
        f"{{{{ is_number({value}) and {value} | float {past} {limit} }}}}",
        minutes,
    )


def _times(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    if patterned(condition):
        raise Refused(PUBLIC if condition.get(CONF_PUBLIC_HOLIDAYS) else WEEKS)
    first, last = parse_clock(condition["start"]), parse_clock(condition["end"])
    start, end = first.strftime("%H:%M:%S"), last.strftime("%H:%M:%S")
    days = [day for day in WEEKDAYS if day in (condition.get(CONF_DAYS) or WEEKDAYS)]
    every = len(days) == len(WEEKDAYS)
    if first < last or (every and first != last):
        inside = {"condition": "time", "after": start, "before": end, **({} if every else {"weekday": days})}
    else:
        # It runs into the next day and belongs to the day it starts on.
        after = [WEEKDAYS[(WEEKDAYS.index(day) + 1) % len(WEEKDAYS)] for day in days]
        inside = _joined(
            "or",
            [
                {"condition": "time", "after": start, "weekday": days},
                {"condition": "time", "before": end, "weekday": [day for day in WEEKDAYS if day in after]},
            ],
        )
    edges = [start] if start == end else [start, end]
    return Told(_not(inside) if condition.get(CONF_ON_DUTY) else inside, [{"trigger": "time", "at": edges}])


def _dates(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    first, last = parse_month_day(condition["start"]), parse_month_day(condition["end"])
    start, end = (f"{month:02}-{day:02}" for month, day in (first, last))
    today = "now().strftime('%m-%d')"
    inside = f"'{start}' <= {today} <= '{end}'" if first <= last else f"{today} >= '{start}' or {today} <= '{end}'"
    return Told(
        {"condition": "template", "value_template": f"{{{{ {inside} }}}}"}, [{"trigger": "time", "at": "00:00:00"}]
    )


def _sun(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    if CONF_BELOW in condition:
        of = {"entity_id": SUN_ENTITY, "attribute": "elevation"}
        return Told(
            {"condition": "numeric_state", **of, CONF_BELOW: _number(condition[CONF_BELOW])},
            [{"trigger": "state", **of}],
        )
    start, end = (int(condition.get(key) or 0) for key in (CONF_START_OFFSET, CONF_END_OFFSET))
    if not start and not end:
        return Told(
            {"condition": "state", "entity_id": SUN_ENTITY, "state": "below_horizon"},
            [_changes(SUN_ENTITY)],
            _says(SUN_ENTITY),
        )
    _check_sun(hass, start, end)
    after, before = _offset(start), _offset(end)
    return Told(
        {
            "condition": "sun",
            "after": "sunset",
            "after_offset": after,
            "before": "sunrise",
            "before_offset": before,
        },
        [
            {"trigger": "sun", "event": "sunset", "offset": after},
            {"trigger": "sun", "event": "sunrise", "offset": before},
        ],
    )


def _offset(minutes: int) -> str:
    hours, rest = divmod(abs(minutes), 60)
    return f"{'-' if minutes < 0 else ''}{hours:02}:{rest:02}:00"


def _check_sun(hass: HomeAssistant, start: int, end: int) -> None:
    """Home Assistant's condition goes by the sunset and the sunrise of today.

    So it is wrong where one of them, with its minutes, is on another day, and where the sun does not go down or come up.
    """
    today = dt_util.now().date()
    for ahead in range(0, 366, _SUN_STEP):
        day = today + timedelta(days=ahead)
        at = []
        for event, minutes in (("sunrise", end), ("sunset", start)):
            if (found := get_astral_event_date(hass, event, day)) is None:
                raise Refused(SUN)
            moments = (dt_util.as_local(found), dt_util.as_local(found + timedelta(minutes=minutes)))
            if any(moment.date() != day for moment in moments):
                raise Refused(SUN)
            at.append(moments[1])
        if at[0] >= at[1]:
            raise Refused(SUN)


def _away(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    everybody = not condition.get(CONF_PERSON)
    people = sorted(p.entity_id for p in away_people(hass, condition)) if everybody else [condition[CONF_PERSON]]
    if not people or not all(valid_entity_id(person) for person in people):
        raise Refused(NOBODY)
    who = people[0] if len(people) == 1 else people
    home = {"condition": "state", "entity_id": who, "match": "any", "state": STATE_HOME}
    return Told(
        _not(home),
        [_changes(who)],
        # One at home is enough, whatever is known about the others.
        _joined("or", [home, _says(who)]),
        "{{ " + " or ".join(f"is_state('{person}', '{STATE_HOME}')" for person in people) + " }}",
        minutes,
        {PERSONS} if everybody else set(),
    )


def _calendar(hass: HomeAssistant, condition: dict, minutes: float) -> Told:
    if condition.get(CONF_WORD):
        # The state of a calendar is about one event, also while there are two.
        raise Refused(WORD)
    entity = _entity(condition)
    return Told({"condition": "state", "entity_id": entity, "state": "on"}, [_changes(entity)], _says(entity))


# The kinds that can be told, and every key such a condition may have. With another key it is refused.
TELLS = {
    RULE_PLUG_OFF: (_states, {CONF_ENTITY}),
    RULE_PLUG_POWER: (_limit, {CONF_ENTITY, CONF_WATTS, CONF_MINUTES}),
    RULE_TIMES: (_times, {"start", "end", CONF_DAYS, CONF_ON_DUTY, "weeks", "cycle", CONF_PUBLIC_HOLIDAYS}),
    RULE_DATES: (_dates, {"start", "end"}),
    RULE_SUN_DOWN: (_sun, {CONF_START_OFFSET, CONF_END_OFFSET, CONF_BELOW}),
    RULE_ENTITY: (_states, {CONF_ENTITY, CONF_STATE, CONF_STATES, CONF_ATTRIBUTE}),
    RULE_NUMBER: (_limit, {CONF_ENTITY, CONF_ABOVE, CONF_BELOW, CONF_MINUTES, CONF_ATTRIBUTE}),
    RULE_AWAY: (_away, {CONF_PERSON, CONF_MINUTES}),
    RULE_CALENDAR: (_calendar, {CONF_ENTITY, CONF_WORD}),
}


def _tell(hass: HomeAssistant, condition: dict, alone: bool) -> Told:
    kind = condition.get(CONF_RULE)
    if kind in NEVER:
        raise Refused(NEVER[kind])
    if kind not in TELLS:
        raise Refused(KIND)
    make, keys = TELLS[kind]
    if set(condition) - keys - {CONF_RULE, CONF_NEGATE}:
        raise Refused(KIND)
    minutes = minutes_of(condition)
    if minutes and (not alone or condition.get(CONF_NEGATE)):
        raise Refused(MINUTES)
    try:
        told = make(hass, condition, minutes)
    except (KeyError, TypeError, ValueError) as err:
        # A rule in edited storage can be anything.
        raise Refused(KIND) from err
    if condition.get(CONF_NEGATE):
        told.condition = _not(told.condition)
    return told


def _each(items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Each one once."""
    return [item for at, item in enumerate(items) if item not in items[:at]]


def _triggers(told: list[Told]) -> list[dict[str, Any]]:
    """The triggers of all conditions. Those for a state, and those for a time, are one trigger with a list."""
    lists: dict[str, list[str]] = {"entity_id": [], "at": []}
    others = []
    for trigger in _each([trigger for one in told for trigger in one.triggers]):
        key = "at" if trigger["trigger"] == "time" else "entity_id" if "to" in trigger else ""
        if key:
            found = trigger[key]
            lists[key] += [one for one in ([found] if isinstance(found, str) else found) if one not in lists[key]]
        else:
            others.append(trigger)
    states, clocks = (found[0] if len(found) == 1 else found for found in lists.values())
    return [
        *([_changes(states)] if states else []),
        *([{"trigger": "time", "at": clocks}] if clocks else []),
        *others,
        # What changed while nobody looked.
        {"trigger": "homeassistant", "event": "start"},
        {"trigger": "event", "event_type": "automation_reloaded"},
    ]


def automation(hass: HomeAssistant, rule: dict, name: str, helper: str) -> tuple[dict[str, Any], list[str]]:
    """The automation for a rule, and what somebody has to know about it. Raises `Refused`."""
    members = everything(rule)
    if not members:
        raise Refused(KIND)
    # The reason that says most about the rule: a kind that is never told goes before one that is odd.
    for condition in members:
        if condition.get(CONF_RULE) in NEVER:
            raise Refused(NEVER[condition[CONF_RULE]])
    told = [_tell(hass, condition, len(members) == 1) for condition in members]
    join, groups = parts(rule)
    words, own = [one.condition for one in told], []
    at = 0
    for group_join, group in groups:
        own.append(_joined(group_join, words[at : at + len(group)]))
        at += len(group)
    holds = [_joined(join, own), *words[at:]]
    if join != JOIN_OR or len(own) == 1:
        # Conditions under each other are joined by "and" already.
        holds = [*own, *words[at:]]

    def turn(way: str) -> list[dict[str, Any]]:
        return [{"action": f"input_boolean.turn_{way}", "target": {"entity_id": helper}}]

    lasts = told[0] if len(told) == 1 and told[0].minutes else None
    then = turn("on")
    if lasts:
        then = [
            {
                "wait_template": lasts.over,
                "timeout": {"minutes": _number(lasts.minutes)},
                "continue_on_timeout": True,
            },
            {"if": "{{ wait.completed }}", "then": turn("off"), "else": turn("on")},
        ]
    guards = _each([one.known for one in told if one.known])
    made = {
        "alias": f"Off Duty: {name}",
        "triggers": _triggers(told),
        # The guards are actions and not the conditions of the automation: a run can wait for its turn, and by then an
        # entity can be gone.
        "actions": [*guards, {"if": holds, "then": then, "else": turn("off")}],
        "mode": "queued",
        "max": 2 if lasts else 10,
        "max_exceeded": "silent",
    }
    notes = set().union(*(one.notes for one in told))
    if rule.get(CONF_WAITS) or CONF_WAIT_ELSE in rule:
        notes.add(WAITS)
    elif rule.get(CONF_WAIT):
        notes.add(WAIT)
    if rule.get(CONF_AUTOMATIONS) or any(rule.get(key) for key in (*RULE_SCRIPTS, CONF_CHECKLIST, CONF_STOP_APP)):
        notes.add(ACTS)
    if rule.get(CONF_TRIAL_UNTIL):
        notes.add(TRIAL)
    if len(told) > 1 and guards:
        notes.add(SEVERAL)
    return made, [note for note in NOTES if note in notes]


def beside(rule: dict, name: str, where: dict[str, str]) -> dict[str, Any]:
    """The automation that asks Off Duty: it tells what happens in a notification, to put something else in its place."""
    if rule.get(CONF_RULE) == RULE_MUST_STAY_ON:
        moments = {"went_missing": "went missing", "was_switched_off": "was switched off"}
        if not rule.get(CONF_ENTITY):
            del moments["was_switched_off"]
    else:
        moments = {"went_off_duty": "went off duty", "came_back": "came back on duty"}
    return {
        "alias": f"Off Duty: {name}",
        "triggers": [{"trigger": f"{DOMAIN}.{moment}", "target": where, "id": moment} for moment in moments],
        "actions": [
            {
                "choose": [
                    {
                        "conditions": [{"condition": "trigger", "id": moment}],
                        "sequence": [
                            {
                                "action": "persistent_notification.create",
                                "data": {"message": f"{{{{ trigger.name }}}} {words}"},
                            }
                        ],
                    }
                    for moment, words in moments.items()
                ]
            }
        ],
        "mode": "queued",
    }


def text(made: dict[str, Any]) -> str:
    """As YAML. By way of JSON, or a part that is in it twice would be written as a reference to the first one."""
    return dump(json.loads(json.dumps(made)))


def copies(hass: HomeAssistant, manager: OffDutyManager, kind: str, target_id: str) -> dict[str, Any] | None:
    """Both automations for the rule of a device, a label or a room, as text. None when there is no such rule."""
    if kind == "device":
        if (rule := manager.watched.get(target_id)) is None:
            return None
        device = dr.async_get(hass).async_get(target_id)
        name = device_name(device) if device else target_id
        sensor = "missing" if rule.get(CONF_RULE) == RULE_MUST_STAY_ON else "off_duty"
        entity = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{target_id}_{sensor}")
        where = {"entity_id": entity} if entity else {"device_id": target_id}
    else:
        rule = next((rule_of(group) for group in manager.groups if target(group) == (kind, target_id)), None)
        if rule is None:
            return None
        name, where = name_of(hass, kind, target_id) or target_id, {f"{kind}_id": target_id}
    helper = f"input_boolean.{slugify(name)}_off_duty"
    answer: dict[str, Any] = {"name": name, "helper": helper, "beside": text(beside(rule, name, where))}
    try:
        made, notes = automation(hass, rule, name, helper)
    except Refused as err:
        return {**answer, "refused": err.reason}
    wait = {"wait": rule[CONF_WAIT]} if WAIT in notes else {}
    return {**answer, "yaml": text(made), "notes": notes, **wait}


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "off_duty/yaml", **_TARGET})
@callback
def ws_yaml(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A rule as automations to copy. Nothing is changed or kept."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    kind, target_id, _ = _target(msg)
    if (answer := copies(hass, manager, kind, target_id)) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "There is no such rule")
    else:
        connection.send_result(msg["id"], answer)


COMMANDS = (ws_yaml,)
