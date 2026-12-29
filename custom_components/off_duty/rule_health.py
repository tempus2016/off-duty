"""Whether a rule can still work: are the entities it reads there, and do they say anything.

A rule is saved with the ids of the entities it reads: a plug, a sensor, a person, a calendar. Later
somebody deletes the plug, disables it, or it stays unavailable for weeks, and the rule goes on as if
nothing happened. This module finds that, for every kind of condition, so that Off Duty can say so in one
place: the overview (Needs attention) and a Repairs issue.

What an entity of a rule can be:

- **Gone**: it has no state and is not in the entity registry. It will never answer again. Only said once
  that has lasted a while (`gone_wait`): an entity without a registry entry (a template switch in YAML, the
  sun, an old-style group) loses its state for a moment when its YAML is reloaded, and MQTT discovery
  deletes an entity and makes it again.
- **Disabled**: somebody disabled it in Home Assistant. It will not answer until somebody enables it.
- **Unavailable for long**: it is there, but has been unavailable or unknown for 24 hours without a break.
  One that has no state because its integration is not loaded counts as this, not as gone. Shorter than
  24 hours is not pointed out: a plug that drops off the Wi-Fi overnight is no fault of the rule. An entity
  of an integration that Off Duty itself keeps unloaded is not counted at all: that it says nothing is what
  Off Duty wanted. Its count begins when the integration is set up again.
  An attribute that is not there while its entity is counts as this too, but only after a week: many are only
  there while something is on. Since when is kept beside the entities, as "media_player.x (source)".

What that does to the rule is decided in the manager, not here. In short: a condition whose entity is gone
(for long enough) or disabled counts as not true, so its device is not kept unloaded by an answer that can
never change. One whose entity is only unavailable, or gone for a moment, keeps its last answer, as it
always did.

A room rule reads whatever sensors its room has, so none of them is an entity of the rule: they are looked up again on
every pass (rooms.py). That the room is gone, or has no sensor left, is a problem of its own.

Since when an entity is unavailable is kept in the store (`inputs`), because Home Assistant forgets it in a
restart: every state is written again then. Since when one is gone is kept there too (`gone`), because every
change of the options starts Off Duty again.

When somebody gives an entity another id, the rules that use it are rewritten to the new id (`renamed`):
that is what Home Assistant does for its own helpers. Only the places where a rule keeps an entity id are
rewritten: `entity` and `person` of each condition, the list `automations`, `value_entity`, `stuck_entity`,
`signal_entity`, `wake_switch`, `spare`, the two scripts and `checklist`. The text of a template is never touched.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    AWAY_OWN_TRACKER,
    CONF_ATTRIBUTE,
    CONF_AUTOMATIONS,
    CONF_CHECKLIST,
    CONF_CONDITION,
    CONF_CONDITIONS,
    CONF_ENTITY,
    CONF_PERSON,
    CONF_RULE,
    CONF_SECOND,
    CONF_SIGNAL_ENTITY,
    CONF_SPARE,
    CONF_STUCK_ENTITY,
    CONF_UNLESS,
    CONF_VALUE_ENTITY,
    CONF_WAKE_SWITCH,
    FOLLOW_LOOP,
    FOLLOW_SELF,
    GONE_LOOP,
    GONE_OWN,
    GONE_SELF,
    ROOM_OWN_SENSOR,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_ENTITY,
    RULE_IDLE,
    RULE_MUST_STAY_ON,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_SCRIPTS,
    RULE_SUN_DOWN,
    SUN_ENTITY,
    TEMPLATE_OWN_DOMAIN,
    TEMPLATE_OWN_ENTITY,
)
from .devices import reading
from .rules import UNSEEN, everything, reads_of

ENTITY_GONE = "entity_gone"
ENTITY_DISABLED = "entity_disabled"
ENTITY_UNAVAILABLE = "entity_unavailable"
# These will never answer again by themselves.
NEVER_AGAIN = (ENTITY_GONE, ENTITY_DISABLED)

# How long an entity has to be unavailable without a break before its rule is pointed out.
LONG = timedelta(hours=24)

# How long an entity has to be gone before its condition counts as not true and its rule is pointed out. Not
# shorter than the boot delay of the device: see `gone_wait`.
GONE_WAIT = timedelta(minutes=5)

# An attribute can be missing for days with nothing wrong: a receiver that is off has no source. Longer than a week
# is more likely an attribute that got another name, and the last answer would stand for good.
ATTRIBUTE_LONG = timedelta(days=7)

# The condition a problem is about when it is about no condition: the switch or the value of a must-stay-on
# device, or the device itself.
NO_CONDITION = -1

# Problems that are about one device, not about what the rule reads. Of the rule of a label or a room these
# show on the device, the others once on the rule.
OF_THE_DEVICE = frozenset(
    {
        "own_entity",
        AWAY_OWN_TRACKER,
        FOLLOW_SELF,
        FOLLOW_LOOP,
        TEMPLATE_OWN_ENTITY,
        TEMPLATE_OWN_DOMAIN,
        ROOM_OWN_SENSOR,
        GONE_SELF,
        GONE_LOOP,
        GONE_OWN,
    }
)

# The places where a rule keeps the id of one entity, in a condition or beside them. `automations` is a list of them. What
# follows a rename (`renamed`) and the map of what hangs on what (dependencies.py) both go by this.
ENTITY_KEYS = (
    CONF_ENTITY,
    CONF_PERSON,
    CONF_VALUE_ENTITY,
    CONF_STUCK_ENTITY,
    CONF_SIGNAL_ENTITY,
    CONF_WAKE_SWITCH,
    CONF_SPARE,
    *RULE_SCRIPTS,
    CONF_CHECKLIST,
)

# The kinds of condition that read one entity, by the key they keep its id under.
_READS = {
    RULE_PLUG_OFF: CONF_ENTITY,
    RULE_PLUG_POWER: CONF_ENTITY,
    RULE_ENTITY: CONF_ENTITY,
    RULE_NUMBER: CONF_ENTITY,
    RULE_IDLE: CONF_ENTITY,
    RULE_CALENDAR: CONF_ENTITY,
    RULE_AWAY: CONF_PERSON,
}


@dataclass(frozen=True)
class Problem:
    """One reason a rule cannot work, or cannot be trusted."""

    # ENTITY_GONE, ENTITY_DISABLED, ENTITY_UNAVAILABLE, or a key from const.py (FOLLOW_GONE, CALENDAR_GONE, ...).
    key: str
    # Which condition, in the order of `everything(rule)`, or NO_CONDITION.
    index: int = NO_CONDITION
    # The entity it is about, when it is about one.
    entity: str = ""
    # Since when that entity is unavailable.
    since: datetime | None = None
    # The device is off duty by this very condition, on an answer that cannot change: a fault, not a warning.
    stuck: bool = False

    @property
    def shared(self) -> bool:
        """About what the rule reads, so the same for every device that has the rule."""
        return self.key not in OF_THE_DEVICE

    def shown(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "index": self.index,
            "entity": self.entity,
            "since": self.since.isoformat() if self.since else None,
            "stuck": self.stuck,
            "shared": self.shared,
        }


def inputs(rule: dict) -> list[tuple[int, str]]:
    """Every entity the rule reads by id, with the condition that reads it. Not what a template reads."""
    if rule.get(CONF_RULE) == RULE_MUST_STAY_ON:
        keys = (CONF_ENTITY, CONF_VALUE_ENTITY, CONF_STUCK_ENTITY, CONF_SIGNAL_ENTITY)
        # Once, also when two alerts watch the same entity.
        return [(NO_CONDITION, entity) for entity in dict.fromkeys(rule.get(key) for key in keys) if entity]
    found: list[tuple[int, str]] = []
    for index, condition in enumerate(everything(rule)):
        kind = condition.get(CONF_RULE)
        if kind == RULE_SUN_DOWN:
            found.append((index, SUN_ENTITY))
        elif entity := condition.get(_READS.get(kind, "")):
            found.append((index, entity))
    return found


def shown_inputs(rule: dict) -> set[str]:
    """The entities the rule reads that somebody who only looks may know of: not the sensor of its signal."""
    return {entity for _, entity in inputs({key: value for key, value in rule.items() if key != CONF_SIGNAL_ENTITY})}


def gone_wait(boot_delay: float) -> timedelta:
    """How long an entity has to be gone before a device with this boot delay (seconds) acts on it.

    Five minutes, or the boot delay when that is longer: going back on duty sets the integration up after
    the boot delay, and an entity that is back before then must not have cost anything.
    """
    return max(GONE_WAIT, timedelta(seconds=boot_delay))


def is_gone(hass: HomeAssistant, entity_id: str) -> bool:
    """True for an entity that has no state and is not in the entity registry."""
    return hass.states.get(entity_id) is None and er.async_get(hass).async_get(entity_id) is None


def is_unseen(hass: HomeAssistant, entity_id: str, resting: Collection[str] = ()) -> bool:
    """True for an entity that is there but says nothing: unavailable, unknown, or its integration is not loaded.

    `resting` are the config entries Off Duty keeps unloaded: their entities say nothing on purpose.
    """
    entity = er.async_get(hass).async_get(entity_id)
    if entity is not None and entity.config_entry_id in resting:
        return False
    state = hass.states.get(entity_id)
    if state is not None:
        return state.state in UNSEEN
    return entity is not None and entity.disabled_by is None


def attributes_of(rule: dict) -> dict[str, dict]:
    """The conditions of a rule that look at an attribute, by what `reads_of` calls that."""
    return {reads_of(condition): condition for condition in everything(rule) if condition.get(CONF_ATTRIBUTE)}


def _says_nothing(hass: HomeAssistant, condition: dict, resting: Collection[str]) -> bool:
    """True for an attribute that is not there, also because its entity says nothing."""
    entity = er.async_get(hass).async_get(condition[CONF_ENTITY])
    if entity is not None and entity.config_entry_id in resting:
        return False
    said = reading(hass, condition)
    return said is None or said in UNSEEN


def note_unseen(
    hass: HomeAssistant,
    entity_ids: set[str],
    since: dict[str, datetime],
    now: datetime,
    resting: Collection[str] = (),
    attributes: dict[str, dict] | None = None,
) -> bool:
    """Keep since when each of these entities says nothing. Returns True when `since` changed.

    An entity that reports a real state, is gone, belongs to an integration Off Duty keeps unloaded, or is
    not read by any rule any more is dropped. `attributes` are kept beside them, as `attributes_of` gives them.
    """
    mine = attributes or {}
    return _note(
        since,
        entity_ids | mine.keys(),
        now,
        lambda key: _says_nothing(hass, mine[key], resting) if key in mine else is_unseen(hass, key, resting),
    )


def note_gone(hass: HomeAssistant, entity_ids: set[str], since: dict[str, datetime], now: datetime) -> bool:
    """Keep since when each of these entities is gone. Returns True when `since` changed.

    An entity that is there again, or is not read by any rule any more, is dropped.
    """
    return _note(since, entity_ids, now, lambda entity_id: is_gone(hass, entity_id))


def _note(since: dict[str, datetime], entity_ids: set[str], now: datetime, counts: Any) -> bool:
    before = dict(since)
    for entity_id in [e for e in since if e not in entity_ids]:
        del since[entity_id]
    for entity_id in entity_ids:
        if counts(entity_id):
            since.setdefault(entity_id, now)
        else:
            since.pop(entity_id, None)
    return since != before


def entity_problem(
    hass: HomeAssistant,
    entity_id: str,
    since: dict[str, datetime],
    now: datetime,
    *,
    gone: dict[str, datetime],
    wait: timedelta = GONE_WAIT,
    resting: Collection[str] = (),
) -> tuple[str, datetime | None] | None:
    """What is wrong with an entity a rule reads, as a key and since when, or None when nothing is.

    `since` and `gone` say since when each entity is unavailable or gone, `wait` how long gone has to last
    before it counts, and `resting` which config entries Off Duty keeps unloaded.
    """
    state = hass.states.get(entity_id)
    if state is not None and state.state not in UNSEEN:
        return None
    entity = er.async_get(hass).async_get(entity_id)
    if state is None and entity is None:
        # Gone, but perhaps only for a moment: its YAML is being reloaded, or it is deleted and made again.
        began = gone.get(entity_id)
        return (ENTITY_GONE, None) if began is not None and now - began >= wait else None
    if entity is not None and entity.disabled_by is not None:
        # Somebody did that on purpose, and it does not come and go: said at once.
        return ENTITY_DISABLED, None
    if entity is not None and entity.config_entry_id in resting:
        return None
    began = since.get(entity_id)
    if began is not None and now - began >= LONG:
        return ENTITY_UNAVAILABLE, began
    return None


def attribute_problem(
    hass: HomeAssistant, condition: dict, since: dict[str, datetime], now: datetime, resting: Collection[str] = ()
) -> datetime | None:
    """Since when the attribute a condition looks at is missing, when that is long enough to say so.

    Not while its entity is unavailable: that is what `entity_problem` is about.
    """
    state = hass.states.get(condition[CONF_ENTITY])
    if state is None or state.state in UNSEEN or not _says_nothing(hass, condition, resting):
        return None
    began = since.get(reads_of(condition))
    return began if began is not None and now - began >= ATTRIBUTE_LONG else None


def renamed(rule: dict, old: str, new: str) -> dict:
    """The rule with every place that keeps the entity id `old` rewritten to `new`. Templates are left alone.

    Works for a rule in either shape it is kept in, and for the rule of a label or a room.
    """
    out = dict(rule)
    for key in ENTITY_KEYS:
        if out.get(key) == old:
            out[key] = new
    if isinstance(out.get(CONF_AUTOMATIONS), list):
        out[CONF_AUTOMATIONS] = [new if entity == old else entity for entity in out[CONF_AUTOMATIONS]]
    for key in (CONF_SECOND, CONF_CONDITION):
        if isinstance(out.get(key), dict):
            out[key] = renamed(out[key], old, new)
    for key in (CONF_CONDITIONS, CONF_UNLESS):
        if isinstance(out.get(key), list):
            out[key] = [renamed(item, old, new) if isinstance(item, dict) else item for item in out[key]]
    return out
