"""Check the rules: is there one that never does anything, or that works against something else?

Only when somebody asks, with a button in Settings. Nothing is changed, kept or logged.

A finding has to be right. A check that cries wolf is worse than none, so everything here is something that follows
from the rules and the clock, and where that cannot be told nothing is said:

- **Never, always**: what nobody can know ahead (a plug, a person, an event, a day that may be a public holiday) is
  counted both ways, as `rules.both_ways` does. A rule that does not hold even when all of that is in its favour never
  holds, and one that holds when all of it is against always does. For the next 12 months, and that is what is said:
  29 February comes round again.
- **Two things at once**: conditions that ask of one entity what it cannot be, such as off and on.
- **The wait**: the rule holds for less long, each time, than it has to hold before its device goes off duty.
- **The follower**: it follows a device and has a part of the rule of that device as well.
- **Shared switch**: off duty when a switch is off that another device must have on.
- **Automations**: one that turns a plug on at a fixed time at which a rule needs it off, and one that switches off
  what must stay on. Only what is written out in the automation: a template, a script and a room say nothing here.

- **A switch that goes away**: the switch or the spare of a device that must stay on is of an integration that Off Duty
  may unload for the rules of other devices. The editor refuses such a spare when it is chosen, and not a rule that
  another device gets later. The other entities such a rule reads (a value, the sensor for the internet) are no
  matter: the manager keeps their integrations loaded.

The last four are hints: it can be exactly what somebody wants, or never happen.

What is not in here, because it is told elsewhere: a rule that cannot work because something it reads is gone
(rule_health.py), one that was not used for long (unused.py), and a device that is off for long (forgotten.py). A rule
with something wrong with it is not looked at, and neither is one on trial: that is being tried out already.

PRIVATE: an answer names devices, automations and entities. It is for administrators, and in no log or diagnostics.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable, Iterable, Iterator
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import datetime, time, timedelta, tzinfo
from itertools import product
from typing import TYPE_CHECKING, Any

from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ABOVE,
    CONF_ATTRIBUTE,
    CONF_BELOW,
    CONF_ENTITY,
    CONF_FOLLOWED,
    CONF_NEGATE,
    CONF_RULE,
    CONF_SPARE,
    DOMAIN,
    JOIN_AND,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    WEEKDAYS,
)
from .groups import name_of, rule_of, target
from .past import BUSY, Deadline, PastError
from .rules import (
    PublicDays,
    Span,
    both_ways,
    combine,
    conditions,
    everything,
    exceptions,
    minutes_of,
    parts,
    past_limit,
    soonest_off,
    state_among,
    states_of,
    to_float,
    wait_of,
)
from .rules import _judge as judge_of  # what tells whether one condition holds at a moment to come
from .sun import SunEvents, sun_events
from .trial import on_trial
from .websocket import _require_manager

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

# How far ahead is looked, and first of all: most rules show in a few days that nothing is wrong with them.
YEAR = timedelta(days=366)
SOON = timedelta(days=9)
# How long one check may take, in seconds.
LIMIT = 30
CHECK_FAILED = "check_failed"
# Of conditions about many entities that each wait for many states, not every combination is tried.
MAX_TRIED = 5000

NEVER, NEVER_EXCEPTION, AT_ONCE = "never", "never_exception", "at_once"
ALWAYS, WAIT, FOLLOWER = "always", "wait", "follower"
SHARED, TURNS_ON, TURNS_OFF = "shared", "turns_on", "turns_off"
UNLOADS_SWITCH, UNLOADS_SPARE = "unloads_switch", "unloads_spare"

# Kinds about the device itself: the same words in the rule of another device mean something else there.
_OF_ITS_OWN = frozenset({RULE_SWITCH, RULE_MANUAL, RULE_MUST_STAY_ON, RULE_FOLLOWS})


@dataclass(frozen=True)
class Subject:
    """One rule: of a device, or of a label or a room."""

    kind: str  # "device", "label" or "area"
    id: str
    rule: dict
    # Something it reads is gone, disabled or silent for long, or it is on trial: only looked at as the other one.
    skipped: bool = False
    # For a device that must stay on: what it switches and Off Duty may unload, as (key, entity, the devices whose
    # rules do that together).
    unloads: tuple[tuple[str, str, tuple[str, ...]], ...] = ()


@dataclass(frozen=True)
class Automation:
    """What one automation that is on does by itself, as far as it is written out."""

    entity_id: str
    name: str
    turns_on: frozenset[str] = frozenset()
    turns_off: frozenset[str] = frozenset()
    # When it starts at a fixed time: the time, and the weekdays or None for every day.
    at: tuple[tuple[time, frozenset[str] | None], ...] = ()


@dataclass(frozen=True)
class Question:
    """Everything the check needs from Home Assistant, taken in the event loop. The rest is done in a thread."""

    now: datetime
    zone: tzinfo
    subjects: tuple[Subject, ...]
    automations: tuple[Automation, ...] = ()
    public: PublicDays | None = None
    sun: SunEvents = field(default_factory=lambda: ([], []))


def check(question: Question, deadline: Deadline) -> list[dict[str, Any]]:
    """Every finding, in the order of the rules, the hints last. Each has what the panel makes its sentence of."""
    found: list[tuple[Subject, dict[str, Any]]] = []
    hints: list[tuple[Subject, dict[str, Any]]] = []
    # Ten devices with one rule are looked at once.
    known: dict[str, dict[str, Any] | None] = {}
    rules = {subject.id: subject.rule for subject in question.subjects if subject.kind == "device"}
    on_trial_now = {subject.id for subject in question.subjects if on_trial(subject.rule)}
    for subject in question.subjects:
        deadline.look()
        if subject.skipped:
            continue
        with suppress(ValueError, KeyError, TypeError, AttributeError):
            # One rule that cannot be read, in edited storage, does not keep the others from being looked at.
            _look(subject, question, known, rules, on_trial_now, found, hints)
    # Of rules that never take their device off duty, nothing is unloaded.
    idle = {subject.id for subject, what in found if what["key"] != ALWAYS}
    hints += [
        (subject, {"key": key, "entity": entity, "device": devices[0]})
        for subject in question.subjects
        if not subject.skipped
        for key, entity, devices in subject.unloads
        if not idle.intersection(devices)
    ]
    return [
        {"for": subject.kind, "id": subject.id, "hint": hint, **what}
        for hint, listed in ((False, found), (True, hints))
        for subject, what in listed
    ]


def _look(
    subject: Subject,
    question: Question,
    known: dict[str, dict[str, Any] | None],
    rules: dict[str, dict],
    tried: set[str],
    found: list[tuple[Subject, dict[str, Any]]],
    hints: list[tuple[Subject, dict[str, Any]]],
) -> None:
    """Look at one rule, and add what there is to say about it."""
    if subject.rule.get(CONF_RULE) == RULE_MUST_STAY_ON:
        hints += [(subject, hint) for hint in _switched_off(subject, question.automations)]
        return
    key = json.dumps(subject.rule, sort_keys=True, default=str)
    if key not in known:
        known[key] = _by_itself(subject.rule, question)
    if finding := known[key]:
        # What a rule that does nothing does besides says nothing.
        found.append((subject, finding))
        return
    hints += [(subject, hint) for hint in _follows_twice(subject, rules, tried)]
    hints += [(subject, hint) for hint in _shared(subject, question.subjects)]
    hints += [(subject, hint) for hint in _turned_on(subject, question)]


# ---------------------------------------------------------------------- one rule by itself


def _by_itself(rule: dict, question: Question) -> dict[str, Any] | None:
    """What is wrong with a rule whatever else there is, or None."""
    if entity := two_at_once(rule):
        return {"key": AT_ONCE, "entity": entity}
    judges = [judge_of(condition, question.zone, *_known(condition, question)) for condition in everything(rule)]
    if not any(judges):
        return None

    def hours(rule: dict, first: datetime, last: datetime) -> tuple[list[Span], list[Span]]:
        return _hours(rule, question, first, last)

    now = question.now
    if _fine(rule, *hours(rule, now, now + SOON), question):
        return None
    end = now + YEAR
    sure, could = hours(rule, now, end)
    if sure == [(now, None)]:
        return {"key": ALWAYS}
    if not could:
        if not exceptions(rule):
            return {"key": NEVER}
        without = {CONF_RULE: "combined", "join": parts(rule)[0], "conditions": _groups(rule)}
        return {"key": NEVER_EXCEPTION if hours(without, now, end)[1] else NEVER}

    def off_in(spans: list[Span]) -> bool:
        # One that begins just before the end of these months has its wait over after them.
        return any(soonest_off(rule, low, high or end, question.zone) for low, high in spans)

    if not wait_of(rule) or off_in(could):
        return None
    if could[0][0] == now:
        # It holds already, or can: since when decides whether its wait can be over.
        could = [span for span in hours(rule, now - YEAR, end)[1] if span[1] is None or span[1] > now]
        if could[0][0] == now - YEAR or off_in(could):
            return None
    longest = max((high or end) - low for low, high in could)
    return {"key": WAIT, "minutes": round(longest.total_seconds() / 60, 1)}


def _groups(rule: dict) -> list[dict]:
    return [{"join": join, "conditions": members} for join, members in parts(rule)[1]]


def _fine(rule: dict, sure: list[Span], could: list[Span], question: Question) -> bool:
    """Whether a few days show already that the rule holds long enough, and not all the time."""
    if len(sure) == 1 and sure[0][1] is None and sure[0][0] == question.now:
        return False
    end = question.now + SOON
    return any(soonest_off(rule, low, high or end, question.zone) for low, high in could)


def _known(condition: dict, question: Question) -> tuple[SunEvents, None, PublicDays | None]:
    """What `rules` needs to look ahead for this condition. Where the sun does not set every day, it needs nothing."""
    return question.sun, None, _public(question)


def _public(question: Question) -> PublicDays:
    """The public holidays. Without a source nobody knows them: that is told elsewhere, and here it is a doubt."""
    return question.public or (lambda day: None)


def _hours(rule: dict, question: Question, first: datetime, last: datetime) -> tuple[list[Span], list[Span]]:
    return both_ways(rule, first, last, question.zone, question.sun, None, _public(question))


def two_at_once(rule: dict) -> str | None:
    """An entity that would have to be two things at once for this rule to hold, or None.

    Tries everything the conditions name, and something else, for each entity that several of them look at. Every
    other condition counts as holding, so what is left cannot hold whatever those do. Not for an attribute: that can
    be a list, and says several things. Nor for a number that is turned round: its minutes count then.
    """
    members = everything(rule)
    mine: dict[str, list[int]] = {}
    for index, condition in enumerate(members):
        kind = condition.get(CONF_RULE)
        if kind not in (RULE_PLUG_OFF, RULE_ENTITY, RULE_NUMBER) or condition.get(CONF_ATTRIBUTE):
            continue
        if kind == RULE_NUMBER and condition.get(CONF_NEGATE):
            continue
        mine.setdefault(str(condition.get(CONF_ENTITY)), []).append(index)
    mine = {entity: listed for entity, listed in mine.items() if len(listed) > 1}
    for entity, listed in mine.items():
        if not _can_hold(rule, len(members), {entity: [members[index] for index in listed]}, {entity: listed}):
            return entity
    if len(mine) > 1 and not _can_hold(
        rule, len(members), {entity: [members[index] for index in listed] for entity, listed in mine.items()}, mine
    ):
        return next(iter(mine))
    return None


def _can_hold(rule: dict, count: int, about: dict[str, list[dict]], places: dict[str, list[int]]) -> bool:
    tried = [_states(listed) for listed in about.values()]
    combinations = 1
    for states in tried:
        combinations *= len(states)
    if combinations > MAX_TRIED:
        return True
    for picked in product(*tried):
        offs = [True] * count
        for entity, state in zip(about, picked, strict=True):
            for condition, place in zip(about[entity], places[entity], strict=True):
                offs[place] = _says(condition, state)
        if combine(rule, [(off, "") for off in offs])[0]:
            return True
    return False


def _states(listed: list[dict]) -> list[str]:
    """States that differ for these conditions: each that is named, one that is not, and numbers at and around a limit."""
    found = {"off", "\0"}
    limits: set[float] = set()
    for condition in listed:
        if condition[CONF_RULE] == RULE_ENTITY:
            found.update(states_of(condition))
        elif condition[CONF_RULE] == RULE_NUMBER:
            limits.update(condition[key] for key in (CONF_ABOVE, CONF_BELOW) if key in condition)
    limits |= {number for state in found if (number := to_float(state)) is not None}
    ordered = sorted(limits)
    between = [(low + high) / 2 for low, high in zip(ordered, ordered[1:], strict=False)]
    around = [ordered[0] - 1, ordered[-1] + 1] if ordered else []
    return [*found, *(repr(float(number)) for number in (*ordered, *between, *around))]


def _says(condition: dict, state: str) -> bool:
    if condition[CONF_RULE] == RULE_PLUG_OFF:
        return state == "off"
    if condition[CONF_RULE] == RULE_NUMBER:
        number = to_float(state)
        return number is not None and past_limit(number, condition)
    return (state_among(condition, state) is not None) != bool(condition.get(CONF_NEGATE))


# ---------------------------------------------------------------------- a rule and something else


def _flat(rule: dict) -> tuple[str, list[tuple[str, frozenset[str]]]]:
    """How the parts of a rule are joined, and the parts, so that two rules can be held against each other."""
    join, groups = parts(rule)
    if len(groups) == 1:
        join, groups = groups[0][0], [(JOIN_AND, [member]) for member in groups[0][1]]
    return join, [
        (
            # How one condition is joined says nothing.
            group_join if len(members) > 1 else JOIN_AND,
            frozenset(json.dumps(member, sort_keys=True, default=str) for member in members),
        )
        for group_join, members in groups
    ]


def _follows_twice(subject: Subject, rules: dict[str, dict], tried: set[str]) -> Iterator[dict[str, Any]]:
    """A device it follows that has a part of its rule as well, joined in the same way.

    Not when the wait or an exception of the other one makes a difference, and not for a condition that lasts some
    minutes: each device counts those for itself.
    """
    join, mine = _flat(subject.rule)
    for condition in conditions(subject.rule):
        other = rules.get(condition.get(CONF_FOLLOWED, ""))
        if condition.get(CONF_RULE) != RULE_FOLLOWS or condition.get(CONF_NEGATE) or other is None:
            continue
        if wait_of(other) or exceptions(other) or condition[CONF_FOLLOWED] in tried:
            continue
        alone = (JOIN_AND, frozenset({json.dumps(condition, sort_keys=True, default=str)}))
        if alone not in mine or len(mine) < 2:
            continue
        comparable = [one for one in conditions(other) if one.get(CONF_RULE) not in _OF_ITS_OWN and not minutes_of(one)]
        texts = {json.dumps(one, sort_keys=True, default=str) for one in comparable}
        other_join, theirs = _flat(other)
        if any(
            part != alone and part in theirs and part[1] <= texts and (len(theirs) == 1 or other_join == join)
            for part in mine
        ):
            yield {"key": FOLLOWER, "device": condition[CONF_FOLLOWED]}


def _off_when(rule: dict) -> set[str]:
    """The entities this rule waits for to be off."""
    return {
        condition[CONF_ENTITY]
        for condition in conditions(rule)
        if condition.get(CONF_RULE) == RULE_PLUG_OFF and condition.get(CONF_ENTITY)
    }


def _shared(subject: Subject, subjects: Iterable[Subject]) -> Iterator[dict[str, Any]]:
    """Off duty when a switch is off that is the switch of a device that must stay on."""
    waits_for = _off_when(subject.rule)
    for other in subjects:
        entity = other.rule.get(CONF_ENTITY) if other.rule.get(CONF_RULE) == RULE_MUST_STAY_ON else None
        if entity in waits_for:
            yield {"key": SHARED, "entity": entity, "device": other.id}


def _switched_off(subject: Subject, automations: Iterable[Automation]) -> Iterator[dict[str, Any]]:
    """An automation that switches off the switch of a device that must stay on, and does not turn it on again."""
    entity = subject.rule.get(CONF_ENTITY)
    for automation in automations:
        if entity in automation.turns_off and entity not in automation.turns_on:
            yield {"key": TURNS_OFF, "entity": entity, "automation": automation.name}


def _turned_on(subject: Subject, question: Question) -> Iterator[dict[str, Any]]:
    """An automation that turns the plug of this rule on at a fixed time in the hours at which the rule needs it off.

    Only for a rule with hours as well. That an automation turns the plug on is how one with nothing but its plug
    is meant to work: the device comes back.
    """
    members = everything(subject.rule)
    plugs = _off_when(subject.rule)
    held = set(subject.rule.get("automations") or [])
    judges: list[Callable[[datetime], bool | None] | None] | None = None
    for automation in question.automations:
        # One the rule itself switches off while the device is off duty is not in the way.
        if not automation.at or automation.entity_id in held:
            continue
        for plug in sorted(plugs & (automation.turns_on - automation.turns_off)):
            if judges is None:
                judges = [judge_of(member, question.zone, *_known(member, question)) for member in members]
            if at := _in_its_hours(subject.rule, members, judges, plug, automation, question):
                yield {"key": TURNS_ON, "entity": plug, "automation": automation.name, "time": f"{at:%H:%M}"}


def _in_its_hours(
    rule: dict, members: list[dict], judges: list, plug: str, automation: Automation, question: Question
) -> time | None:
    """A time this automation starts at, on a day in the next 12 months, when only this plug decides for the rule."""
    if not any(judges):
        return None

    def holds(at: datetime, off: bool) -> bool:
        answers = []
        for member, judge in zip(members, judges, strict=True):
            if member.get(CONF_ENTITY) == plug and member[CONF_RULE] in (RULE_PLUG_OFF, RULE_ENTITY):
                if not member.get(CONF_ATTRIBUTE):
                    answers.append(_says(member, "off" if off else "on"))
                    continue
            said = judge(at) if judge else None
            # What nobody knows is against what is looked for: the finding holds whatever that does.
            answers.append(not off if said is None else said)
        return combine(rule, [(answer, "") for answer in answers])[0]

    today = question.now.astimezone(question.zone).date()
    for clock, weekdays in automation.at:
        for ahead in range(1, YEAR.days):
            day = today + timedelta(days=ahead)
            if weekdays is not None and WEEKDAYS[day.weekday()] not in weekdays:
                continue
            at = datetime.combine(day, clock, tzinfo=question.zone).astimezone(dt_util.UTC)
            if holds(at, True) and not holds(at, False) and holds(at - timedelta(minutes=1), True):
                return clock
    return None


# ---------------------------------------------------------------------- what an automation does

_ACTION_KEYS = ("action", "service")
_TURN = {"turn_on": True, "turn_off": False}


def _listed(value: Any) -> list[Any]:
    if isinstance(value, str):
        return [item.strip() for item in value.split(",")]
    return value if isinstance(value, list) else [] if value is None else [value]


def switches(config: Any, entity_of: Callable[[str], str | None]) -> tuple[set[str], set[str]]:
    """The entities the actions of an automation turn on, and the ones they turn off. Only those written out.

    A step that is disabled is left out with all that is in it. `entity_of` gives the id of an entity in the registry.
    """
    on: set[str] = set()
    off: set[str] = set()

    def walk(step: Any) -> None:
        if isinstance(step, list):
            for item in step:
                walk(item)
            return
        # One that is switched on or off by a template may not run.
        if not isinstance(step, dict) or step.get("enabled", True) is not True:
            return
        called = next((step[key] for key in _ACTION_KEYS if isinstance(step.get(key), str)), "")
        turned = _TURN.get(called.rpartition(".")[2])
        if turned is not None:
            named = [
                entity
                for holder in (step, step.get("target"), step.get("data"))
                if isinstance(holder, dict)
                for entity in _listed(holder.get("entity_id"))
            ]
            (on if turned else off).update(entity for entity in named if isinstance(entity, str))
        elif step.get("type") in _TURN and "device_id" in step and isinstance(step.get("entity_id"), str):
            (on if _TURN[step["type"]] else off).add(entity_of(step["entity_id"]) or "")
        for key, inner in step.items():
            # What is in "data" is for the action. Everything else can have steps in it: choose, if, repeat, parallel.
            if key not in ("target", "data", "if", "conditions", "condition", "while", "until", "wait_for_trigger"):
                if isinstance(inner, dict | list):
                    walk(inner)

    if isinstance(config, dict):
        walk(config.get("actions", config.get("action")))
    return on - {""}, off - {""}


def starts_at(config: Any) -> tuple[tuple[time, frozenset[str] | None], ...]:
    """The fixed times an automation starts at. Not for one with conditions of its own: those can keep it from running."""
    if not isinstance(config, dict) or config.get("conditions", config.get("condition")):
        return ()
    found: list[tuple[time, frozenset[str] | None]] = []
    for trigger in _listed(config.get("triggers", config.get("trigger"))):
        if not isinstance(trigger, dict) or trigger.get("trigger", trigger.get("platform")) != "time":
            continue
        if trigger.get("enabled", True) is not True:
            continue
        days = trigger.get("weekday")
        weekdays = None if days is None else frozenset(str(day) for day in _listed(days))
        for at in _listed(trigger.get("at")):
            clock = dt_util.parse_time(at) if isinstance(at, str) else None
            if clock is not None:
                found.append((clock, weekdays))
    return tuple(found)


@callback
def automations(hass: HomeAssistant, entities: set[str]) -> tuple[Automation, ...]:
    """The automations that are on and that turn one of these entities on or off."""
    from homeassistant.components import automation  # noqa: PLC0415

    registry = er.async_get(hass)

    def entity_of(text: str) -> str | None:
        return er.async_resolve_entity_id(registry, text)

    found: list[Automation] = []
    component = hass.data.get(automation.DATA_COMPONENT)
    for one in list(component.entities) if component and entities else []:
        state = hass.states.get(one.entity_id)
        if state is None or state.state != "on":
            continue
        config = getattr(one, "raw_config", None)
        on, off = switches(config, entity_of)
        if (on | off) & entities:
            found.append(Automation(one.entity_id, state.name, frozenset(on), frozenset(off), starts_at(config)))
    return tuple(sorted(found, key=lambda one: (one.name.casefold(), one.entity_id)))


# ---------------------------------------------------------------------- asking


@callback
def _unloads(hass: HomeAssistant, manager: OffDutyManager, rule: dict) -> tuple[tuple[str, str, tuple[str, ...]], ...]:
    """The switch and the spare of this must-stay-on rule that are gone once other devices are off duty.

    Not `refused_spare`: that refuses to be safe, as soon as one device of the integration has a rule. Here it has to
    be so that Off Duty unloads it. The device the switch is of comes first.
    """
    if rule.get(CONF_RULE) != RULE_MUST_STAY_ON:
        return ()
    registry = er.async_get(hass)
    found = []
    for key, name in ((UNLOADS_SWITCH, CONF_ENTITY), (UNLOADS_SPARE, CONF_SPARE)):
        entity = registry.async_get(rule.get(name) or "")
        if entity is None or entity.config_entry_id is None:
            continue
        if devices := manager.may_unload(entity.config_entry_id):
            devices.sort(key=lambda one: one != entity.device_id)
            found.append((key, entity.entity_id, tuple(devices)))
    return tuple(found)


@callback
def _ask(hass: HomeAssistant, manager: OffDutyManager) -> Question:
    now = dt_util.utcnow().replace(microsecond=0)
    subjects = []
    for device_id, rule in manager.watched.items():
        state = manager.devices.get(device_id)
        skipped = state is None or bool(state.health) or on_trial(rule)
        subjects.append(Subject("device", device_id, rule, skipped, _unloads(hass, manager, rule)))
    for group in manager.groups:
        kind, group_id = target(group)
        key = f"{kind}:{group_id}"
        # Without a device it does nothing, whatever it says.
        having = any(one.source and one.source.key == key for one in manager.devices.values())
        broken = not having or bool(manager.group_health(key))
        skipped = broken or name_of(hass, kind, group_id) is None or on_trial(rule_of(group))
        subjects.append(Subject(kind, group_id, rule_of(group), skipped))
    rules = [subject.rule for subject in subjects if not subject.skipped]
    named = {
        condition[CONF_ENTITY]
        for rule in rules
        for condition in ([rule] if rule.get(CONF_RULE) == RULE_MUST_STAY_ON else conditions(rule))
        if condition.get(CONF_RULE) in (RULE_PLUG_OFF, RULE_MUST_STAY_ON) and condition.get(CONF_ENTITY)
    }
    sun: SunEvents = ([], [])
    if any(condition.get(CONF_RULE) == RULE_SUN_DOWN for rule in rules for condition in everything(rule)):
        around = YEAR.days + 2
        sun = sun_events(hass, now, around, around)
        # Where the sun does not go down or come up on some day, its hours are not what is worked out here.
        if any(len(events) != 2 * around + 1 for events in sun):
            sun = ([], [])
    zone = dt_util.get_default_time_zone()
    return Question(now, zone, tuple(subjects), automations(hass, named), manager.public_holidays.days, sun)


async def async_check(hass: HomeAssistant, manager: OffDutyManager) -> dict[str, Any]:
    """Look at every rule. One check at a time: one that took too long counts until its thread noticed."""
    data = hass.data.setdefault(DOMAIN, {})
    if data.get("checking"):
        raise PastError(BUSY)
    question = _ask(hass, manager)
    data["checking"] = True

    def work() -> list[dict[str, Any]]:
        try:
            return check(question, Deadline(LIMIT))
        finally:
            data["checking"] = False

    try:
        job = hass.async_add_executor_job(work)
    except BaseException:
        data["checking"] = False
        raise
    findings = await job
    looked = [subject for subject in question.subjects if not subject.skipped]
    return {
        "at": question.now.isoformat(),
        "rules": len(looked),
        "skipped": len(question.subjects) - len(looked),
        "findings": findings,
    }


@websocket_api.require_admin
@websocket_api.websocket_command({"type": "off_duty/check"})
@websocket_api.async_response
async def ws_check(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Look for rules that never do anything, or that work against something else. Nothing is changed."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    try:
        answer = await async_check(hass, manager)
    except PastError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    except Exception as err:  # noqa: BLE001
        # Rules in edited storage can be anything. Not what is in them: that is private.
        _LOGGER.warning("The rules could not be checked: %s", type(err).__name__)
        connection.send_error(msg["id"], CHECK_FAILED, "The rules could not be checked.")
        return
    connection.send_result(msg["id"], answer)


COMMANDS = (ws_check,)
