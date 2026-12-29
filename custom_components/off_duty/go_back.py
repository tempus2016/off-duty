"""Look at the earlier versions of a rule, and use one of them again. What is kept, and when, is in versions.py.

Using one again is saving a rule: it goes through the schema and the checks of `off_duty/rule/set` (or of
`off_duty/group/set`), it is one change of the options, and it can be undone for a short time as an import can. What
belongs to the rule is treated as after any other change of it: a wait begins again, and what was set by hand ends when
it is another kind of rule.

More is asked of an old rule than of one from the editor, because nobody filled it in just now:

- everything it uses has to be there. A script, a switch or a sensor that is gone is named, and nothing is saved;
- a trial that is over begins again, for as long as a new one lasts. Without that the rule would do nothing, and without
  the trial it would unload what it never unloaded;
- the panel says which version it showed as the rule of today. When it is another one by now, nothing is saved: what
  somebody agreed to was a change of that rule.

For administrators only: a version has everything that somebody wrote in the rule.
"""

from __future__ import annotations

import logging
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .const import (
    ATTR_DEVICE_ID,
    CONF_AREA,
    CONF_DEVICES,
    CONF_GROUPS,
    CONF_LABEL,
    CONF_RULE,
    CONF_TRIAL_DAYS,
    CONF_TRIAL_UNTIL,
    DEFAULT_TRIAL_DAYS,
    RULE_MUST_STAY_ON,
    VERSION_CHANGED,
    VERSION_GONE,
    VERSION_MISSING,
    VERSION_UNKNOWN,
)
from .groups import name_of
from .manager import OffDutyManager
from .saved_conditions import bare_options, contents, fill
from .transfer import REPLACE, Item, _acts, _Devices, _missing, save_with_undo
from .trial import is_over
from .websocket import (
    GROUP_RULE_SCHEMA,
    RULE_SCHEMA,
    _require_manager,
    refusal,
    refused_group,
    refused_rules,
    with_saved,
)

_LOGGER = logging.getLogger(__name__)

# One of the three: a device with a rule of its own, a label or a room.
_ID = vol.All(str, vol.Length(min=1, max=255))
_TARGET = {vol.Exclusive(key, "target"): _ID for key in (ATTR_DEVICE_ID, CONF_LABEL, CONF_AREA)}


def _target(msg: dict[str, Any]) -> tuple[str, str, str]:
    """Whose rule: "device", "label" or "area", its id, and what its versions are kept under."""
    for kind in (CONF_LABEL, CONF_AREA):
        if kind in msg:
            return kind, msg[kind], f"{kind}:{msg[kind]}"
    device_id = msg.get(ATTR_DEVICE_ID, "")
    return "device", device_id, device_id


def _ready(manager: OffDutyManager, kind: str, rule: dict[str, Any]) -> dict[str, Any] | None:
    """The rule as it would be saved now, or None when it is none this Off Duty knows.

    What is saved for several rules is not part of a version: it is as it is today.
    """
    try:
        if rule.get(CONF_TRIAL_UNTIL) and is_over(rule, dt_util.utcnow()):
            rule = {k: v for k, v in rule.items() if k != CONF_TRIAL_UNTIL} | {CONF_TRIAL_DAYS: DEFAULT_TRIAL_DAYS}
        return with_saved(manager, (RULE_SCHEMA if kind == "device" else GROUP_RULE_SCHEMA)(rule))
    except vol.Invalid:
        return None
    except Exception as err:  # noqa: BLE001
        # A file somebody changed, or a rule of a newer Off Duty. Not what is in it: that is private.
        _LOGGER.warning("An earlier version of a rule could not be read: %s", type(err).__name__)
        return None


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/rule/versions", **_TARGET})
@websocket_api.async_response
async def ws_versions(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The versions of a rule that are kept, the newest first: that one is the rule of today.

    With what somebody has to know before using one again: what it does besides taking its device off duty, next to
    the rule of today, and what it uses that is gone. `known` is False for a rule this Off Duty cannot use.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    kind, target, key = _target(msg)
    versions = manager.history.of(key)
    if not versions:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "There is no such rule")
        return
    kept, devices = contents(manager.entry.options), _Devices(hass)
    today = fill(versions[-1]["rule"], kept)
    answer = []
    for one in reversed(versions):
        shown = fill(one["rule"], kept)
        line = {"id": one["id"], "at": one["at"], "rule": shown, "same": shown == today}
        rule = _ready(manager, kind, one["rule"])
        if rule is None:
            answer.append({**line, "known": False, "acts": [], "stay_on": False, "missing": []})
            continue
        item = Item(0, kind, "", REPLACE, target, rule)
        answer.append(
            {
                **line,
                "known": True,
                "acts": [] if line["same"] else _acts(devices, item, today),
                "stay_on": today.get(CONF_RULE) == RULE_MUST_STAY_ON and rule[CONF_RULE] != RULE_MUST_STAY_ON,
                "missing": _missing(hass, rule),
            }
        )
    connection.send_result(msg["id"], answer)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/rule/back",
        **_TARGET,
        vol.Required("version"): _ID,
        # The version that was shown as the rule of today.
        vol.Required("today"): _ID,
    }
)
@websocket_api.async_response
async def ws_back(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Use an earlier version of a rule again. The answer has the key to undo it with, for a short time."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    kind, target, key = _target(msg)
    versions = manager.history.of(key)
    one = next((one for one in versions if one["id"] == msg["version"]), None)
    refused = None
    if one is None:
        refused = refusal(VERSION_GONE)
    elif versions[-1]["id"] != msg["today"]:
        refused = refusal(VERSION_CHANGED)
    elif (rule := _ready(manager, kind, one["rule"])) is None:
        refused = refusal(VERSION_UNKNOWN)
    elif gone := _missing(hass, rule):
        refused = refusal(VERSION_MISSING, {"entity": gone[0]})
    if one is None or refused:
        connection.send_error(msg["id"], *refused)
        return
    before = dict(manager.entry.options)
    if kind == "device":
        refused = await refused_rules(hass, manager, target, {target: rule})
        after = {**before, CONF_DEVICES: {**manager.watched, target: rule}}
        changed = [target]
    elif name_of(hass, kind, target) is None:
        refused = websocket_api.ERR_NOT_FOUND, "Label or room not found"
    else:
        refused, groups, _ = await refused_group(hass, manager, kind, target, rule)
        after = {**before, CONF_DEVICES: manager.watched, CONF_GROUPS: groups}
        changed = [k for k, state in manager.devices.items() if state.source and state.source.key == key]
    if refused:
        connection.send_error(msg["id"], *refused)
        return
    # Working a template out takes a moment: a rule that somebody saved meanwhile must not be lost.
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if dict(manager.entry.options) != before:
        connection.send_error(msg["id"], *refusal(VERSION_CHANGED))
        return
    undo = None if bare_options(after) == before else save_with_undo(hass, manager, after, changed)
    connection.send_result(msg["id"], {"undo": undo})


COMMANDS = (ws_versions, ws_back)
