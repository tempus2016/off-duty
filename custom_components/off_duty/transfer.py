"""The rules as a file: export all of them, and import them again. For a backup, a second house, or sharing.

WHAT THE FILE IS

JSON, as `export` builds it:

    {
      "format": "off_duty_rules",          always this
      "format_version": 1,                 the shape of this file itself
      "off_duty": "0.3.0",                 the Off Duty that wrote it; only shown, never acted on
      "options_version": [1, 1],           the version of the rules and settings, as in migrate.py
      "exported": "2026-12-24T10:00:00+00:00",
      "rules": [{"device": {"id", "name", "integration", "manufacturer", "model"}, "rule": {...}}],
      "groups": [{"label": {"id", "name"}, "rule": {...}}, {"area": {"id", "name"}, "rule": {...}}],
      "settings": {"boot_delay": 60, ...}
    }

A rule is exactly what the options hold for its device. So the file names the entities a rule reads, the
automations it switches off, the address a rule asks, and the text of a template: that is the rule. Of the
device only what is needed to find it again in another Home Assistant: its name, the integration it is of,
its manufacturer and its model. Never its serial number, its addresses, its identifiers, anything of its
config entry, the log, or what Off Duty stores about it. Of the settings everything but where alerts are sent:
those are phones, and they are another house's.

A FILE IS NOT TRUSTED

It may come from a forum. So `read` takes the text as it was in the file, and nothing of it is used before
it passed, in this order: its size, that it is JSON and not nested deeply, that it is one of these files,
that it is not from a newer Off Duty, and its shape (a key that is not known refuses the file). A file from
an older Off Duty goes through the same steps as the options of an update (`ENTRY_STEPS` in migrate.py).

Then every rule is held against what `off_duty/rule/set` and `off_duty/group/set` hold a rule against: the
same schemas, and the same checks of what it may read. A rule that fails is left out and shown with the
reason; it does not refuse the file. What a template would answer is not worked out until somebody chose to
import that rule: to work it out is to run it.

Devices are found by their id (the same Home Assistant, or a restored one), and else by their name and
integration, when exactly one device here has both. Never by a guess: a rule whose device is not found, or
fits several, is left out.

Nothing is saved by looking (`off_duty/import/check`). `off_duty/import/apply` gets the same text again with
what somebody ticked, reads and checks all of it again, and then saves everything in one change of the
options, or nothing. A rule that is not in the file is never touched. The options from before are kept for
a short time (undo.py), so the import can be undone exactly.
"""

from __future__ import annotations

import json
from dataclasses import dataclass, field
from typing import Any

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import HANDLERS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from .const import (
    CONF_AREA,
    CONF_BATTERY_BELOW,
    CONF_DEVICES,
    CONF_FOLLOWED,
    CONF_GROUPS,
    CONF_LABEL,
    CONF_NOTIFY,
    CONF_QUIET_HOURS,
    CONF_RULE,
    DOMAIN,
    FOLLOW_GONE,
    NO_BATTERY,
    RULE_FOLLOWS,
    RULE_MUST_STAY_ON,
    RULE_TEMPLATE,
)
from .devices import device_name, refused_follow
from .groups import KINDS, members, name_of, rule_of, with_group
from .groups import target as target_of
from .health import battery, quiet_problem
from .manager import OffDutyManager
from .migrate import ENTRY_STEPS, _run
from .rule_health import inputs, is_gone
from .rules import conditions, followed
from .undo import remember_import
from .websocket import (
    _REFUSED,
    GROUP_RULE_SCHEMA,
    RULE_SCHEMA,
    SETTINGS,
    _checked,
    _kind,
    _refused,
    _refused_automation,
    _require_manager,
)

FORMAT = "off_duty_rules"
FORMAT_VERSION = 1

# The longest text of a file, in characters. Home Assistant drops a websocket message of more than 4 MiB,
# and a character is at most 3 bytes there (and at most 2 when it has to be escaped): this stays below it.
# A thousand rules are about 300,000 characters.
MAX_TEXT = 1_000_000
# How deep the file may be nested. A rule with groups is 6 deep.
MAX_DEPTH = 10

# Why a file is not used at all.
TOO_BIG = "import_too_big"
NOT_JSON = "import_not_json"
NOT_OURS = "import_not_ours"
NEWER = "import_newer"
INVALID = "import_invalid"
# Why nothing was imported.
CHANGED = "import_changed"
NOTHING = "import_nothing"

FILE_REFUSED = {
    TOO_BIG: "That file is too big to be a file of Off Duty rules.",
    NOT_JSON: "That file could not be read: it is not a file of Off Duty rules.",
    NOT_OURS: "That is not a file of Off Duty rules.",
    NEWER: "That file is from a newer Off Duty. Update Off Duty here first, then import it.",
    INVALID: "That file is not as Off Duty writes it, so nothing of it is used.",
    CHANGED: "The file does not fit what was shown any more. Nothing was imported: choose the file again.",
    NOTHING: "Choose something to import.",
}

# What a rule of the file is here. Only the first four can be imported.
NEW = "new"
REPLACE = "replace"
SAME = "same"
NOT_FOUND = "not_found"
SEVERAL = "several"
REFUSED = "refused"

_TEXT = vol.All(str, vol.Length(max=255))
_DEVICE = vol.Schema(
    {
        vol.Optional("id"): _TEXT,
        vol.Optional("name"): _TEXT,
        vol.Optional("integration"): _TEXT,
        vol.Optional("manufacturer"): _TEXT,
        vol.Optional("model"): _TEXT,
    }
)
_NAMED = vol.Schema({vol.Optional("id"): _TEXT, vol.Optional("name"): _TEXT})
_VERSION = vol.ExactSequence([vol.All(int, vol.Range(min=1)), vol.All(int, vol.Range(min=1))])
# The settings a file may carry: all but where alerts are sent.
_SETTINGS = vol.Schema({vol.Optional(key): value for key, value in SETTINGS.items() if key != CONF_NOTIFY})
_FILE = vol.Schema(
    {
        vol.Required("format"): FORMAT,
        vol.Required("format_version"): FORMAT_VERSION,
        vol.Optional("off_duty"): _TEXT,
        vol.Required("options_version"): _VERSION,
        vol.Optional("exported"): _TEXT,
        # What a rule may be is checked for each rule by itself: one that fails is left out, not the file.
        vol.Optional("rules", default=list): [{vol.Required("device"): _DEVICE, vol.Required("rule"): dict}],
        vol.Optional("groups", default=list): [
            vol.Any(
                {vol.Required(CONF_LABEL): _NAMED, vol.Required("rule"): dict},
                {vol.Required(CONF_AREA): _NAMED, vol.Required("rule"): dict},
            )
        ],
        vol.Optional("settings", default=dict): dict,
    }
)


class FileRefused(Exception):
    """The file is not used at all. `key` is one of FILE_REFUSED."""

    def __init__(self, key: str) -> None:
        super().__init__(FILE_REFUSED[key])
        self.key = key


def _version() -> tuple[int, int]:
    """The version of the rules and settings this Off Duty writes."""
    flow = HANDLERS[DOMAIN]
    return flow.VERSION, flow.MINOR_VERSION


def _described(hass: HomeAssistant, device_id: str) -> dict[str, str]:
    """A device, with what is needed to find it again and no more."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None:
        return {"id": device_id}
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
    found = {
        "id": device_id,
        "name": device_name(device),
        "integration": entry.domain if entry else None,
        "manufacturer": device.manufacturer,
        "model": device.model,
    }
    return {key: str(value)[:255] for key, value in found.items() if value}


async def export(hass: HomeAssistant, manager: OffDutyManager) -> dict[str, Any]:
    """Every rule and the settings, as the file has them."""
    options = manager.entry.options
    integration = await async_get_integration(hass, DOMAIN)
    groups = []
    for group in manager.groups:
        kind, group_id = target_of(group)
        name = name_of(hass, kind, group_id)
        groups.append({kind: {"id": group_id} | ({"name": name} if name else {}), "rule": rule_of(group)})
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "off_duty": str(integration.version),
        "options_version": list(_version()),
        "exported": dt_util.utcnow().replace(microsecond=0).isoformat(),
        "rules": [{"device": _described(hass, device_id), "rule": rule} for device_id, rule in manager.watched.items()],
        "groups": groups,
        "settings": {key: options[key] for key in SETTINGS if key in options and key != CONF_NOTIFY},
    }


def _depth(value: Any) -> int:
    """How deep lists and dictionaries are nested. Without calling itself: the file may be made to break that."""
    deepest, todo = 0, [(value, 1)]
    while todo:
        item, depth = todo.pop()
        if isinstance(item, dict):
            item = list(item.values())
        if isinstance(item, list):
            deepest = max(deepest, depth)
            if depth > MAX_DEPTH:
                break
            todo.extend((child, depth + 1) for child in item)
    return deepest


@dataclass
class File:
    """A file that passed: what it holds, brought up to this version of the rules."""

    off_duty: str
    exported: str
    # Each with "device" (as `_described` wrote it) and "rule" (not checked yet).
    rules: list[dict[str, Any]]
    # Each with "kind" (label or area), "id", "name" and "rule" (not checked yet).
    groups: list[dict[str, Any]]
    settings: dict[str, Any]


def read(text: Any) -> File:
    """The file with this text, or FileRefused. Nothing of it is used before all of it passed."""
    if not isinstance(text, str) or len(text) > MAX_TEXT:
        raise FileRefused(TOO_BIG)
    try:
        found = json.loads(text)
    except (ValueError, RecursionError) as err:
        raise FileRefused(NOT_JSON) from err
    if not isinstance(found, dict) or found.get("format") != FORMAT:
        raise FileRefused(NOT_OURS)
    if _depth(found) > MAX_DEPTH:
        raise FileRefused(INVALID)
    # Before its shape: a newer file may well have keys this Off Duty does not know.
    shape, version = found.get("format_version"), found.get("options_version")
    try:
        version = tuple(_VERSION(version))
    except vol.Invalid as err:
        raise FileRefused(INVALID) from err
    if type(shape) is not int:
        raise FileRefused(INVALID)
    if shape > FORMAT_VERSION or version > _version():
        raise FileRefused(NEWER)
    try:
        found = _FILE(found)
    except vol.Invalid as err:
        raise FileRefused(INVALID) from err
    # As the options would have them, so that the steps of an update can be run on them. Each rule under its
    # place in the file: a step looks at rules, not at which device or label they are for.
    options: dict[str, Any] = {
        **found["settings"],
        CONF_DEVICES: {str(at): item["rule"] for at, item in enumerate(found["rules"])},
        # Each as a rule for a label, as the options have them: which label or room it is for is in the file.
        CONF_GROUPS: [{**item["rule"], CONF_LABEL: str(at)} for at, item in enumerate(found["groups"])],
    }
    if any(kind in item["rule"] for item in found["groups"] for kind in KINDS):
        # What a rule is for is said next to it. A rule that says so itself is not one Off Duty wrote.
        raise FileRefused(INVALID)
    if CONF_DEVICES in found["settings"] or CONF_GROUPS in found["settings"]:
        # Rules are never among the settings.
        raise FileRefused(INVALID)
    try:
        options = _run(ENTRY_STEPS, version, _version(), options)
        rules = [
            {"device": item["device"], "rule": options[CONF_DEVICES][str(at)]} for at, item in enumerate(found["rules"])
        ]
        groups = []
        for at, item in enumerate(found["groups"]):
            kind = CONF_LABEL if CONF_LABEL in item else CONF_AREA
            described, rule = item[kind], rule_of(options[CONF_GROUPS][at])
            groups.append(
                {"kind": kind, "id": described.get("id", ""), "name": described.get("name", ""), "rule": rule}
            )
        settings = _SETTINGS({key: value for key, value in options.items() if key not in (CONF_DEVICES, CONF_GROUPS)})
    except (vol.Invalid, KeyError, IndexError, TypeError, AttributeError, ValueError) as err:
        raise FileRefused(INVALID) from err
    return File(found.get("off_duty", ""), found.get("exported", ""), rules, groups, settings)


@dataclass
class Item:
    """One rule of the file, for a device or for a label or a room, and what it is here."""

    index: int
    # "device", "label" or "area".
    kind: str
    name: str
    status: str
    # The device, label or room here that it is for, when one was found.
    target: str = ""
    # The rule as it would be saved: checked, and with the devices it follows as they are here.
    rule: dict[str, Any] = field(default_factory=dict)
    # Why it cannot be imported: a key of `_REFUSED` in websocket.py, or "invalid", and what that is about.
    problem: str = ""
    about: dict[str, str] = field(default_factory=dict)
    # The entities it reads that are not in this Home Assistant. It can be imported; the rule is then pointed
    # out as one that cannot work, until the entity is there.
    missing: list[str] = field(default_factory=list)
    # It has a template: somebody has to read it, since Home Assistant will run it.
    template: bool = False
    # It replaces a rule "must stay on" by one that takes the device off duty.
    stay_on: bool = False

    @property
    def wanted(self) -> bool:
        return self.status in (NEW, REPLACE)

    def shown(self) -> dict[str, Any]:
        return {
            "index": self.index,
            "kind": self.kind,
            "name": self.name,
            "status": self.status,
            "rule": self.rule,
            "problem": self.problem,
            "message": _REFUSED.get(self.problem, ""),
            "about": self.about,
            "missing": self.missing,
            "template": self.template,
            "stay_on": self.stay_on,
        }


def _find_device(hass: HomeAssistant, described: dict[str, str], taken: set[str]) -> tuple[str, str]:
    """The device here that a rule of the file is for: (its id, "") or ("", why not)."""
    dev_reg = dr.async_get(hass)
    if (device_id := described.get("id")) and dev_reg.async_get(device_id) is not None:
        return (device_id, "") if device_id not in taken else ("", SEVERAL)
    name, domain = described.get("name", "").casefold(), described.get("integration")
    if not name or not domain:
        return "", NOT_FOUND
    found = []
    for device in dev_reg.devices:
        if device.disabled_by is not None or device_name(device).casefold() != name:
            continue
        entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
        if entry is not None and entry.domain == domain:
            found.append(device)
    if not found:
        return "", NOT_FOUND
    if len(found) > 1:
        # Two with the same name: the make and the model may tell them apart. If not, it is not guessed.
        wanted = (described.get("manufacturer"), described.get("model"))
        found = [device for device in found if (device.manufacturer, device.model) == wanted]
    if len(found) != 1:
        return "", SEVERAL
    return (found[0].id, "") if found[0].id not in taken else ("", SEVERAL)


def _find_group(hass: HomeAssistant, group: dict[str, Any], taken: set[tuple[str, str]]) -> tuple[str, str]:
    """The label or the room here that a rule of the file is for: (its id, "") or ("", why not)."""
    kind = group["kind"]
    if group["id"] and name_of(hass, kind, group["id"]) is not None:
        return (group["id"], "") if (kind, group["id"]) not in taken else ("", SEVERAL)
    name = group["name"].casefold()
    if kind == CONF_LABEL:
        found = [label.label_id for label in lr.async_get(hass).async_list_labels() if label.name.casefold() == name]
    else:
        found = [area.id for area in ar.async_get(hass).async_list_areas() if area.name.casefold() == name]
    if not name or len(found) != 1:
        return "", SEVERAL if name and found else NOT_FOUND
    return (found[0], "") if (kind, found[0]) not in taken else ("", SEVERAL)


def _here(rule: Any, ids: dict[str, str]) -> Any:
    """The rule with the devices it follows as they are called here. One that is not known stays, and is refused."""
    if isinstance(rule, list):
        return [_here(item, ids) for item in rule]
    if not isinstance(rule, dict):
        return rule
    changed = {key: _here(value, ids) if isinstance(value, dict | list) else value for key, value in rule.items()}
    if rule.get(CONF_RULE) == RULE_FOLLOWS and isinstance(rule.get(CONF_FOLLOWED), str):
        changed[CONF_FOLLOWED] = ids.get(rule[CONF_FOLLOWED], rule[CONF_FOLLOWED])
    return changed


def _has_template(rule: dict[str, Any]) -> bool:
    return any(condition.get(CONF_RULE) == RULE_TEMPLATE for condition in conditions(rule))


def _invalid(err: vol.Invalid) -> dict[str, str]:
    """What is wrong with a rule that is not one, short enough to show."""
    return {"error": str(err)[:200]}


@dataclass
class Plan:
    """What an import would do, or does."""

    file: File
    items: list[Item]
    # The settings of the file that are different here.
    settings: dict[str, Any]
    # With the chosen rules in place.
    devices: dict[str, dict[str, Any]]
    groups: list[dict[str, Any]]


async def plan(
    hass: HomeAssistant,
    manager: OffDutyManager,
    file: File,
    chosen: set[tuple[str, int]] | None = None,
) -> Plan:
    """Hold every rule of the file against this Home Assistant.

    Without `chosen`: for showing. Every rule that could be imported counts as chosen, and templates are not
    worked out. With `chosen` (pairs of "rule" or "group" and the place in the file): for saving. Only those
    are in `devices` and `groups`, and their templates are worked out and checked.
    """
    saving = chosen is not None
    watched, old_groups = manager.watched, manager.groups
    items: list[Item] = []
    # Which device here each device of the file is, also for the rules that follow one of them.
    taken: set[str] = set()
    found: list[tuple[str, str]] = []
    for item in file.rules:
        device_id, why = _find_device(hass, item["device"], taken)
        taken.add(device_id)
        found.append((device_id, why))
    ids = {
        item["device"]["id"]: device_id
        for item, (device_id, _) in zip(file.rules, found, strict=True)
        if device_id and "id" in item["device"]
    }

    dev_reg = dr.async_get(hass)
    for at, (item, (device_id, why)) in enumerate(zip(file.rules, found, strict=True)):
        device = dev_reg.async_get(device_id) if device_id else None
        name = device_name(device) if device else item["device"].get("name") or item["device"].get("id", "")
        entry = Item(at, "device", name, why or NEW, device_id)
        items.append(entry)
        try:
            entry.rule = _here(RULE_SCHEMA(item["rule"]), ids)
        except vol.Invalid as err:
            entry.status, entry.problem, entry.about = REFUSED, "invalid", _invalid(err)
            continue
        entry.template = _has_template(entry.rule)
        if why:
            continue
        old = watched.get(device_id)
        entry.missing = sorted({entity for _, entity in inputs(entry.rule) if is_gone(hass, entity)})
        if old == entry.rule:
            entry.status = SAME
        elif old is not None:
            entry.status = REPLACE
            entry.stay_on = old.get(CONF_RULE) == RULE_MUST_STAY_ON and entry.rule[CONF_RULE] != RULE_MUST_STAY_ON

    taken_groups: set[tuple[str, str]] = set()
    for at, group in enumerate(file.groups):
        group_id, why = _find_group(hass, group, taken_groups)
        kind = group["kind"]
        taken_groups.add((kind, group_id))
        name = (name_of(hass, kind, group_id) if group_id else None) or group["name"] or group["id"]
        entry = Item(at, kind, name, why or NEW, group_id)
        items.append(entry)
        try:
            entry.rule = _here(GROUP_RULE_SCHEMA(group["rule"]), ids)
        except vol.Invalid as err:
            entry.status, entry.problem, entry.about = REFUSED, "invalid", _invalid(err)
            continue
        entry.template = _has_template(entry.rule)
        if why:
            continue
        entry.missing = sorted({entity for _, entity in inputs(entry.rule) if is_gone(hass, entity)})
        old = next((rule_of(g) for g in old_groups if target_of(g) == (kind, group_id)), None)
        if old == entry.rule:
            entry.status = SAME
        elif old is not None:
            entry.status = REPLACE

    def is_chosen(entry: Item) -> bool:
        if not saving:
            return entry.wanted
        return ("rule" if entry.kind == "device" else "group", entry.index) in chosen

    if saving and any(is_chosen(entry) and not entry.wanted for entry in items):
        # Something ticked cannot be imported (any more): the file or this Home Assistant is not as it was shown.
        raise FileRefused(CHANGED)

    devices = {**watched, **{e.target: e.rule for e in items if e.kind == "device" and is_chosen(e)}}
    groups = old_groups
    for entry in items:
        if entry.kind != "device" and is_chosen(entry):
            groups = with_group(groups, {entry.kind: entry.target, **entry.rule})
    resolved = members(hass, devices, groups)
    every = {**{device_id: rule for device_id, (rule, _) in resolved.items()}, **devices}

    for entry in items:
        if not is_chosen(entry):
            continue
        # Worked out only for what somebody chose to import: to work a template out is to run it.
        checked = await _checked(hass, entry.rule) if saving else {}
        if entry.kind == "device":
            targets = [entry.target]
            old = watched.get(entry.target, {})
        else:
            targets = [
                k for k, (_, source) in resolved.items() if (source.kind, source.id) == (entry.kind, entry.target)
            ]
            old = next((g for g in old_groups if target_of(g) == (entry.kind, entry.target)), {})
        refused = _problem(hass, entry, old, targets, checked, every)
        if refused:
            entry.status, entry.problem, entry.about = REFUSED, refused[0], refused[1]
    settings = {key: value for key, value in file.settings.items() if manager.entry.options.get(key) != value}
    return Plan(file, items, settings, devices, groups)


def _problem(
    hass: HomeAssistant,
    entry: Item,
    old: dict[str, Any],
    targets: list[str],
    checked: dict[str, Any],
    every: dict[str, dict[str, Any]],
) -> tuple[str, dict[str, str]] | None:
    """Why a rule cannot be saved for what it is for, as `off_duty/rule/set` and `group/set` would refuse it."""
    rule = entry.rule
    if found := _refused_automation(hass, rule, old):
        return found[0], {"entity": found[1]}
    unloads = rule[CONF_RULE] != RULE_MUST_STAY_ON
    dev_reg = dr.async_get(hass)
    # A label or a room without a device yet: what does not depend on the device is still checked.
    for target in targets or [""]:
        device = dev_reg.async_get(target)
        # Of a label or a room: which of its devices it is about.
        names = {"name": device_name(device)} if device and entry.kind != "device" else {}
        if CONF_BATTERY_BELOW in rule and not battery(hass, target).found:
            return NO_BATTERY, names
        if CONF_QUIET_HOURS in rule and (refused := quiet_problem(hass, target)):
            return refused, names
        if found := _refused(hass, target, rule, checked, unloads):
            return found[0], found[1] | names
        for other in followed(rule):
            if other not in every:
                return FOLLOW_GONE, names
            if refused := refused_follow(hass, every, target, other):
                return refused, names
    return None


def _error(connection: websocket_api.ActiveConnection, msg: dict[str, Any], err: FileRefused) -> None:
    connection.send_error(msg["id"], err.key, str(err), err.key, DOMAIN)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/export"})
@websocket_api.async_response
async def ws_export(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Every rule and the settings, as a file has them. The panel makes the file."""
    if manager := _require_manager(hass, connection, msg):
        connection.send_result(msg["id"], await export(hass, manager))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/import/check", vol.Required("text"): str})
@websocket_api.async_response
async def ws_import_check(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What importing this file would do. Nothing is saved, and no template of the file is run."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    try:
        found = await plan(hass, manager, read(msg["text"]))
    except FileRefused as err:
        _error(connection, msg, err)
        return
    connection.send_result(
        msg["id"],
        {
            "off_duty": found.file.off_duty,
            "exported": found.file.exported,
            "items": [item.shown() for item in found.items],
            "settings": sorted(found.settings),
        },
    )


_PLACES = vol.All([vol.All(int, vol.Range(min=0))], vol.Unique())


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/import/apply",
        vol.Required("text"): str,
        # The rules to import, by their place in the file: of devices, and of labels and rooms.
        vol.Optional("rules", default=list): _PLACES,
        vol.Optional("groups", default=list): _PLACES,
        vol.Optional("settings", default=False): bool,
    }
)
@websocket_api.async_response
async def ws_import_apply(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Import the chosen rules of a file, and its settings when asked: all in one save, or nothing.

    The file is read and checked again here, from its text: what the panel was shown is not trusted. A rule
    that is not in the file stays as it is. The answer has the key to undo the import with, for a short time.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    chosen = {("rule", at) for at in msg["rules"]} | {("group", at) for at in msg["groups"]}
    before = dict(manager.entry.options)
    try:
        file = read(msg["text"])
        if any(at >= len(file.rules) for at in msg["rules"]) or any(at >= len(file.groups) for at in msg["groups"]):
            raise FileRefused(CHANGED)
        found = await plan(hass, manager, file, chosen)
    except FileRefused as err:
        _error(connection, msg, err)
        return
    # Working the templates out takes a moment: a rule that somebody saved meanwhile must not be lost.
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if dict(manager.entry.options) != before:
        _error(connection, msg, FileRefused(CHANGED))
        return
    imported = [item for item in found.items if (("rule" if item.kind == "device" else "group", item.index) in chosen)]
    for item in imported:
        if item.status == REFUSED:
            # All or nothing: the first rule that cannot be saved is named, and nothing is.
            names = item.about | {"name": item.name}
            connection.send_error(msg["id"], item.problem, _REFUSED[item.problem], item.problem, DOMAIN, names)
            return
    settings = found.settings if msg["settings"] else {}
    if not imported and not settings:
        _error(connection, msg, FileRefused(NOTHING))
        return
    key = _save(hass, manager, found, imported, settings)
    connection.send_result(msg["id"], {"undo": key, "imported": len(imported), "settings": bool(settings)})


@callback
def _save(
    hass: HomeAssistant, manager: OffDutyManager, found: Plan, imported: list[Item], settings: dict[str, Any]
) -> str:
    """One change of the options, so one reload. What is known about a device whose rule is replaced is kept for the undo."""
    after = {**manager.entry.options, **settings, CONF_DEVICES: found.devices}
    if found.groups:
        after[CONF_GROUPS] = found.groups
    changed = [item.target for item in imported if item.kind == "device"]
    for item in imported:
        if item.kind != "device":
            changed += [
                k
                for k, s in manager.devices.items()
                if s.source and (s.source.kind, s.source.id) == (item.kind, item.target)
            ]
    key = remember_import(hass, manager, after, changed)
    rules = manager.rules
    resolved = members(hass, found.devices, found.groups)
    for device_id in {*changed, *resolved}:
        old = rules.get(device_id)
        new = found.devices.get(device_id) or (resolved[device_id][0] if device_id in resolved else None)
        # As when a device gets another kind of rule in the editor: what was set by hand ends.
        if old is not None and new is not None and _kind(old) != _kind(new):
            manager.overrides.pop(device_id, None)
    hass.config_entries.async_update_entry(manager.entry, options=after)
    return key


COMMANDS = (ws_export, ws_import_check, ws_import_apply)
