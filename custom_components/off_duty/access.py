"""Who may look at the panel. The server decides this, never the panel.

An administrator may do everything. A user an administrator chose in Settings (the option `readers`, a list
of user ids) may look: the overview, the timeline and the log, and nothing that changes anything. Everybody
else gets nothing. Every command that changes something keeps `websocket_api.require_admin`; only the few
commands that are for looking use `require_read`. A test goes through every command Off Duty registers and
fails for one that is in neither list, so a new command is for administrators until somebody says otherwise.

The actions and the switches are another door: anybody who is logged in can use them, unless an administrator
chose otherwise (the option `admins_control`). Then `async_check_control` turns other users away, for all of
them but waking a device: a wall tablet with the dashboard card keeps that. Waking also turns on the switch an
administrator chose in the rule of that device, and starts the script chosen there for when it is back. Whoever
wakes cannot say which ones. The same goes for the script for when it goes off duty, for whoever may do that.

With one more option (`ask_to_wake`, off by default, only together with `admins_control`) waking is for administrators
as well: the action, the button entity and Assist. Other users ask for it instead, see asking.py.

A scan of an NFC tag is a way in of its own (`async_check_scan`): the user who scanned needs the same as for the action.
"""

from __future__ import annotations

import re
from collections.abc import Callable, Iterable
from functools import wraps
from typing import Any

from homeassistant.auth.models import User
from homeassistant.components import websocket_api
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError

from .charge import REMINDERS
from .const import (
    CONF_ABOVE,
    CONF_ADMINS_CONTROL,
    CONF_ASK_TO_WAKE,
    CONF_ATTRIBUTE,
    CONF_AUTOMATIONS,
    CONF_BATTERY_BELOW,
    CONF_BELOW,
    CONF_BOOT_DELAY,
    CONF_CHECKLIST,
    CONF_CONDITION,
    CONF_CONDITIONS,
    CONF_CYCLE,
    CONF_DAYS,
    CONF_END,
    CONF_END_OFFSET,
    CONF_ENTITY,
    CONF_FOLLOWED,
    CONF_HOST,
    CONF_HOURS,
    CONF_JOIN,
    CONF_MARK_ONLY,
    CONF_MINUTES,
    CONF_ON_DUTY,
    CONF_ON_FAIL,
    CONF_PERSON,
    CONF_PUBLIC_HOLIDAYS,
    CONF_QUIET_HOURS,
    CONF_READERS,
    CONF_ROOM,
    CONF_RULE,
    CONF_SECOND,
    CONF_SIGNAL_ENTITY,
    CONF_SPARE,
    CONF_START,
    CONF_START_OFFSET,
    CONF_STATE,
    CONF_STATES,
    CONF_STUCK_ENTITY,
    CONF_STUCK_HOURS,
    CONF_TEMPLATE,
    CONF_TRIAL_UNTIL,
    CONF_TRIES,
    CONF_TURN_ON,
    CONF_UNLESS,
    CONF_VALUE_ABOVE,
    CONF_VALUE_BELOW,
    CONF_VALUE_ENTITY,
    CONF_VALUE_MINUTES,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_WAITS,
    CONF_WATTS,
    CONF_WEEKS,
    CONF_WHOLE,
    CONF_WORD,
    CYCLE_FROM,
    CYCLE_OFF,
    CYCLE_ON,
    DOMAIN,
    NOTE_INSTALLING,
    RULE_ATTRIBUTE,
    RULE_MUST_STAY_ON,
    RULE_SCRIPTS,
    WAIT_FROM,
    WAIT_MINUTES,
    WAIT_TO,
)
from .rule_health import NO_CONDITION, shown_inputs

ADMIN = "admin"
READER = "reader"
# What the panel is told when somebody who was looking may not look any more.
NOBODY = "none"

# What somebody who may only look gets of what the panel shows: the devices and what they are doing. Named one
# by one, at every depth: something new in the snapshot, in a device or in any other part of it is for
# administrators until it is added here. A test holds the snapshot of a full house against these lists. The
# two numbers are in the texts of the overview ("Alerts after 5 min").
_FOR_READERS = ("boot_delay", "missing_minutes", "log_size")
_DEVICE = (
    "id",
    "name",
    "integration",
    "off_duty",
    "by_hand",
    "mode",
    "woken",
    "woken_until",
    "since",
    "held_since",
    "waiting_until",
    "unloaded",
    "setup_at",
    "waits_answer",
    "waits_for",
    "tries",
    "tries_of",
    "try_at",
    "note",
    "problem",
    "missing",
    "unavailable_since",
    "switched_off",
    "off_since",
    "reloading",
    "not_back",
    "expected_since",
    "paused_off",
    "automations_off",
    "battery_low",
    "battery",
    "quiet",
    "last_heard",
    "value_wrong",
    "value",
    "value_since",
    "stuck",
    "stuck_since",
    "signal_weak",
    "signal",
)
# Of the reminders to charge its battery and to run it: only one that is due.
_CHARGE = ("days", "due")
# Of what is planned once: when. There is nothing else in it, and *Set off* with its end is shown as well.
_PLANNED = ("start", "until")
# What a device says about why: written by Off Duty, and shown without the address of a rule that asks one.
_DEVICE_REASONS = ("reason", "waiting_reason", "paused_reason")
_HEALTH = ("key", "index", "entity", "since", "stuck", "shared")
_FROM = ("kind", "id", "name")
_MAINTENANCE = ("since", "until", "reminded", "until_back")
# Not its periods: those are for the rule editor.
_TRIAL = ("until", "over", "count", "seconds", "real", "unfit", "since")
_UPTIME = (
    "percent",
    "days_7",
    "outages_30",
    "outages_7",
    "downtime_30",
    "maintenance_30",
    "since",
    "today",
    "days",
)
_GROUP = ("kind", "id", "name", "devices")
_CAUSE = ("key", "kind", "name", "since", "behind", "devices", "back", "seen")
# The alerts somebody is on, by kind, and since when. Nobody is told who: Off Duty does not keep that.
_SEEN = ("missing", "not_back", "switched_off", "battery_low", "quiet", "value_wrong", "stuck", "signal_weak")
_WEEK = ("unloaded", "set_up", "failed", "cut_at")
_FIGURES = ("tries", "unloaded", "set_up", "since")
# With the price of a kWh: the card on the overview shows the money, so somebody who looks sees it anyway.
_ENERGY = ("month", "since", "at", "kwh", "price", "currency")
_ENERGY_DEVICE = ("id", "kwh", "hours", "watts", "low", "off", "counted")
_ENERGY_NONE = ("id", "why")
_PAUSE = ("on", "until", "count", "entity")
_HOLIDAY = ("devices", "until", "chosen")
# A mode is a switch in Home Assistant, so whoever may look sees its name there as well.
# Not `auto`: how it starts by itself names persons, a zone and a calendar, and `by` says that somebody is away.
_MODE = ("id", "name", "icon", "does", "entity", "on", "since", "devices")
# Of holiday mode by itself only what started the holiday that runs, and its calendar: the calendar is named
# in the line about a holiday that an event started. The word it looks for is not.
_HOLIDAY_AUTO = ("by", "since", "calendar")

# The lines of what is coming up. Not when a device that is lent out should be back: they read "Set by hand".
COMING_FOR_READERS = frozenset({"off", "on", "planned", "decides", "trial", "watched", "holiday"})

# What a rule may say to somebody who only looks: what the overview puts in words. A key that is not here is
# left out, so a new one is for administrators until it is added.
_RULE = (
    CONF_RULE,
    CONF_ENTITY,
    CONF_HOURS,
    CONF_ATTRIBUTE,
    CONF_STATE,
    CONF_STATES,
    CONF_WATTS,
    CONF_MINUTES,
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
    CONF_FOLLOWED,
    CONF_PERSON,
    CONF_ROOM,
    CONF_JOIN,
    CONF_SECOND,
    CONF_CONDITIONS,
    CONF_CONDITION,
    CONF_UNLESS,
    CONF_BOOT_DELAY,
    CONF_TRIES,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_TRIAL_UNTIL,
    CONF_WHOLE,
    CONF_MARK_ONLY,
    CONF_AUTOMATIONS,
    CONF_TURN_ON,
    CONF_ON_FAIL,
    CONF_BATTERY_BELOW,
    CONF_QUIET_HOURS,
    CONF_VALUE_ENTITY,
    CONF_VALUE_ABOVE,
    CONF_VALUE_BELOW,
    CONF_VALUE_MINUTES,
    CONF_STUCK_ENTITY,
    CONF_STUCK_HOURS,
)
# Not in that list on purpose: the switch a wake turns on (CONF_WAKE_SWITCH), also for an event (CONF_EVENT_SWITCH), its two scripts (RULE_SCRIPTS), its to-do list (CONF_CHECKLIST), how early an integration
# starts (CONF_START_EARLY), that its boot delay ends when it answers (CONF_BOOT_ANSWER) or grows by itself
# (CONF_BOOT_AUTO), that it is woken over the network (CONF_WAKE_LAN), which devices have to be back first (CONF_START_AFTER: the row says so while it waits), after how many days it asks to charge its battery (CONF_CHARGE) or to run it (CONF_EXERCISE), that its integration runs for a minute at night (CONF_KEEP_LOGIN, CONF_UPDATE_CHECK), that its alerts can wait
# (CONF_CAN_WAIT), and of a device that must stay on its spare (CONF_SPARE) and the sensor of its signal (CONF_SIGNAL_ENTITY). They are nothing the overview shows.
# Nor the texts somebody wrote about the device (RULE_TEXTS): those are private.
# Kept as a key and emptied: the text of a template (somebody may have written anything in one), the word a
# calendar rule looks for in the names of events, and the address a rule asks for an answer.
_RULE_EMPTIED = (CONF_TEMPLATE, CONF_WORD, CONF_HOST)

# The lines of the log whose reason somebody who only looks may read: the ones Off Duty writes itself, from
# its own texts and what the overview shows anyway (an entity, a person, a calendar, a label or a room by
# name). Every other line keeps its time, device and action, and loses its reason. So do the three that are
# left out on purpose, because their reason can be what another integration said when it failed (and for
# `notify_failed` where the alert was going): `notify_failed`, `unload_failed`, `turn_on_failed`. And the two about
# the scripts of a rule, because their reason names one: `script_started`, `script_failed`. For the same reason the two
# about its to-do list, `checklist_added` and `checklist_failed`, and
# the three about a spare: `spare_on`, `spare_was_on`, `spare_failed`. And `updates_read`: a version is a text of another
# integration. And the four about the app of a rule, which name it: `app_stopped`, `app_started`, `app_kept`,
# `app_failed`. And the four about a request to wake a device, which name users: `wake_asked`, `wake_allowed`,
# `wake_refused`, `wake_unanswered`. And `tag`: the name somebody gave a tag. A new kind of line is not here, so
# its reason is not shown until somebody decides.
LOG_REASONS = frozenset(
    {
        "off_duty",
        "on_duty",
        "unloaded",
        "set_up",
        "set_up_failed",
        "not_started",
        "not_waited",
        "signal_sent",
        "signal_failed",
        "boot_changed",
        "missing",
        "found",
        "not_back",
        "switched_off",
        "turned_on",
        "plug_reloaded",
        "alert_ended",
        "override_ended",
        "planned",
        "plan_ended",
        "plan_removed",
        "seen_again",
        "data_updated",
        "rule_added",
        "rule_changed",
        "rule_removed",
        "rule_updated",
        "wake_changed",
        "wake_ended",
        "trial_off",
        "trial_on",
        "trial_over",
        "trial_real",
        "paused",
        "resumed",
        "holiday_started",
        "holiday_ended",
        "holiday_report",
        "mode_on",
        "mode_off",
        "mode_started",
        "mode_ended",
        "cause",
        "cause_over",
        "maintenance_started",
        "maintenance_ended",
        "maintenance_reminder",
        "button",
        "seen",
        "seen_over",
        "sent_on",
        "charge_due",
        "charge_over",
        "exercise_due",
        "exercise_over",
        "season_check",
        "season_check_over",
        "login_kept",
        "login_expired",
        "visit_failed",
        "held_back",
        "power_cut",
        "battery_low",
        "battery_ok",
        "quiet",
        "heard_again",
        "value_wrong",
        "value_ok",
        "stuck",
        "stuck_ok",
        "signal_weak",
        "signal_ok",
        "automations_off",
        "automations_on",
        "automation_failed",
    }
)
# On a line of the log whose reason names something a reader may not know: see `log_for_reader`.
PRIVATE = "private"
_LOG_LINE = ("at", "device_id", "name", "action")

# "printer.local does not answer", alone or as one of the reasons of a rule with several conditions.
_HOST_SILENT = re.compile(r"(?:^|(?<= and ))\S+ does not answer(?=$| and )")
NO_HOST = "Its address does not answer"
# "media_player.x (source) is “TV”": what an attribute says is always written between these. See `rules._quoted`.
_ATTRIBUTE_SAYS = re.compile(r"(\([^()]+\) is )“[^”]*”")


@callback
def readers(hass: HomeAssistant) -> list[str]:
    """The ids of the users who may look. Read from the options, so it also holds while Off Duty reloads."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        found = entry.options.get(CONF_READERS)
        return [user for user in found if isinstance(user, str)] if isinstance(found, list) else []
    return []


@callback
def admins_control(hass: HomeAssistant) -> bool:
    """Whether only administrators may use the actions and switches. Everybody may, until one chose otherwise."""
    return any(entry.options.get(CONF_ADMINS_CONTROL, False) for entry in hass.config_entries.async_entries(DOMAIN))


async def async_check_control(hass: HomeAssistant, context: Context | None) -> None:
    """Refuse an action or a switch to a user who is no administrator, when only those may use them.

    An automation that runs by itself has no user and is never refused. A script that somebody starts runs
    as that user. A user who is not known any more is no administrator.
    """
    if not admins_control(hass) or context is None or context.user_id is None:
        return
    user = await hass.auth.async_get_user(context.user_id)
    if user is None or not user.is_admin:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="admins_only")


@callback
def asks_to_wake(hass: HomeAssistant) -> bool:
    """Whether a user who is no administrator asks for a wake instead of waking. Nobody does, until one chose that."""
    entries = hass.config_entries.async_entries(DOMAIN)
    return admins_control(hass) and any(entry.options.get(CONF_ASK_TO_WAKE, False) for entry in entries)


async def async_check_wake(hass: HomeAssistant, context: Context | None) -> None:
    """Refuse a wake to a user who has to ask for it. By the same rules as `async_check_control`."""
    if not asks_to_wake(hass):
        return
    try:
        await async_check_control(hass, context)
    except ServiceValidationError as err:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="ask_to_wake") from err


async def async_check_scan(hass: HomeAssistant, context: Context, wake: bool) -> None:
    """Refuse the scan of a tag to a user who may not do what it does. See tags.py.

    A scan without a user came from a reader or from an automation. Who held the tag nobody knows, so unlike an action
    of an automation it is refused as soon as not everybody may control Off Duty, also when it would only wake a device.
    """
    if context.user_id is None:
        allowed = not admins_control(hass)
    else:
        user = await hass.auth.async_get_user(context.user_id)
        allowed = user is not None and user.is_active
    if not allowed:
        raise ServiceValidationError(translation_domain=DOMAIN, translation_key="admins_only")
    await (async_check_wake if wake else async_check_control)(hass, context)


@callback
def role(hass: HomeAssistant, user: User | None) -> str | None:
    """What a user is to Off Duty: an administrator, somebody who may look, or nobody (None)."""
    if user is None or not user.is_active:
        return None
    if user.is_admin:
        return ADMIN
    return READER if user.id in readers(hass) else None


@callback
def may_read(hass: HomeAssistant, connection: websocket_api.ActiveConnection) -> bool:
    return role(hass, connection.user) is not None


def require_read(func: Callable[..., None]) -> Callable[..., None]:
    """For a command that only shows something: for administrators and for the users who may look.

    Anybody else gets the answer `unauthorized`, as from a command for administrators. It is sent, not
    raised: Home Assistant writes an error in its log for every one that is raised, and while somebody may
    look the sidebar entry is there for every user, so a user who was not chosen opening it is nothing wrong.
    """

    @wraps(func)
    def with_reader(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        if not may_read(hass, connection):
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized")
            return
        func(hass, connection, msg)

    return with_reader


def _named(found: Any, keys: Iterable[str]) -> dict[str, Any] | None:
    """The named keys of a part of the snapshot, and nothing else of it. None for a part that is not there."""
    return {key: found[key] for key in keys if key in found} if isinstance(found, dict) else None


def _each(found: Any, keys: Iterable[str]) -> list[dict[str, Any]]:
    return [{key: item[key] for key in keys if key in item} for item in found or [] if isinstance(item, dict)]


def _rule(rule: Any) -> Any:
    """A rule as somebody who only looks gets it: its named keys, and three of them emptied."""
    if isinstance(rule, list):
        return [_rule(item) for item in rule]
    if not isinstance(rule, dict):
        return rule
    out: dict[str, Any] = {}
    for key, value in rule.items():
        if key in _RULE_EMPTIED:
            out[key] = ""
        elif key in (CONF_SECOND, CONF_CONDITIONS, CONF_CONDITION, CONF_UNLESS):
            out[key] = _rule(value)
        elif key == CONF_CYCLE:
            out[key] = _named(value, (CYCLE_ON, CYCLE_OFF, CYCLE_FROM))
        elif key == CONF_WAITS:
            out[key] = _each(value, (WAIT_FROM, WAIT_TO, WAIT_MINUTES))
        elif key in _RULE:
            out[key] = value
    if rule.get(CONF_RULE) == RULE_ATTRIBUTE and (CONF_STATE in out or CONF_STATES in out):
        # An attribute can say something private: which one is told, not what the rule waits for.
        out.pop(CONF_STATES, None)
        out[CONF_STATE] = ""
    return out


def _reason(text: Any) -> str:
    """A reason Off Duty wrote, without the address of a rule that asks one for an answer or what an attribute says."""
    return _ATTRIBUTE_SAYS.sub(r"\1…", _HOST_SILENT.sub(NO_HOST, text)) if isinstance(text, str) else ""


def _health(device: dict[str, Any]) -> list[dict[str, Any]]:
    """What is wrong with the rule of a device, without what is about its scripts, its spare, its to-do list or its
    signal: those are not shown.
    """
    rule = device.get("rule") or {}
    hidden = {rule[key] for key in (*RULE_SCRIPTS, CONF_SPARE, CONF_CHECKLIST, CONF_SIGNAL_ENTITY) if rule.get(key)}
    if rule.get("rule") == RULE_MUST_STAY_ON:
        # A spare or a signal that is watched for something else as well is told of.
        hidden -= shown_inputs(rule)
    found = device.get("health") or []
    return _each([p for p in found if p.get("index") != NO_CONDITION or p.get("entity") not in hidden], _HEALTH)


def _device(device: dict[str, Any]) -> dict[str, Any]:
    trial = _named(device.get("trial"), _TRIAL)
    return {
        **{key: device[key] for key in _DEVICE if key in device},
        **{key: _reason(device.get(key)) for key in _DEVICE_REASONS},
        "rule": _rule(device.get("rule")),
        "health": _health(device),
        "from": _named(device.get("from"), _FROM),
        "maintenance": _named(device.get("maintenance"), _MAINTENANCE),
        "seen": _named(device.get("seen"), _SEEN) or {},
        "trial": trial and {**trial, "periods": []},
        "uptime": _named(device.get("uptime"), _UPTIME),
        "planned": _each(device.get("planned"), _PLANNED),
        **{
            kind: _named(count, _CHARGE) if (count := device.get(kind)) and count.get("due") else None
            for kind in REMINDERS
        },
        # A longer boot delay and a rule nobody needs are suggestions: things to decide.
        "boot": None,
        "boot_auto": None,
        "unused": None,
        "forgotten": None,
        # When people wake it is for administrators, and so is another rule.
        "better": None,
        "season": None,
        "power_check": None,
        # What needs a look before it is back is for who can do something about it.
        "season_start": None,
        "sign_in": False,
        "updates": [],
        "updates_at": None,
        "updates_now": [],
        "note": "" if device.get("note") == NOTE_INSTALLING else device.get("note"),
        # Who asked to wake it. Whoever asked gets their own requests in another way: see asking.py.
        "asked": None,
        # To whom a device is lent and until when: they read "Set by hand".
        "lent": None,
        # What somebody wrote about its outages.
        "diary": None,
        # Which tag does what is a setting.
        "tags": [],
        # What its rule was before is for who may change it.
        "earlier": 0,
    }


def _energy(energy: Any) -> dict[str, Any] | None:
    if not isinstance(energy, dict):
        return None
    return {
        **{key: energy[key] for key in _ENERGY if key in energy},
        "devices": _each(energy.get("devices"), _ENERGY_DEVICE),
        "none": _each(energy.get("none"), _ENERGY_NONE),
    }


def _group(group: dict[str, Any]) -> dict[str, Any]:
    return {
        **{key: group[key] for key in _GROUP if key in group},
        "rule": _rule(group.get("rule")),
        "health": _each(group.get("health"), _HEALTH),
        "earlier": 0,
    }


@callback
def _may_be_reader(user: User | None) -> bool:
    """A user who can be shown the panel as somebody who only looks: there, active, and no administrator
    (who sees everything as it is) and none that Home Assistant made for itself."""
    return user is not None and user.is_active and not user.is_admin and not user.system_generated


async def async_may_be_readers(hass: HomeAssistant, chosen: Iterable[str]) -> list[str]:
    """The users of a list that can be readers, in its order."""
    users = {user.id: user for user in await hass.auth.async_get_users()}
    return [user_id for user_id in chosen if _may_be_reader(users.get(user_id))]


async def async_any_reader(hass: HomeAssistant) -> bool:
    """Whether a user of the list can look now. One that was deleted, was made inactive or became an
    administrator is no reason to show the sidebar entry to everybody."""
    return bool(await async_may_be_readers(hass, readers(hass)))


async def async_clean_readers(hass: HomeAssistant, entry: Any) -> bool:
    """Take the users who cannot be readers any more off the saved list. True when that changed it.

    A user who was deleted or made inactive, and one who became an administrator: Settings shows that one as
    "Everything", so the choice "Can look" must not come back by itself on the day they are an ordinary user
    again. Somebody has to choose them again.
    """
    found = entry.options.get(CONF_READERS)
    if not isinstance(found, list):
        return False
    chosen = [user for user in found if isinstance(user, str)]
    kept = await async_may_be_readers(hass, chosen)
    # The options are read again: something else may have saved while the users were looked up.
    if kept == chosen or entry.options.get(CONF_READERS) != found:
        return False
    hass.config_entries.async_update_entry(entry, options={**entry.options, CONF_READERS: kept})
    return True


def log_for_reader(log: Iterable[Any]) -> list[dict[str, Any]]:
    """The log for somebody who only looks: every line, and the reason only of the kinds in LOG_REASONS.

    Done when it is read, so lines that were written before this was decided are covered too. A line that is
    marked private keeps its reason for administrators, whatever its kind.
    """
    return [
        {
            **{key: line.get(key) for key in _LOG_LINE},
            **({"again": True} if line.get("again") is True else {}),
            "reason": _reason(line.get("reason"))
            if line.get("action") in LOG_REASONS and not line.get(PRIVATE)
            else "",
        }
        for line in log
        if isinstance(line, dict)
    ]


def for_reader(snapshot: dict[str, Any]) -> dict[str, Any]:
    """What the panel shows, for somebody who may only look.

    Without the settings, where alerts go, who else may look, the suggestions (those are things to decide)
    and the first time guide. Every part is put together from named keys, never copied whole.
    """
    return {
        **{key: snapshot[key] for key in _FOR_READERS if key in snapshot},
        "devices": [_device(device) for device in snapshot.get("devices") or []],
        "groups": [_group(group) for group in snapshot.get("groups") or []],
        "causes": _each(snapshot.get("causes"), _CAUSE),
        "week": _named(snapshot.get("week"), _WEEK),
        "figures": _named(snapshot.get("figures"), _FIGURES),
        "energy": _energy(snapshot.get("energy")),
        "pause": _named(snapshot.get("pause"), _PAUSE),
        "holiday": _named(snapshot.get("holiday"), _HOLIDAY),
        "modes": _each(snapshot.get("modes"), _MODE),
        "holiday_auto": {key: (snapshot.get("holiday_auto") or {}).get(key) for key in _HOLIDAY_AUTO},
        "suggestions": {"enabled": False, "at": None, "ignored": 0, "items": []},
        "guide": False,
        "role": READER,
    }
