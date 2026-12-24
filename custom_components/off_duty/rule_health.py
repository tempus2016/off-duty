"""Whether a rule can still work: are the entities it reads there, and do they say anything.

A rule is saved with the ids of the entities it reads: a plug, a sensor, a person, a calendar. Later
somebody deletes the plug, disables it, or it stays unavailable for weeks, and the rule goes on as if
nothing happened. This module finds that, for every kind of condition, so that Off Duty can say so in one
place: the overview (Needs attention) and a Repairs issue.

What an entity of a rule can be:

- **Gone**: it has no state and is not in the entity registry. It will never answer again.
- **Disabled**: somebody disabled it in Home Assistant. It will not answer until somebody enables it.
- **Unavailable for long**: it is there, but has been unavailable or unknown for 24 hours without a break.
  One that has no state because its integration is not loaded counts as this, not as gone. Shorter than
  24 hours is not pointed out: a plug that drops off the Wi-Fi overnight is no fault of the rule.

What that does to the rule is decided in the manager, not here. In short: a condition whose entity is gone
or disabled counts as not true, so its device is not kept unloaded by an answer that can never change. One
whose entity is only unavailable keeps its last answer, as it always did.

Since when an entity is unavailable is kept in the store (`inputs`), because Home Assistant forgets it in a
restart: every state is written again then.

When somebody gives an entity another id, the rules that use it are rewritten to the new id (`renamed`):
that is what Home Assistant does for its own helpers. Only the places where a rule keeps an entity id are
rewritten: `entity` and `person` of each condition, and the list `automations`. The text of a template is
never touched.
"""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from .const import (
    AWAY_OWN_TRACKER,
    CONF_AUTOMATIONS,
    CONF_CONDITIONS,
    CONF_ENTITY,
    CONF_PERSON,
    CONF_RULE,
    CONF_SECOND,
    FOLLOW_LOOP,
    FOLLOW_SELF,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_ENTITY,
    RULE_MUST_STAY_ON,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_SUN_DOWN,
    SUN_ENTITY,
    TEMPLATE_OWN_DOMAIN,
    TEMPLATE_OWN_ENTITY,
)
from .rules import UNSEEN, conditions

ENTITY_GONE = "entity_gone"
ENTITY_DISABLED = "entity_disabled"
ENTITY_UNAVAILABLE = "entity_unavailable"
# These will never answer again by themselves.
NEVER_AGAIN = (ENTITY_GONE, ENTITY_DISABLED)

# How long an entity has to be unavailable without a break before its rule is pointed out.
LONG = timedelta(hours=24)

# The condition a problem is about when it is about no condition: the switch of a must-stay-on device, or
# the device itself.
NO_CONDITION = -1

# Problems that are about one device, not about what the rule reads. Of the rule of a label or a room these
# show on the device, the others once on the rule.
OF_THE_DEVICE = frozenset(
    {"own_entity", AWAY_OWN_TRACKER, FOLLOW_SELF, FOLLOW_LOOP, TEMPLATE_OWN_ENTITY, TEMPLATE_OWN_DOMAIN}
)

# The kinds of condition that read one entity, by the key they keep its id under.
_READS = {
    RULE_PLUG_OFF: CONF_ENTITY,
    RULE_PLUG_POWER: CONF_ENTITY,
    RULE_ENTITY: CONF_ENTITY,
    RULE_CALENDAR: CONF_ENTITY,
    RULE_AWAY: CONF_PERSON,
}


@dataclass(frozen=True)
class Problem:
    """One reason a rule cannot work, or cannot be trusted."""

    # ENTITY_GONE, ENTITY_DISABLED, ENTITY_UNAVAILABLE, or a key from const.py (FOLLOW_GONE, CALENDAR_GONE, ...).
    key: str
    # Which condition, in the order of `conditions(rule)`, or NO_CONDITION.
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
        return [(NO_CONDITION, rule[CONF_ENTITY])] if rule.get(CONF_ENTITY) else []
    found: list[tuple[int, str]] = []
    for index, condition in enumerate(conditions(rule)):
        kind = condition.get(CONF_RULE)
        if kind == RULE_SUN_DOWN:
            found.append((index, SUN_ENTITY))
        elif entity := condition.get(_READS.get(kind, "")):
            found.append((index, entity))
    return found


def is_unseen(hass: HomeAssistant, entity_id: str) -> bool:
    """True for an entity that is there but says nothing: unavailable, unknown, or its integration is not loaded."""
    state = hass.states.get(entity_id)
    if state is not None:
        return state.state in UNSEEN
    entity = er.async_get(hass).async_get(entity_id)
    return entity is not None and entity.disabled_by is None


def note_unseen(hass: HomeAssistant, entity_ids: set[str], since: dict[str, datetime], now: datetime) -> bool:
    """Keep since when each of these entities says nothing. Returns True when `since` changed.

    An entity that reports a real state, is gone, or is not read by any rule any more is dropped.
    """
    before = dict(since)
    for entity_id in [e for e in since if e not in entity_ids]:
        del since[entity_id]
    for entity_id in entity_ids:
        if is_unseen(hass, entity_id):
            since.setdefault(entity_id, now)
        else:
            since.pop(entity_id, None)
    return since != before


def entity_problem(
    hass: HomeAssistant, entity_id: str, since: dict[str, datetime], now: datetime
) -> tuple[str, datetime | None] | None:
    """What is wrong with an entity a rule reads, as a key and since when, or None when nothing is."""
    state = hass.states.get(entity_id)
    if state is not None and state.state not in UNSEEN:
        return None
    entity = er.async_get(hass).async_get(entity_id)
    if state is None and entity is None:
        return ENTITY_GONE, None
    if entity is not None and entity.disabled_by is not None:
        return ENTITY_DISABLED, None
    began = since.get(entity_id)
    if began is not None and now - began >= LONG:
        return ENTITY_UNAVAILABLE, began
    return None


def renamed(rule: dict, old: str, new: str) -> dict:
    """The rule with every place that keeps the entity id `old` rewritten to `new`. Templates are left alone.

    Works for a rule in either shape it is kept in, and for the rule of a label or a room.
    """
    out = dict(rule)
    for key in (CONF_ENTITY, CONF_PERSON):
        if out.get(key) == old:
            out[key] = new
    if isinstance(out.get(CONF_AUTOMATIONS), list):
        out[CONF_AUTOMATIONS] = [new if entity == old else entity for entity in out[CONF_AUTOMATIONS]]
    if isinstance(out.get(CONF_SECOND), dict):
        out[CONF_SECOND] = renamed(out[CONF_SECOND], old, new)
    if isinstance(out.get(CONF_CONDITIONS), list):
        out[CONF_CONDITIONS] = [
            renamed(item, old, new) if isinstance(item, dict) else item for item in out[CONF_CONDITIONS]
        ]
    return out
