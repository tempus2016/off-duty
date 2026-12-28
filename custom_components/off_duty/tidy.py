"""Tidy-up advice: several devices of one room or label with exactly the same rule could have one rule together.

Suggested only when it changes nothing but where the rule is kept:

- at least `MIN_ALIKE` devices with that label, or in that room, have a rule of their own that is the same in every
  setting, and a rule for a label or a room can have all of it (not must stay on, a switch, by hand, or a setting
  that is for one device);
- after it every device has the rule it has now. This is worked out with `groups.members`, the same way Off Duty
  works it out when it starts. So nothing is suggested when a device there has no rule and would get this one, or when
  the rule of another label would come before it;
- no rule is on trial: what a trial has seen is about one device.

A device there with another rule of its own keeps it: its own rule goes before the one of a label or a room. The
answer names them (`others`), and the panel says what is different.

Accepting it is one change of the options, with the undo of an import. Off Duty knows a device by its id and sees the
same rule as before, so its state, its waits and what was set by hand go on. Only the earlier versions of the single
rules go, because those rules are gone. The undo brings them back.

What somebody ignored is kept by the id of the room or label, in the store with the other ignored suggestions. So a
new name changes nothing, and other devices or another rule there do not bring it back.

PRIVATE: an answer has whole rules, with notes. It is for administrators only.
"""

from __future__ import annotations

import logging
from typing import TYPE_CHECKING, Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import (
    CONF_AREA,
    CONF_DEVICES,
    CONF_GROUPS,
    CONF_LABEL,
    CONF_RULE,
    RULE_MUST_STAY_ON,
    SUGGESTION_LABEL,
    TIDY_CHANGED,
)
from .groups import candidates, members, name_of, rule_of, target, with_group
from .rules import conditions
from .transfer import save_with_undo
from .trial import on_trial
from .websocket import GROUP_RULE_SCHEMA, _require_manager, refusal, refused_group

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

# With fewer devices one rule for all of them is hardly less work.
MIN_ALIKE = 4


def alike(own: dict[str, dict[str, Any]]) -> list[tuple[dict[str, Any], list[str]]]:
    """The rules that enough devices have, and that a label or a room can have as well, with those devices."""
    found: list[tuple[dict[str, Any], list[str]]] = []
    for device_id, rule in own.items():
        if same := next((ids for other, ids in found if other == rule), None):
            same.append(device_id)
        else:
            found.append((rule, [device_id]))
    return [(rule, ids) for rule, ids in found if len(ids) >= MIN_ALIKE and _for_a_group(rule)]


def _for_a_group(rule: dict[str, Any]) -> bool:
    if on_trial(rule):
        return False
    try:
        GROUP_RULE_SCHEMA(rule)
    except vol.Invalid:
        return False
    except Exception as err:  # noqa: BLE001
        # Edited storage can hold anything. Not what is in it: that is private.
        _LOGGER.debug("A rule could not be read: %s", type(err).__name__)
        return False
    return bool(conditions(rule))


def after(
    own: dict[str, dict[str, Any]], groups: list[dict[str, Any]], item: dict[str, Any]
) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
    """The rules of devices and of labels and rooms once this advice is taken."""
    chosen = set(item["devices"])
    rest = {device_id: rule for device_id, rule in own.items() if device_id not in chosen}
    return rest, with_group(groups, {item["kind"]: item["id"], **item["rule"]})


@callback
def advice(
    hass: HomeAssistant,
    own: dict[str, dict[str, Any]],
    groups: list[dict[str, Any]],
    ignored: set[str],
    rules: list[tuple[dict[str, Any], list[str]]],
) -> list[dict[str, Any]]:
    """What could be tidied up now, the most devices first. `rules` comes from `alike`.

    A device is in one of them at most: what is left for its other label or its room is worked out again after that.
    """
    if not rules:
        return []
    dev_reg = dr.async_get(hass)
    before = {device_id: rule for device_id, (rule, _) in members(hass, own, groups).items()} | own
    found: list[dict[str, Any]] = []
    for rule, ids in rules:
        places: set[tuple[str, str]] = set()
        for device_id in ids:
            if (device := dev_reg.async_get(device_id)) is None:
                continue
            places |= {(CONF_LABEL, label) for label in device.labels if label != SUGGESTION_LABEL}
            if device.area_id:
                places.add((CONF_AREA, device.area_id))
        for kind, group_id in sorted(places):
            if f"{kind}:{group_id}" in ignored or (name := name_of(hass, kind, group_id)) is None:
                continue
            old = next((rule_of(group) for group in groups if target(group) == (kind, group_id)), None)
            if old is not None and old != rule:
                continue
            there = [device.id for device in candidates(hass, kind, group_id)]
            chosen = [device_id for device_id in there if device_id in ids]
            if len(chosen) < MIN_ALIKE:
                continue
            item = {"kind": kind, "id": group_id, "name": name, "rule": rule, "devices": chosen}
            rest, new = after(own, groups, item)
            resolved = members(hass, rest, new)
            if {device_id: one for device_id, (one, _) in resolved.items()} | rest != before:
                continue
            if any(resolved[device_id][1].key != f"{kind}:{group_id}" for device_id in chosen):
                continue
            item["others"] = [
                device_id
                for device_id in there
                if device_id in rest and rest[device_id][CONF_RULE] != RULE_MUST_STAY_ON
            ]
            item["stay_on"] = len([device_id for device_id in there if device_id in rest]) - len(item["others"])
            found.append(item)
    found.sort(key=lambda item: (-len(item["devices"]), item["name"].casefold(), item["kind"], item["id"]))
    taken: set[str] = set()
    shown = []
    for item in found:
        if not taken.intersection(item["devices"]):
            taken.update(item["devices"])
            shown.append(item)
    return shown


# ---------------------------------------------------------------------- the panel

_PLACE = vol.All(str, vol.Length(min=1, max=255))
_TARGET = {vol.Exclusive(key, "target"): _PLACE for key in (CONF_LABEL, CONF_AREA)}


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/tidy/accept",
        **_TARGET,
        # What was shown: the devices that lose their own rule, and that rule.
        vol.Required("devices"): vol.All([_PLACE], vol.Length(min=MIN_ALIKE)),
        vol.Required("rule"): dict,
    }
)
@websocket_api.async_response
async def ws_accept(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Give the room or label the rule its devices have, and take away theirs, in one save. Answers with the undo key.

    Only what is suggested right now, for exactly the devices and the rule somebody saw. All of it is checked first.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    item = _shown(manager, msg)
    if item is None:
        connection.send_error(msg["id"], *refusal(TIDY_CHANGED))
        manager.scanner.async_look_tidy()
        return
    before = dict(manager.entry.options)
    rest, _ = after(manager.watched, manager.groups, item)
    refused, groups, _ = await refused_group(hass, manager, item["kind"], item["id"], item["rule"], rest)
    if refused:
        connection.send_error(msg["id"], *refused)
        return
    # That took a moment: somebody may have saved a rule, or moved a device to that room.
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if dict(manager.entry.options) != before or _shown(manager, msg) != item:
        connection.send_error(msg["id"], *refusal(TIDY_CHANGED))
        manager.scanner.async_look_tidy()
        return
    # No device gets another rule, so nothing about them is kept for the undo: what is known now goes on.
    undo = save_with_undo(hass, manager, {**before, CONF_DEVICES: rest, CONF_GROUPS: groups}, [])
    connection.send_result(msg["id"], {"undo": undo})


def _shown(manager: OffDutyManager, msg: dict[str, Any]) -> dict[str, Any] | None:
    """The advice somebody is looking at, when it is still the same."""
    for item in manager.scanner.tidy():
        if msg.get(item["kind"]) == item["id"]:
            same = item["rule"] == msg["rule"] and set(item["devices"]) == set(msg["devices"])
            return item if same else None
    return None


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/tidy/ignore", **_TARGET})
@callback
def ws_ignore(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Never suggest one rule for this room or label again."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    kind, group_id = target(msg)
    if name_of(hass, kind, group_id) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Label or room not found")
        return
    manager.scanner.async_ignore_tidy(f"{kind}:{group_id}")
    connection.send_result(msg["id"])


COMMANDS = (ws_accept, ws_ignore)
