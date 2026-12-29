"""Saved conditions: a condition with a name of its own, such as School holidays, that several rules use.

It is kept once, in the options (`saved_conditions`), and changed there. A rule that uses it has a condition of the kind
"saved" with its id. That is a kind Off Duty 1.0.1 and older do not know, so they leave such a device on duty.

Where it is opened: `OffDutyManager.watched` and `.groups` give the rules with what is saved put in them (`fill`), and
`rules.conditions` and `rules.everything` then give that, as if it was written in the rule. So whatever works a rule out
sees a plain condition, and says, waits and hides what it does for that kind. In particular:

- Changing a saved condition is the same as changing it in each of its rules: their waits, trials and counted wakes start
  again, and the other conditions keep their answers. Another name changes nothing. Putting a saved condition in the
  place of an equal one changes nothing either.
- One that is not there any more (an edited file) is a condition that never holds: `{"rule": "saved"}`. As an exception
  it always holds, so the device stays on duty. The panel and a Repairs issue say so.

What is put in is a copy for reading. The options never have it (`bare_options`, at every place that writes rules), and if
one was there it would be replaced. Everything about a condition that a rule refuses, a saved one is refused for as well, in
every rule that uses it: see `ws_saved_save` in websocket.py.

The name is somebody's own text: only administrators see it, in the panel. It is in no reason, log, entity or message.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Any

import voluptuous as vol

from .const import (
    CONF_CONDITION,
    CONF_DEVICES,
    CONF_GROUPS,
    CONF_RULE,
    CONF_SAVED,
    CONF_SAVED_CONDITIONS,
    EXCEPTIONS,
    MAX_SAVED,
    RULE_NOT,
    RULE_SAVED,
    SAVED_GONE,
    SAVED_NAME,
    SAVED_NOT_HERE,
    SAVED_TOO_MANY,
)
from .rule_health import renamed as renamed_rule
from .rules import conditions, each_saved, everything, saved_in

MAX_NAME = 40
NAME = vol.All(str, vol.Length(max=200), lambda text: " ".join(text.split()), vol.Length(min=1, max=MAX_NAME))


def saved(options: Mapping[str, Any]) -> list[dict[str, Any]]:
    """The saved conditions as the options have them. The options are only a file: what is not one is left out."""
    found: dict[str, dict[str, Any]] = {}
    listed = options.get(CONF_SAVED_CONDITIONS)
    for one in listed if isinstance(listed, list) else []:
        if not isinstance(one, dict) or not isinstance(one.get(CONF_CONDITION), dict):
            continue
        if isinstance(one.get("id"), str) and isinstance(one.get("name"), str):
            found.setdefault(one["id"], {key: one[key] for key in ("id", "name", CONF_CONDITION)})
    return list(found.values())


def contents(options: Mapping[str, Any]) -> dict[str, dict[str, Any]]:
    """What is saved, by its id."""
    return {one["id"]: one[CONF_CONDITION] for one in saved(options)}


def fill(rule: dict[str, Any], found: Mapping[str, dict[str, Any]]) -> dict[str, Any]:
    """The rule with what is saved put in each condition that stands for it. The same object when it uses none."""

    def put(condition: dict[str, Any]) -> dict[str, Any]:
        rest = {key: value for key, value in condition.items() if key != CONF_CONDITION}
        saved_id = condition.get(CONF_SAVED)
        inner = found.get(saved_id) if isinstance(saved_id, str) else None
        return rest if inner is None else rest | {CONF_CONDITION: inner}

    return each_saved(rule, put)


def bare(rule: dict[str, Any]) -> dict[str, Any]:
    """The rule as the options keep it: a saved condition is only its id."""
    return fill(rule, {})


def filled(options: Mapping[str, Any]) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """The rules of the options, of the devices and of the labels and rooms, with what is saved put in."""
    found = contents(options)
    devices, groups = options.get(CONF_DEVICES) or {}, options.get(CONF_GROUPS) or []
    return {key: fill(rule, found) for key, rule in devices.items()}, [fill(group, found) for group in groups]


def bare_options(options: Mapping[str, Any]) -> dict[str, Any]:
    """The options as they are kept: no rule has a copy of what is saved, and no list that is empty."""
    out = dict(options)
    if CONF_DEVICES in out:
        out[CONF_DEVICES] = {key: bare(rule) for key, rule in out[CONF_DEVICES].items()}
    if CONF_GROUPS in out:
        out[CONF_GROUPS] = [bare(group) for group in out[CONF_GROUPS]]
    if not out.get(CONF_SAVED_CONDITIONS, True):
        del out[CONF_SAVED_CONDITIONS]
    return out


def broken_in(rule: dict[str, Any]) -> str | None:
    """Why a saved condition cannot be where this rule has it, or None. For a rule with what is saved put in.

    It is not there, or it is of a kind that cannot be turned round or be an exception, such as an empty room.
    """
    if any(condition.get(CONF_RULE) == RULE_SAVED for condition in everything(rule)):
        return SAVED_GONE
    return SAVED_NOT_HERE if any(condition == {CONF_RULE: RULE_NOT} for condition in everything(rule)) else None


def can_turn(condition: dict[str, Any]) -> bool:
    """Whether this condition can be turned round and be an exception."""
    return all(one.get(CONF_RULE) in EXCEPTIONS for one in conditions(condition))


def refused(others: Iterable[dict[str, Any]], name: str) -> str | None:
    """Why there cannot be one with this name beside the others, or None."""
    others = list(others)
    if any(other["name"].casefold() == name.casefold() for other in others):
        return SAVED_NAME
    return SAVED_TOO_MANY if len(others) >= MAX_SAVED else None


def free_name(name: str, others: Iterable[dict[str, Any]]) -> str:
    """This name, or with a number behind it when another one has it."""
    taken = {other["name"].casefold() for other in others}
    found, number = name, 1
    while found.casefold() in taken:
        number += 1
        found = f"{name[: MAX_NAME - len(str(number)) - 1].rstrip()} {number}"
    return found


def used_of(options: Mapping[str, Any], rules: Iterable[dict[str, Any]]) -> list[dict[str, Any]]:
    """The saved conditions these rules use, as the options have them."""
    ids = {saved_id for rule in rules for saved_id in saved_in(rule)}
    return [one for one in saved(options) if one["id"] in ids]


def put_back(options: Mapping[str, Any], kept: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """What is saved now, with those of `kept` that are not there any more. One that was changed since stays as it is."""
    found = saved(options)
    for one in kept:
        if all(one["id"] != other["id"] for other in found):
            found.append({**one, "name": free_name(one["name"], found)})
    return found


def renamed(listed: Any, old: str, new: str) -> Any:
    """What is saved with the entity id `new` where it had `old`. The same list when none had it."""
    if not isinstance(listed, list):
        return listed
    found = [
        one | {CONF_CONDITION: renamed_rule(one[CONF_CONDITION], old, new)}
        if isinstance(one, dict) and isinstance(one.get(CONF_CONDITION), dict)
        else one
        for one in listed
    ]
    return listed if found == listed else found
