"""WebSocket commands for the panel. For administrators, but for the three that only show something: the
users an administrator chose may call those too. See access.py."""

from __future__ import annotations

from datetime import timedelta
from math import isfinite
from typing import Any
from uuid import uuid4

import voluptuous as vol
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util

from . import from_sentence, houses, leaving, sample, season_start, watchdog
from .access import (
    ADMIN,
    COMING_FOR_READERS,
    NOBODY,
    async_may_be_readers,
    for_reader,
    log_for_reader,
    require_read,
    role,
)
from .alerts import SEEN_KINDS
from .apps import REFUSED_APPS, async_choices, async_refused
from .asking import NOT_NEEDED, NOT_OFF, OPEN, TOO_MANY, UNKNOWN, CannotAsk, asking
from .auto_modes import MODE_ZONE_GONE, refused_auto, wanted_auto
from .automations import refused_automation, wanted_of
from .buttons import ASK_NO, ASK_RULE, ASK_WHILE
from .charge import CHARGE, REMINDERS
from .coming import KINDS
from .const import (
    ATTR_DEVICE_ID,
    ATTR_MINUTES,
    ATTR_START,
    ATTR_UNTIL,
    ATTR_UNTIL_SEEN,
    ATTR_UNTIL_TIME,
    AUTOMATION_DISABLED,
    AUTOMATION_DOMAIN,
    AUTOMATION_GONE,
    AWAY_GONE,
    AWAY_NOBODY,
    AWAY_OWN_TRACKER,
    AWAY_UNTRACKED,
    CALENDAR_DOMAIN,
    CALENDAR_GONE,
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
    CONF_EXERCISE_TEXT,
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
    CONF_NOTE,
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
    CONF_STORED_AT,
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
    EXCEPTIONS,
    FOLLOW_GONE,
    FOLLOW_LOOP,
    FOLLOW_MUST_STAY_ON,
    FOLLOW_SELF,
    GONE_DEVICE,
    GONE_LOOP,
    GONE_NOTHING,
    GONE_OWN,
    GONE_SELF,
    HOST_INVALID,
    HOST_OUTSIDE,
    JOIN_AND,
    JOIN_OR,
    MAX_ACCEPTED,
    MAX_ATTRIBUTE_LENGTH,
    MAX_AUTOMATIONS,
    MAX_AWAY_MINUTES,
    MAX_BATTERY_BELOW,
    MAX_CHARGE_DAYS,
    MAX_CHECKLIST,
    MAX_CHECKLIST_LINE,
    MAX_CONDITIONS,
    MAX_ENERGY_PRICE,
    MAX_ESCALATE_MINUTES,
    MAX_EXCEPTIONS,
    MAX_EXERCISE_TEXT_LENGTH,
    MAX_GONE_MINUTES,
    MAX_HOLIDAY_DEVICES,
    MAX_HOLIDAY_HOURS,
    MAX_HOLIDAY_NEAR,
    MAX_HOLIDAY_PERSONS,
    MAX_HOST_LENGTH,
    MAX_IDLE_HOURS,
    MAX_KEEP_LOGIN,
    MAX_NO_ANSWER_MINUTES,
    MAX_NOTE_LENGTH,
    MAX_NUMBER_MINUTES,
    MAX_QUIET_HOURS,
    MAX_READERS,
    MAX_ROOM_LENGTH,
    MAX_ROOM_MINUTES,
    MAX_SAVED,
    MAX_STAGGER,
    MAX_START_AFTER,
    MAX_START_EARLY,
    MAX_STATES,
    MAX_STORED_AT_LENGTH,
    MAX_STUCK_HOURS,
    MAX_SUN_BELOW,
    MAX_SUN_OFFSET,
    MAX_TEMPLATE_LENGTH,
    MAX_TRIAL_DAYS,
    MAX_TRIES,
    MAX_VALUE_MINUTES,
    MAX_WAIT,
    MAX_WAITS,
    MAX_WORD_LENGTH,
    MIN_CHARGE_DAYS,
    MIN_ESCALATE_MINUTES,
    MIN_HOLIDAY_HOURS,
    MIN_HOLIDAY_NEAR,
    MIN_IDLE_HOURS,
    MIN_KEEP_LOGIN,
    MIN_SUN_BELOW,
    NO_BATTERY,
    NO_LAST_SEEN,
    NO_SIGNAL,
    NOT_SUGGESTED,
    NUMBER_DOMAINS,
    ON_FAIL_ALERT,
    ON_FAIL_RELOAD,
    ORDER_GONE,
    ORDER_LOOP,
    ORDER_TOGETHER,
    PERSON_DOMAIN,
    PUBLIC_AS_SUNDAY,
    PUBLIC_SKIP,
    ROOM_GONE,
    ROOM_NO_SENSOR,
    ROOM_OWN_SENSOR,
    RULE_ATTRIBUTE,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_CHECKLISTS,
    RULE_COMBINED,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_NO_ANSWER,
    RULE_NOT,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SAVED,
    RULE_SCRIPTS,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TEXTS,
    RULE_TIMES,
    RULE_UNLESS,
    RULE_WEEKS,
    SAVABLE,
    SAVED_CHANGED,
    SAVED_GONE,
    SAVED_NAME,
    SAVED_NOT_HERE,
    SAVED_TOO_MANY,
    SAVED_USED,
    SCRIPT_DOMAIN,
    SEVERAL_GROUP_RULE,
    SEVERAL_NO_BOOT_DELAY,
    SEVERAL_NOT_WATCHED,
    SIGNAL_DISABLED,
    SIGNAL_NO_STATISTICS,
    SIGNAL_UPDATE,
    SWITCH_DOMAINS,
    TEMPLATE_ALL_STATES,
    TEMPLATE_ERROR,
    TEMPLATE_NOTHING,
    TEMPLATE_OFF_DUTY_ENTITY,
    TEMPLATE_OWN_DOMAIN,
    TEMPLATE_OWN_ENTITY,
    TEMPLATE_SLOW,
    TIDY_CHANGED,
    TODO_DOMAIN,
    TURN_ON_AFTER_OUTAGE,
    TURN_ON_ALWAYS,
    TURNABLE,
    UNDO_CHANGED,
    UNDO_DEVICE_GONE,
    UNDO_GONE,
    UNDO_OTHER_RULE,
    VERSION_CHANGED,
    VERSION_GONE,
    VERSION_MISSING,
    VERSION_UNKNOWN,
    WAIT_FROM,
    WAIT_MINUTES,
    WAIT_TO,
    WEEKDAYS,
    WEEKS_EVEN,
    WEEKS_ODD,
)
from .daily import SPANS
from .devices import device_name, plug_entry, refused_away, refused_calendar, refused_entity
from .diary import MAX_NOTE, beside_log
from .groups import choices, members, name_of, rule_of, with_group
from .groups import target as target_of
from .health import battery, quiet_problem
from .holidays import HOLIDAY_CALENDAR_GONE, HOLIDAY_CALENDAR_OWN, HOLIDAY_PERSON_GONE, refused_holiday
from .idle import IdleTrack, count_for, use_shown
from .internet import INTERNET_CLOUD, INTERNET_GONE, INTERNET_KIND, INTERNET_UNLOADS, refused_internet
from .loans import MAX_NAME, fits
from .manager import OffDutyManager, wake_end
from .modes import AUTO as MODE_AUTO
from .modes import FIELDS as MODE_FIELDS
from .modes import MAX_MODES, MODE_NAME, MODE_NO_DEVICES, MODE_TOO_MANY
from .modes import refused as refused_mode
from .modes import saved as saved_modes
from .new_devices import MOST as MOST_NEW
from .past import PastError, async_test
from .pings import clean_host, refused_host
from .planned_off import (
    PLAN_END_FIRST,
    PLAN_MUST_STAY_ON,
    PLAN_NONE,
    PLAN_OVERLAP,
    PLAN_PAST,
    PLAN_TOO_FAR,
    PLAN_TOO_MANY,
    moment,
)
from .public_holidays import PUBLIC_GONE, PUBLIC_OWN, PUBLIC_SENSOR, PUBLIC_WORKDAYS, refused_source
from .reached import refused_others
from .rooms import RoomTrack, count_for_room, refused_room, room_shown
from .rules import (
    UNSEEN,
    ahead,
    ahead_days,
    conditions,
    each_once,
    events_of,
    everything,
    exceptions,
    known_ahead,
    parse_clock,
    parse_cycle,
    parse_month_day,
    saved_in,
    states_of,
    stored,
    too_much,
    with_waits,
    without_power,
)
from .saved_conditions import NAME as SAVED_NAMES
from .saved_conditions import bare_options, broken_in, can_turn, contents, fill, put_back
from .saved_conditions import refused as refused_saved
from .saved_conditions import saved as saved_conditions
from .signal_watch import refused_signal
from .spare import SPARE_OWN, SPARE_PLUG, SPARE_SAME, SPARE_UNLOADS, refused_spare
from .start_order import first_of, refused_order
from .summary import unloaded_again
from .sun import sun_events
from .tags import DOES as TAG_DOES
from .tags import MAX_EACH as MAX_TAGS
from .tags import TAG_GONE, TAG_MUST_STAY_ON, TAG_TAKEN, TAG_TOO_MANY, pruned
from .tags import known as known_tags
from .tags import put_back as put_back_tags
from .tags import refused as refused_tag
from .tags import saved as saved_tags
from .templates import Answer, async_check, preview, refused_template
from .twins import MOST as MOST_TWINS
from .twins import rule as twin_rule
from .twins import twins_of
from .undo import (
    by_hand,
    forget,
    kept,
    remember_device,
    remember_devices,
    remember_group,
    remember_mode,
    remember_saved,
)
from .versions import history
from .weak_spots import weak_spots
from .why_not import WhyNot


def _month_day(value: Any) -> str:
    try:
        parse_month_day(value)
    except ValueError as err:
        raise vol.Invalid(str(err)) from err
    return str(value).strip()


def _clock(value: Any) -> str:
    try:
        return parse_clock(value).strftime("%H:%M")
    except ValueError as err:
        raise vol.Invalid(str(err)) from err


def _wanted_state(value: Any) -> str:
    """A state to wait for. While an entity is unavailable or unknown, the last answer stands."""
    text = cv.string(value).strip()
    if not text or text.casefold() in UNSEEN:
        raise vol.Invalid("not a state a rule can wait for")
    return text


_REFUSED = {
    **REFUSED_APPS,
    "own_entity": "That entity belongs to the integration Off Duty would unload, "
    "so it could never bring the device back.",
    "off_duty_entity": "That entity is Off Duty's own, so the rule could end up waiting for itself.",
    FOLLOW_SELF: "A device cannot follow itself.",
    FOLLOW_GONE: "That device is not watched by Off Duty, so there is nothing to follow.",
    FOLLOW_MUST_STAY_ON: "That device must stay on, so it is never off duty.",
    FOLLOW_LOOP: "That device follows this one, so the two would wait for each other.",
    ORDER_GONE: "That device is not watched by Off Duty, so nobody can say when it is back.",
    ORDER_TOGETHER: "That device starts together with this one: they share an integration.",
    ORDER_LOOP: "That device waits for this one, so the two would wait for each other.",
    AWAY_GONE: "That person is not in Home Assistant any more.",
    AWAY_UNTRACKED: "Home Assistant cannot tell where that person is: the person has no device tracker.",
    AWAY_NOBODY: "Home Assistant cannot tell where anybody is: no person has a device tracker.",
    AWAY_OWN_TRACKER: "The integration Off Duty would unload says where that person is, "
    "so nobody would be seen to come home.",
    CALENDAR_GONE: "That calendar is not in Home Assistant.",
    ROOM_GONE: "That room is not in Home Assistant.",
    ROOM_NO_SENSOR: "That room has no presence or motion sensor, so nobody can say that it is empty.",
    ROOM_OWN_SENSOR: "The only presence and motion sensors in that room go away with this device, "
    "so nobody would be seen to come in.",
    GONE_SELF: "A device cannot wait for itself to be gone.",
    GONE_LOOP: "The rule of that device waits for this one, so the two would wait for each other.",
    GONE_DEVICE: "That device is not in Home Assistant.",
    GONE_NOTHING: "Nothing in Home Assistant says whether that device is there.",
    GONE_OWN: "Only the integration Off Duty would unload says whether that device is there, "
    "so nobody would see it come back.",
    HOLIDAY_CALENDAR_GONE: "That calendar is not in Home Assistant.",
    HOLIDAY_CALENDAR_OWN: "That is Off Duty's own calendar: it shows what Off Duty does.",
    PUBLIC_GONE: "That entity is not in Home Assistant.",
    PUBLIC_OWN: "That is Off Duty's own calendar: it shows what Off Duty does.",
    PUBLIC_WORKDAYS: "That calendar shows the days that are worked, not the public holidays. "
    "Choose the Workday sensor instead.",
    PUBLIC_SENSOR: "Choose a Workday sensor that is about today and does not count holidays as workdays.",
    INTERNET_GONE: "That entity is not in Home Assistant.",
    INTERNET_KIND: "Choose a sensor that is on while there is a connection.",
    INTERNET_CLOUD: "That sensor needs the internet itself, so it could never say that it is down.",
    INTERNET_UNLOADS: "Off Duty may unload the integration of that sensor. Then nobody would say that it is down.",
    HOLIDAY_PERSON_GONE: "One of those persons is not in Home Assistant any more.",
    NO_BATTERY: "This device has no battery sensor, so Off Duty cannot watch its battery.",
    NO_LAST_SEEN: "Home Assistant only hears from this device when a value changes, "
    "so Off Duty needs its Last seen sensor, and that is not there or not enabled.",
    NO_SIGNAL: "That is not a sensor of this device that says how strong its signal is.",
    SIGNAL_DISABLED: "The signal sensor of this device is disabled. Enable it in Home Assistant first.",
    SIGNAL_NO_STATISTICS: "Home Assistant keeps no statistics of the signal sensor of this device.",
    HOST_INVALID: "Enter an address or a name of your own network, for example 192.168.1.40 or printer.local.",
    HOST_OUTSIDE: "That address is not in your own network. Off Duty only asks devices at home.",
    # {entity} and {error} are filled in by the panel, from what is sent along.
    TEMPLATE_ERROR: "Your template does not work: {error}",
    TEMPLATE_OWN_ENTITY: "Your template reads {entity}, which belongs to the integration Off Duty would unload, "
    "so it could never bring the device back.",
    TEMPLATE_OFF_DUTY_ENTITY: "Your template reads {entity}, which is Off Duty's own, "
    "so the rule could end up waiting for itself.",
    TEMPLATE_OWN_DOMAIN: "Your template reads every {entity} entity, and the integration Off Duty would unload "
    "has one of those. Name the entities it needs instead.",
    TEMPLATE_ALL_STATES: "Your template reads every entity in Home Assistant, so it would be worked out again "
    "on every change in the house. Name the entities it needs instead.",
    TEMPLATE_NOTHING: "Your template reads no entity and no clock, so its answer would never change.",
    TEMPLATE_SLOW: "Your template takes too long to work out.",
    AUTOMATION_GONE: "{entity} is not in Home Assistant, so Off Duty cannot switch it off.",
    AUTOMATION_DISABLED: "{entity} is disabled in Home Assistant, so there is nothing to switch off.",
    UNDO_GONE: "That can no longer be undone.",
    UNDO_CHANGED: "A rule or a setting was changed since, so nothing was put back.",
    MODE_ZONE_GONE: "That zone is not in Home Assistant.",
    MODE_NAME: "There is a mode with that name already. Choose another name.",
    MODE_NO_DEVICES: "Choose at least one device.",
    MODE_TOO_MANY: f"There can be {MAX_MODES} modes. Delete one first.",
    SAVED_GONE: "The saved condition of this rule is not there any more. Choose another condition.",
    SAVED_NOT_HERE: "An empty room or an access point cannot be turned round or be an exception.",
    SAVED_NAME: "There is a saved condition with that name already. Choose another name.",
    SAVED_TOO_MANY: f"There can be {MAX_SAVED} saved conditions. Delete one first.",
    SAVED_USED: "It is used, so it was not deleted. Take it out of these rules first: {names}",
    SAVED_CHANGED: "Something changed in the meantime, so nothing was saved. Try again.",
    UNDO_OTHER_RULE: "There is another rule in its place now, so nothing was changed.",
    UNDO_DEVICE_GONE: "That device is not in Home Assistant any more, so nothing was changed.",
    VERSION_GONE: "This earlier rule is not kept any more.",
    TIDY_CHANGED: "Something changed in the meantime, so nothing was saved. Look at the suggestion again.",
    VERSION_CHANGED: "The rule was changed in the meantime, so nothing was saved. Look at the earlier rules again.",
    VERSION_UNKNOWN: "This version of Off Duty does not know that rule, so it cannot be used again.",
    VERSION_MISSING: "That rule uses {entity}, which is not in Home Assistant any more. Nothing was changed.",
    TAG_GONE: "This tag is not in Home Assistant any more.",
    TAG_TOO_MANY: f"A device can have {MAX_TAGS} tags. Remove one first.",
    TAG_MUST_STAY_ON: "This device must stay on, so a tag can do nothing for it.",
    # {name} is filled in by the panel, from what is sent along.
    TAG_TAKEN: "That tag already does something for {name}. Remove it there first.",
    SEVERAL_NOT_WATCHED: "{name} has no rule, so nothing was changed.",
    SEVERAL_GROUP_RULE: "{name} has the rule of a label or a room and none of its own, so nothing was changed.",
    SEVERAL_NO_BOOT_DELAY: "{name} must stay on, so it has no boot delay. Nothing was changed.",
    NOT_SUGGESTED: "{name} is not suggested with a rule any more, so nothing was saved.",
    PLAN_MUST_STAY_ON: "{name} must stay on, so it is never off duty. Nothing was planned.",
    PLAN_END_FIRST: "The end has to be after the start.",
    PLAN_PAST: "That time has passed. Choose a later one.",
    PLAN_TOO_FAR: "Choose an end within the next 2 years.",
    PLAN_OVERLAP: "{name} is planned to be off duty then already.",
    PLAN_TOO_MANY: "{name} has 5 planned times already. Remove one first.",
    PLAN_NONE: "Nothing is planned for then.",
    SPARE_OWN: "That is a switch of Off Duty itself, so it cannot be a spare.",
    SPARE_PLUG: "That is the switch of the device itself. Choose another one as its spare.",
    SPARE_SAME: "That switch belongs to the device itself or to its integration, so it may be gone at the same time. "
    "Choose another one as its spare.",
    SPARE_UNLOADS: "Off Duty may unload the integration of that switch, so it may not be there when it is needed. "
    "Choose another one as the spare.",
    **from_sentence.SAID,
    **watchdog.SAID,
    **houses.SAID,
}

_HOST = vol.All(cv.string, clean_host, vol.Length(min=1, max=MAX_HOST_LENGTH))

_TEMPLATE = vol.All(cv.string, vol.Strip, vol.Length(min=1, max=MAX_TEMPLATE_LENGTH))

_SUN_OFFSET = vol.All(vol.Coerce(int), vol.Range(min=-MAX_SUN_OFFSET, max=MAX_SUN_OFFSET))


def _one_way_for_the_sun(rule: dict[str, Any]) -> dict[str, Any]:
    """The sun rule counts from sunset and sunrise, or looks at the height of the sun: not both."""
    for condition in everything(rule):
        if CONF_BELOW in condition and (CONF_START_OFFSET in condition or CONF_END_OFFSET in condition):
            raise vol.Invalid("use the minutes or the height of the sun, not both")
    return rule


def _limit(value: Any) -> float:
    """A limit, of a number rule or for the value of a must-stay-on device: any number there is."""
    if isinstance(value, bool):
        raise vol.Invalid("not a number")
    try:
        number = float(value)
    except (TypeError, ValueError, OverflowError) as err:
        raise vol.Invalid("not a number") from err
    if not isfinite(number):
        raise vol.Invalid("not a number")
    return number or 0.0  # -0.0 is 0


def _one_limit(rule: dict[str, Any]) -> dict[str, Any]:
    """A number rule has a number to stay under or one to stay over: not both, and not neither."""
    for condition in everything(rule):
        if condition[CONF_RULE] == RULE_NUMBER and (CONF_ABOVE in condition) == (CONF_BELOW in condition):
            raise vol.Invalid("use above or below, one of the two")
    return rule


def _cycle(value: Any) -> dict[str, Any]:
    """So many days on and so many off, from a day."""
    try:
        on, off, first = parse_cycle(value)
    except ValueError as err:
        raise vol.Invalid(str(err)) from err
    return {CYCLE_ON: on, CYCLE_OFF: off, CYCLE_FROM: first.isoformat()}


def _one_pattern(rule: dict[str, Any]) -> dict[str, Any]:
    """Times that are not the same every week say how: in odd or even weeks or by a pattern of days, not both, and
    what they do on a public holiday."""
    if any(condition[CONF_RULE] == RULE_WEEKS for condition in (*conditions(rule), *exceptions(rule))):
        raise vol.Invalid("use weeks or cycle, one of the two, or public_holidays")
    return rule


def _one_or_several_states(rule: dict[str, Any]) -> dict[str, Any]:
    """An entity rule has one state or a list of them: not both, not neither, and none of them twice.

    An idle rule can do without: then every change of its entity is use.
    """
    for condition in everything(rule):
        if condition[CONF_RULE] not in (RULE_ENTITY, RULE_IDLE):
            continue
        if condition[CONF_RULE] == RULE_ENTITY and (CONF_STATE in condition) == (CONF_STATES in condition):
            raise vol.Invalid("use state or states, one of the two")
        wanted = states_of(condition)
        if len({state.casefold() for state in wanted}) != len(wanted):
            raise vol.Invalid("a state is in the list twice")
    return rule


def _one_kind_of_attribute(rule: dict[str, Any]) -> dict[str, Any]:
    """What an attribute is held against is a text or a limit. The minutes belong to a limit."""
    for condition in everything(rule):
        numbers = condition[CONF_RULE] == RULE_NUMBER
        wrong = (CONF_STATE, CONF_STATES) if numbers else (CONF_MINUTES,)
        if CONF_ATTRIBUTE in condition and any(key in condition for key in wrong):
            raise vol.Invalid("an attribute has a state or a limit, not both")
    return rule


_BOOT_DELAY = vol.All(vol.Coerce(int), vol.Range(min=0, max=900))
# How many times an integration that does not start is set up, the first try included.
_TRIES = vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_TRIES))
_MISSING_MINUTES = vol.All(vol.Coerce(float), vol.Range(min=1, max=1440))


# What a rule can look at, and the settings that takes.
_CONDITIONS: dict[str, dict] = {
    RULE_PLUG_OFF: {vol.Required(CONF_ENTITY): cv.entity_id},
    RULE_PLUG_POWER: {
        vol.Required(CONF_ENTITY): cv.entity_id,
        vol.Required(CONF_WATTS): vol.All(vol.Coerce(float), vol.Range(min=0, max=1000)),
        vol.Required(CONF_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=0, max=240)),
    },
    RULE_TIMES: {
        vol.Required(CONF_START): _clock,
        vol.Required(CONF_END): _clock,
        # How long a list is comes first everywhere: a list is held against its schema one item at a time.
        vol.Optional(CONF_DAYS): vol.All(vol.Length(min=1, max=len(WEEKDAYS)), [vol.In(WEEKDAYS)], vol.Unique()),
        # The times say when the device is in use, and it is off duty the rest of the week.
        vol.Optional(CONF_ON_DUTY): cv.boolean,
    },
    RULE_DATES: {vol.Required(CONF_START): _month_day, vol.Required(CONF_END): _month_day},
    RULE_SUN_DOWN: {
        # Minutes after sunset and after sunrise; below zero is before.
        vol.Optional(CONF_START_OFFSET): _SUN_OFFSET,
        vol.Optional(CONF_END_OFFSET): _SUN_OFFSET,
        # Instead of those: off duty while the sun is lower than this, in degrees.
        vol.Optional(CONF_BELOW): vol.All(vol.Coerce(float), vol.Range(min=MIN_SUN_BELOW, max=MAX_SUN_BELOW)),
    },
    # One state, or a list of several: see `_one_or_several_states`.
    RULE_ENTITY: {
        vol.Required(CONF_ENTITY): cv.entity_id,
        vol.Optional(CONF_STATE): _wanted_state,
        vol.Optional(CONF_STATES): vol.All(vol.Length(min=2, max=MAX_STATES), [_wanted_state]),
    },
    # A number that is under or over a limit, in the unit of its entity. One of the two: see `_one_limit`. The
    # minutes are how long it has to stay there first.
    RULE_NUMBER: {
        vol.Required(CONF_ENTITY): cv.entity_domain(NUMBER_DOMAINS),
        vol.Optional(CONF_ABOVE): _limit,
        vol.Optional(CONF_BELOW): _limit,
        vol.Optional(CONF_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=0, max=MAX_NUMBER_MINUTES)),
    },
    # An entity nobody has used for so many hours: it did not change, or with states was in none of them. See idle.py.
    RULE_IDLE: {
        vol.Required(CONF_ENTITY): cv.entity_id,
        vol.Required(CONF_HOURS): vol.All(vol.Coerce(float), vol.Range(min=MIN_IDLE_HOURS, max=MAX_IDLE_HOURS)),
        vol.Optional(CONF_STATES): vol.All(vol.Length(min=1, max=MAX_STATES), [_wanted_state]),
    },
    # A room of Home Assistant where nobody has been for so many minutes, as all its sensors say. See rooms.py.
    RULE_ROOM: {
        vol.Required(CONF_ROOM): vol.All(cv.string, vol.Length(min=1, max=MAX_ROOM_LENGTH)),
        vol.Required(CONF_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=1, max=MAX_ROOM_MINUTES)),
    },
    # The id of another watched device. Which ones can be followed is checked when the rule is saved.
    RULE_FOLLOWS: {vol.Required(CONF_FOLLOWED): vol.All(cv.string, vol.Length(min=1))},
    # The id of any other device, an access point for example, that has been gone for so many minutes. See reached.py.
    RULE_GONE: {
        vol.Required(CONF_FOLLOWED): vol.All(cv.string, vol.Length(min=1, max=MAX_ROOM_LENGTH)),
        vol.Required(CONF_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=1, max=MAX_GONE_MINUTES)),
    },
    # Without a person: everybody, so off duty while nobody is home. The minutes are how long away first.
    RULE_AWAY: {
        vol.Optional(CONF_PERSON): cv.entity_domain(PERSON_DOMAIN),
        vol.Optional(CONF_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=1, max=MAX_AWAY_MINUTES)),
    },
    # During the events of a calendar. With a word: only the events that have it in their name.
    RULE_CALENDAR: {
        vol.Required(CONF_ENTITY): cv.entity_domain(CALENDAR_DOMAIN),
        vol.Optional(CONF_WORD): vol.All(cv.string, vol.Strip, vol.Length(min=1, max=MAX_WORD_LENGTH)),
    },
    # An address or a name of the home network; which ones is checked when the rule is saved. The minutes are
    # how long it has to be silent first.
    RULE_NO_ANSWER: {
        vol.Required(CONF_HOST): _HOST,
        vol.Optional(CONF_MINUTES): vol.All(vol.Coerce(float), vol.Range(min=1, max=MAX_NO_ANSWER_MINUTES)),
    },
    # A template of Home Assistant, as text. What it may read is checked when the rule is saved.
    RULE_TEMPLATE: {vol.Required(CONF_TEMPLATE): _TEMPLATE},
}
_JOIN = vol.In([JOIN_OR, JOIN_AND])


def _of_its_kind(schemas: dict[str, vol.Schema]) -> Any:
    """Hold a rule or a condition against the schema of its kind, and no other.

    Not `vol.Any`: that tries every schema in turn, so one that fits none costs as many times more.
    """

    def check(value: Any) -> Any:
        kind = value.get(CONF_RULE) if isinstance(value, dict) else None
        schema = schemas.get(kind) if isinstance(kind, str) else None
        if schema is None:
            raise vol.Invalid("not a kind of rule")
        return schema(value)

    return check


# An entity or a number condition that looks at an attribute of any entity: see `_one_kind_of_attribute`.
_CONDITIONS[RULE_ATTRIBUTE] = {
    **_CONDITIONS[RULE_ENTITY],
    **_CONDITIONS[RULE_NUMBER],
    vol.Required(CONF_ENTITY): cv.entity_id,
    vol.Required(CONF_ATTRIBUTE): vol.All(cv.string, vol.Strip, vol.Length(min=1, max=MAX_ATTRIBUTE_LENGTH)),
}
# One that is kept with a name for several rules: only which one. What it looks at can come with it, because the panel gets
# the rules that way, and is left out: that is in the options. See saved_conditions.py.
_CONDITIONS[RULE_SAVED] = {
    vol.Required(CONF_SAVED): vol.All(str, vol.Length(min=1, max=64)),
    vol.Remove(CONF_CONDITION): object,
}
# One of those turned round: it has the condition itself in it. That is never one of the kind "not" again.
_CONDITIONS[RULE_NOT] = {
    vol.Required(CONF_CONDITION): _of_its_kind(
        {
            kind: vol.Schema({vol.Required(CONF_RULE): kind, **_CONDITIONS[kind]})
            for kind in sorted({*TURNABLE, RULE_ATTRIBUTE, RULE_SAVED})
        }
    )
}
# Times that are not the same every week: see `_one_pattern`.
_CONDITIONS[RULE_WEEKS] = {
    **_CONDITIONS[RULE_TIMES],
    vol.Optional(CONF_WEEKS): vol.In([WEEKS_ODD, WEEKS_EVEN]),
    vol.Optional(CONF_CYCLE): _cycle,
    vol.Optional(CONF_PUBLIC_HOLIDAYS): vol.In([PUBLIC_AS_SUNDAY, PUBLIC_SKIP]),
}
_CONDITION = _of_its_kind(
    {kind: vol.Schema({vol.Required(CONF_RULE): kind, **fields}) for kind, fields in _CONDITIONS.items()}
)
_SECOND = {vol.Inclusive(CONF_JOIN, "second"): _JOIN, vol.Inclusive(CONF_SECOND, "second"): _CONDITION}
# More than two conditions, or groups: a list of conditions and groups. A group has no group in it.
# No list is longer than a rule has conditions, and that is checked before its items are: a file that is
# imported, or anybody who may save a rule, could send a list of any length.
_FEW = vol.Length(min=1, max=MAX_CONDITIONS)
_GROUP = vol.Schema({vol.Required(CONF_JOIN): _JOIN, vol.Required(CONF_CONDITIONS): vol.All(_FEW, [_CONDITION])})


def _group_or_condition(value: Any) -> Any:
    """An item of a rule with more than two conditions: a group when it has conditions of its own."""
    return _GROUP(value) if isinstance(value, dict) and CONF_CONDITIONS in value else _CONDITION(value)


_COMBINED = {
    vol.Required(CONF_JOIN): _JOIN,
    vol.Required(CONF_CONDITIONS): vol.All(_FEW, [_group_or_condition]),
}


# A rule with exceptions has the rule itself in it. Not one with a switch, by hand or for a device that must stay on:
# what somebody does on purpose has no exceptions. See `EXCEPTIONS` for what one can look at.
_UNLESS = {
    vol.Required(CONF_CONDITION): _of_its_kind(
        {
            **{
                kind: vol.Schema({vol.Required(CONF_RULE): kind, **fields, **_SECOND})
                for kind, fields in _CONDITIONS.items()
            },
            RULE_COMBINED: vol.Schema({vol.Required(CONF_RULE): RULE_COMBINED, **_COMBINED}),
        }
    ),
    vol.Required(CONF_UNLESS): vol.All(
        vol.Length(min=1, max=MAX_EXCEPTIONS),
        [
            _of_its_kind(
                {
                    kind: vol.Schema({vol.Required(CONF_RULE): kind, **_CONDITIONS[kind]})
                    for kind in sorted({*EXCEPTIONS, RULE_ATTRIBUTE, RULE_NOT, RULE_SAVED, RULE_WEEKS})
                }
            )
        ],
    ),
}


def _not_too_much(rule: dict[str, Any]) -> dict[str, Any]:
    if problem := too_much(rule):
        raise vol.Invalid(problem)
    return rule


_NOTIFY = vol.All([cv.entity_domain("notify")], vol.Unique())


_WHOLE = {vol.Optional(CONF_WHOLE): cv.boolean}
# Only mark the device off duty, and leave its integration loaded. For every rule but must stay on.
_MARK = {vol.Optional(CONF_MARK_ONLY): cv.boolean}
# How long the rule has to hold before the device goes off duty, in minutes. Not for a rule with a switch or by
# hand: what somebody does on purpose counts at once.
_MINUTES_OF_WAIT = vol.All(vol.Coerce(float), vol.Range(min=0, max=MAX_WAIT))
_WAIT = {
    vol.Optional(CONF_WAIT): _MINUTES_OF_WAIT,
    # Other minutes at some hours, and the minutes at the rest of them. Whether they fit together: `_hours_that_fit`.
    vol.Optional(CONF_WAITS): vol.All(
        list,
        vol.Length(max=MAX_WAITS),
        [
            {
                vol.Required(WAIT_FROM): _clock,
                vol.Required(WAIT_TO): _clock,
                vol.Required(WAIT_MINUTES): _MINUTES_OF_WAIT,
            }
        ],
    ),
    vol.Optional(CONF_WAIT_ELSE): _MINUTES_OF_WAIT,
}


# Automations that are switched off while the device is off duty. Which ones is checked when the rule is saved.
_AUTOMATIONS = {
    vol.Optional(CONF_AUTOMATIONS): vol.All(
        vol.Length(max=MAX_AUTOMATIONS), [cv.entity_domain(AUTOMATION_DOMAIN)], vol.Unique()
    )
}

# The switch that is turned on when somebody wakes the device. For the rule of one device, chosen on purpose, and
# for every kind but must stay on. Which ones it can be is checked when the rule is saved.
_WAKE = {
    vol.Optional(CONF_WAKE_SWITCH): cv.entity_domain(SWITCH_DOMAINS),
    # Also by itself for an event: dropped without a switch or an event, see `_switch_for_an_event`.
    vol.Optional(CONF_EVENT_SWITCH): cv.boolean,
}

# Whether the device is started over the network. For a label or a room as well: each device has its own network card.
_LAN = {vol.Optional(CONF_WAKE_LAN): cv.boolean}


# The scripts that are started when the device goes off duty and when it is back. Only a script, and only for the rule
# of one device: one for a label or a room would start it for each of its devices.
_SCRIPTS = {vol.Optional(key): cv.entity_domain(SCRIPT_DOMAIN) for key in RULE_SCRIPTS}

# The app that is stopped while the device is off duty. For the rule of one device, as its scripts. See apps.py.
_APP = {vol.Optional(CONF_STOP_APP): vol.All(str, vol.Match(r"^[-_.A-Za-z0-9]{1,100}$"))}

# So many minutes before the rule ends its integration is set up. For the rule of one device, and only kept by one
# whose end can be known ahead: see `_early_when_known`.
_EARLY = {vol.Optional(CONF_START_EARLY): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_START_EARLY))}

# The boot delay ends when the device answers on its address. For the rule of one device: only that has an address.
# Or it grows by itself when the starts of the device take longer: not both, see `_answer_or_learn`.
_ANSWER = {vol.Optional(CONF_BOOT_ANSWER): cv.boolean, vol.Optional(CONF_BOOT_AUTO): cv.boolean}


# The devices that have to be back before this one starts. For the rule of one device: a rule for a label or a room
# would have its devices wait for each other. See start_order.py.
_ORDER = {
    vol.Optional(CONF_START_AFTER): vol.All(
        vol.Length(max=MAX_START_AFTER), [vol.All(str, vol.Length(min=1, max=64))], vol.Unique()
    )
}


# Its integration runs for a minute at night while the device stays off duty: every so many days for its login, and once a
# month to look for updates. For the rule of one device: every device of that integration has to ask for it itself.
_VISITS = {
    vol.Optional(CONF_KEEP_LOGIN): vol.All(vol.Coerce(int), vol.Range(min=MIN_KEEP_LOGIN, max=MAX_KEEP_LOGIN)),
    vol.Optional(CONF_UPDATE_CHECK): cv.boolean,
}


def _text(longest: int) -> vol.All:
    """A text somebody wrote, without the space around it. An empty one is not kept: see `_marked_or_not`."""
    return vol.All(str, str.strip, vol.Length(max=longest))


# The days off duty after which Off Duty asks to charge its battery, and those after which it asks to run it, with what
# to do then. For a label or a room as well: each device has its own count.
_REMINDER_DAYS = vol.All(vol.Coerce(int), vol.Range(min=MIN_CHARGE_DAYS, max=MAX_CHARGE_DAYS))
_REMIND = {
    vol.Optional(CONF_CHARGE): _REMINDER_DAYS,
    vol.Optional(CONF_EXERCISE): _REMINDER_DAYS,
    vol.Optional(CONF_EXERCISE_TEXT): _text(MAX_EXERCISE_TEXT_LENGTH),
}

# Why the device has this rule, and where it is kept while it is off duty. The first is for a label or a room as
# well. The second is about one device, and not for one that must stay on: that is never packed away.
_NOTE = {vol.Optional(CONF_NOTE): _text(MAX_NOTE_LENGTH)}
_STORED = {vol.Optional(CONF_STORED_AT): _text(MAX_STORED_AT_LENGTH)}


# What to do when the device goes off duty for long and when it is back, and the to-do list it is put on. For the rule of
# one device, as its scripts. One line too many is refused; what is empty is dropped: see `_lines_for_a_list`.
_CHECKLIST = {
    vol.Optional(CONF_CHECKLIST): cv.entity_domain(TODO_DOMAIN),
    **{
        vol.Optional(key): vol.All(list, vol.Length(max=MAX_CHECKLIST), [_text(MAX_CHECKLIST_LINE)])
        for key in RULE_CHECKLISTS
    },
}


def _trial_until(value: Any) -> str:
    """The moment a trial ends, as it is kept. One that has passed is fine: that trial is over, not real."""
    found = dt_util.parse_datetime(cv.string(value))
    if found is None or found.tzinfo is None:
        raise vol.Invalid("not a moment in time")
    try:
        if found > dt_util.utcnow() + timedelta(days=MAX_TRIAL_DAYS, hours=1):
            raise vol.Invalid(f"a trial lasts {MAX_TRIAL_DAYS} days at most")
        return dt_util.as_utc(found).isoformat()
    except (OverflowError, ValueError) as err:
        # The first or the last day there is, in a time zone that puts it beyond that.
        raise vol.Invalid("not a moment in time") from err


# A rule on trial: nothing is unloaded for it, Off Duty only notes what it would have done. The panel asks for
# so many days from now (`trial_days`), or sends the end of a trial that is going on back as it is. Not for a
# rule with a switch or by hand: there is nothing to try out about what somebody does on purpose.
_TRIAL = {
    vol.Optional(CONF_TRIAL_UNTIL): _trial_until,
    vol.Optional(CONF_TRIAL_DAYS): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_TRIAL_DAYS)),
}


def _trial_from_now(rule: dict[str, Any]) -> dict[str, Any]:
    """Only the end of the trial is kept: so many days from the moment the rule is saved."""
    if CONF_TRIAL_DAYS not in rule:
        return rule
    until = dt_util.utcnow().replace(microsecond=0) + timedelta(days=rule[CONF_TRIAL_DAYS])
    return {k: v for k, v in rule.items() if k != CONF_TRIAL_DAYS} | {CONF_TRIAL_UNTIL: until.isoformat()}


def _limits_that_fit(rule: dict[str, Any]) -> dict[str, Any]:
    """The value of a must-stay-on device needs an entity and a limit, and two limits need room between them."""
    above, below = rule.get(CONF_VALUE_ABOVE), rule.get(CONF_VALUE_BELOW)
    if CONF_VALUE_ENTITY not in rule:
        if above is not None or below is not None or CONF_VALUE_MINUTES in rule:
            raise vol.Invalid("a limit needs the entity that gives the value")
    elif above is None and below is None:
        raise vol.Invalid("a value needs a limit")
    elif above is not None and below is not None and below >= above:
        raise vol.Invalid("the lower limit must be under the upper one")
    return rule


def _hours_of_something(rule: dict[str, Any]) -> dict[str, Any]:
    """Hours without the entity they are about would be an alert somebody counts on and never gets."""
    if CONF_STUCK_HOURS in rule and CONF_STUCK_ENTITY not in rule:
        raise vol.Invalid("the hours need the entity that says the same")
    return rule


def _rule_schema(kind: str, fields: dict) -> vol.Schema:
    return vol.Schema(
        {
            vol.Required(CONF_RULE): kind,
            vol.Optional(CONF_BOOT_DELAY): _BOOT_DELAY,
            vol.Optional(CONF_TRIES): _TRIES,
            **_NOTE,
            **fields,
        }
    )


def _marked_or_not(rule: dict[str, Any]) -> dict[str, Any]:
    """Only a rule that is mark only has the key, and so on: one that is off or empty is not kept."""
    empty = [
        key
        for key in (
            CONF_MARK_ONLY,
            CONF_AUTOMATIONS,
            CONF_CAN_WAIT,
            CONF_BOOT_ANSWER,
            CONF_BOOT_AUTO,
            CONF_START_AFTER,
            CONF_WAKE_LAN,
            CONF_EVENT_SWITCH,
            CONF_UPDATE_CHECK,
            *RULE_TEXTS,
        )
        if not rule.get(key)
    ]
    return {k: v for k, v in rule.items() if k not in empty}


def _text_of_a_reminder(rule: dict[str, Any]) -> dict[str, Any]:
    """What to do when it is time to run the device says nothing in a rule that never says when that is."""
    if CONF_EXERCISE_TEXT in rule and CONF_EXERCISE not in rule:
        return {k: v for k, v in rule.items() if k != CONF_EXERCISE_TEXT}
    return rule


def _lines_for_a_list(rule: dict[str, Any]) -> dict[str, Any]:
    """The lines of a checklist, each once and none empty. They say nothing without a to-do list, nor that without them."""
    keys = (CONF_CHECKLIST, *RULE_CHECKLISTS)
    if not any(key in rule for key in keys):
        return rule
    lists = {key: found for key in RULE_CHECKLISTS if (found := each_once(rule.get(key) or []))}
    rest = {k: v for k, v in rule.items() if k not in keys}
    return rest | ({CONF_CHECKLIST: rule[CONF_CHECKLIST], **lists} if lists and rule.get(CONF_CHECKLIST) else {})


def _answer_or_learn(rule: dict[str, Any]) -> dict[str, Any]:
    """A boot delay that ends when the device answers says nothing to learn from. Nobody can say which was meant."""
    if rule.get(CONF_BOOT_ANSWER) and rule.get(CONF_BOOT_AUTO):
        raise vol.Invalid("a boot delay ends when the device answers or grows by itself, not both")
    return rule


def _fails_only_when_turned_on(rule: dict[str, Any]) -> dict[str, Any]:
    """What to do when turning on fails is only kept by a rule that turns something on."""
    if CONF_ON_FAIL in rule and not (rule.get(CONF_ENTITY) and rule.get(CONF_TURN_ON)):
        return {k: v for k, v in rule.items() if k != CONF_ON_FAIL}
    return rule


def _hours_that_fit(rule: dict[str, Any]) -> dict[str, Any]:
    """The waits at other hours as they are kept. Two that overlap are refused: nobody can say which one was meant."""
    if CONF_WAITS not in rule and CONF_WAIT_ELSE not in rule:
        return rule
    try:
        return with_waits(rule)
    except ValueError as err:
        raise vol.Invalid(str(err)) from err


def _still_to_open(found: list[dict[str, Any]]) -> bool:
    """Whether one of these stands for a saved condition that is not put in yet: nobody can say yet what it looks at."""
    return any(condition[CONF_RULE] == RULE_SAVED for condition in found)


def _early_when_known(rule: dict[str, Any]) -> dict[str, Any]:
    """Nobody knows ahead when a plug goes on or somebody comes home: such a rule has no early start."""
    if CONF_START_EARLY not in rule or _still_to_open(everything(rule)):
        return rule
    if not any(known_ahead(condition) for condition in everything(rule)):
        return {k: v for k, v in rule.items() if k != CONF_START_EARLY}
    return rule


def _switch_for_an_event(rule: dict[str, Any]) -> dict[str, Any]:
    """Without a switch there is nothing to turn on, and without an exception for events there is no moment for it."""
    events = events_of(rule) or _still_to_open(exceptions(rule))
    if CONF_EVENT_SWITCH in rule and not (rule.get(CONF_WAKE_SWITCH) and events):
        return {k: v for k, v in rule.items() if k != CONF_EVENT_SWITCH}
    return rule


def _updates_with_power(rule: dict[str, Any]) -> dict[str, Any]:
    """A device without power says nothing about its updates. Its login can be one of the cloud, so that one stays."""
    if CONF_UPDATE_CHECK in rule and without_power(rule):
        return {k: v for k, v in rule.items() if k != CONF_UPDATE_CHECK}
    return rule


RULE_SCHEMA = vol.All(
    _of_its_kind(
        {
            **{
                kind: _rule_schema(
                    kind,
                    {
                        **fields,
                        **_SECOND,
                        **_WHOLE,
                        **_MARK,
                        **_WAIT,
                        **_TRIAL,
                        **_AUTOMATIONS,
                        **_REMIND,
                        **_LAN,
                        **_WAKE,
                        **_SCRIPTS,
                        **_APP,
                        **_CHECKLIST,
                        **_EARLY,
                        **_STORED,
                        **_ANSWER,
                        **_ORDER,
                        **_VISITS,
                    },
                )
                for kind, fields in _CONDITIONS.items()
            },
            RULE_SWITCH: _rule_schema(
                RULE_SWITCH,
                {
                    **_SECOND,
                    **_WHOLE,
                    **_MARK,
                    **_AUTOMATIONS,
                    **_REMIND,
                    **_LAN,
                    **_WAKE,
                    **_SCRIPTS,
                    **_APP,
                    **_CHECKLIST,
                    **_EARLY,
                    **_STORED,
                    **_ANSWER,
                    **_ORDER,
                    **_VISITS,
                },
            ),
            RULE_COMBINED: _rule_schema(
                RULE_COMBINED,
                {
                    **_COMBINED,
                    **_WHOLE,
                    **_MARK,
                    **_WAIT,
                    **_TRIAL,
                    **_AUTOMATIONS,
                    **_REMIND,
                    **_LAN,
                    **_WAKE,
                    **_SCRIPTS,
                    **_APP,
                    **_CHECKLIST,
                    **_EARLY,
                    **_STORED,
                    **_ANSWER,
                    **_ORDER,
                    **_VISITS,
                },
            ),
            RULE_UNLESS: _rule_schema(
                RULE_UNLESS,
                {
                    **_UNLESS,
                    **_WHOLE,
                    **_MARK,
                    **_WAIT,
                    **_TRIAL,
                    **_AUTOMATIONS,
                    **_REMIND,
                    **_LAN,
                    **_WAKE,
                    **_SCRIPTS,
                    **_APP,
                    **_CHECKLIST,
                    **_EARLY,
                    **_STORED,
                    **_ANSWER,
                    **_ORDER,
                    **_VISITS,
                },
            ),
            RULE_MANUAL: _rule_schema(
                RULE_MANUAL,
                {
                    **_WHOLE,
                    **_MARK,
                    **_AUTOMATIONS,
                    **_REMIND,
                    **_LAN,
                    **_WAKE,
                    **_SCRIPTS,
                    **_APP,
                    **_CHECKLIST,
                    **_STORED,
                    **_ANSWER,
                    **_ORDER,
                    **_VISITS,
                },
            ),
            RULE_MUST_STAY_ON: _rule_schema(
                RULE_MUST_STAY_ON,
                {
                    vol.Optional(CONF_ENTITY): cv.entity_domain(SWITCH_DOMAINS),
                    vol.Optional(CONF_TURN_ON): vol.In([TURN_ON_AFTER_OUTAGE, TURN_ON_ALWAYS]),
                    vol.Optional(CONF_ON_FAIL): vol.In([ON_FAIL_RELOAD, ON_FAIL_ALERT]),
                    # Turned on once when the device is gone. See spare.py.
                    vol.Optional(CONF_SPARE): cv.entity_domain(SWITCH_DOMAINS),
                    # Two warnings about a device that still shows as available. See health.py.
                    vol.Optional(CONF_BATTERY_BELOW): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_BATTERY_BELOW)),
                    vol.Optional(CONF_QUIET_HOURS): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_QUIET_HOURS)),
                    # An alert for a number that has been past a limit for so many minutes.
                    vol.Optional(CONF_VALUE_ENTITY): cv.entity_domain(NUMBER_DOMAINS),
                    vol.Optional(CONF_VALUE_ABOVE): _limit,
                    vol.Optional(CONF_VALUE_BELOW): _limit,
                    vol.Optional(CONF_VALUE_MINUTES): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_VALUE_MINUTES)),
                    # And one for an entity, of any kind, that has said the same for so many hours.
                    vol.Optional(CONF_STUCK_ENTITY): cv.entity_id,
                    vol.Optional(CONF_STUCK_HOURS): vol.All(vol.Coerce(int), vol.Range(min=1, max=MAX_STUCK_HOURS)),
                    # A warning when its signal got much weaker, by this sensor of the device. See signal_watch.py.
                    vol.Optional(CONF_SIGNAL_ENTITY): cv.entity_domain("sensor"),
                    # During Do not disturb its alerts wait as well.
                    vol.Optional(CONF_CAN_WAIT): cv.boolean,
                },
            ),
        }
    ),
    _one_way_for_the_sun,
    _one_limit,
    _one_or_several_states,
    _one_kind_of_attribute,
    _one_pattern,
    _not_too_much,
    _trial_from_now,
    _hours_that_fit,
    _marked_or_not,
    _text_of_a_reminder,
    _lines_for_a_list,
    _answer_or_learn,
    _fails_only_when_turned_on,
    _limits_that_fit,
    _hours_of_something,
    _early_when_known,
    _switch_for_an_event,
    _updates_with_power,
    # One or two conditions without a group are kept as ever, however they were sent.
    stored,
)

# A rule for a label or a room: when its devices are off duty, and how long each one's integration waits before
# it is set up again. Not must stay on, a switch or by hand, not a whole integration, no switch to turn on when
# somebody wakes one, no early start, no address to ask, no boot delay that follows the starts, no devices to
# wait for, no minute at night for its login or its updates and no place where it is kept: those are for one device,
# chosen on purpose. A signal over the network is fine: it goes to the network card of each device itself.
GROUP_RULE_SCHEMA = vol.All(
    _of_its_kind(
        {
            **{
                kind: _rule_schema(
                    kind, {**fields, **_SECOND, **_MARK, **_REMIND, **_LAN, **_WAIT, **_TRIAL, **_AUTOMATIONS}
                )
                for kind, fields in _CONDITIONS.items()
            },
            RULE_COMBINED: _rule_schema(
                RULE_COMBINED, {**_COMBINED, **_MARK, **_REMIND, **_LAN, **_WAIT, **_TRIAL, **_AUTOMATIONS}
            ),
            RULE_UNLESS: _rule_schema(
                RULE_UNLESS, {**_UNLESS, **_MARK, **_REMIND, **_LAN, **_WAIT, **_TRIAL, **_AUTOMATIONS}
            ),
        }
    ),
    _one_way_for_the_sun,
    _one_limit,
    _one_or_several_states,
    _one_kind_of_attribute,
    _one_pattern,
    _not_too_much,
    _trial_from_now,
    _hours_that_fit,
    _marked_or_not,
    _text_of_a_reminder,
    stored,
)
# What can be saved for several rules: one condition, turned round or not. Never another saved one.
SAVED_SCHEMA = vol.All(
    _of_its_kind(
        {
            kind: vol.Schema({vol.Required(CONF_RULE): kind, **_CONDITIONS[kind]})
            for kind in sorted({*SAVABLE, RULE_ATTRIBUTE, RULE_WEEKS})
        }
        | {
            RULE_NOT: vol.Schema(
                {
                    vol.Required(CONF_RULE): RULE_NOT,
                    vol.Required(CONF_CONDITION): _of_its_kind(
                        {
                            kind: vol.Schema({vol.Required(CONF_RULE): kind, **_CONDITIONS[kind]})
                            for kind in sorted({*TURNABLE, RULE_ATTRIBUTE})
                        }
                    ),
                }
            )
        }
    ),
    _one_way_for_the_sun,
    _one_limit,
    _one_or_several_states,
    _one_kind_of_attribute,
    _one_pattern,
)
_GROUP_TARGET = {
    vol.Exclusive(CONF_LABEL, "target"): vol.All(cv.string, vol.Length(min=1)),
    vol.Exclusive(CONF_AREA, "target"): vol.All(cv.string, vol.Length(min=1)),
}


@callback
def async_register_commands(hass: HomeAssistant) -> None:
    for command in (
        ws_subscribe,
        ws_log,
        ws_battery,
        ws_signal,
        ws_leaving,
        ws_diary,
        ws_diary_note,
        ws_diary_pattern,
        ws_timeline,
        ws_timeline_long,
        ws_uptime_months,
        ws_coming,
        ws_device,
        ws_preview,
        ws_sentence,
        ws_sentence_names,
        ws_test,
        ws_why,
        ws_rule_set,
        ws_rule_remove,
        ws_rules_boot_delay,
        ws_rules_remove,
        ws_wait_skip,
        ws_try_now,
        ws_trial_end,
        ws_pause,
        ws_resume,
        ws_maintenance_start,
        ws_maintenance_end,
        ws_seen,
        ws_charged,
        ws_season_done,
        ws_lend,
        ws_plan,
        ws_plan_cancel,
        ws_groups,
        ws_group_set,
        ws_group_remove,
        ws_undo,
        ws_mode_save,
        ws_mode_remove,
        ws_mode_turn,
        ws_saved_save,
        ws_saved_remove,
        ws_apps,
        ws_tags,
        ws_tag_link,
        ws_tag_unlink,
        ws_settings,
        ws_users,
        ws_notify_test,
        ws_summary_send,
        ws_watchdog_set,
        ws_watchdog_test,
        ws_house_save,
        ws_house_remove,
        ws_house_try,
        ws_house_link,
        ws_suggestions_scan,
        ws_suggestions_ignore,
        ws_suggestions_none,
        ws_suggestions_keep,
        ws_suggestions_forgotten,
        ws_suggestions_reset,
        ws_suggestions_watch,
        ws_suggestions_accept,
        ws_guide_seen,
        ws_ask,
        ws_ask_subscribe,
        ws_ask_answer,
    ):
        websocket_api.async_register_command(hass, command)
    # Here, not at the top: the rules as a file are held against the checks of this module.
    from .conflicts import COMMANDS as CHECKS  # noqa: PLC0415
    from .copy_yaml import COMMANDS as COPY  # noqa: PLC0415
    from .dependencies import COMMANDS as MAP  # noqa: PLC0415
    from .go_back import COMMANDS as VERSIONS  # noqa: PLC0415
    from .replace import COMMANDS as NEW_DEVICE  # noqa: PLC0415
    from .tidy import COMMANDS as TIDY  # noqa: PLC0415
    from .transfer import COMMANDS as FILES  # noqa: PLC0415
    from .what_if import COMMANDS as WHAT_IF  # noqa: PLC0415

    for command in (*FILES, *VERSIONS, *CHECKS, *TIDY, *MAP, *COPY, *WHAT_IF, *NEW_DEVICE):
        websocket_api.async_register_command(hass, command)


@callback
def _manager(hass: HomeAssistant) -> OffDutyManager | None:
    entries = hass.config_entries.async_loaded_entries(DOMAIN)
    return entries[0].runtime_data if entries else None


@callback
def _require_manager(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> OffDutyManager | None:
    manager = _manager(hass)
    if manager is None:
        connection.send_error(msg["id"], "not_loaded", "Off Duty is not loaded")
    return manager


@require_read
@websocket_api.websocket_command({vol.Required("type"): "off_duty/subscribe"})
@callback
def ws_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send what the panel shows now, and again each time it changes.

    To an administrator everything, to a user who may look what is for looking (see access.py). Who the
    user is to Off Duty is asked before every send: somebody who is taken off the list, or is no
    administrator any more, gets one last message that says so and nothing after it.
    """
    last: dict[str, Any] | None = None

    @callback
    def send() -> None:
        nonlocal last
        who = role(hass, connection.user)
        if who is None:
            if unsubscribe := connection.subscriptions.pop(msg["id"], None):
                unsubscribe()
            connection.send_event(msg["id"], {"role": NOBODY})
            return
        # Looked up each time: saving a rule reloads Off Duty, which makes a new manager.
        manager = _manager(hass)
        if manager is None:
            return
        snapshot = manager.snapshot()
        snapshot = {**snapshot, "role": ADMIN} if who == ADMIN else for_reader(snapshot)
        if snapshot != last:
            last = snapshot
            connection.send_event(msg["id"], snapshot)

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_UPDATE, send)
    connection.send_result(msg["id"])
    send()
    # Somebody looks: the energy that was not used is counted again when the last count is old. See energy.py.
    if manager := _manager(hass):
        manager.energy.async_wanted()


@require_read
@websocket_api.websocket_command({vol.Required("type"): "off_duty/log"})
@callback
def ws_log(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The action log, newest first."""
    if manager := _require_manager(hass, connection, msg):
        pairs = zip(manager.log, unloaded_again(manager.log), strict=True)
        log = [{**line, "again": True} if again else line for line, again in pairs][::-1]
        # Somebody who only looks gets every line, but not every reason: see access.py.
        if role(hass, connection.user) == ADMIN:
            log = beside_log(log, {device_id: state.diary for device_id, state in manager.devices.items()})
        else:
            log = log_for_reader(log)
        connection.send_result(msg["id"], log)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/battery",
        vol.Required(ATTR_DEVICE_ID): str,
        # The limit in the editor, saved or not. Without one: until it is empty.
        vol.Optional("below", default=0): vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_BATTERY_BELOW)),
    }
)
@websocket_api.async_response
async def ws_battery(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """About when the battery of a device gets under a limit, or None when nobody can say. See forecast.py."""
    if manager := _require_manager(hass, connection, msg):
        connection.send_result(msg["id"], await manager.forecast.async_ask(msg[ATTR_DEVICE_ID], msg["below"]))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/leaving"})
@websocket_api.async_response
async def ws_leaving(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What is worth a look before a holiday, for the dialog that starts one. Nothing is changed. See leaving.py."""
    if manager := _require_manager(hass, connection, msg):
        found = leaving.look(hass, manager)
        connection.send_result(msg["id"], found + await leaving.async_batteries(manager, found, dt_util.utcnow()))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/signal",
        vol.Required(ATTR_DEVICE_ID): str,
        vol.Required("entity_id"): cv.entity_id,
    }
)
@websocket_api.async_response
async def ws_signal(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The signal of a device in the last two weeks, or None when nothing is on record. See signal_watch.py."""
    if manager := _require_manager(hass, connection, msg):
        connection.send_result(msg["id"], await manager.signals.async_ask(msg[ATTR_DEVICE_ID], msg["entity_id"]))


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/diary", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_diary(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The outages of a device that must stay on, the newest first, with their notes. See diary.py."""
    if manager := _require_manager(hass, connection, msg):
        if (state := manager.devices.get(msg[ATTR_DEVICE_ID])) is None:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        connection.send_result(msg["id"], state.diary.shown())


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/diary/pattern", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_diary_pattern(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What the outages of a device have in common, or None when there are too few to say. See weak_spots.py."""
    if manager := _require_manager(hass, connection, msg):
        if msg[ATTR_DEVICE_ID] not in manager.devices:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        connection.send_result(msg["id"], weak_spots(hass, manager.devices, msg[ATTR_DEVICE_ID]))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/diary/note",
        vol.Required(ATTR_DEVICE_ID): str,
        # Which outage: the moment it began, as `off_duty/diary` gives it.
        vol.Required("outage"): str,
        # Checked below: Home Assistant writes what a schema refuses in its log, and this is private.
        vol.Required("note"): object,
    }
)
@callback
def ws_diary_note(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Write a note on an outage, or take it away with an empty one."""
    if manager := _require_manager(hass, connection, msg):
        note = msg["note"].strip() if isinstance(msg["note"], str) else None
        if note is None or len(note) > MAX_NOTE:
            connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "That note is too long.")
            return
        if not manager.write_outage(msg[ATTR_DEVICE_ID], msg["outage"], note):
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "This outage is not kept any more.")
            return
        connection.send_result(msg["id"])


@require_read
@websocket_api.websocket_command({vol.Required("type"): "off_duty/timeline"})
@websocket_api.async_response
async def ws_timeline(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The last 7 days of every watched device as bars, with the hours of its rule. See timeline.py."""
    if manager := _require_manager(hass, connection, msg):
        try:
            answer = await manager.timeline.async_read()
        except HomeAssistantError as err:
            connection.send_error(msg["id"], err.translation_key or "failed", str(err))
            return
        connection.send_result(msg["id"], answer)


@require_read
@websocket_api.websocket_command({vol.Required("type"): "off_duty/timeline/long", vol.Required("span"): vol.In(SPANS)})
@callback
def ws_timeline_long(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """How much of each day, or of each week of a year, every watched device was off duty. See daily.py."""
    if manager := _require_manager(hass, connection, msg):
        connection.send_result(msg["id"], manager.daily.shown(manager.devices, msg["span"]))


@require_read
@websocket_api.websocket_command({vol.Required("type"): "off_duty/uptime/months", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_uptime_months(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The uptime of a device that must stay on, month by month. See uptime.py."""
    if manager := _require_manager(hass, connection, msg):
        state = manager.devices.get(msg[ATTR_DEVICE_ID])
        if state is None or not state.must_stay_on:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no uptime")
            return
        connection.send_result(msg["id"], state.uptime.by_month())


@require_read
@websocket_api.websocket_command({vol.Required("type"): "off_duty/coming"})
@websocket_api.async_response
async def ws_coming(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What is going to change in the next 7 days, as far as that is certain. See coming.py.

    Somebody who only looks is not told of a loan: to them such a device is set by hand.
    """
    if manager := _require_manager(hass, connection, msg):
        kinds = KINDS if role(hass, connection.user) == ADMIN else COMING_FOR_READERS
        connection.send_result(msg["id"], await manager.coming.async_read(kinds))


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/device",
        vol.Required(ATTR_DEVICE_ID): str,
        # The calendars the editor shows the next event of.
        vol.Optional("calendars", default=[]): vol.All(
            [cv.entity_domain(CALENDAR_DOMAIN)], vol.Length(max=MAX_CONDITIONS)
        ),
        # The hosts the editor shows whether they answer.
        vol.Optional("hosts", default=[]): vol.All([_HOST], vol.Length(max=MAX_CONDITIONS)),
        # The switches the editor says of whether Off Duty could reload their integration.
        vol.Optional("plugs", default=[]): vol.All([cv.entity_domain(SWITCH_DOMAINS)], vol.Length(max=MAX_CONDITIONS)),
        # The templates the editor shows the answer of, while somebody types them.
        vol.Optional("templates", default=[]): vol.All([_TEMPLATE], vol.Length(max=MAX_CONDITIONS)),
        # The devices the editor says of whether they are there.
        vol.Optional("others", default=[]): vol.All(vol.Length(max=MAX_CONDITIONS), [str]),
    }
)
@websocket_api.async_response
async def ws_device(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What Off Duty can do for a device, watched or not: shown in the rule editor."""
    if manager := _require_manager(hass, connection, msg):
        info = manager.device_info(msg[ATTR_DEVICE_ID])
        # The panel cannot read these either: it shows when the next event of a calendar rule is.
        info["calendars"] = await manager.calendars.async_ahead(msg["calendars"], dt_util.utcnow())
        # Only hosts a rule may ask: the editor is not a way to ping anything else.
        info["pings"] = await manager.async_pings(
            msg[ATTR_DEVICE_ID], [host for host in msg["hosts"] if not refused_host(host)]
        )
        # Worked out here and now, off the event loop first: the editor shows what a rule with it would do.
        info["templates"] = {
            text: preview(hass, msg[ATTR_DEVICE_ID], await async_check(hass, text)) for text in msg["templates"]
        }
        # Why Off Duty would not reload the integration of each switch, or "" when it would.
        info["others_now"] = manager.others_now(msg[ATTR_DEVICE_ID], msg["others"])
        info["plugs"] = {entity: plug_entry(hass, entity)[1] for entity in msg["plugs"]}
        # The AI that can fill in the editor from a sentence, or None: then the panel says nothing about it.
        info["ai"] = from_sentence.agent(hass)
        connection.send_result(msg["id"], info)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/preview",
        vol.Required("rule"): RULE_SCHEMA,
        # The device the rule is for: Off Duty may know longer than Home Assistant that nobody used an entity.
        vol.Optional(ATTR_DEVICE_ID): str,
    }
)
@callback
def ws_preview(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """When a rule that is being edited would next have its device off duty and back. Nothing is saved.

    Worked out here and not in the panel: the server has the time zone, the sunsets and the one set of
    checks the manager uses. None for a rule nothing is known ahead of.
    """
    manager = _manager(hass)
    rule = with_saved(manager, msg["rule"]) if manager else msg["rule"]
    now = dt_util.utcnow()
    sunny = any(condition[CONF_RULE] == RULE_SUN_DOWN for condition in everything(rule))
    events = sun_events(hass, now, ahead_days(rule) + 2) if sunny else ([], [])
    state = manager.devices.get(msg.get(ATTR_DEVICE_ID, "")) if manager else None
    members = everything(rule)
    known = state.idles if state else []

    def count(condition: dict[str, Any]) -> IdleTrack | None:
        if condition[CONF_RULE] == RULE_ROOM:
            return count_for_room(hass, known, msg.get(ATTR_DEVICE_ID, ""), condition, now)
        return count_for(hass, known, condition, now) if condition[CONF_RULE] == RULE_IDLE else None

    counts = [count(condition) for condition in members]
    earliest = [track and track.due(condition, now) for condition, track in zip(members, counts, strict=True)]
    public = manager.public_holidays.days if manager else None
    found = ahead(rule, now, dt_util.get_default_time_zone(), events, earliest, public)
    if found and any(counts):
        # For what the editor says of right now.
        both = [(condition, track) for condition, track in zip(members, counts, strict=True) if track]
        found["idle"] = [use_shown(c, track, now) for c, track in both if not isinstance(track, RoomTrack)]
        found["rooms"] = [room_shown(hass, c, track, now) for c, track in both if isinstance(track, RoomTrack)]
    connection.send_result(msg["id"], found)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/sentence/names",
        vol.Required(ATTR_DEVICE_ID): str,
        # Checked by hand: the error of a schema has the text in it, and Home Assistant writes that in its log.
        vol.Required("text"): object,
    }
)
@callback
def ws_sentence_names(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The entities that `off_duty/sentence` would name to the AI for this sentence. Nothing is sent to it here."""
    if _require_manager(hass, connection, msg) is None:
        return
    if dr.async_get(hass).async_get(msg[ATTR_DEVICE_ID]) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Device not found")
        return
    try:
        said = from_sentence.sentence(msg["text"])
    except from_sentence.Unusable as err:
        connection.send_error(msg["id"], *refusal(err.code))
        return
    named = from_sentence.fitting(hass, msg[ATTR_DEVICE_ID], said)
    connection.send_result(msg["id"], [{"entity": one.entity_id, "name": one.name} for one in named])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/sentence",
        vol.Required(ATTR_DEVICE_ID): str,
        # The AI the editor named beside its button: it goes to that one or to none.
        vol.Required("ai"): cv.entity_domain(from_sentence.AI_TASK),
        vol.Required("text"): object,
    }
)
@websocket_api.async_response
async def ws_sentence(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """A rule for the editor, made of a sentence by the user's own AI. Nothing is saved. See from_sentence.py.

    It goes through everything a rule goes through that somebody saves, so what is sent back could be saved as it is.
    """
    if _require_manager(hass, connection, msg) is None:
        return
    device_id = msg[ATTR_DEVICE_ID]
    if (device := dr.async_get(hass).async_get(device_id)) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Device not found")
        return
    try:
        said = from_sentence.sentence(msg["text"])
        if (found := from_sentence.agent(hass)) is None or found["entity"] != msg["ai"]:
            raise from_sentence.Unusable(from_sentence.NO_AI)
        named = from_sentence.fitting(hass, device_id, said)
        text = from_sentence.instructions(device_name(device), said, named)
        answer = await from_sentence.async_ask(hass, msg["ai"], text, connection.user.id, connection.context(msg))
        try:
            rule = RULE_SCHEMA(from_sentence.answered(answer, named))
        except vol.Invalid:
            raise from_sentence.Unusable(from_sentence.NONSENSE) from None
    except from_sentence.Unusable as err:
        connection.send_error(msg["id"], *refusal(err.code))
        return
    # A minute may have gone by: somebody can have lost their rights, and Off Duty can have been loaded again.
    if role(hass, connection.user) != ADMIN:
        connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized")
        return
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if refused := await refused_rules(hass, manager, device_id, {device_id: with_saved(manager, rule)}):
        connection.send_error(msg["id"], *refused)
        return
    connection.send_result(msg["id"], {"rule": rule})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/test", vol.Required(ATTR_DEVICE_ID): str, vol.Required("rule"): RULE_SCHEMA}
)
@websocket_api.async_response
async def ws_test(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """What a rule that is being edited would have done in the last days, and what the device did. See past.py.

    Nothing is saved or changed. None for a rule the past says nothing about. A rule this device cannot have is
    refused as it is when it is saved, but for its templates, which are not worked out.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    device_id, rule = msg[ATTR_DEVICE_ID], with_saved(manager, msg["rule"])
    if dr.async_get(hass).async_get(device_id) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Device not found")
        return
    if found := _refused(hass, device_id, rule, {}, rule[CONF_RULE] != RULE_MUST_STAY_ON):
        refused, about = found
        connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN, about or None)
        return
    try:
        answer = await async_test(hass, manager, connection, device_id, rule)
    except PastError as err:
        connection.send_error(msg["id"], err.code, str(err))
        return
    connection.send_result(msg["id"], answer)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/why", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_why(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Why a device is on duty or off duty by the rule that is saved, now and each time that changes. See why_not.py.

    Looked at after every pass, which is once a second at most, and only sent when it is another answer: the
    editor asks once and gets the changes. None for a device without a rule, and for one that must stay on.
    Somebody who is no administrator any more gets nothing after that.
    """
    why = WhyNot(hass, msg[ATTR_DEVICE_ID])
    last: Any = msg

    @callback
    def send() -> None:
        nonlocal last
        if role(hass, connection.user) != ADMIN:
            if unsubscribe := connection.subscriptions.pop(msg["id"], None):
                unsubscribe()
            return
        # Looked up each time: saving a rule reloads Off Duty, which makes a new manager.
        if (manager := _manager(hass)) is None:
            return
        answer = why.answer(manager)
        if answer != last:
            last = answer
            connection.send_event(msg["id"], answer)

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_UPDATE, send)
    connection.send_result(msg["id"])
    send()


def with_saved(manager: OffDutyManager, rule: dict[str, Any]) -> dict[str, Any]:
    """A rule that passed its schema, with what is saved put in: so it is checked, and shown, as it will work.

    Then the settings that hang on what it looks at are gone through again: the schema could not see that.
    """
    return settled(fill(rule, contents(manager.entry.options)))


def settled(rule: dict[str, Any]) -> dict[str, Any]:
    return _updates_with_power(_switch_for_an_event(_early_when_known(rule)))


async def _checked(hass: HomeAssistant, rule: dict[str, Any]) -> dict[str, tuple[Answer, str]]:
    """Each template of a rule, worked out once. What it read is then held against every device that gets the rule."""
    return {
        condition[CONF_TEMPLATE]: await async_check(hass, condition[CONF_TEMPLATE])
        for condition in everything(rule)
        if condition[CONF_RULE] == RULE_TEMPLATE
    }


def _refused(
    hass: HomeAssistant, target: str, rule: dict[str, Any], checked: dict[str, tuple[Answer, str]], unloads: bool = True
) -> tuple[str, dict[str, str]] | None:
    """Why this device cannot have this rule: the key, and the entity or the error it is about. Or None."""
    for key in (CONF_VALUE_ENTITY, CONF_STUCK_ENTITY):
        # Only a must-stay-on rule has these, and there the device's own entity is what they are for.
        if (watched := rule.get(key)) and (refused := refused_entity(hass, target, watched, unloads=False)):
            return refused, {}
    if (signal := rule.get(CONF_SIGNAL_ENTITY)) and (refused := refused_signal(hass, target, signal)):
        return refused, {}
    if refused := broken_in(rule):
        return refused, {}
    for condition in everything(rule):
        refused = None
        about: dict[str, str] = {}
        if condition[CONF_RULE] == RULE_TEMPLATE:
            # Without an answer the template was not worked out: an import shows it to somebody first.
            answer = checked.get(condition[CONF_TEMPLATE])
            if answer is not None and (found := refused_template(hass, target, answer)):
                refused = found[0]
                if found[1]:
                    about = {"error" if refused == TEMPLATE_ERROR else "entity": found[1]}
        elif condition[CONF_RULE] == RULE_CALENDAR:
            refused = refused_calendar(hass, target, condition[CONF_ENTITY])
        elif CONF_ENTITY in condition:
            refused = refused_entity(hass, target, condition[CONF_ENTITY], unloads)
        elif condition[CONF_RULE] == RULE_AWAY:
            refused = refused_away(hass, target, condition)
        elif condition[CONF_RULE] == RULE_NO_ANSWER:
            refused = refused_host(condition[CONF_HOST])
        elif condition[CONF_RULE] == RULE_ROOM:
            refused = refused_room(hass, target, condition[CONF_ROOM])
        if refused:
            return refused, about
    return None


def _refused_automation(hass: HomeAssistant, rule: dict[str, Any], old: dict[str, Any]) -> tuple[str, str] | None:
    """Why the rule cannot switch off one of its automations: the key and the automation. Or None.

    Only the ones that are new in the rule are checked. One that was deleted since stays until somebody
    takes it out: the editor shows it as gone, and a rule with it can still be changed in other ways.
    """
    for entity_id in wanted_of(rule):
        if entity_id not in wanted_of(old) and (refused := refused_automation(hass, entity_id)):
            return refused, entity_id
    return None


def _refused_wake(hass: HomeAssistant, device_id: str, rule: dict[str, Any]) -> str | None:
    """Why this device cannot turn on this switch when it is woken, as an error key, or None.

    Not one of the integration Off Duty unloads for it: that switch is not there when it is needed. And not one
    of Off Duty itself, which would set another device off duty, or stop all of it.
    """
    entity_id = rule.get(CONF_WAKE_SWITCH)
    return refused_entity(hass, device_id, entity_id) if entity_id else None


def _refused_checklist(hass: HomeAssistant, device_id: str, rule: dict[str, Any]) -> str | None:
    """Why nothing can be put on this to-do list for this device, as an error key, or None.

    One of the integration Off Duty unloads for it is gone at the moment it is needed.
    """
    entity_id = rule.get(CONF_CHECKLIST)
    return refused_entity(hass, device_id, entity_id) if entity_id else None


def _copied_rule(rule: dict[str, Any], old: dict[str, Any]) -> dict[str, Any]:
    """A rule for another device: when it is off duty is copied, how its integration is handled is its own.

    How long the rule has to hold first is part of when, so it is copied: a longer wait unloads nothing more.
    A trial is copied as well: on trial is the safe way for a rule to start on another device.
    How often a start that failed is tried again is copied too: it unloads nothing, and it is the same number
    for nearly everybody.
    "Only mark it" is copied: it unloads nothing. A device that is only marked now stays so, whatever the
    rule that is copied says: a copy must not start to unload an integration somebody wanted left alone.
    The automations a rule switches off are never copied: they are about this device, and a copy must not
    start to switch other things off. Nor is the switch a wake or an event turns on: that is the plug of this device. Nor
    whether it is woken over the network: that turns the other device on, and nobody chose it for that one. Nor are
    its two scripts, for the same reason as the automations. Nor its checklists: what to do with a pump is not what to
    do with a mower.
    How early its integration starts is about how long this device takes, as the boot delay is. So is whether that
    delay ends when the device answers: the other one may have no address, or answer long before it is ready.
    And whether the delay follows the starts: nothing is learned for a device nobody chose it for.
    Nor when to charge its battery or to run it: the other device may have none, and not suffer from standing still.
    Nor which devices have to be back before it starts: that is about how this one is connected.
    Nor the app that is stopped with it: that acts on something else, and nobody chose it for the other one.
    Nor whether its integration runs for a minute at night: nobody chose that for the other one.
    Where it is kept is not copied: that is one device in one place. The note is, because it says why the rule is
    there. But not over a note the other device has: nobody would see that one go.
    """
    own = (
        CONF_BOOT_DELAY,
        CONF_BOOT_ANSWER,
        CONF_BOOT_AUTO,
        CONF_WHOLE,
        CONF_AUTOMATIONS,
        CONF_WAKE_LAN,
        CONF_WAKE_SWITCH,
        CONF_EVENT_SWITCH,
        *RULE_SCRIPTS,
        CONF_CHECKLIST,
        *RULE_CHECKLISTS,
        CONF_START_EARLY,
        CONF_START_AFTER,
        CONF_STOP_APP,
        CONF_CHARGE,
        CONF_EXERCISE,
        CONF_EXERCISE_TEXT,
        CONF_KEEP_LOGIN,
        CONF_UPDATE_CHECK,
        CONF_STORED_AT,
    )
    kept = {k: v for k, v in old.items() if k in own or (k in (CONF_MARK_ONLY, CONF_NOTE) and v)}
    return _switch_for_an_event(_early_when_known({k: v for k, v in rule.items() if k not in own} | kept))


# What `send_error` gets after the number of the message.
type Refusal = tuple[str, str] | tuple[str, str, str, str, dict[str, str] | None]


def refusal(key: str, about: dict[str, str] | None = None) -> Refusal:
    return key, _REFUSED[key], key, DOMAIN, about or None


async def refused_rules(
    hass: HomeAssistant, manager: OffDutyManager, device_id: str, rules: dict[str, dict[str, Any]]
) -> Refusal | None:
    """Why these devices cannot have these rules, or None. `device_id` is the one somebody is looking at."""
    rule = rules[device_id]
    unloads = rule[CONF_RULE] != RULE_MUST_STAY_ON
    if found := _refused_automation(hass, rule, manager.watched.get(device_id, {})):
        return refusal(found[0], {"entity": found[1]})
    refused = _refused_wake(hass, device_id, rule) or _refused_checklist(hass, device_id, rule)
    if refused := refused or refused_spare(hass, device_id, rule, manager.rules):
        return refusal(refused)
    for target, new in rules.items():
        # One it has already is looked at again before it is stopped: the rest of the rule can be changed meanwhile.
        named = new.get(CONF_STOP_APP)
        if named and named != manager.watched.get(target, {}).get(CONF_STOP_APP):
            if refused := await async_refused(hass, manager, target, new):
                return refusal(refused)
    checked = await _checked(hass, rule)
    for target in rules:
        if (device := dr.async_get(hass).async_get(target)) is None:
            return websocket_api.ERR_NOT_FOUND, "Device not found"
        if CONF_BATTERY_BELOW in rule and not battery(hass, target).found:
            return refusal(NO_BATTERY)
        if CONF_QUIET_HOURS in rule and (refused := quiet_problem(hass, target)):
            return refusal(refused)
        if found := _refused(hass, target, rule, checked, unloads):
            refused, about = found
            # The editor shows one device: say so when it is another one.
            return refusal(refused, about | ({"name": device_name(device)} if target != device_id else {}))
    # With the new rules in place: a device cannot follow itself, one that is never off duty, or one that follows it.
    for target, new in rules.items():
        # A device that has its rule from a label or a room can be followed like any other.
        if refused := refused_others(hass, {**manager.rules, **rules}, target, new):
            device = dr.async_get(hass).async_get(target)
            return refusal(refused, {"name": device_name(device)} if target != device_id else None)
        # Nor can it wait for one that waits for it. One it waited for before may be gone meanwhile.
        old = first_of(manager.watched.get(target, {}))
        if refused := refused_order(hass, {**manager.rules, **rules}, target, old):
            device = dr.async_get(hass).async_get(target)
            return refusal(refused, {"name": device_name(device)} if target != device_id else None)
    return None


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/rule/set",
        vol.Required(ATTR_DEVICE_ID): str,
        vol.Required("rule"): RULE_SCHEMA,
        # Other devices that get the same condition.
        vol.Optional("also", default=[]): [str],
        # The same device through another integration: it follows this one. See twins.py.
        vol.Optional("twins", default=[]): vol.All([str], vol.Length(max=MOST_TWINS)),
        # For the "by hand" rule: put the device off duty as part of saving.
        vol.Optional("set"): {
            vol.Optional(ATTR_UNTIL): cv.date,
            vol.Optional(ATTR_UNTIL_SEEN, default=False): cv.boolean,
        },
    }
)
@websocket_api.async_response
async def ws_rule_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Watch devices, or change the rule of ones that are watched. All of them are saved, or none."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    device_id, rule = msg[ATTR_DEVICE_ID], with_saved(manager, msg["rule"])
    unloads = rule[CONF_RULE] != RULE_MUST_STAY_ON
    if msg["also"] and not unloads:
        connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "A must-stay-on rule is for one device")
        return
    rules = {device_id: rule}
    for other in msg["also"]:
        if other != device_id:
            rules[other] = _copied_rule(rule, manager.watched.get(other, {}))
    if msg["twins"] and unloads:
        there = {twin.id for twin in twins_of(hass, device_id)}
        for twin in msg["twins"]:
            # One that got a rule meanwhile keeps it.
            if twin in there and twin not in manager.rules and twin not in rules:
                rules[twin] = twin_rule(device_id)
    if refused := await refused_rules(hass, manager, device_id, rules):
        connection.send_error(msg["id"], *refused)
        return
    devices = {**manager.watched, **rules}
    until = msg.get("set")
    unchanged = [target for target, new in rules.items() if manager.watched.get(target) == new]
    for target, new in rules.items():
        # The rule it has now, which may be the one of its label or room.
        old = manager.rules.get(target)
        # Set by hand or on holiday: that ends when the device gets another kind of rule, not when a
        # condition is added to the rule it has (which may change the shape the rule is kept in).
        if old is None or _kind(old) != _kind(new):
            manager.rule_replaced(target, new[CONF_RULE] == RULE_MUST_STAY_ON)
        if until is not None and target not in unchanged:
            manager.add_override(target, until.get(ATTR_UNTIL), until[ATTR_UNTIL_SEEN])
    if until is not None and unchanged:
        await manager.async_set(unchanged, until.get(ATTR_UNTIL), until[ATTR_UNTIL_SEEN], replace=True)
    _update_options(hass, manager, {CONF_DEVICES: devices})
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/rule/remove", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_rule_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop watching a device. The answer has the key to undo it with, for a short time."""
    if manager := _require_manager(hass, connection, msg):
        key = remember_device(hass, manager, msg[ATTR_DEVICE_ID])
        devices = {k: v for k, v in manager.watched.items() if k != msg[ATTR_DEVICE_ID]}
        _update_options(hass, manager, {CONF_DEVICES: devices})
        connection.send_result(msg["id"], {"undo": key})


_SEVERAL = vol.All([str], vol.Length(min=1))


@callback
def _own_rules(
    hass: HomeAssistant,
    manager: OffDutyManager,
    connection: websocket_api.ActiveConnection,
    msg: dict[str, Any],
    boot_delay: bool = False,
) -> dict[str, dict[str, Any]] | None:
    """The rule of each chosen device, as the options have it. All of them, or none.

    A device without a rule of its own cannot be changed here: one that is not watched, and one that has the
    rule of its label or room (that rule is changed for all its devices, where it is). With `boot_delay`, a
    device that must stay on neither: Off Duty never sets its integration up, so it has none. The first one
    that fails is named in the error, and None is returned.
    """
    watched, every = manager.watched, manager.rules
    found: dict[str, dict[str, Any]] = {}
    for device_id in msg[ATTR_DEVICE_ID]:
        rule = watched.get(device_id)
        refused = None
        if rule is None:
            refused = SEVERAL_GROUP_RULE if device_id in every else SEVERAL_NOT_WATCHED
        elif boot_delay and rule.get(CONF_RULE) == RULE_MUST_STAY_ON:
            refused = SEVERAL_NO_BOOT_DELAY
        if refused:
            device = dr.async_get(hass).async_get(device_id)
            names = {"name": device_name(device) if device else device_id}
            connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN, names)
            return None
        found[device_id] = rule
    return found


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/rules/boot_delay",
        vol.Required(ATTR_DEVICE_ID): _SEVERAL,
        # Without it: the default of the settings again.
        vol.Optional(CONF_BOOT_DELAY): _BOOT_DELAY,
    }
)
@callback
def ws_rules_boot_delay(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Change the boot delay of several devices, all in one save. Answers with how many rules changed.

    Only that key of each rule changes, and only of the devices that were chosen: a rule that includes the
    other devices of its integration gets it as its own, and nothing is copied to anybody else.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if (rules := _own_rules(hass, manager, connection, msg, boot_delay=True)) is None:
        return
    if CONF_BOOT_DELAY in msg:
        changed = {device_id: {**rule, CONF_BOOT_DELAY: msg[CONF_BOOT_DELAY]} for device_id, rule in rules.items()}
    else:
        changed = {
            k: {key: value for key, value in rule.items() if key != CONF_BOOT_DELAY} for k, rule in rules.items()
        }
    _update_options(hass, manager, {CONF_DEVICES: {**manager.watched, **changed}})
    connection.send_result(msg["id"], {"changed": sum(changed[device_id] != rules[device_id] for device_id in rules)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/rules/remove", vol.Required(ATTR_DEVICE_ID): _SEVERAL}
)
@callback
def ws_rules_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop watching several devices, all in one save. The answer has the one key that puts all of them back."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if (rules := _own_rules(hass, manager, connection, msg)) is None:
        return
    key = remember_devices(hass, manager, list(rules))
    _update_options(hass, manager, {CONF_DEVICES: {k: v for k, v in manager.watched.items() if k not in rules}})
    connection.send_result(msg["id"], {"undo": key, "removed": len(rules)})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/wait/skip", vol.Required(ATTR_DEVICE_ID): str})
@websocket_api.async_response
async def ws_wait_skip(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Off duty now, for a device whose rule holds but has not held long enough yet."""
    if manager := _require_manager(hass, connection, msg):
        await manager.async_skip_wait([msg[ATTR_DEVICE_ID]])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/try/now", vol.Required(ATTR_DEVICE_ID): str})
@websocket_api.async_response
async def ws_try_now(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Set up the integration of a device that did not start now, not at its next try."""
    if manager := _require_manager(hass, connection, msg):
        await manager.async_try_now([msg[ATTR_DEVICE_ID]])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/pause",
        vol.Exclusive(ATTR_MINUTES, "end"): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
        vol.Exclusive(ATTR_UNTIL_TIME, "end"): cv.time,
    }
)
@websocket_api.async_response
async def ws_pause(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Stop all unloading: for some minutes, until a time, or until somebody resumes."""
    if manager := _require_manager(hass, connection, msg):
        await manager.async_pause(wake_end(dt_util.utcnow(), msg.get(ATTR_MINUTES), msg.get(ATTR_UNTIL_TIME)))
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/resume"})
@websocket_api.async_response
async def ws_resume(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """End a pause."""
    if manager := _require_manager(hass, connection, msg):
        await manager.async_resume()
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/maintenance/start",
        vol.Required(ATTR_DEVICE_ID): str,
        vol.Exclusive(ATTR_MINUTES, "end"): vol.All(vol.Coerce(int), vol.Range(min=1, max=1440)),
        vol.Exclusive(ATTR_UNTIL_TIME, "end"): cv.time,
    }
)
@websocket_api.async_response
async def ws_maintenance_start(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Somebody works on a must-stay-on device: no alerts and no turning on, for a while or until done."""
    if manager := _require_manager(hass, connection, msg):
        state = manager.devices.get(msg[ATTR_DEVICE_ID])
        if state is None or not state.must_stay_on:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device is not one that must stay on")
            return
        until = wake_end(dt_util.utcnow(), msg.get(ATTR_MINUTES), msg.get(ATTR_UNTIL_TIME))
        await manager.async_start_maintenance([state.device_id], until)
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/maintenance/end", vol.Required(ATTR_DEVICE_ID): str})
@websocket_api.async_response
async def ws_maintenance_end(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """The work on a must-stay-on device is done: it is watched again from now."""
    if manager := _require_manager(hass, connection, msg):
        await manager.async_end_maintenance([msg[ATTR_DEVICE_ID]])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/lend",
        vol.Required(ATTR_DEVICE_ID): _SEVERAL,
        # To whom. Checked below: Home Assistant writes what a schema refuses in its log, and this is private. Never in
        # an action either: what an action is called with is an event everybody can read.
        vol.Optional("to", default=""): object,
        vol.Required("back"): cv.date,
    }
)
@websocket_api.async_response
async def ws_lend(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Set devices off duty because they are lent out, or lend them for longer. All of them, or none. See loans.py."""
    if manager := _require_manager(hass, connection, msg):
        chosen = list(dict.fromkeys(msg[ATTR_DEVICE_ID]))
        if any(device_id not in manager.devices or manager.devices[device_id].must_stay_on for device_id in chosen):
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        to = msg["to"].strip() if isinstance(msg["to"], str) else None
        if to is None or len(to) > MAX_NAME:
            connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "That name is too long.")
            return
        if not fits(msg["back"], dt_util.utcnow()):
            connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, "Choose today or a later day.")
            return
        await manager.async_lend(chosen, to, msg["back"])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/plan",
        vol.Required(ATTR_DEVICE_ID): _SEVERAL,
        # By the clock where Home Assistant is, whatever the clock of the browser says.
        vol.Required(ATTR_START): cv.datetime,
        vol.Required(ATTR_UNTIL): cv.datetime,
    }
)
@websocket_api.async_response
async def ws_plan(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Plan an off duty time once, for all of these devices or for none. See planned_off.py."""
    if manager := _require_manager(hass, connection, msg):
        chosen = list(dict.fromkeys(msg[ATTR_DEVICE_ID]))
        if any(device_id not in manager.devices for device_id in chosen):
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        start, until = moment(msg[ATTR_START]), moment(msg[ATTR_UNTIL])
        if found := manager.refused_plan(chosen, start, until):
            key, name = found
            connection.send_error(msg["id"], key, _REFUSED[key], key, DOMAIN, {"name": name})
            return
        await manager.async_plan(chosen, start, until)
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/plan/cancel",
        vol.Required(ATTR_DEVICE_ID): str,
        vol.Required(ATTR_START): cv.datetime,
    }
)
@websocket_api.async_response
async def ws_plan_cancel(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Take back one planned time of a device: the one that begins then."""
    if manager := _require_manager(hass, connection, msg):
        device_id = msg[ATTR_DEVICE_ID]
        if device_id not in manager.devices or not await manager.async_cancel_plan(
            [device_id], moment(msg[ATTR_START])
        ):
            connection.send_error(msg["id"], PLAN_NONE, _REFUSED[PLAN_NONE], PLAN_NONE, DOMAIN)
            return
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/season_done", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_season_done(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Somebody looked at what needs a look before this device is back. One that is over by now is no error."""
    if manager := _require_manager(hass, connection, msg):
        if msg[ATTR_DEVICE_ID] not in manager.devices:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        manager.async_season_done(msg[ATTR_DEVICE_ID])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/charged",
        vol.Required(ATTR_DEVICE_ID): str,
        # Which of its reminders.
        vol.Optional("reminder", default=CHARGE): vol.In(list(REMINDERS)),
    }
)
@callback
def ws_charged(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The battery of a device was charged, or it was run: that reminder is done, and the days are counted again.

    A reminder that is over by now is no error: the panel shows that by itself.
    """
    if manager := _require_manager(hass, connection, msg):
        if msg[ATTR_DEVICE_ID] not in manager.devices:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        manager.async_charged(msg[ATTR_DEVICE_ID], msg["reminder"])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/seen",
        vol.Exclusive(ATTR_DEVICE_ID, "about"): str,
        # The key of a cause that devices share, as the snapshot has it.
        vol.Exclusive("cause", "about"): str,
        # Of the device: the alerts whoever pressed was looking at.
        vol.Optional("alerts", default=list(SEEN_KINDS)): vol.All(vol.Length(min=1, max=10), [vol.In(SEEN_KINDS)]),
    }
)
@callback
def ws_seen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Somebody is on an alert that is open: it is not repeated for a day, and the others are told.

    An alert that is over by now is no error: the panel shows that by itself.
    """
    if manager := _require_manager(hass, connection, msg):
        if "cause" in msg:
            manager.async_seen_cause(msg["cause"])
        elif msg.get(ATTR_DEVICE_ID) in manager.devices:
            manager.async_seen([msg[ATTR_DEVICE_ID]], msg["alerts"])
        else:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
            return
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/trial/end", vol.Required(ATTR_DEVICE_ID): str})
@websocket_api.async_response
async def ws_trial_end(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Make the rule of a device real. For a device of a label or a room: the rule of that label or room."""
    if manager := _require_manager(hass, connection, msg):
        if not await manager.async_end_trial(msg[ATTR_DEVICE_ID]):
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule on trial")
            return
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/groups"})
@callback
def ws_groups(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Every label and room, with the devices that have its rule or would get it, and the ones left out."""
    if manager := _require_manager(hass, connection, msg):
        connection.send_result(msg["id"], choices(hass, manager.watched, manager.groups))


async def refused_group(
    hass: HomeAssistant,
    manager: OffDutyManager,
    kind: str,
    group_id: str,
    rule: dict[str, Any],
    own: dict[str, dict[str, Any]] | None = None,
) -> tuple[Refusal | None, list[dict[str, Any]], list[str]]:
    """Why a label or a room cannot have this rule, or None. With the list it is in then, and the devices that get it.

    `own`: the rules devices have of their own once it is saved, when that changes with it. Its devices had this very
    rule then, so its automations are no new ones.
    """
    old_group = (
        rule
        if own is not None
        else next((group for group in manager.groups if target_of(group) == (kind, group_id)), {})
    )
    if found := _refused_automation(hass, rule, old_group):
        return refusal(found[0], {"entity": found[1]}), [], []
    groups = with_group(manager.groups, {kind: group_id, **rule})
    own = manager.watched if own is None else own
    found = members(hass, own, groups)
    mine = [device_id for device_id, (_, source) in found.items() if (source.kind, source.id) == (kind, group_id)]
    rules = {**own, **{device_id: member for device_id, (member, _) in found.items()}}
    checked = await _checked(hass, rule)
    dev_reg = dr.async_get(hass)
    # Without a device yet, what does not depend on the device is still checked: the host, the template, the
    # person, and that the device to follow is watched.
    for device_id in mine or [""]:
        device = dev_reg.async_get(device_id)
        names = {"name": device_name(device)} if device else {}
        if refused := _refused(hass, device_id, rule, checked):
            return refusal(refused[0], refused[1] | names), [], []
        if problem := refused_others(hass, rules, device_id, rule):
            return refusal(problem, names), [], []
    return None, groups, mine


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/group/set", **_GROUP_TARGET, vol.Required("rule"): GROUP_RULE_SCHEMA}
)
@websocket_api.async_response
async def ws_group_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Give a label or a room a rule, or change the one it has. Every device it is for is checked first."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    kind, group_id = target_of(msg)
    if not group_id or name_of(hass, kind, group_id) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "Label or room not found")
        return
    rule = with_saved(manager, msg["rule"])
    refused, groups, mine = await refused_group(hass, manager, kind, group_id, rule)
    if refused:
        connection.send_error(msg["id"], *refused)
        return
    for device_id in mine:
        old = manager.rules.get(device_id)
        # As when a device gets another kind of rule of its own: what was set by hand ends.
        if old is None or _kind(old) != _kind(rule):
            manager.rule_replaced(device_id, rule[CONF_RULE] == RULE_MUST_STAY_ON)
    _update_options(hass, manager, {CONF_GROUPS: groups})
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/group/remove", **_GROUP_TARGET})
@callback
def ws_group_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete the rule of a label or a room. Its devices are not watched any more, unless another rule is for them."""
    if manager := _require_manager(hass, connection, msg):
        undo = remember_group(hass, manager, target_of(msg))
        groups = [group for group in manager.groups if target_of(group) != target_of(msg)]
        # Without one left, the options are as they were before the first one.
        options = {key: value for key, value in manager.entry.options.items() if key != CONF_GROUPS}
        hass.config_entries.async_update_entry(
            manager.entry, options=pruned(hass, bare_options(options | ({CONF_GROUPS: groups} if groups else {})))
        )
        connection.send_result(msg["id"], {"undo": undo})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/undo", vol.Required("undo"): str})
@websocket_api.async_response
async def ws_undo(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Put back a rule that was deleted a moment ago, with what Off Duty knew about its devices. See undo.py.

    The rule comes back as the options had it, so it is not checked again as a new rule is: one that could
    not work before the delete shows that again. What is checked is what may have changed since: the device
    is still there, and nothing else has taken the place of the rule. Rules that were deleted together come
    back together, in one save, or not at all.
    """
    # The delete reloads Off Duty, and that may still be going on: an undo right after it waits for it.
    for entry in hass.config_entries.async_entries(DOMAIN):
        async with entry.setup_lock:
            pass
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    deleted = kept(hass, msg["undo"])
    refused = None
    if deleted is None:
        refused = UNDO_GONE
    elif deleted.options is not None:
        # An import: only while the rules and settings are still as it left them.
        if dict(manager.entry.options) != deleted.after:
            refused = UNDO_CHANGED
    elif deleted.mode is not None:
        others = saved_modes(manager.entry.options)
        refused = refused_mode(others, deleted.mode["name"], deleted.mode["devices"])
    elif deleted.group is not None:
        if target_of(deleted.group) in map(target_of, manager.groups):
            refused = UNDO_OTHER_RULE
    elif any(device_id in manager.watched for device_id in deleted.rules):
        refused = UNDO_OTHER_RULE
    elif any(dr.async_get(hass).async_get(device_id) is None for device_id in deleted.rules):
        refused = UNDO_DEVICE_GONE
    if deleted is None or refused:
        connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN)
        return
    if deleted.mode is not None:
        modes = saved_modes(manager.entry.options)
        modes.insert(deleted.index, deleted.mode)
        if deleted.mode_since:
            # This manager writes it to the store when it stops, and the next one finds the mode it is about.
            manager.modes.on[deleted.mode["id"]] = deleted.mode_since
        manager.auto_modes.bring_back(deleted.mode["id"], deleted.mode_auto)
        _update_options(hass, manager, {CONF_MODES: modes})
        forget(hass, msg["undo"])
        connection.send_result(msg["id"])
        return
    # The saved conditions its rules use, or the one that was deleted itself.
    again = {CONF_SAVED_CONDITIONS: put_back(manager.entry.options, deleted.saved)}
    again |= put_back_tags(manager.entry.options, deleted.tags)
    # A device of a label or a room that got a rule of its own meanwhile keeps that, and what is known about it.
    back = [k for k in deleted.states if deleted.group is None or k not in manager.watched]
    history(hass).put_back(deleted.versions)
    manager.bring_back(
        {k: deleted.states[k] for k in back},
        by_hand(deleted, manager, back),
        {k: v for k, v in deleted.switches.items() if k in back},
    )
    if deleted.options is not None:
        # Every rule and setting as before the import, in one save. Rules the import added are gone again.
        hass.config_entries.async_update_entry(manager.entry, options=deleted.options)
    elif deleted.group is not None:
        groups = manager.groups
        groups.insert(deleted.index, deleted.group)
        _update_options(hass, manager, {CONF_GROUPS: groups, **again})
    else:
        _update_options(hass, manager, {CONF_DEVICES: {**manager.watched, **deleted.rules}, **again})
    forget(hass, msg["undo"])
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/mode/save",
        vol.Optional("mode"): vol.All(str, vol.Length(max=64)),
        **MODE_FIELDS,
        vol.Optional("auto"): vol.Any(None, MODE_AUTO),
    }
)
@callback
def ws_mode_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Make a mode, or change the one with the id `mode`. One that is on stays on, with its new devices.

    A device that is not watched or that must stay on is left out: a mode can do nothing with it.
    `auto`: how it starts and ends by itself, None for not. Without it that stays as it is.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    modes = saved_modes(manager.entry.options)
    at = next((index for index, one in enumerate(modes) if one["id"] == msg.get("mode")), None)
    if "mode" in msg and at is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "There is no such mode any more.")
        return
    watched = manager.devices
    devices = [d for d in dict.fromkeys(msg["devices"]) if d in watched and not watched[d].must_stay_on]
    if refused := refused_mode([one for index, one in enumerate(modes) if index != at], msg["name"], devices):
        connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN)
        return
    auto = wanted_auto(msg["auto"]) if "auto" in msg else modes[at].get("auto") if at is not None else None
    if "auto" in msg and auto and (refused := refused_auto(hass, auto)):
        connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN)
        return
    mode = {"id": msg.get("mode") or uuid4().hex[:12], **{key: msg[key] for key in ("name", "icon", "does")}}
    mode |= {"auto": auto} if auto else {}
    modes[slice(at, at + 1) if at is not None else slice(len(modes), None)] = [{**mode, "devices": devices}]
    _update_options(hass, manager, {CONF_MODES: modes})
    connection.send_result(msg["id"], {"mode": mode["id"]})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/mode/remove", vol.Required("mode"): str})
@callback
def ws_mode_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete a mode. When it is on, the rules of its devices decide again at once."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    undo = remember_mode(hass, manager, msg["mode"])
    if (mode := manager.modes.get(msg["mode"])) and mode.id in manager.modes.on:
        manager.mode_turned(mode, False)
    modes = [one for one in saved_modes(manager.entry.options) if one["id"] != msg["mode"]]
    # Without one left, the options are as they were before the first one.
    options = {key: value for key, value in manager.entry.options.items() if key != CONF_MODES}
    hass.config_entries.async_update_entry(manager.entry, options=options | ({CONF_MODES: modes} if modes else {}))
    connection.send_result(msg["id"], {"undo": undo})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/mode/turn", vol.Required("mode"): str, vol.Required("on"): bool}
)
@websocket_api.async_response
async def ws_mode_turn(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Turn a mode on or off, as its switch does."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    if manager.modes.get(msg["mode"]) is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "There is no such mode any more.")
        return
    await manager.async_turn_mode(msg["mode"], msg["on"])
    connection.send_result(msg["id"])


# How many rules are named when a saved condition cannot be deleted.
MAX_USED = 5


def _uses(
    hass: HomeAssistant, own: dict[str, dict[str, Any]], groups: list[dict[str, Any]], saved_id: str
) -> list[tuple[str, dict[str, Any], list[str]]]:
    """The rules that use a saved condition: whose each is, by name, the rule, and the devices that have it."""
    dev_reg = dr.async_get(hass)
    found = [
        (device_name(device) if (device := dev_reg.async_get(device_id)) else device_id, rule, [device_id])
        for device_id, rule in own.items()
        if saved_id in saved_in(rule)
    ]
    resolved = members(hass, own, groups)
    for group in groups:
        if saved_id in saved_in(group):
            kind, group_id = target_of(group)
            mine = [k for k, (_, source) in resolved.items() if (source.kind, source.id) == (kind, group_id)]
            found.append((name_of(hass, kind, group_id) or group_id, rule_of(group), mine))
    return found


async def _refused_saved(
    hass: HomeAssistant, manager: OffDutyManager, saved_id: str, condition: dict[str, Any]
) -> Refusal | None:
    """Why a saved condition cannot be this one, or None. Held against every device of every rule that uses it.

    Only this condition is looked at: that something else in one of those rules cannot work is no reason to refuse it.
    """
    options = manager.entry.options
    found = contents(options) | {saved_id: condition}
    own = {device_id: fill(rule, found) for device_id, rule in manager.watched.items()}
    groups = [fill(group, found) for group in manager.groups]
    every = {device_id: rule for device_id, (rule, _) in members(hass, own, groups).items()} | own
    checked = await _checked(hass, condition)
    others = condition[CONF_RULE] in (RULE_FOLLOWS, RULE_GONE)
    dev_reg = dr.async_get(hass)
    # Also when no rule uses it yet: what does not depend on the device.
    for name, rule, targets in _uses(hass, own, groups, saved_id) or [("", condition, [])]:
        if not can_turn(condition) and broken_in(rule) == SAVED_NOT_HERE:
            return refusal(SAVED_NOT_HERE, {"name": name})
        for target in targets or [""]:
            names = {"name": device_name(device)} if (device := dev_reg.async_get(target)) else {}
            if problem := _refused(hass, target, condition, checked):
                return refusal(problem[0], problem[1] | names)
            if others and (refused := refused_others(hass, every, target, rule)):
                return refusal(refused, names)
    return None


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/saved/save",
        # Which one is changed. Without it: a new one.
        vol.Optional(CONF_SAVED): vol.All(str, vol.Length(max=64)),
        vol.Required("name"): SAVED_NAMES,
        vol.Required(CONF_CONDITION): SAVED_SCHEMA,
    }
)
@websocket_api.async_response
async def ws_saved_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save a condition with a name, or change one: then for every rule that uses it, in one save.

    To its rules that is the same as when somebody changes the condition in each of them. All of them can have it, or
    nothing is saved: the error names the device that cannot. Another name alone changes no rule.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    before = dict(manager.entry.options)
    listed = saved_conditions(before)
    at = next((index for index, one in enumerate(listed) if one["id"] == msg.get(CONF_SAVED)), None)
    if CONF_SAVED in msg and at is None:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "There is no such condition any more.")
        return
    if key := refused_saved([one for index, one in enumerate(listed) if index != at], msg["name"]):
        connection.send_error(msg["id"], *refusal(key))
        return
    condition = msg[CONF_CONDITION]
    saved_id = msg.get(CONF_SAVED) or uuid4().hex[:12]
    new = at is None or listed[at][CONF_CONDITION] != condition
    if new:
        if refused := await _refused_saved(hass, manager, saved_id, condition):
            connection.send_error(msg["id"], *refused)
            return
        # Working a template out takes a moment: what somebody saved meanwhile must not be lost.
        if (manager := _require_manager(hass, connection, msg)) is None:
            return
        if dict(manager.entry.options) != before:
            connection.send_error(msg["id"], *refusal(SAVED_CHANGED))
            return
    one = {"id": saved_id, "name": msg["name"], CONF_CONDITION: condition}
    listed[slice(at, at + 1) if at is not None else slice(len(listed), None)] = [one]
    if new:
        found = {other["id"]: other[CONF_CONDITION] for other in listed}
        for device_id, old in manager.rules.items():
            # As when a device gets another kind of rule in the editor: what was set by hand ends.
            if saved_id in saved_in(old) and _kind(old) != _kind(fill(old, found)):
                manager.rule_replaced(device_id, False)
    _update_options(hass, manager, {CONF_SAVED_CONDITIONS: listed})
    connection.send_result(msg["id"], {CONF_SAVED: saved_id})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/saved/remove", vol.Required(CONF_SAVED): str})
@callback
def ws_saved_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Delete a saved condition that no rule uses. The answer has the key to undo it with, for a short time."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    listed = saved_conditions(manager.entry.options)
    left = [one for one in listed if one["id"] != msg[CONF_SAVED]]
    if len(left) == len(listed):
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "There is no such condition any more.")
        return
    if used := _uses(hass, manager.watched, manager.groups, msg[CONF_SAVED]):
        # The panel says how many there are. A few by name are enough to find them.
        names = ", ".join([name for name, _, _ in used[:MAX_USED]] + ["…"] * (len(used) > MAX_USED))
        connection.send_error(msg["id"], *refusal(SAVED_USED, {"names": names}))
        return
    undo = remember_saved(hass, manager, msg[CONF_SAVED])
    _update_options(hass, manager, {CONF_SAVED_CONDITIONS: left})
    connection.send_result(msg["id"], {"undo": undo})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/apps", vol.Required(ATTR_DEVICE_ID): vol.All(str, vol.Length(max=64))}
)
@websocket_api.async_response
async def ws_apps(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The apps the rule of a device can stop. `apps` is null without a Supervisor, or when it does not answer."""
    if manager := _require_manager(hass, connection, msg):
        connection.send_result(msg["id"], {"apps": await async_choices(hass, manager, msg[ATTR_DEVICE_ID])})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/tags"})
@callback
def ws_tags(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The NFC tags Home Assistant knows, each with the device it does something for, or None. See tags.py."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    links = {link["tag"]: link["device"] for link in saved_tags(manager.entry.options)}
    counts = {device_id for device_id, state in manager.devices.items() if not state.must_stay_on}
    found = [
        {**tag, "device": device if (device := links.get(tag["tag"])) in counts else None} for tag in known_tags(hass)
    ]
    connection.send_result(msg["id"], {"tags": found})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/tag/link",
        vol.Required(ATTR_DEVICE_ID): vol.All(str, vol.Length(max=64)),
        vol.Required("tag"): vol.All(str, vol.Length(max=64)),
        vol.Required("does"): vol.In(TAG_DOES),
    }
)
@callback
def ws_tag_link(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Have a tag do something for a device, or something else than it did for that device."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    device_id, tag = msg[ATTR_DEVICE_ID], msg["tag"]
    if device_id not in manager.devices:
        connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "That device has no rule")
        return
    if found := refused_tag(hass, manager, device_id, tag):
        connection.send_error(msg["id"], *refusal(found[0], {"name": found[1]} if found[0] == TAG_TAKEN else None))
        return
    links = saved_tags(manager.entry.options)
    link = {"tag": tag, "device": device_id, "does": msg["does"]}
    # In its place when it does something for this device already.
    at = next((index for index, one in enumerate(links) if one["tag"] == tag), len(links))
    links[at : at + 1] = [link]
    _update_options(hass, manager, {CONF_TAGS: links})
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/tag/unlink", vol.Required("tag"): vol.All(str, vol.Length(max=64))}
)
@callback
def ws_tag_unlink(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Have a tag do nothing any more. Also for one that was deleted in Home Assistant."""
    if manager := _require_manager(hass, connection, msg):
        left = [link for link in saved_tags(manager.entry.options) if link["tag"] != msg["tag"]]
        _update_options(hass, manager, {CONF_TAGS: left})
        connection.send_result(msg["id"])


# The settings, each with what it may be. A file that is imported is held against the same ones: see transfer.py.
SETTINGS: dict[str, Any] = {
    CONF_BOOT_DELAY: _BOOT_DELAY,
    # In seconds. 0: integrations may start at the same moment. See start_order.py.
    CONF_STAGGER: vol.All(vol.Coerce(int), vol.Range(min=0, max=MAX_STAGGER)),
    CONF_MISSING_MINUTES: _MISSING_MINUTES,
    CONF_SUGGESTIONS: cv.boolean,
    CONF_SHOW_REASON: cv.boolean,
    CONF_GROUP_ALERTS: cv.boolean,
    # Buttons under the alerts that go to a phone. See buttons.py.
    CONF_ALERT_BUTTONS: cv.boolean,
    # One message after a power cut. See power.py.
    CONF_POWER_REPORT: cv.boolean,
    # One message when a holiday is over. See holiday_report.py.
    CONF_HOLIDAY_REPORT: cv.boolean,
    # Tell of a battery that probably runs out within two weeks. See forecast.py.
    CONF_BATTERY_FORECAST: cv.boolean,
    # In days. 0: nobody looks ahead. See season_start.py.
    CONF_SEASON_CHECK: vol.All(vol.Coerce(int), vol.Range(min=0, max=season_start.MAX_DAYS)),
    # Do not disturb: on or off, and from when until when ("HH:MM", local time). Two equal times are no time at all.
    CONF_DND: cv.boolean,
    CONF_DND_FROM: _clock,
    CONF_DND_TO: _clock,
    # 0 turns this alert off.
    CONF_NOT_BACK_MINUTES: vol.All(vol.Coerce(float), vol.Range(min=0, max=1440)),
    CONF_NOTIFY: _NOTIFY,
    # In hours. 0 sends an alert once.
    CONF_NOTIFY_REPEAT: vol.All(vol.Coerce(float), vol.Range(min=0, max=168)),
    # Where an alert goes as well when nobody reacts, and after how many minutes. See escalation.py.
    CONF_ESCALATE_TO: _NOTIFY,
    CONF_ESCALATE_MINUTES: vol.All(vol.Coerce(float), vol.Range(min=MIN_ESCALATE_MINUTES, max=MAX_ESCALATE_MINUTES)),
    # The weekly summary: on or off, its weekday and its time of day ("HH:MM"), in local time.
    CONF_SUMMARY: cv.boolean,
    CONF_SUMMARY_DAY: vol.In(WEEKDAYS),
    CONF_SUMMARY_TIME: _clock,
    # Holiday mode by itself: after everybody has been away for some hours (the persons that count; none means
    # everybody), during the events of a calendar ("" is off) with a word or any, and whether the first
    # person at home ends it. See holidays.py.
    CONF_HOLIDAY_AWAY: cv.boolean,
    CONF_HOLIDAY_HOURS: vol.All(vol.Coerce(float), vol.Range(min=MIN_HOLIDAY_HOURS, max=MAX_HOLIDAY_HOURS)),
    CONF_HOLIDAY_PERSONS: vol.All(vol.Length(max=MAX_HOLIDAY_PERSONS), [cv.entity_domain(PERSON_DOMAIN)], vol.Unique()),
    CONF_HOLIDAY_CALENDAR: vol.Any("", cv.entity_domain(CALENDAR_DOMAIN)),
    CONF_HOLIDAY_WORD: vol.All(cv.string, vol.Length(max=MAX_WORD_LENGTH)),
    CONF_HOLIDAY_END_HOME: cv.boolean,
    # In kilometres: it ends already when somebody this near is on the way home. 0 is off. See coming_home.py.
    CONF_HOLIDAY_NEAR: vol.All(vol.Coerce(float), vol.Any(0, vol.Range(min=MIN_HOLIDAY_NEAR, max=MAX_HOLIDAY_NEAR))),
    # Which days are public holidays: a calendar, or a sensor of the Workday integration. "" is off. See
    # public_holidays.py. Not a part of holiday mode.
    CONF_PUBLIC_FROM: vol.Any("", cv.entity_domain([CALENDAR_DOMAIN, "binary_sensor"])),
    # What says whether the internet is there. "" is nothing. See internet.py.
    CONF_INTERNET: vol.Any("", cv.entity_domain("binary_sensor")),
    # What a kWh costs, for the money next to the energy that was not used. 0 shows no money. See energy.py.
    CONF_ENERGY_PRICE: vol.All(vol.Coerce(float), vol.Range(min=0, max=MAX_ENERGY_PRICE)),
    # The users who may look at the panel without being an administrator, by user id. See access.py.
    CONF_READERS: vol.All(vol.Length(max=MAX_READERS), [vol.All(str, vol.Length(min=1, max=64))], vol.Unique()),
    # Whether only administrators may use the actions and switches, except to wake a device. See access.py.
    CONF_ADMINS_CONTROL: cv.boolean,
    # Whether other users then ask for a wake instead of waking. See asking.py.
    CONF_ASK_TO_WAKE: cv.boolean,
}
_ALWAYS_SENT = (CONF_BOOT_DELAY, CONF_MISSING_MINUTES)
# The settings a file of rules never carries: they name things of this house. See transfer.py.
# A file never turns on holiday mode by itself either: it would unload a house the file was not written for.
# And the price of a kWh is the one of this house, as are its users: a file never says who may look,
# or who may control Off Duty. Public holidays come from an entity of this house, too,
# and so does whether the internet is there. Whether anybody is followed on the way home is not for a file to say.
NOT_IN_A_FILE = (
    CONF_NOTIFY,
    CONF_ESCALATE_TO,
    CONF_HOLIDAY_AWAY,
    CONF_HOLIDAY_PERSONS,
    CONF_HOLIDAY_CALENDAR,
    CONF_HOLIDAY_WORD,
    CONF_HOLIDAY_NEAR,
    CONF_PUBLIC_FROM,
    CONF_INTERNET,
    # Not one of SETTINGS: it has a command of its own. Named here all the same, so that nobody adds it to a file.
    CONF_WATCHDOG,
    CONF_HOUSES,
    CONF_ENERGY_PRICE,
    CONF_READERS,
    CONF_ADMINS_CONTROL,
    CONF_ASK_TO_WAKE,
)


_CANNOT_ASK = {
    NOT_NEEDED: "You do not need to ask.",
    UNKNOWN: "Off Duty does not watch this device.",
    NOT_OFF: "This device is not off duty.",
    OPEN: "Somebody asked already.",
    TOO_MANY: "That was asked too often. Try again in an hour.",
}


@websocket_api.websocket_command(
    {vol.Required("type"): "off_duty/ask", vol.Required(ATTR_DEVICE_ID): vol.All(str, vol.Length(max=64))}
)
@callback
def ws_ask(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Ask an administrator to wake a device. For every user who is logged in: asking.py says who may, and for what."""
    if manager := _require_manager(hass, connection, msg):
        try:
            manager.asking.ask(manager, connection.user, msg[ATTR_DEVICE_ID])
        except CannotAsk as err:
            connection.send_error(msg["id"], err.key, _CANNOT_ASK[err.key])
            return
        connection.send_result(msg["id"])


@websocket_api.websocket_command({vol.Required("type"): "off_duty/ask/subscribe"})
@callback
def ws_ask_subscribe(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send whether this user asks for a wake, with their own requests, and again each time that changes.

    For every user who is logged in, because the dashboard card is for all of them. There is nothing in it about
    anybody else.
    """
    last: dict[str, Any] | None = None

    @callback
    def send() -> None:
        nonlocal last
        now = asking(hass).shown_to(connection.user)
        if now != last:
            last = now
            connection.send_event(msg["id"], now)

    connection.subscriptions[msg["id"]] = async_dispatcher_connect(hass, SIGNAL_UPDATE, send)
    connection.send_result(msg["id"])
    send()


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/ask/answer",
        vol.Required(ATTR_DEVICE_ID): str,
        vol.Required("answer"): vol.In([ASK_WHILE, ASK_RULE, ASK_NO]),
    }
)
@websocket_api.async_response
async def ws_ask_answer(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """An administrator answers a request in the panel, as with the buttons on a phone."""
    if manager := _require_manager(hass, connection, msg):
        state = manager.devices.get(msg[ATTR_DEVICE_ID])
        if state is None or not await manager.asking.async_answer(manager, state, msg["answer"], connection.user):
            connection.send_error(msg["id"], "over", "That request is over.")
            return
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/users"})
@websocket_api.async_response
async def ws_users(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The users of Home Assistant, for "Who sees the panel" in Settings. Only an administrator gets them."""
    users = [user for user in await hass.auth.async_get_users() if not user.system_generated and user.is_active]
    users.sort(key=lambda user: (not user.is_admin, (user.name or "").casefold()))
    connection.send_result(
        msg["id"], [{"id": user.id, "name": user.name or "", "admin": user.is_admin} for user in users]
    )


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/settings",
        **{(vol.Required if key in _ALWAYS_SENT else vol.Optional)(key): value for key, value in SETTINGS.items()},
        vol.Optional("holiday_devices"): vol.All(vol.Length(max=MAX_HOLIDAY_DEVICES), [str]),
    }
)
@websocket_api.async_response
async def ws_settings(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Change the defaults.

    With `holiday_devices`: also which devices a holiday is for, for one that starts by itself. Kept as the
    last choice, as when a holiday is started; nothing is started by this.
    """
    # Before the manager is asked for: nothing may wait between that and the save.
    readers = await async_may_be_readers(hass, msg[CONF_READERS]) if CONF_READERS in msg else None
    if manager := _require_manager(hass, connection, msg):
        source = msg.get(CONF_PUBLIC_FROM)
        # Only another one: the settings can be saved while the one from before is gone.
        refused = source and source != manager.public_holidays.source and refused_source(hass, source)
        internet = msg.get(CONF_INTERNET)
        if not refused and internet and internet != manager.internet:
            unloads = {s.entry_id for s in manager.devices.values() if s.entry_id and not s.must_stay_on}
            refused = refused_internet(hass, internet, unloads)
        if refused := refused_holiday(hass, msg) or refused:
            connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN)
            return
        if readers is not None:
            msg = {**msg, CONF_READERS: readers}
        if (chosen := msg.get("holiday_devices")) is not None:
            devices = manager.devices
            manager.remember_holiday_devices([d for d in chosen if d in devices and not devices[d].must_stay_on])
        _update_options(hass, manager, {k: v for k, v in msg.items() if k not in ("id", "type", "holiday_devices")})
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/notify/test", vol.Required(CONF_NOTIFY): _NOTIFY})
@websocket_api.async_response
async def ws_notify_test(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send a sample of an alert to these places, saved or not. Nothing of it is in the log or counted."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    places = msg[CONF_NOTIFY]
    if not sample.begin(hass, places, dt_util.utcnow()):
        connection.send_error(msg["id"], "too_soon", "Wait 10 seconds between two tests.")
        return
    for target in places:
        try:
            await manager.alerts.async_send_test(target)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises is the answer
            connection.send_error(msg["id"], "notify_failed", f"{target}: {err}")
            return
    connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/watchdog/set",
        # Checked by hand: a value that does not fit a schema ends up in the log of Home Assistant.
        vol.Required("address"): object,
    }
)
@callback
def ws_watchdog_set(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Save the address of the outside watchdog, or take it away with "". The first call follows by itself."""
    if manager := _require_manager(hass, connection, msg):
        try:
            address = watchdog.checked(msg["address"])
        except watchdog.Refused as err:
            connection.send_error(msg["id"], err.code, _REFUSED[err.code], err.code, DOMAIN)
            return
        _update_options(hass, manager, {CONF_WATCHDOG: address})
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/watchdog/test"})
@websocket_api.async_response
async def ws_watchdog_test(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Call the saved address now. Answers with what came of it, as the snapshot has it."""
    if manager := _require_manager(hass, connection, msg):
        try:
            connection.send_result(msg["id"], await manager.watchdog.async_test())
        except watchdog.Refused as err:
            connection.send_error(msg["id"], err.code, _REFUSED[err.code], err.code, DOMAIN)


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/house/save",
        # The id of one that is there already. An empty address and token then stay as they are.
        vol.Optional("house"): vol.All(str, vol.Length(max=64)),
        # Checked by hand: a value that does not fit a schema ends up in the log of Home Assistant.
        vol.Required("name"): object,
        vol.Required("address"): object,
        vol.Required("token"): object,
    }
)
@websocket_api.async_response
async def ws_house_save(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Add another house, or change one. Saved only when it answers, and as it should: see houses.py."""
    if (manager := _require_manager(hass, connection, msg)) is None:
        return

    def typed(manager: OffDutyManager) -> dict[str, str]:
        return houses.checked(manager.entry.options, msg.get("house"), msg["name"], msg["address"], msg["token"])

    try:
        house = typed(manager)
        # Another name only needs no try.
        if house["id"] != msg.get("house"):
            code, status = await houses.async_check(hass, house)
            if code != houses.CONNECTED:
                connection.send_error(
                    msg["id"],
                    houses.NOT_REACHED,
                    houses.WHY[code],
                    houses.NOT_REACHED,
                    DOMAIN,
                    {"code": code, "status": str(status or "")},
                )
                return
        # That took a while: Off Duty may have been reloaded, and another house saved or removed.
        if (manager := _require_manager(hass, connection, msg)) is None:
            return
        house = typed(manager)
    except houses.Refused as err:
        connection.send_error(msg["id"], err.code, _REFUSED[err.code], err.code, DOMAIN)
        return
    there = houses.saved(manager.entry.options)
    if "house" in msg:
        there = [house if one["id"] == msg["house"] else one for one in there]
    else:
        there.append(house)
    _update_options(hass, manager, {CONF_HOUSES: there})
    connection.send_result(msg["id"])


_HOUSE = {vol.Required("house"): vol.All(str, vol.Length(max=64))}


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/house/remove", **_HOUSE})
@callback
def ws_house_remove(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Forget another house, with its address and token. There is no undo: nothing keeps the token."""
    if manager := _require_manager(hass, connection, msg):
        there = [one for one in houses.saved(manager.entry.options) if one["id"] != msg["house"]]
        _update_options(hass, manager, {CONF_HOUSES: there})
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/house/try", **_HOUSE})
@callback
def ws_house_try(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Connect to another house now, also when that was given up. What comes of it is in the next snapshot."""
    if manager := _require_manager(hass, connection, msg):
        try:
            manager.houses.again(msg["house"])
        except houses.Refused as err:
            connection.send_error(msg["id"], err.code, _REFUSED[err.code], err.code, DOMAIN)
            return
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/house/link", **_HOUSE})
@callback
def ws_house_link(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The address of the panel of another house, for the link in an open row. The snapshot has only its host."""
    if manager := _require_manager(hass, connection, msg):
        try:
            connection.send_result(msg["id"], {"link": manager.houses.link(msg["house"])})
        except houses.Refused as err:
            connection.send_error(msg["id"], err.code, _REFUSED[err.code], err.code, DOMAIN)


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/summary/send"})
@websocket_api.async_response
async def ws_summary_send(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Send the weekly summary as it would be now, to the saved places. The week's own summary still comes."""
    if manager := _require_manager(hass, connection, msg):
        if not manager.alerts.notify:
            connection.send_error(msg["id"], "no_targets", "Choose where to send alerts first.")
        elif failed := await manager.summary.async_send_now():
            connection.send_error(msg["id"], "notify_failed", failed[0])
        else:
            connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/suggestions/scan"})
@websocket_api.async_response
async def ws_suggestions_scan(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Look through the history now instead of tomorrow. Answers with the number of suggestions."""
    if manager := _require_manager(hass, connection, msg):
        try:
            await manager.scanner.async_scan()
        except HomeAssistantError as err:
            connection.send_error(msg["id"], err.translation_key or "failed", str(err))
            return
        connection.send_result(msg["id"], {"found": len(manager.scanner.snapshot()["items"])})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/suggestions/ignore",
        vol.Required(ATTR_DEVICE_ID): str,
        # Of a device with a rule: "rule" for a better one (better_rule.py), nothing for its boot delay.
        # "season" for a rule with dates (seasonal.py), "power" for an alert about its power (power_check.py).
        # Of any device: "log" for the lines its integration writes (noisy.py), "cause" for its integration being gone.
        vol.Optional("about"): vol.In(["rule", "season", "power", "log", "cause"]),
    }
)
@callback
def ws_suggestions_ignore(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Never suggest this device again. For a device with a rule: not the boot delay that is suggested for it now.

    With `about`: only not the better rule, not the one with dates, or not the lines its integration writes to the log.
    """
    if manager := _require_manager(hass, connection, msg):
        if msg.get("about") == "log":
            manager.noisy.async_ignore(msg[ATTR_DEVICE_ID])
        elif msg.get("about") == "cause":
            manager.scanner.async_ignore_cause(msg[ATTR_DEVICE_ID])
        elif msg.get("about") == "power":
            manager.ignore_check(msg[ATTR_DEVICE_ID])
        elif msg.get("about") == "season":
            manager.ignore_season(msg[ATTR_DEVICE_ID])
        elif msg.get("about"):
            manager.ignore_better(msg[ATTR_DEVICE_ID])
        elif msg[ATTR_DEVICE_ID] in manager.devices:
            manager.ignore_boot(msg[ATTR_DEVICE_ID])
        else:
            manager.scanner.async_ignore(msg[ATTR_DEVICE_ID])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/suggestions/none",
        vol.Required(ATTR_DEVICE_ID): vol.All(list, vol.Length(min=1, max=MOST_NEW), [str]),
    }
)
@callback
def ws_suggestions_none(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Several new devices that were asked about in one line: none of them needs a rule."""
    if manager := _require_manager(hass, connection, msg):
        manager.new_devices.async_none(msg[ATTR_DEVICE_ID])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/suggestions/keep", vol.Required(ATTR_DEVICE_ID): str})
@callback
def ws_suggestions_keep(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Keep a rule that was suggested for a look because it was not used. It is suggested again after as long again."""
    if manager := _require_manager(hass, connection, msg):
        manager.keep_unused(msg[ATTR_DEVICE_ID])
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/suggestions/forgotten",
        vol.Required(ATTR_DEVICE_ID): str,
        # "later": ask again in 6 months. "keep": do not ask again. The third answer is off_duty/rule/remove.
        vol.Required("answer"): vol.In(("later", "keep")),
    }
)
@callback
def ws_suggestions_forgotten(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Somebody still has a device that has been off duty for half a year."""
    if manager := _require_manager(hass, connection, msg):
        manager.answer_forgotten(msg[ATTR_DEVICE_ID], msg["answer"] == "keep")
        connection.send_result(msg["id"])


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/suggestions/reset"})
@websocket_api.async_response
async def ws_suggestions_reset(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Suggest ignored devices again. They were left out of the last look, so take a new one."""
    if manager := _require_manager(hass, connection, msg):
        manager.scanner.async_forget_ignored()
        try:
            await manager.scanner.async_scan()
        except HomeAssistantError as err:
            connection.send_error(msg["id"], err.translation_key or "failed", str(err))
            return
        connection.send_result(msg["id"], {"found": len(manager.scanner.snapshot()["items"])})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/suggestions/watch",
        vol.Required(ATTR_DEVICE_ID): vol.All([str], vol.Length(min=1)),
    }
)
@callback
def ws_suggestions_watch(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """Give suggested devices the rule "must stay on", all in one save. Answers with how many got it.

    Only devices that are suggested for it right now. The rule is the plain one: no switch to turn on
    again, no battery or quiet warning. Those are for somebody to choose in the editor.
    """
    if manager := _require_manager(hass, connection, msg):
        chosen = manager.scanner.to_watch(msg[ATTR_DEVICE_ID])
        if not chosen:
            connection.send_error(msg["id"], websocket_api.ERR_NOT_FOUND, "None of these devices is suggested")
            return
        rules = {device_id: {CONF_RULE: RULE_MUST_STAY_ON} for device_id in chosen}
        _update_options(hass, manager, {CONF_DEVICES: {**manager.watched, **rules}})
        connection.send_result(msg["id"], {"watched": len(chosen)})


@websocket_api.require_admin
@websocket_api.websocket_command(
    {
        vol.Required("type"): "off_duty/suggestions/accept",
        vol.Required(ATTR_DEVICE_ID): vol.All([str], vol.Length(min=1, max=MAX_ACCEPTED)),
    }
)
@websocket_api.async_response
async def ws_suggestions_accept(
    hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]
) -> None:
    """Give suggested devices the rule they are suggested with, all in one save. Answers with how many got it.

    For the first time guide. Each rule is the one the editor fills in for that suggestion, and it goes through
    the checks of a rule that is saved there: the same schema, and the same reasons to refuse it. Only devices
    that are suggested with a rule right now. All of them or none: the error names the device.
    """
    if (manager := _require_manager(hass, connection, msg)) is None:
        return
    offered = manager.scanner.ready_rules()
    rules: dict[str, dict[str, Any]] = {}
    for device_id in dict.fromkeys(msg[ATTR_DEVICE_ID]):
        device = dr.async_get(hass).async_get(device_id)
        names = {"name": device_name(device) if device else device_id}
        if device_id not in offered:
            connection.send_error(msg["id"], NOT_SUGGESTED, _REFUSED[NOT_SUGGESTED], NOT_SUGGESTED, DOMAIN, names)
            return
        try:
            rule = with_saved(manager, RULE_SCHEMA(offered[device_id]))
        except vol.Invalid as err:
            connection.send_error(msg["id"], websocket_api.ERR_INVALID_FORMAT, f"{names['name']}: {err}")
            return
        if found := _refused(hass, device_id, rule, await _checked(hass, rule)):
            refused, about = found
            connection.send_error(msg["id"], refused, _REFUSED[refused], refused, DOMAIN, about | names)
            return
        rules[device_id] = rule
    _update_options(hass, manager, {CONF_DEVICES: {**manager.watched, **rules}})
    connection.send_result(msg["id"], {"accepted": len(rules)})


@websocket_api.require_admin
@websocket_api.websocket_command({vol.Required("type"): "off_duty/guide/seen"})
@callback
def ws_guide_seen(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
    """The first time guide was closed. It does not open by itself again, on any screen."""
    if manager := _require_manager(hass, connection, msg):
        manager.async_guide_seen()
        connection.send_result(msg["id"])


def _kind(rule: dict) -> str | None:
    """The kind of the first condition: what the rule is, whatever shape it is kept in."""
    return next((condition[CONF_RULE] for condition in conditions(rule)), rule.get(CONF_RULE))


@callback
def _update_options(hass: HomeAssistant, manager: OffDutyManager, changes: dict[str, Any]) -> None:
    """Save the options. Off Duty's update listener reloads it when they really changed."""
    options = pruned(hass, bare_options({**manager.entry.options, **changes}))
    hass.config_entries.async_update_entry(manager.entry, options=options)
