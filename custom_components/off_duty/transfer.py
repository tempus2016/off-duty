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
      "modes": [{"name", "icon", "does", "devices": [{"id", "name", ...}], "by_itself"}],      only with a mode
      "saved_conditions": [{"id", "name", "condition": {...}}],      only with one: what "saved" in a rule is about
      "settings": {"boot_delay": 60, ...}
    }

A rule is what the options hold for its device, without where that device is kept (`stored_at`). A note that
somebody wrote about the rule is in the file, and so is what to do when it is time to run the device. So the file names the entities a rule reads, the
automations it switches off, the address a rule asks, and the text of a template: that is the rule. Of the
device only what is needed to find it again in another Home Assistant: its name, the integration it is of,
its manufacturer and its model. Never its serial number, its addresses, its identifiers, anything of its
config entry, the log, or what Off Duty stores about it. Of the settings everything but where alerts are sent:
those are phones, and they are another house's.

A mode (modes.py) is in it without whether it is on. By its name it is the same one here or a new one, and it gets the
devices of the file that are here and have a rule that can take them off duty. A new one is off. When it starts and ends
by itself the file only says so (`by_itself`): the persons, the zone and the calendar are of the house it was written in.
A mode that is replaced keeps those it has here.

A saved condition (saved_conditions.py) comes along with a rule that uses it, and only then. When the same one is here,
with that name and that content, the rule uses that. Otherwise it is a new one, also when there is one here with its name
and another content: then it gets a number behind its name, and the one that is here stays as it is. A rule whose saved
condition is not in the file, or is none, is left out.

A FILE IS NOT TRUSTED

It may come from a forum. So `read` takes the text as it was in the file, and nothing of it is used before
it passed, in this order: its size, that it is JSON and not nested deeply, that it is one of these files,
that every text of it can be saved (no half of a character, no number that is not one), how many rules it
has, that it is not from a newer Off Duty, and its shape (a key that is not known refuses the file). A file
from an older Off Duty goes through the same steps as the options of an update (`ENTRY_STEPS` in migrate.py).

It may also be made to keep Home Assistant busy. So reading it is done outside the event loop, no file has
more than `MAX_RULES` rules, a rule with a list or a dictionary longer than a rule can have is left out before
it is held against anything, the devices of this house are looked through once and not for each rule, and
the answer leaves out what cannot be imported anyway and cuts every text of the file that it repeats.

Then every rule is held against what `off_duty/rule/set` and `off_duty/group/set` hold a rule against: the
same schemas, and the same checks of what it may read. A rule that fails is left out and shown with the
reason; it does not refuse the file. What a template would answer is not worked out until somebody chose to
import that rule: to work it out is to run it.

Devices are found by their id (the same Home Assistant, or a restored one), and else by their name and
integration, when exactly one device here has both. Never by a guess: a rule whose device is not found, or
fits several, is left out.

A rule can do more than take its own device off duty: switch a plug on (again), switch automations off,
unload an integration with more devices on it, or change what guards a device that must stay on. `plan`
says so for each rule (`Item.acts`), and the panel does not tick those by itself.

Nothing is saved by looking (`off_duty/import/check`). `off_duty/import/apply` gets the same text again with
what somebody ticked, reads and checks all of it again, and then saves everything in one change of the
options, or nothing. A rule that is not in the file is never touched. The options from before are kept for
a short time (undo.py), so the import can be undone exactly.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Callable
from dataclasses import dataclass, field
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.config_entries import HANDLERS
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.loader import async_get_integration
from homeassistant.util import dt as dt_util

from . import season_start
from .const import (
    CONF_ALERT_BUTTONS,
    CONF_AREA,
    CONF_AUTOMATIONS,
    CONF_BATTERY_BELOW,
    CONF_BATTERY_FORECAST,
    CONF_BOOT_DELAY,
    CONF_CHECKLIST,
    CONF_CONDITION,
    CONF_DEVICES,
    CONF_DND,
    CONF_DND_FROM,
    CONF_DND_TO,
    CONF_ENTITY,
    CONF_ESCALATE_MINUTES,
    CONF_EVENT_SWITCH,
    CONF_FOLLOWED,
    CONF_GROUP_ALERTS,
    CONF_GROUPS,
    CONF_HOLIDAY_END_HOME,
    CONF_HOLIDAY_HOURS,
    CONF_HOLIDAY_REPORT,
    CONF_LABEL,
    CONF_MARK_ONLY,
    CONF_MISSING_MINUTES,
    CONF_MODES,
    CONF_NOT_BACK_MINUTES,
    CONF_NOTIFY_REPEAT,
    CONF_POWER_REPORT,
    CONF_QUIET_HOURS,
    CONF_RULE,
    CONF_RUN_AFTER,
    CONF_RUN_BEFORE,
    CONF_SAVED,
    CONF_SAVED_CONDITIONS,
    CONF_SEASON_CHECK,
    CONF_SHOW_REASON,
    CONF_SPARE,
    CONF_STAGGER,
    CONF_START_AFTER,
    CONF_STOP_APP,
    CONF_STORED_AT,
    CONF_SUGGESTIONS,
    CONF_SUMMARY,
    CONF_SUMMARY_DAY,
    CONF_SUMMARY_TIME,
    CONF_TRIAL_UNTIL,
    CONF_TURN_ON,
    CONF_WAKE_LAN,
    CONF_WAKE_SWITCH,
    CONF_WHOLE,
    DEFAULT_BOOT_DELAY,
    DEFAULT_DND_FROM,
    DEFAULT_DND_TO,
    DEFAULT_ESCALATE_MINUTES,
    DEFAULT_HOLIDAY_HOURS,
    DEFAULT_MISSING_MINUTES,
    DEFAULT_NOT_BACK_MINUTES,
    DEFAULT_STAGGER,
    DEFAULT_SUMMARY_DAY,
    DEFAULT_SUMMARY_TIME,
    DOMAIN,
    MAX_AUTOMATIONS,
    MAX_CONDITIONS,
    MAX_EXCEPTIONS,
    MAX_GROUPS,
    MAX_SAVED,
    NO_BATTERY,
    RULE_CHECKLISTS,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_MUST_STAY_ON,
    RULE_TEMPLATE,
    SAVED_TOO_MANY,
)
from .devices import device_name, hardware
from .groups import KINDS, members, name_of, rule_of
from .groups import target as target_of
from .health import battery, quiet_problem
from .manager import OffDutyManager
from .migrate import ENTRY_STEPS, _run
from .modes import FIELDS as MODE_FIELDS
from .modes import MAX_MODES, MODE_NO_DEVICES, MODE_TOO_MANY
from .modes import saved as saved_modes
from .reached import refused_others
from .rule_health import inputs, is_gone
from .rules import each_saved, everything, saved_in
from .saved_conditions import NAME as SAVED_NAMES
from .saved_conditions import bare, bare_options, fill, filled, free_name
from .saved_conditions import saved as saved_conditions
from .scripts import scripts_of
from .spare import refused_spare
from .start_order import first_of, refused_order
from .tags import pruned
from .undo import kept, remember_import
from .websocket import (
    _REFUSED,
    GROUP_RULE_SCHEMA,
    NOT_IN_A_FILE,
    RULE_SCHEMA,
    SAVED_SCHEMA,
    SETTINGS,
    _checked,
    _kind,
    _refused,
    _refused_automation,
    _refused_wake,
    _require_manager,
    settled,
)

_LOGGER = logging.getLogger(__name__)

FORMAT = "off_duty_rules"
FORMAT_VERSION = 1

# The longest text of a file, in characters. Home Assistant drops a websocket message of more than 4 MiB,
# and a character is at most 3 bytes there (and at most 2 when it has to be escaped): this stays below it.
# A thousand rules are about 300,000 characters.
MAX_TEXT = 1_000_000
# How deep the file may be nested. A rule with groups and conditions that are turned round is 8 deep.
MAX_DEPTH = 10
# How many rules for devices a file may have, and how many for labels and rooms. Far more than a house has;
# each one is held against this Home Assistant, and that takes time.
MAX_RULES = 2000
# No dictionary of a rule has more keys than this, and no list more items: the longest are the automations.
# A rule with a longer one is left out before it is held against a schema, which looks at every item.
MAX_KEYS = 30
MAX_ITEMS = MAX_AUTOMATIONS
# The dictionaries in a rule: itself, its conditions (two for one that is turned round) and its groups. With
# exceptions the rule is inside another one, and they are as its conditions.
MAX_PARTS = 2 + 2 * (MAX_CONDITIONS + MAX_EXCEPTIONS) + MAX_GROUPS
# The longest text of the file that the answer repeats: a name of something that was not found, and why a
# rule is not one.
MAX_NAME = 80
MAX_REASON = 120

# Why a file is not used at all.
TOO_BIG = "import_too_big"
NOT_JSON = "import_not_json"
NOT_OURS = "import_not_ours"
NEWER = "import_newer"
INVALID = "import_invalid"
TOO_MANY = "import_too_many"
# Why nothing was imported.
CHANGED = "import_changed"
NOTHING = "import_nothing"

FILE_REFUSED = {
    TOO_BIG: "That file is too big to be a file of Off Duty rules.",
    NOT_JSON: "That file could not be read: it is not a file of Off Duty rules.",
    NOT_OURS: "That is not a file of Off Duty rules.",
    NEWER: "That file is from a newer Off Duty. Update Off Duty here first, then import it.",
    INVALID: "That file is not as Off Duty writes it, so nothing of it is used.",
    TOO_MANY: f"That file has more than {MAX_RULES:,} rules, so nothing of it is used.",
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

# What a rule would do besides taking its own device off duty. Somebody has to choose these on purpose.
# It switches something on again when that is off: with "entity", and "when" (always, or after an outage).
ACT_TURN_ON = "turn_on"
# It switches something on when somebody wakes the device: with "entity". Not when it does that today.
ACT_WAKE_SWITCH = "wake_switch"
# It starts the device itself over the network, when somebody wakes it and when it comes back. Not when it does that today.
ACT_WAKE_LAN = "wake_lan"
# It switches that same switch on by itself for an event in a calendar. Not when it does that today.
ACT_EVENT_SWITCH = "event_switch"
ACT_SPARE = "spare"
# It starts a script when the device goes off duty, or when it is back: with "entity". Not when it does that today.
ACT_RUN_BEFORE = "run_before"
ACT_RUN_AFTER = "run_after"
# It puts lines of its own on a to-do list: with "entity". Also when it does that today, with other lines.
ACT_CHECKLIST = "checklist"
ACT_STOP_APP = "stop_app"
# It switches automations off while the device is off duty: with "entities", the ones it does not switch today.
ACT_AUTOMATIONS = "automations"
# It unloads the integration for the other devices on it as well: with "count", how many those are.
ACT_WHOLE = "whole_integration"
# Today the device, label or room is only marked off duty. With this rule its integration is unloaded.
ACT_UNLOADS = "unloads"
# The rule is only tried today, and the one of the file is not.
ACT_TRIAL = "trial"
# It changes the rule of a device that must stay on, in any way.
ACT_STAY_ON = "stay_on"

# What a setting is when the options do not have it: for showing what an import would change.
_DEFAULTS: dict[str, Any] = {
    CONF_BOOT_DELAY: DEFAULT_BOOT_DELAY,
    CONF_STAGGER: DEFAULT_STAGGER,
    CONF_MISSING_MINUTES: DEFAULT_MISSING_MINUTES,
    CONF_NOT_BACK_MINUTES: DEFAULT_NOT_BACK_MINUTES,
    CONF_NOTIFY_REPEAT: 0,
    CONF_ESCALATE_MINUTES: DEFAULT_ESCALATE_MINUTES,
    CONF_SUGGESTIONS: True,
    CONF_SHOW_REASON: False,
    CONF_GROUP_ALERTS: True,
    CONF_ALERT_BUTTONS: True,
    CONF_POWER_REPORT: True,
    CONF_HOLIDAY_REPORT: True,
    CONF_BATTERY_FORECAST: False,
    CONF_SEASON_CHECK: season_start.DEFAULT_DAYS,
    CONF_DND: False,
    CONF_DND_FROM: DEFAULT_DND_FROM,
    CONF_DND_TO: DEFAULT_DND_TO,
    CONF_SUMMARY: False,
    CONF_SUMMARY_DAY: DEFAULT_SUMMARY_DAY,
    CONF_SUMMARY_TIME: DEFAULT_SUMMARY_TIME,
    CONF_HOLIDAY_HOURS: DEFAULT_HOLIDAY_HOURS,
    CONF_HOLIDAY_END_HOME: True,
}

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
_SETTINGS = vol.Schema({vol.Optional(key): value for key, value in SETTINGS.items() if key not in NOT_IN_A_FILE})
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
        # A mode is short: one that is not as Off Duty writes it refuses the file.
        vol.Optional("modes", default=list): vol.All(
            list,
            vol.Length(max=MAX_MODES),
            [
                {
                    **MODE_FIELDS,
                    vol.Required("devices"): vol.All(list, vol.Length(max=MAX_RULES), [_DEVICE]),
                    vol.Optional("by_itself", default=False): bool,
                }
            ],
        ),
        # What each may be is checked by itself, as a rule is.
        vol.Optional(CONF_SAVED_CONDITIONS, default=list): vol.All(
            list,
            vol.Length(max=MAX_SAVED),
            [
                {
                    vol.Required("id"): vol.All(str, vol.Length(min=1, max=64)),
                    vol.Required("name"): SAVED_NAMES,
                    vol.Required(CONF_CONDITION): dict,
                }
            ],
        ),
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
    registry = dr.async_get(hass)
    device = registry.async_get(device_id)
    if device is None:
        return {"id": device_id}
    thing = hardware(registry, device)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device.config_entry_id else None
    found = {
        "id": device_id,
        "name": device_name(device),
        "integration": entry.domain if entry else None,
        "manufacturer": thing.manufacturer if thing else None,
        "model": thing.model if thing else None,
    }
    return {key: str(value)[:255] for key, value in found.items() if value}


def _for_a_file(rule: dict[str, Any]) -> dict[str, Any]:
    """The rule without where its device is kept: that is about this house, and the file may go to another one."""
    return {key: value for key, value in rule.items() if key != CONF_STORED_AT}


def _without_gone(rule: dict[str, Any], every: dict[str, Any]) -> dict[str, Any]:
    """The rule without the devices it waits for that are not watched any more: with one, it could not be imported."""
    if CONF_START_AFTER not in rule:
        return rule
    first = [device_id for device_id in first_of(rule) if device_id in every]
    rest = {key: value for key, value in rule.items() if key != CONF_START_AFTER}
    return rest | ({CONF_START_AFTER: first} if first else {})


def _kept_where(rule: dict[str, Any], old: dict[str, Any] | None) -> dict[str, Any]:
    """A rule of the file with the place its device has here. The file never says one, so an import ends none."""
    rule = _for_a_file(rule)
    if old and old.get(CONF_STORED_AT) and rule[CONF_RULE] != RULE_MUST_STAY_ON:
        rule[CONF_STORED_AT] = old[CONF_STORED_AT]
    return rule


def _modes(hass: HomeAssistant, manager: OffDutyManager) -> list[dict[str, Any]]:
    """The modes as the file has them: with their devices as those of the rules, and not whether they are on."""
    return [
        {
            "name": mode.name,
            "icon": mode.icon,
            "does": mode.does,
            "devices": [_described(hass, device_id) for device_id in manager.mode_devices(mode)],
            **({"by_itself": True} if mode.auto else {}),
        }
        for mode in manager.modes.all
    ]


async def export(hass: HomeAssistant, manager: OffDutyManager) -> dict[str, Any]:
    """Every rule and the settings, as the file has them."""
    options = manager.entry.options
    integration = await async_get_integration(hass, DOMAIN)
    groups = []
    for group in manager.groups:
        kind, group_id = target_of(group)
        name = name_of(hass, kind, group_id)
        groups.append(
            {kind: {"id": group_id} | ({"name": name} if name else {}), "rule": _for_a_file(bare(rule_of(group)))}
        )
    return {
        "format": FORMAT,
        "format_version": FORMAT_VERSION,
        "off_duty": str(integration.version),
        "options_version": list(_version()),
        "exported": dt_util.utcnow().replace(microsecond=0).isoformat(),
        "rules": [
            {"device": _described(hass, device_id), "rule": _without_gone(_for_a_file(bare(rule)), manager.rules)}
            for device_id, rule in manager.watched.items()
        ],
        "groups": groups,
        **({"modes": modes} if (modes := _modes(hass, manager)) else {}),
        **({CONF_SAVED_CONDITIONS: kept} if (kept := saved_conditions(options)) else {}),
        "settings": {key: options[key] for key in SETTINGS if key in options and key not in NOT_IN_A_FILE},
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
    # Each with "name", "icon", "does" and "devices" (as `_described` wrote them).
    modes: list[dict[str, Any]] = field(default_factory=list)
    # Each with "id" (as the rules of the file use it), "name" and "condition" (not checked yet).
    saved: list[dict[str, Any]] = field(default_factory=list)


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
    try:
        # What Home Assistant could not write again must never reach the options: every config entry is in
        # one file, so nothing at all could be saved any more. That is half of a character ("\ud800"), and
        # a number that is none or has no end (NaN, 1e999).
        json.dumps(found, ensure_ascii=False, allow_nan=False).encode()
    except (ValueError, RecursionError) as err:
        raise FileRefused(NOT_JSON) from err
    # Before its shape, which looks at every rule.
    if any(isinstance(found.get(key), list) and len(found[key]) > MAX_RULES for key in ("rules", "groups", "modes")):
        raise FileRefused(TOO_MANY)
    if isinstance(found.get("settings"), dict) and len(found["settings"]) > len(SETTINGS):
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
        CONF_SAVED_CONDITIONS: found[CONF_SAVED_CONDITIONS],
    }
    if any(kind in item["rule"] for item in found["groups"] for kind in KINDS):
        # What a rule is for is said next to it. A rule that says so itself is not one Off Duty wrote.
        raise FileRefused(INVALID)
    beside = (CONF_DEVICES, CONF_GROUPS, CONF_SAVED_CONDITIONS)
    if any(key in found["settings"] for key in beside):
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
        settings = _SETTINGS({key: value for key, value in options.items() if key not in beside})
        saved = saved_conditions(options)
    except (vol.Invalid, KeyError, IndexError, TypeError, AttributeError, ValueError, OverflowError) as err:
        raise FileRefused(INVALID) from err
    return File(found.get("off_duty", ""), found.get("exported", ""), rules, groups, settings, found["modes"], saved)


@dataclass
class Item:
    """One rule of the file, for a device or for a label or a room, and what it is here."""

    index: int
    # "device", "label", "area" or "mode".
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
    # What it would do besides taking its own device off duty: each with "what" (an ACT_ above) and what
    # that is about. Somebody has to choose such a rule on purpose.
    acts: list[dict[str, Any]] = field(default_factory=list)
    # The saved conditions the rule brings along: each with "name", and "as" when it gets another name here.
    brings: list[dict[str, str]] = field(default_factory=list)
    # Of a mode: as it would be saved, and how many devices of the file it does not get here.
    mode: dict[str, Any] = field(default_factory=dict)
    without: int = 0
    # Of a mode: it starts by itself where the file was written. How is not in the file, and not known here either.
    by_hand: bool = False

    @property
    def where(self) -> tuple[str, int]:
        """Its place in the file, as the panel says which ones it wants."""
        return {"device": "rule", "mode": "mode"}.get(self.kind, "group"), self.index

    @property
    def wanted(self) -> bool:
        return self.status in (NEW, REPLACE)

    def shown(self) -> dict[str, Any]:
        if not self.wanted:
            # It cannot be imported, so nobody has to read its rule. Its name may be one of the file: cut.
            return {
                "index": self.index,
                "kind": self.kind,
                "name": self.name[:MAX_NAME],
                "status": self.status,
                **(
                    {"problem": self.problem, "message": _REFUSED.get(self.problem, ""), "about": self.about}
                    if self.problem
                    else {}
                ),
            }
        return {
            "index": self.index,
            "kind": self.kind,
            "name": self.name,
            "status": self.status,
            "rule": self.rule,
            "missing": self.missing,
            "template": self.template,
            "stay_on": self.stay_on,
            "acts": self.acts,
            **({"brings": self.brings} if self.brings else {}),
            **(
                {
                    "mode": {
                        "does": self.mode["does"],
                        "devices": len(self.mode["devices"]),
                        "without": self.without,
                        **({"by_hand": True} if self.by_hand else {}),
                    }
                }
                if self.mode
                else {}
            ),
        }


class _Devices:
    """The devices of this house by name and integration, looked through once for all the rules of a file."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._reg = dr.async_get(hass)
        self._named: dict[tuple[str, str], list[dr.DeviceEntry]] | None = None

    def get(self, device_id: str) -> dr.DeviceEntry | None:
        return self._reg.async_get(device_id)

    def named(self, name: str, domain: str) -> list[dr.DeviceEntry]:
        if self._named is None:
            self._named = {}
            domains: dict[str, str | None] = {}
            for device in self._reg.devices:
                entry_id = device.config_entry_id
                if device.disabled_by is not None or not entry_id:
                    continue
                if entry_id not in domains:
                    entry = self._hass.config_entries.async_get_entry(entry_id)
                    domains[entry_id] = entry.domain if entry else None
                if of := domains[entry_id]:
                    self._named.setdefault((device_name(device).casefold(), of), []).append(device)
        return self._named.get((name, domain), [])

    def others(self, device_id: str) -> int:
        """How many more devices the integration of this device has."""
        device = self.get(device_id)
        if device is None or not device.config_entry_id:
            return 0
        return sum(
            1 for other in dr.async_entries_for_config_entry(self._reg, device.config_entry_id) if other.id != device_id
        )


def _find_device(devices: _Devices, described: dict[str, str], taken: set[str]) -> tuple[str, str]:
    """The device here that a rule of the file is for: (its id, "") or ("", why not)."""
    if (device_id := described.get("id")) and devices.get(device_id) is not None:
        return (device_id, "") if device_id not in taken else ("", SEVERAL)
    name, domain = described.get("name", "").casefold(), described.get("integration")
    if not name or not domain:
        return "", NOT_FOUND
    found = devices.named(name, domain)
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
    """The rule with the devices it follows, looks at or waits for as they are called here. One that is not known stays, and is refused."""
    if isinstance(rule, list):
        return [_here(item, ids) for item in rule]
    if not isinstance(rule, dict):
        return rule
    changed = {key: _here(value, ids) if isinstance(value, dict | list) else value for key, value in rule.items()}
    if first := first_of(rule):
        changed[CONF_START_AFTER] = [ids.get(device_id, device_id) for device_id in first]
    if rule.get(CONF_RULE) in (RULE_FOLLOWS, RULE_GONE) and isinstance(rule.get(CONF_FOLLOWED), str):
        changed[CONF_FOLLOWED] = ids.get(rule[CONF_FOLLOWED], rule[CONF_FOLLOWED])
    return changed


def _has_template(rule: dict[str, Any]) -> bool:
    return any(condition.get(CONF_RULE) == RULE_TEMPLATE for condition in everything(rule))


def _invalid(err: vol.Invalid | str) -> dict[str, str]:
    """What is wrong with a rule that is not one, short enough to show."""
    return {"error": str(err)[:MAX_REASON]}


def _too_long(rule: Any) -> str | None:
    """Why a rule has more in it than a rule can have, or None. Counted here, before any schema sees it.

    A schema looks at every item of a list and every key of a dictionary before it says no, so a rule with a
    list of a hundred thousand conditions would keep Home Assistant busy for a long time.
    """
    todo, count = [rule], 0
    while todo:
        item = todo.pop()
        if isinstance(item, dict):
            count += 1
            if count > MAX_PARTS:
                return "a rule has no more than six conditions and three exceptions"
            if len(item) > MAX_KEYS:
                return "a rule has no dictionary this long"
            todo.extend(value for value in item.values() if isinstance(value, dict | list))
        elif isinstance(item, list):
            if len(item) > MAX_ITEMS:
                return "a rule has no list this long"
            todo.extend(value for value in item if isinstance(value, dict | list))
    return None


def _missing(hass: HomeAssistant, rule: dict[str, Any]) -> list[str]:
    """The entities a rule uses that are not here: what it reads, what it turns on, its scripts and its to-do list."""
    used = {entity for _, entity in inputs(rule)} | set(scripts_of(rule))
    used |= {rule[key] for key in (CONF_WAKE_SWITCH, CONF_SPARE, CONF_CHECKLIST) if rule.get(key)}
    return sorted(entity for entity in used if is_gone(hass, entity))


def _acts(devices: _Devices, entry: Item, current: dict[str, Any] | None) -> list[dict[str, Any]]:
    """What the rule would do besides taking its own device off duty, next to the rule of today (or None)."""
    rule, old = entry.rule, current or {}
    found: list[dict[str, Any]] = []
    stays_on = rule[CONF_RULE] == RULE_MUST_STAY_ON
    if stays_on and rule.get(CONF_ENTITY) and rule.get(CONF_TURN_ON):
        found.append({"what": ACT_TURN_ON, "entity": rule[CONF_ENTITY], "when": rule[CONF_TURN_ON]})
    if (switch := rule.get(CONF_WAKE_SWITCH)) and switch != old.get(CONF_WAKE_SWITCH):
        found.append({"what": ACT_WAKE_SWITCH, "entity": switch})
    if switch and rule.get(CONF_EVENT_SWITCH) and not (old.get(CONF_EVENT_SWITCH) and switch == old[CONF_WAKE_SWITCH]):
        # By itself, and not only when somebody asks for it.
        found.append({"what": ACT_EVENT_SWITCH, "entity": switch})
    if rule.get(CONF_WAKE_LAN) and not old.get(CONF_WAKE_LAN):
        found.append({"what": ACT_WAKE_LAN})
    if (spare := rule.get(CONF_SPARE)) and spare != old.get(CONF_SPARE):
        found.append({"what": ACT_SPARE, "entity": spare})
    for what, key in ((ACT_RUN_BEFORE, CONF_RUN_BEFORE), (ACT_RUN_AFTER, CONF_RUN_AFTER)):
        if (script := rule.get(key)) and script != old.get(key):
            found.append({"what": what, "entity": script})
    if (app := rule.get(CONF_STOP_APP)) and app != old.get(CONF_STOP_APP):
        # By its slug: whether it is here, and whether it may be stopped, is looked at each time before that.
        found.append({"what": ACT_STOP_APP, "app": app})
    if (listed := rule.get(CONF_CHECKLIST)) and any(
        rule.get(key) != old.get(key) for key in (CONF_CHECKLIST, *RULE_CHECKLISTS)
    ):
        found.append({"what": ACT_CHECKLIST, "entity": listed})
    if more := [entity for entity in rule.get(CONF_AUTOMATIONS, []) if entity not in old.get(CONF_AUTOMATIONS, [])]:
        found.append({"what": ACT_AUTOMATIONS, "entities": more})
    if rule.get(CONF_WHOLE) and not old.get(CONF_WHOLE) and (count := devices.others(entry.target)):
        found.append({"what": ACT_WHOLE, "count": count})
    if old.get(CONF_MARK_ONLY) and not rule.get(CONF_MARK_ONLY) and not stays_on:
        found.append({"what": ACT_UNLOADS})
    if old.get(CONF_TRIAL_UNTIL) and not rule.get(CONF_TRIAL_UNTIL) and not stays_on:
        found.append({"what": ACT_TRIAL})
    if old.get(CONF_RULE) == RULE_MUST_STAY_ON and old != rule:
        found.append({"what": ACT_STAY_ON})
    return found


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
    modes: list[dict[str, Any]]
    # The saved conditions of today, with the new ones the chosen rules use.
    saved: list[dict[str, Any]] = field(default_factory=list)


def _saved_here(
    file: File, ids: dict[str, str], own: list[dict[str, Any]]
) -> tuple[dict[str, str], dict[str, dict[str, Any]]]:
    """What the saved conditions of the file are here: the id each one has here, and the new ones by that id.

    One is the same as one here when the condition is, and its id or its name as well. One that is not a condition that
    can be saved is left out, so the rules that use it are refused.
    """
    here: dict[str, str] = {}
    new: dict[str, dict[str, Any]] = {}
    for one in file.saved:
        condition = one[CONF_CONDITION]
        if _too_long(condition):
            continue
        try:
            condition = _here(SAVED_SCHEMA(condition), ids)
        except vol.Invalid:
            continue
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("A saved condition of an imported file was left out: %s", type(err).__name__)
            continue
        same = [other for other in own if other[CONF_CONDITION] == condition]
        found = next((other for other in same if other["id"] == one["id"]), None) or next(
            (other for other in same if other["name"].casefold() == one["name"].casefold()), None
        )
        if found is None:
            name = free_name(one["name"], [*own, *new.values()])
            found = {"id": uuid4().hex[:12], "name": name, CONF_CONDITION: condition}
            new[found["id"]] = found
        here[one["id"]] = found["id"]
    return here, new


async def plan(
    hass: HomeAssistant,
    manager: OffDutyManager,
    file: File,
    chosen: set[tuple[str, int]] | None = None,
) -> Plan:
    """Hold every rule of the file against this Home Assistant.

    Without `chosen`: for showing. Every rule that could be imported counts as chosen, and templates are not
    worked out. With `chosen` (pairs of "rule", "group" or "mode" and the place in the file): for saving. Only those
    are in `devices` and `groups`, and their templates are worked out and checked.
    """
    saving = chosen is not None
    watched, old_groups = manager.watched, manager.groups
    items: list[Item] = []
    devices = _Devices(hass)
    # A rule that breaks something nobody thought of is left out as any other that is not one. Said once.
    broke: list[str] = []

    own = saved_conditions(manager.entry.options)

    def judged(entry: Item, schema: Any, rule: Any, ids: dict[str, str]) -> bool:
        """Hold the rule against what a rule may be. False: it is left out, and the entry says why."""
        try:
            if problem := _too_long(rule):
                raise vol.Invalid(problem)
            # One that is not in the file is no other one that happens to be here.
            entry.rule = _here(
                each_saved(schema(rule), lambda one: {**one, CONF_SAVED: here.get(one[CONF_SAVED], "")}), ids
            )
            entry.rule = settled(fill(entry.rule, kept))
            entry.brings = [
                {"name": was_named[one], **({"as": new[one]["name"]} if new[one]["name"] != was_named[one] else {})}
                for one in saved_in(entry.rule)
                if one in new
            ]
            entry.template = _has_template(entry.rule)
        except vol.Invalid as err:
            entry.status, entry.problem, entry.about = REFUSED, "invalid", _invalid(err)
            return False
        except Exception as err:  # noqa: BLE001
            left_out(entry, err)
            return False
        return True

    def left_out(entry: Item, err: Exception) -> None:
        broke.append(type(err).__name__)
        entry.status, entry.problem, entry.about = REFUSED, "invalid", _invalid("it could not be read")
        entry.rule, entry.acts, entry.missing = {}, [], []

    # Which device here each device of the file is, also for the rules that follow one of them.
    taken: set[str] = set()
    found: list[tuple[str, str]] = []
    for item in file.rules:
        device_id, why = _find_device(devices, item["device"], taken)
        taken.add(device_id)
        found.append((device_id, why))
    ids = {
        item["device"]["id"]: device_id
        for item, (device_id, _) in zip(file.rules, found, strict=True)
        if device_id and "id" in item["device"]
    }

    here, new = _saved_here(file, ids, own)
    was_named = {here[one["id"]]: one["name"] for one in file.saved if one["id"] in here}
    kept = {one["id"]: one[CONF_CONDITION] for one in (*own, *new.values())}

    for at, (item, (device_id, why)) in enumerate(zip(file.rules, found, strict=True)):
        device = devices.get(device_id) if device_id else None
        name = device_name(device) if device else item["device"].get("name") or item["device"].get("id", "")
        entry = Item(at, "device", name, why or NEW, device_id)
        items.append(entry)
        if not judged(entry, RULE_SCHEMA, item["rule"], ids) or why:
            continue
        old = watched.get(device_id)
        entry.rule = _kept_where(entry.rule, old)
        try:
            entry.missing = _missing(hass, entry.rule)
            if old == entry.rule:
                entry.status = SAME
                continue
            # Without a rule of its own it may have the one of a label or a room today.
            state = manager.devices.get(device_id)
            entry.acts = _acts(devices, entry, old if old is not None else state.rule if state else None)
        except Exception as err:  # noqa: BLE001
            left_out(entry, err)
            continue
        if old is not None:
            entry.status = REPLACE
            entry.stay_on = old.get(CONF_RULE) == RULE_MUST_STAY_ON and entry.rule[CONF_RULE] != RULE_MUST_STAY_ON

    group_rules = {target_of(group): rule_of(group) for group in old_groups}
    taken_groups: set[tuple[str, str]] = set()
    for at, group in enumerate(file.groups):
        group_id, why = _find_group(hass, group, taken_groups)
        kind = group["kind"]
        taken_groups.add((kind, group_id))
        name = (name_of(hass, kind, group_id) if group_id else None) or group["name"] or group["id"]
        entry = Item(at, kind, name, why or NEW, group_id)
        items.append(entry)
        if not judged(entry, GROUP_RULE_SCHEMA, group["rule"], ids) or why:
            continue
        old = group_rules.get((kind, group_id))
        try:
            entry.missing = _missing(hass, entry.rule)
            if old == entry.rule:
                entry.status = SAME
                continue
            entry.acts = _acts(devices, entry, old)
        except Exception as err:  # noqa: BLE001
            left_out(entry, err)
            continue
        if old is not None:
            entry.status = REPLACE

    def is_chosen(entry: Item) -> bool:
        if not saving:
            return entry.wanted
        return entry.where in chosen

    if saving and any(is_chosen(entry) and not entry.wanted for entry in items):
        # Something ticked cannot be imported (any more): the file or this Home Assistant is not as it was shown.
        raise FileRefused(CHANGED)

    rules = {**watched, **{e.target: e.rule for e in items if e.kind == "device" and is_chosen(e)}}
    # The rules for labels and rooms in their order, each in the place of the one its label or room had.
    placed = {target_of(group): group for group in old_groups}
    for entry in items:
        if entry.kind != "device" and is_chosen(entry):
            placed[(entry.kind, entry.target)] = {entry.kind: entry.target, **entry.rule}
    groups = list(placed.values())
    resolved = members(hass, rules, groups)
    every = {**{device_id: rule for device_id, (rule, _) in resolved.items()}, **rules}
    inside: dict[tuple[str, str], list[str]] = {}
    for device_id, (_, source) in resolved.items():
        inside.setdefault((source.kind, source.id), []).append(device_id)

    saved = list(own)
    for entry in items:
        if not is_chosen(entry):
            continue
        more = [new[one] for one in saved_in(entry.rule) if one in new and new[one] not in saved]
        if len(saved) + len(more) > MAX_SAVED and more:
            entry.status, entry.problem = REFUSED, SAVED_TOO_MANY
            continue
        saved += more
        try:
            # Worked out only for what somebody chose to import: to work a template out is to run it.
            checked = await _checked(hass, entry.rule) if saving else {}
            if entry.kind == "device":
                targets = [entry.target]
                old = watched.get(entry.target, {})
            else:
                targets = inside.get((entry.kind, entry.target), [])
                old = group_rules.get((entry.kind, entry.target), {})
            refused = _problem(hass, entry, old, targets, checked, every)
        except Exception as err:  # noqa: BLE001
            if saving:
                # Nothing is saved when a chosen rule cannot be judged.
                raise FileRefused(CHANGED) from err
            left_out(entry, err)
            continue
        if refused:
            entry.status, entry.problem, entry.about = REFUSED, refused[0], refused[1]
    modes = _plan_modes(manager, file, devices, every, items, is_chosen)
    if broke:
        # Never what the file says: only what kind of mistake it was.
        _LOGGER.warning(
            "%s of an imported file could not be judged and were left out (%s)",
            f"{len(broke)} rules" if len(broke) > 1 else "A rule",
            ", ".join(sorted(set(broke))),
        )
    settings = {key: value for key, value in file.settings.items() if manager.entry.options.get(key) != value}
    return Plan(file, items, settings, rules, groups, modes, saved)


def _plan_modes(
    manager: OffDutyManager,
    file: File,
    devices: _Devices,
    every: dict[str, dict[str, Any]],
    items: list[Item],
    is_chosen: Callable[[Item], bool],
) -> list[dict[str, Any]]:
    """The modes with the ones of the file in place, which are added to `items`. After the rules: a mode needs devices
    that have one, and can do nothing with a device that must stay on."""
    modes = saved_modes(manager.entry.options)
    names: set[str] = set()
    for index, wanted in enumerate(file.modes):
        name = wanted["name"].casefold()
        at = next((place for place, mode in enumerate(modes) if mode["name"].casefold() == name), None)
        taken: set[str] = set()
        for described in wanted["devices"]:
            device_id, _ = _find_device(devices, described, taken)
            taken.add(device_id)
        can = [device_id for device_id, rule in every.items() if rule[CONF_RULE] != RULE_MUST_STAY_ON]
        fits = [device_id for device_id in can if device_id in taken]
        entry = Item(index, "mode", wanted["name"], NEW, without=len(wanted["devices"]) - len(fits))
        items.append(entry)
        entry.mode = {
            "id": modes[at]["id"] if at is not None else uuid4().hex[:12],
            **{key: wanted[key] for key in ("name", "icon", "does")},
            "devices": fits,
        }
        if at is not None and "auto" in modes[at]:
            entry.mode["auto"] = modes[at]["auto"]
        entry.by_hand = wanted["by_itself"] and "auto" not in entry.mode
        if name in names:
            entry.status = SEVERAL
        elif not fits:
            entry.status, entry.problem = REFUSED, MODE_NO_DEVICES
        elif at is not None:
            old = modes[at]
            same = set(old["devices"]) & set(can) == set(fits) and all(
                old[key] == entry.mode[key] for key in ("name", "icon", "does")
            )
            entry.status = SAME if same else REPLACE
            if not same and is_chosen(entry):
                modes[at] = entry.mode
        elif is_chosen(entry) and len(modes) >= MAX_MODES:
            entry.status, entry.problem = REFUSED, MODE_TOO_MANY
        elif is_chosen(entry):
            modes.append(entry.mode)
        names.add(name)
    return modes


def changes(manager: OffDutyManager, settings: dict[str, Any]) -> list[dict[str, Any]]:
    """The settings an import would change, each as it is today and as the file has it. For showing.

    One that the options do not have yet and that the file has as Off Duty starts out is no change to see.
    """
    options = manager.entry.options
    return [
        {"key": key, "old": options.get(key, _DEFAULTS.get(key)), "new": value}
        for key, value in sorted(settings.items())
        if options.get(key, _DEFAULTS.get(key)) != value
    ]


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
    if entry.kind == "device" and (refused := _refused_wake(hass, entry.target, rule)):
        return refused, {}
    if entry.kind == "device" and (refused := refused_spare(hass, entry.target, rule, every)):
        return refused, {}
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
        if refused := refused_others(hass, every, target, rule):
            return refused, names
        if entry.kind == "device" and (refused := refused_order(hass, every, target, first_of(old))):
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
        # Reading is work on a text of any kind: not in the event loop.
        found = await plan(hass, manager, await hass.async_add_executor_job(read, msg["text"]))
    except FileRefused as err:
        _error(connection, msg, err)
        return
    connection.send_result(
        msg["id"],
        {
            "off_duty": found.file.off_duty,
            "exported": found.file.exported,
            "items": [item.shown() for item in found.items],
            "settings": changes(manager, found.settings),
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
        vol.Optional("modes", default=list): _PLACES,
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
    chosen |= {("mode", at) for at in msg["modes"]}
    before = dict(manager.entry.options)
    try:
        file = await hass.async_add_executor_job(read, msg["text"])
        if any(at >= len(getattr(file, key)) for key in ("rules", "groups", "modes") for at in msg[key]):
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
    imported = [item for item in found.items if item.where in chosen]
    for item in imported:
        if not item.wanted and not item.problem:
            # A mode that is the same here, or is in the file twice: the panel never sends one.
            _error(connection, msg, FileRefused(CHANGED))
            return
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
    after = {**manager.entry.options, **settings, CONF_DEVICES: found.devices}
    if found.groups:
        after[CONF_GROUPS] = found.groups
    if found.modes:
        after[CONF_MODES] = found.modes
    if found.saved:
        after[CONF_SAVED_CONDITIONS] = found.saved
    changed = [item.target for item in imported if item.kind == "device"]
    for item in imported:
        if item.kind not in ("device", "mode"):
            changed += [
                k
                for k, s in manager.devices.items()
                if s.source and (s.source.kind, s.source.id) == (item.kind, item.target)
            ]
    return save_with_undo(hass, manager, after, changed)


@callback
def save_with_undo(hass: HomeAssistant, manager: OffDutyManager, after: dict[str, Any], changed: list[str]) -> str:
    """One change of the options, so one reload. What is known about a device whose rule is replaced is kept for the undo."""
    after = pruned(hass, bare_options(after))
    devices, groups = filled(after)
    key = remember_import(hass, manager, after, changed)
    rules = manager.rules
    resolved = members(hass, devices, groups)
    for device_id in {*changed, *resolved}:
        old = rules.get(device_id)
        new = devices.get(device_id) or (resolved[device_id][0] if device_id in resolved else None)
        # As when a device gets another kind of rule in the editor: what was set by hand ends, but not a loan.
        if old is not None and new is not None and _kind(old) != _kind(new):
            manager.rule_replaced(device_id, new[CONF_RULE] == RULE_MUST_STAY_ON)
    if (copy := kept(hass, key)) is not None:
        copy.left = {
            device_id: dict(manager.overrides[device_id]) for device_id in changed if device_id in manager.overrides
        }
    hass.config_entries.async_update_entry(manager.entry, options=after)
    return key


COMMANDS = (ws_export, ws_import_check, ws_import_apply)
