"""Diagnostics: what somebody needs to find a fault, without what is private.

The download is made to be posted in an issue report. So it has no names (of devices, rooms, labels,
people, calendars), no entity ids, no addresses, no template text and nothing Off Duty wrote in words.
Entity ids and the like are replaced by a number that is the same all through the file (`entity_3`), so
it still shows which rules read the same thing. Device ids and config entry ids are the random ones Home
Assistant made: they say nothing about the house and stay.

Every value is let through by name (`_PLAIN`, `_SETTINGS`): a key this file does not know is left out,
with only its name listed. A new rule key is private until somebody says here that it is not.

Everything comes from memory. Nothing is read from the recorder or from disk.
"""

from __future__ import annotations

import hashlib
import ipaddress
import re
from collections.abc import Callable
from datetime import datetime
from typing import Any

from homeassistant.config_entries import HANDLERS, ConfigEntryState
from homeassistant.core import HomeAssistant, split_entity_id, valid_entity_id
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_loaded_integration
from homeassistant.util import dt as dt_util

from . import OffDutyConfigEntry
from .charge import REMINDERS
from .const import (
    CONF_ABOVE,
    CONF_ADMINS_CONTROL,
    CONF_ALERT_BUTTONS,
    CONF_AREA,
    CONF_ASK_TO_WAKE,
    CONF_ATTRIBUTE,
    CONF_AUTOMATIONS,
    CONF_BATTERY_BELOW,
    CONF_BATTERY_FORECAST,
    CONF_BELOW,
    CONF_BOOT_ANSWER,
    CONF_BOOT_AUTO,
    CONF_BOOT_DELAY,
    CONF_CAN_WAIT,
    CONF_CHARGE,
    CONF_CHECKLIST,
    CONF_CONDITION,
    CONF_CONDITIONS,
    CONF_CYCLE,
    CONF_DAYS,
    CONF_DEVICES,
    CONF_DND,
    CONF_DND_FROM,
    CONF_DND_TO,
    CONF_END,
    CONF_END_OFFSET,
    CONF_ENERGY_PRICE,
    CONF_ENTITY,
    CONF_ESCALATE_MINUTES,
    CONF_ESCALATE_TO,
    CONF_EVENT_SWITCH,
    CONF_EXERCISE,
    CONF_FOLLOWED,
    CONF_GROUP_ALERTS,
    CONF_GROUPS,
    CONF_HOLIDAY_AWAY,
    CONF_HOLIDAY_CALENDAR,
    CONF_HOLIDAY_END_HOME,
    CONF_HOLIDAY_HOURS,
    CONF_HOLIDAY_NEAR,
    CONF_HOLIDAY_PERSONS,
    CONF_HOLIDAY_REPORT,
    CONF_HOLIDAY_WORD,
    CONF_HOST,
    CONF_HOURS,
    CONF_HOUSES,
    CONF_INTERNET,
    CONF_JOIN,
    CONF_KEEP_LOGIN,
    CONF_LABEL,
    CONF_MARK_ONLY,
    CONF_MINUTES,
    CONF_MISSING_MINUTES,
    CONF_MODES,
    CONF_NOT_BACK_MINUTES,
    CONF_NOTIFY,
    CONF_NOTIFY_REPEAT,
    CONF_ON_DUTY,
    CONF_ON_FAIL,
    CONF_PERSON,
    CONF_POWER_REPORT,
    CONF_PUBLIC_FROM,
    CONF_PUBLIC_HOLIDAYS,
    CONF_QUIET_HOURS,
    CONF_READERS,
    CONF_ROOM,
    CONF_RULE,
    CONF_SAVED,
    CONF_SAVED_CONDITIONS,
    CONF_SEASON_CHECK,
    CONF_SECOND,
    CONF_SHOW_REASON,
    CONF_SIGNAL_ENTITY,
    CONF_SPARE,
    CONF_STAGGER,
    CONF_START,
    CONF_START_AFTER,
    CONF_START_EARLY,
    CONF_START_OFFSET,
    CONF_STATE,
    CONF_STATES,
    CONF_STOP_APP,
    CONF_STUCK_ENTITY,
    CONF_STUCK_HOURS,
    CONF_SUGGESTIONS,
    CONF_SUMMARY,
    CONF_SUMMARY_DAY,
    CONF_SUMMARY_TIME,
    CONF_TAGS,
    CONF_TEMPLATE,
    CONF_TRIAL_DAYS,
    CONF_TRIAL_UNTIL,
    CONF_TRIES,
    CONF_TURN_ON,
    CONF_UNLESS,
    CONF_UPDATE_CHECK,
    CONF_VALUE_ABOVE,
    CONF_VALUE_BELOW,
    CONF_VALUE_ENTITY,
    CONF_VALUE_MINUTES,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_WAITS,
    CONF_WAKE_LAN,
    CONF_WAKE_SWITCH,
    CONF_WATCHDOG,
    CONF_WATTS,
    CONF_WEEKS,
    CONF_WHOLE,
    CONF_WORD,
    CYCLE_FROM,
    CYCLE_OFF,
    CYCLE_ON,
    DOMAIN,
    LOG_SIZE,
    MAX_START_AFTER,
    MAX_WAITS,
    NEVER_UNLOAD,
    RULE_SCRIPTS,
    STORAGE_MINOR_VERSION,
    STORAGE_VERSION,
    WAIT_FROM,
    WAIT_MINUTES,
    WAIT_TO,
    ZONE_HOME,
)
from .devices import device_entities, telling_entities
from .escalation import Step
from .houses import saved as saved_houses
from .loans import loan
from .manager import DeviceState, OffDutyManager, unloaded_entries
from .modes import saved as saved_modes
from .saved_conditions import saved as saved_conditions
from .system_health import counts, last_error
from .tags import saved as saved_tags

# How many lines of the log go in the download, each as a moment, a device id and a code.
LOG_LINES = 100

# The texts somebody wrote about a device (RULE_TEXTS) are in none of these lists on purpose: the download says
# that the rule has one (under "left_out"), and nothing about it.
# Rule keys whose value is a number, yes or no, a time of day, a date or one word out of a fixed list.
_PLAIN = {
    CONF_RULE,
    CONF_WATTS,
    CONF_MINUTES,
    CONF_HOURS,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_TRIES,
    CONF_START_EARLY,
    CONF_TRIAL_UNTIL,
    CONF_TRIAL_DAYS,
    CONF_START,
    CONF_END,
    CONF_DAYS,
    CONF_ON_DUTY,
    CONF_WEEKS,
    CONF_PUBLIC_HOLIDAYS,
    CONF_START_OFFSET,
    CONF_END_OFFSET,
    CONF_ABOVE,
    CONF_BELOW,
    CONF_JOIN,
    CONF_TURN_ON,
    CONF_WHOLE,
    CONF_MARK_ONLY,
    CONF_ON_FAIL,
    CONF_BATTERY_BELOW,
    CONF_QUIET_HOURS,
    CONF_VALUE_ABOVE,
    CONF_VALUE_BELOW,
    CONF_VALUE_MINUTES,
    CONF_STUCK_HOURS,
    CONF_CAN_WAIT,
    CONF_BOOT_DELAY,
    CONF_BOOT_ANSWER,
    CONF_BOOT_AUTO,
    CONF_CHARGE,
    CONF_EXERCISE,
    CONF_KEEP_LOGIN,
    CONF_UPDATE_CHECK,
    CONF_EVENT_SWITCH,
    CONF_WAKE_LAN,
}
# Settings of the same kind.
_SETTINGS = {
    CONF_BOOT_DELAY,
    CONF_STAGGER,
    CONF_MISSING_MINUTES,
    CONF_NOT_BACK_MINUTES,
    CONF_NOTIFY_REPEAT,
    CONF_ESCALATE_MINUTES,
    CONF_SUGGESTIONS,
    CONF_SHOW_REASON,
    CONF_ALERT_BUTTONS,
    CONF_POWER_REPORT,
    CONF_HOLIDAY_REPORT,
    CONF_BATTERY_FORECAST,
    CONF_SEASON_CHECK,
    CONF_DND,
    CONF_DND_FROM,
    CONF_DND_TO,
    CONF_ADMINS_CONTROL,
    CONF_ASK_TO_WAKE,
    CONF_GROUP_ALERTS,
    CONF_SUMMARY,
    CONF_SUMMARY_DAY,
    CONF_SUMMARY_TIME,
    CONF_HOLIDAY_AWAY,
    CONF_HOLIDAY_HOURS,
    CONF_HOLIDAY_END_HOME,
    CONF_HOLIDAY_NEAR,
}
# The states an entity rule may wait for that say nothing about the house. Any other is replaced.
_STATES = {"on", "off", "home", "not_home", "open", "closed", "locked", "unlocked", "idle", "playing", "paused"}
_STATES |= {"unavailable", "unknown", "standby", "true", "false", "above_horizon", "below_horizon"}

# What a plain text may look like: a time, a date, a moment, a number or one of Off Duty's own words.
_WORD = re.compile(r"[a-z0-9_:+.\-T]{1,40}")
# The ids Home Assistant makes itself, for devices and config entries.
_ID = re.compile(r"[0-9A-Za-z]{20,40}")


class Aliases:
    """Gives every private value a number, the same one each time it comes by."""

    def __init__(self, hass: HomeAssistant) -> None:
        self._hass = hass
        self._known: dict[str, dict[str, str]] = {}

    def of(self, kind: str, value: Any) -> str:
        known = self._known.setdefault(kind, {})
        return known.setdefault(str(value), f"{kind}_{len(known) + 1}")

    def entity(self, value: Any) -> str:
        """An entity id keeps the kind of entity it is, when that is one Home Assistant knows."""
        alias = self.of("entity", value)
        if isinstance(value, str) and valid_entity_id(value):
            domain = split_entity_id(value)[0]
            if domain in self._hass.config.components:
                return f"{domain}.{alias}"
        return alias

    def id(self, value: Any) -> str:
        """An id Home Assistant made stays. Anything else under that name does not."""
        if isinstance(value, str) and _ID.fullmatch(value):
            return value
        return self.of("device", value)

    def counts(self) -> dict[str, int]:
        return {kind: len(known) for kind, known in sorted(self._known.items())}


def _plain(value: Any) -> Any:
    """A value that cannot be a name: a number, yes or no, or a short word of Off Duty's own."""
    if value is None or isinstance(value, (bool, int, float)):
        return value
    if isinstance(value, str) and (not value or _WORD.fullmatch(value)):
        return value
    if isinstance(value, list):
        return [_plain(item) for item in value[:10]]
    return f"({type(value).__name__})"


def _text(value: Any, digest: bool = False) -> dict[str, Any]:
    """Of a text somebody wrote: only how long it is, and for a template a mark to compare two with."""
    text = str(value)
    about: dict[str, Any] = {"length": len(text)}
    if digest:
        about["hash"] = hashlib.sha256(text.encode()).hexdigest()[:12]
    return about


def _state(value: Any, alias: Aliases) -> str:
    """A state every home has stays. Any other can be a word somebody chose."""
    return value if isinstance(value, str) and value in _STATES else alias.of("state", value)


def _host(value: Any, alias: Aliases) -> dict[str, Any]:
    text = str(value)
    return {"host": alias.of("host", text), "is": "address" if _is_address(text) else "name"}


def _is_address(text: str) -> bool:
    try:
        ipaddress.ip_address(text)
    except ValueError:
        return False
    return True


def redacted_rule(rule: Any, alias: Aliases) -> Any:
    """A rule, or one condition of it, with its shape and its numbers, and nothing that names something."""
    if not isinstance(rule, dict):
        return f"({type(rule).__name__})"
    out: dict[str, Any] = {}
    left_out: list[str] = []
    for key, value in rule.items():
        if key in _PLAIN:
            out[key] = _plain(value)
        elif key in (
            CONF_ENTITY,
            CONF_PERSON,
            CONF_VALUE_ENTITY,
            CONF_STUCK_ENTITY,
            CONF_SIGNAL_ENTITY,
            CONF_WAKE_SWITCH,
            CONF_SPARE,
            *RULE_SCRIPTS,
            CONF_CHECKLIST,
        ):
            out[key] = alias.entity(value)
        elif key == CONF_AUTOMATIONS:
            out[key] = [alias.entity(item) for item in value] if isinstance(value, list) else _plain(None)
        elif key == CONF_FOLLOWED:
            out[key] = alias.id(value)
        elif key == CONF_START_AFTER:
            out[key] = [alias.id(item) for item in value[:MAX_START_AFTER]] if isinstance(value, list) else _plain(None)
        elif key == CONF_ATTRIBUTE:
            out[key] = alias.of("attribute", value)
        elif key == CONF_SAVED:
            out[key] = alias.of("saved", value)
        elif key == CONF_STATE:
            # Of an attribute not even a word every home has.
            out[key] = alias.of("state", value) if CONF_ATTRIBUTE in rule else _state(value, alias)
        elif key == CONF_STATES:
            out[key] = (
                [alias.of("state", item) if CONF_ATTRIBUTE in rule else _state(item, alias) for item in value]
                if isinstance(value, list)
                else None
            )
        elif key == CONF_HOST:
            out[key] = _host(value, alias)
        elif key == CONF_STOP_APP:
            out[key] = alias.of("app", value)
        elif key == CONF_TEMPLATE:
            out[key] = _text(value, digest=True)
        elif key == CONF_CYCLE:
            # Two numbers and a day, each by name.
            named = (CYCLE_ON, CYCLE_OFF, CYCLE_FROM)
            out[key] = {name: _plain(value.get(name)) for name in named} if isinstance(value, dict) else _plain(value)
        elif key == CONF_WAITS:
            # Two times of day and a number, each by name.
            out[key] = (
                [
                    {name: _plain(item.get(name)) for name in (WAIT_FROM, WAIT_TO, WAIT_MINUTES)}
                    for item in value[:MAX_WAITS]
                    if isinstance(item, dict)
                ]
                if isinstance(value, list)
                else None
            )
        elif key == CONF_WORD:
            out[key] = _text(value)
        elif key in (CONF_LABEL, CONF_AREA):
            out[key] = alias.of(key, value)
        elif key == CONF_ROOM:
            # The same room as in the rule of a room.
            out[key] = alias.of(CONF_AREA, value)
        elif key in (CONF_SECOND, CONF_CONDITION):
            out[key] = redacted_rule(value, alias)
        elif key in (CONF_CONDITIONS, CONF_UNLESS):
            out[key] = [redacted_rule(item, alias) for item in value] if isinstance(value, list) else None
        else:
            left_out.append(alias.of("key", key) if not _WORD.fullmatch(str(key)) else str(key))
    if left_out:
        out["left_out"] = sorted(left_out)
    return out


def _mode_auto(auto: dict[str, Any]) -> dict[str, Any]:
    return {
        "away": _plain(auto["away"]),
        "hours": _plain(auto["hours"]),
        "persons": len(auto["persons"]),
        "other_zone": auto["zone"] != ZONE_HOME,
        "calendar": bool(auto["calendar"]),
        "word": bool(auto["word"]),
        "end_home": _plain(auto["end_home"]),
        "tell": _plain(auto["tell"]),
    }


def _settings(options: dict[str, Any], alias: Aliases) -> dict[str, Any]:
    out: dict[str, Any] = {key: _plain(options[key]) for key in sorted(_SETTINGS) if key in options}
    # Where the alerts go to, at once and when nobody reacts: how many places, and how many of them are phones
    # (those get buttons).
    for key in (CONF_NOTIFY, CONF_ESCALATE_TO):
        notify = options.get(key)
        targets = notify if isinstance(notify, list) else []
        out[key] = {
            "count": len(targets),
            "phones": sum(str(target).startswith("notify.mobile_app_") for target in targets),
            "targets": [alias.of("notify", target) for target in targets[:20]],
        }
    # Holiday mode by itself: which calendar and which persons, each as a number, and whether there is a word.
    if CONF_HOLIDAY_CALENDAR in options:
        calendar = options[CONF_HOLIDAY_CALENDAR]
        out[CONF_HOLIDAY_CALENDAR] = alias.entity(calendar) if calendar else None
    # The same for what tells the public holidays, and whether the internet is there.
    for key in (CONF_PUBLIC_FROM, CONF_INTERNET):
        if key in options:
            out[key] = alias.entity(options[key]) if options[key] else None
    if CONF_HOLIDAY_PERSONS in options:
        persons = options[CONF_HOLIDAY_PERSONS]
        out[CONF_HOLIDAY_PERSONS] = (
            [alias.entity(person) for person in persons[:50]] if isinstance(persons, list) else None
        )
    if CONF_HOLIDAY_WORD in options:
        out[CONF_HOLIDAY_WORD] = _text(options[CONF_HOLIDAY_WORD])
    # Whether somebody gave a price for a kWh, not the price.
    if CONF_ENERGY_PRICE in options:
        out[CONF_ENERGY_PRICE] = bool(options[CONF_ENERGY_PRICE])
    # Whether something outside is called, not which address: it is as good as a password.
    if CONF_WATCHDOG in options:
        out[CONF_WATCHDOG] = bool(options[CONF_WATCHDOG])
    # How many other houses are shown, never which.
    if CONF_HOUSES in options:
        out[CONF_HOUSES] = len(saved_houses(options))
    # The modes: what each does, and never the name somebody gave it. Of how one starts by itself only how much is chosen:
    # not which persons, which zone, which calendar or which word.
    if CONF_MODES in options:
        out[CONF_MODES] = [
            {
                "id": alias.of("mode", mode["id"]),
                "does": _plain(mode["does"]),
                "name": _text(mode["name"]),
                "devices": [alias.id(device_id) for device_id in mode["devices"][:200]],
                **({"auto": _mode_auto(mode["auto"])} if "auto" in mode else {}),
            }
            for mode in saved_modes(options)
        ]
    # The saved conditions: what each looks at, and never the name somebody gave it.
    if CONF_SAVED_CONDITIONS in options:
        out[CONF_SAVED_CONDITIONS] = [
            {
                "id": alias.of("saved", one["id"]),
                "name": _text(one["name"]),
                CONF_CONDITION: redacted_rule(one[CONF_CONDITION], alias),
            }
            for one in saved_conditions(options)
        ]
    # What the NFC tags do, never the name of one.
    if CONF_TAGS in options:
        out[CONF_TAGS] = [
            {"tag": alias.of("tag", link["tag"]), "device": alias.id(link["device"]), "does": link["does"]}
            for link in saved_tags(options)
        ]
    # How many users may look at the panel without being an administrator, never who.
    if CONF_READERS in options:
        chosen = options[CONF_READERS]
        out[CONF_READERS] = len(chosen) if isinstance(chosen, list) else None
    known = _SETTINGS | {CONF_NOTIFY, CONF_ESCALATE_TO, CONF_DEVICES, CONF_GROUPS, CONF_ENERGY_PRICE, CONF_READERS}
    known |= {
        CONF_HOLIDAY_CALENDAR,
        CONF_HOLIDAY_PERSONS,
        CONF_HOLIDAY_WORD,
        CONF_PUBLIC_FROM,
        CONF_INTERNET,
        CONF_WATCHDOG,
        CONF_HOUSES,
        CONF_MODES,
        CONF_SAVED_CONDITIONS,
        CONF_TAGS,
    }
    other = sorted(str(key) for key in options if key not in known and _WORD.fullmatch(str(key)))
    if other:
        out["left_out"] = other
    return out


def _iso(at: Any) -> str | None:
    return at.isoformat() if isinstance(at, datetime) else None


def _step(step: Step | None) -> dict[str, Any] | None:
    if step is None:
        return None
    return {"since": _iso(step.since), "at": _iso(step.at), "to": len(step.to), "report": step.report}


def _timers(timers: dict[str, tuple[datetime, Any]], alias: Aliases) -> list[dict[str, Any]]:
    return [{"id": alias.id(key), "at": _iso(at)} for key, (at, _cancel) in list(timers.items())[:50]]


def _entry_of(hass: HomeAssistant, state: DeviceState) -> dict[str, Any] | None:
    """The integration of a device: which one, and how it is doing. Never its title or its data."""
    entry = hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
    if entry is None:
        return None
    waiting = unloaded_entries(hass).get(entry.entry_id)
    return {
        "entry_id": entry.entry_id,
        "domain": entry.domain,
        "state": entry.state.value,
        "disabled": entry.disabled_by is not None,
        "hub": entry.domain in NEVER_UNLOAD,
        "unloaded_by_off_duty": waiting is not None,
        "setup_at": _iso(waiting.get("setup_at")) if waiting else None,
    }


def _device(manager: OffDutyManager, state: DeviceState, alias: Aliases, registry: dr.DeviceRegistry) -> dict[str, Any]:
    hass = manager.hass
    device = registry.async_get(state.device_id)
    entities = device_entities(er.async_get(hass), state.device_id) if device else []
    override = manager.overrides.get(state.device_id)
    about: dict[str, Any] = {
        "id": alias.id(state.device_id),
        "in_registry": device is not None,
        "entities": len(entities),
        "entities_without_state": sum(hass.states.get(e.entity_id) is None for e in entities),
        # How many of them tell whether the device is there: fewer when something else added entities to it.
        "entities_judged": len(telling_entities(hass, state.device_id)) if device else 0,
        "integration": _entry_of(hass, state),
        "rule": redacted_rule(state.rule, alias),
        "rule_from": {"kind": state.source.kind, "id": alias.of(state.source.kind, state.source.id)}
        if state.source
        else None,
        "off_duty": state.off_duty,
        "by_rule": state.by_rule,
        "since": _iso(state.since),
        "unloaded": state.unloaded,
        "by_hand": {
            "until": _plain(override.get("until")),
            "until_seen": bool(override.get("until_seen")),
            "holiday": bool(override.get("holiday")),
            # Whether it is lent out, never to whom.
            "lent": loan(override) is not None,
        }
        if isinstance(override, dict)
        else None,
        # The mode that would decide for it, were nothing set by hand.
        **({"mode": alias.of("mode", mode.id)} if (mode := manager.modes.of(state.device_id)) else {}),
        # What is planned once: moments, and whether it is going on.
        "planned_off": [one.saved() for one in state.planned],
        # What each condition of the rule last said, in the order of the rule.
        "checks": [
            {
                "off": check.off,
                "below_since": _iso(check.track.below_since),
                "since": _iso(check.since),
                "how": check.how,
            }
            for check in state.checks
        ],
        "held_since": _iso(state.held_since),
        "held_wait": state.held_wait,
        "waiting_until": _iso(state.waiting_until),
        "woken": state.woken,
        "woken_until": _iso(state.woken_until),
        "paused_off": state.paused_off,
        "on_trial": state.on_trial,
        "mark_only": state.mark_only,
        "not_back": state.not_back,
        "expected_since": _iso(state.expected_since),
        # Its boot delay runs and may end sooner: it did not answer yet. Never which address is asked.
        "waits_answer": manager.waits_answer(state),
        "tries": state.tries,
        "try_at": _iso(state.try_at),
        "early": {
            "until": _iso(state.early_until),
            "lost": _iso(state.early_lost),
            "skip": _iso(state.early_skip),
            "started": state.early_started,
        },
        "notified_at": _iso(state.notified_at),
        "problem": _plain(state.problem),
        "health": [
            {
                "key": _plain(problem.key),
                "index": problem.index,
                "entity": alias.entity(problem.entity) if problem.entity else None,
                "since": _iso(problem.since),
                "stuck": problem.stuck,
            }
            for problem in state.health[:10]
        ],
        "starts": [
            {key: _plain(start.get(key)) for key in ("at", "seconds", "measured")}
            for start in state.starts
            if isinstance(start, dict)
        ],
        "boot_ignored": state.boot_ignored,
        # The boot delay its starts asked for, when its rule lets it follow them. 0 for none.
        "boot_learned": {
            "seconds": state.boot_learned,
            "start": state.boot_learned_from,
            "at": _iso(state.boot_learned_at),
        },
        # The kinds of its alerts somebody is on.
        "seen": {kind: _iso(at) for kind, at in state.seen.items()},
        # What waits for the end of Do not disturb, by the kind of the alert.
        "held": dict(state.held),
        # How far they are on their way to the second places: moments, and to how many it went. See escalation.py.
        "steps": {kind: _step(step) for kind, step in state.steps.items()},
        "rule_since": _iso(state.rule_since),
        "used_at": _iso(state.used_at),
        # How often people woke it from its rule in 4 weeks. Never when: that says something about them.
        "wakes": {"count": len(state.wakes.at), "ignored": state.wakes.ignored},
        # The counts for its reminders to charge it and to run it: moments, seconds, and yes or no.
        **{kind: count.saved() if (count := state.reminders.get(kind)) else None for kind in REMINDERS},
        # Since when it is off duty without a break, and what was answered to "do you still have it?".
        "forgotten": state.forgotten.saved(),
        # This time off duty, and what is known about the next start: moments, a level, and yes or no.
        "season": state.season.saved(),
        "season_start": {**state.season_start.saved(), "back": _iso(state.season_start.back)},
        # The nights its integration ran for a minute: moments, a count, and how many updates wait. Never which.
        "visited": {**state.visited.saved(), "updates": len(state.visited.updates)},
        # How many updates wait now, and whether Off Duty leaves its integration alone because one is being installed.
        "updates_now": len(state.updates_now),
        "installing": manager.updating.holds(state.entry_id),
        # How many outages are kept, and how many of them have a note. Never what it says.
        "diary": {"outages": len(state.diary.outages), "notes": state.diary.notes},
        "included_devices": len(manager.included(state)),
        "automations_off": len(manager.automations.held_by(state.device_id)),
    }
    if state.must_stay_on:
        about["must_stay_on"] = {
            "missing": state.missing,
            "unavailable_since": _iso(state.unavailable_since),
            "cause": _plain(state.cause.split("_")[0]) if state.cause else None,
            "switched_off": state.switched_off,
            "off_since": _iso(state.off_since),
            "switch_gone": state.switch_gone,
            "was_on": state.was_on,
            "turn_ons": [_iso(at) for at in state.turn_ons[-5:]],
            "turn_on_fails": state.turn_on_fails,
            "reload_tried": state.reload_tried,
            "reloaded_at": _iso(state.reloaded_at),
            "reload_step": _plain(state.reload_step),
            # What was done with its spare in this outage. Which one that is has a placeholder in the rule.
            "spare": {key: value for key, value in state.spare.saved().items() if key != "key"}
            if state.spare
            else None,
            "maintenance": {
                "since": _iso(state.maintenance_since),
                "until": _iso(state.maintenance_until),
                "until_back": state.maintenance_until_back,
            }
            if state.maintenance
            else None,
            "battery_low": state.battery_low,
            "battery": state.battery,
            "quiet": state.quiet,
            "last_heard": _iso(state.last_heard),
            "value_wrong": state.value_wrong,
            "value": state.value,
            "value_since": _iso(state.value_since),
            # Not what it says: that can be any text.
            "stuck": state.stuck,
            "stuck_since": _iso(state.stuck_since),
            # The numbers and the moments of the watch over its signal. See signal_watch.py.
            **({"signal": state.signal.saved()} if state.signal.looked or state.signal.since else {}),
        }
    return about


def _log(manager: OffDutyManager, alias: Aliases) -> list[dict[str, Any]]:
    """The last lines of the log: when, which device, and the code of what happened. Not the words."""
    lines = [line for line in manager.log[-LOG_LINES:] if isinstance(line, dict)]
    return [
        {
            "at": _plain(line.get("at")),
            "device_id": alias.id(line["device_id"]) if line.get("device_id") else None,
            "action": _plain(line.get("action")),
        }
        for line in lines
    ]


def _by(items: list[Any], what: Callable[[Any], Any]) -> dict[str, int]:
    found: dict[str, int] = {}
    for item in items:
        key = str(_plain(what(item)))
        found[key] = found.get(key, 0) + 1
    return dict(sorted(found.items()))


def _versions(hass: HomeAssistant, entry: OffDutyConfigEntry) -> dict[str, Any]:
    flow = HANDLERS.get(DOMAIN)
    try:
        version = str(async_get_loaded_integration(hass, DOMAIN).version)
    except Exception:  # noqa: BLE001 - only a version: the rest of the download matters more
        version = None
    return {
        "off_duty": version,
        # What this Off Duty writes, and what the rules and settings were last written as. See migrate.py.
        "store": f"{STORAGE_VERSION}.{STORAGE_MINOR_VERSION}",
        "options": f"{entry.version}.{entry.minor_version}",
        "options_known": f"{flow.VERSION}.{flow.MINOR_VERSION}" if flow else None,
    }


def _energy(manager: OffDutyManager) -> dict[str, Any]:
    """The energy that was not used this month, see energy.py: only figures, and why devices have none."""
    energy = manager.energy
    shown = energy.snapshot()
    return {
        "at": _iso(energy.at),
        "began": _plain(energy.began),
        "month": _plain(shown["month"]),
        "kwh": shown["kwh"],
        "devices": [
            {key: device[key] for key in ("kwh", "hours", "watts", "low", "off", "counted")}
            for device in shown["devices"][:200]
        ],
        "none": _by(shown["none"], lambda item: item["why"]),
        "kept_days": sum(len(record.get("days", {})) for record in energy.records.values()),
        "price": shown["price"] is not None,
    }


def _running(manager: OffDutyManager, alias: Aliases) -> dict[str, Any]:
    hass = manager.hass
    now = dt_util.utcnow()
    registry = dr.async_get(hass)
    scanner = manager.scanner
    states = list(manager.devices.values())
    holiday = manager.holiday
    return {
        "counts": counts(manager, now),
        "last_error": last_error(manager.log),
        "devices": [_device(manager, state, alias, registry) for state in states],
        "rule_kinds": _by(states, lambda s: s.rule.get(CONF_RULE)),
        "integrations": _by(states, lambda s: (_entry_of(hass, s) or {}).get("domain")),
        # The modes that are on, and since when. Which devices: under the settings.
        "modes_on": {alias.of("mode", mode_id): _iso(at) for mode_id, at in manager.modes.on.items()},
        # How many of those started by themselves, and how many absences and events had their turn. Never who is away.
        "modes_by_themselves": {
            "on": sum(one.by is not None for one in manager.auto_modes.all.values()),
            "done": sum(len(one.events_done) + one.away_done for one in manager.auto_modes.all.values()),
        },
        # What came of the last try to reach each other house. Not its name, its address or anything from there.
        "houses": [{key: house[key] for key in ("code", "status", "since")} for house in manager.houses.shown()],
        "pause": {
            "on": manager.paused,
            "since": _iso(manager.paused_since),
            "until": _iso(manager.paused_until),
        },
        "holiday": {
            "devices": len(manager.on_holiday),
            "chosen": len(manager.holiday_devices) if manager.holiday_devices is not None else None,
            # Started by itself ("away", "calendar") or not, and what holiday mode by itself remembers.
            "by": _plain(holiday.by),
            "since": _iso(holiday.since),
            "left": holiday.left,
            "away_since": _iso(holiday.away_since),
            "away_done": holiday.away_done,
            "away_who": len(holiday.away_who) if holiday.away_who is not None else None,
            "events_done": len(holiday.events_done),
            "event_next_done": holiday.event_next_done,
            "leaving": holiday.leaving,
            # It ended because somebody was on the way home: since when nobody arrived. Never who or where.
            "expected_since": _iso(holiday.expected),
            "early_done": holiday.early_done,
            # The holiday that is followed for the report, or the one whose report is still to come.
            "report": {
                "began": _iso(trip.began),
                "ended": _iso(trip.ended),
                "devices": len(trip.devices),
                "last": len(trip.last),
                "unwatched": trip.unwatched,
                "held": trip.held,
            }
            if (trip := manager.holiday_report.trip)
            else None,
        },
        # The apps that were dealt with for this time off duty. See apps.py.
        "apps": [
            {
                "app": alias.of("app", slug),
                "since": _iso(one.since),
                "ours": one.ours,
                "seen": one.seen,
                "tries": one.tries,
                "wanted": _iso(one.wanted),
            }
            for slug, one in manager.apps.records.items()
        ],
        "unloaded": [
            {
                "entry_id": alias.id(entry_id),
                "domain": target.domain if (target := hass.config_entries.async_get_entry(entry_id)) else None,
                "state": target.state.value if target else None,
                "since": _iso(about.get("since")),
                "setup_at": _iso(about.get("setup_at")),
                # When it really starts, which other devices it waits for, and since when it was held up.
                "starts_at": _iso(manager.order.shown(entry_id)[0]),
                "waits_for": [alias.id(device_id) for device_id in manager.order.shown(entry_id)[1]],
                "held_since": _iso(about["turn"].since) if about.get("turn") else None,
                "by_hand": bool(about.get("by_hand")),
            }
            for entry_id, about in unloaded_entries(hass).items()
        ],
        "causes": [
            {
                "kind": _plain(group.cause.kind),
                "devices": len(group.members),
                "behind": group.behind,
                "notified_at": _iso(group.notified_at),
                "over_at": _iso(group.over_at),
                "seen_at": _iso(group.seen_at),
                "held": _plain(group.held),
                "step": _step(group.step),
            }
            for group in manager.causes.values()
        ],
        # A power cut that is still to be told, and whether a message about one named devices. See power.py.
        "power": {
            "pending": manager.power.cut is not None,
            "proven": bool(manager.power.cut and manager.power.cut.proven),
            "boot_known": bool(manager.power.boot),
            "gone_before": len(manager.power.gone),
            "told_at": _iso(manager.power.told.at) if manager.power.told else None,
            "step": _step(manager.power.told.step) if manager.power.told else None,
        },
        # The forecast of the batteries: the last look, and how many are told or are to be told. See forecast.py.
        "forecast": {
            "looked": _iso(manager.forecast.looked),
            "told": len(manager.forecast.told),
            "waiting": len(manager.forecast.waiting),
        },
        "suggestions": {
            "on": scanner.enabled,
            "at": _iso(scanner.at),
            "took": scanner.took,
            "found": _by(scanner.items, lambda item: item.get("kind") if isinstance(item, dict) else None),
            "ignored": len(scanner.ignored),
            "ignored_tidy": len(scanner.ignored_tidy),
            # Integrations that are gone as a whole: only how many.
            "causes": len(scanner.causes),
            "ignored_causes": len(scanner.ignored_causes),
            # Of the devices with a rule: how many are away for the same season every year, and are not to be asked about.
            "seasons": sum(1 for state in manager.devices.values() if manager._season(state, dt_util.utcnow())),  # noqa: SLF001
            "ignored_seasons": len(scanner.ignored_seasons),
            # Of the devices that must stay on: how many get an alert about their power suggested, or did not want it.
            "power_checks": len(scanner.checks),
            "ignored_power_checks": len(scanner.ignored_checks),
            "failing_integrations": len(manager.failing.periods),
            "new": len(manager.new_devices.offered),
            "new_answered": len(manager.new_devices.answered),
            # Which integrations write to the log while their device is away: only how many.
            "noisy_counted": len(manager.noisy.records),
            "noisy": len(manager.noisy.items()),
            "noisy_ignored": len(manager.noisy.ignored),
        },
        "summary": {"on": manager.summary.enabled, "next": _iso(manager.summary.due_at)},
        "energy": _energy(manager),
        "timers": {
            "wait": _timers(manager._wait_timers, alias),  # noqa: SLF001
            "wake": _timers(manager._wake_timers, alias),  # noqa: SLF001
            "try": _timers(manager._try_timers, alias),  # noqa: SLF001
            "early": _timers(manager._early_timers, alias),  # noqa: SLF001
            "order": _timers(manager._order_timers, alias),  # noqa: SLF001
            "pause": _timers(manager._pause_timers, alias),  # noqa: SLF001
            "maintenance": _timers(manager._maintenance_timers, alias),  # noqa: SLF001
        },
        # The entities the rules read that say nothing, or are gone, and since when. See rule_health.py.
        "unseen_since": {alias.entity(entity): _iso(at) for entity, at in list(manager.unseen_since.items())[:50]},
        "gone_since": {alias.entity(entity): _iso(at) for entity, at in list(manager.gone_since.items())[:50]},
        "guide_seen": manager.guide_seen,
        # How many versions of how many rules are kept, and nothing of what is in them. See versions.py.
        "rule_versions": manager.history.counts,
        # How many days of how many devices are counted. See daily.py.
        "daily_totals": manager.daily.counts,
        "log_lines": len(manager.log),
        "log_size": LOG_SIZE,
        "log": _log(manager, alias),
    }


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: OffDutyConfigEntry) -> dict[str, Any]:
    alias = Aliases(hass)
    options = dict(entry.options)
    rules = options.get(CONF_DEVICES)
    groups = options.get(CONF_GROUPS)
    data: dict[str, Any] = {
        "versions": _versions(hass, entry),
        "state": entry.state.value,
        "settings": _settings(options, alias),
        # The rules as they are saved. A device that is watched has the same rule again under "devices",
        # with what Off Duty knows about it.
        "rules": len(rules) if isinstance(rules, dict) else 0,
        "group_rules": [redacted_rule(group, alias) for group in groups] if isinstance(groups, list) else [],
    }
    manager = getattr(entry, "runtime_data", None)
    if entry.state is ConfigEntryState.LOADED and manager is not None:
        data.update(_running(manager, alias))
    elif isinstance(rules, dict):
        # Off Duty is not running: only the rules, as they are saved.
        data["saved_rules"] = [{"id": alias.id(key), "rule": redacted_rule(rule, alias)} for key, rule in rules.items()]
    # How many different entities, hosts and so on were replaced by a number.
    data["replaced"] = alias.counts()
    return data
