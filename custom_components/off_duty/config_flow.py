"""Config flow (one step, no settings) and the options flow that manages watched devices."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import voluptuous as vol
from homeassistant.config_entries import ConfigEntry, ConfigFlow, ConfigFlowResult, OptionsFlow
from homeassistant.core import callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import selector
from homeassistant.util import dt as dt_util

from . import disturb, season_start
from .alerts import targets
from .apps import async_choices, async_refused
from .automations import refused_automation
from .charge import REMINDERS
from .const import (
    AUTOMATION_DOMAIN,
    CALENDAR_DOMAIN,
    CONF_ABOVE,
    CONF_ALERT_BUTTONS,
    CONF_ATTRIBUTE,
    CONF_AUTOMATIONS,
    CONF_BATTERY_BELOW,
    CONF_BATTERY_FORECAST,
    CONF_BELOW,
    CONF_BOOT_ANSWER,
    CONF_BOOT_AUTO,
    CONF_BOOT_DELAY,
    CONF_CAN_WAIT,
    CONF_CHECKLIST,
    CONF_CYCLE,
    CONF_DAYS,
    CONF_DEVICES,
    CONF_DND,
    CONF_DND_FROM,
    CONF_DND_TO,
    CONF_END,
    CONF_END_OFFSET,
    CONF_ENTITY,
    CONF_ESCALATE_MINUTES,
    CONF_ESCALATE_TO,
    CONF_EXERCISE,
    CONF_EXERCISE_TEXT,
    CONF_FOLLOWED,
    CONF_GROUP_ALERTS,
    CONF_HOLIDAY_REPORT,
    CONF_HOST,
    CONF_HOURS,
    CONF_KEEP_LOGIN,
    CONF_MARK_ONLY,
    CONF_MINUTES,
    CONF_MISSING_MINUTES,
    CONF_NEGATE,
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
    CONF_ROOM,
    CONF_RULE,
    CONF_SEASON_CHECK,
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
    CONF_TEMPLATE,
    CONF_TRIAL_DAYS,
    CONF_TRIAL_UNTIL,
    CONF_TRIES,
    CONF_TURN_ON,
    CONF_UPDATE_CHECK,
    CONF_VALUE_ABOVE,
    CONF_VALUE_BELOW,
    CONF_VALUE_ENTITY,
    CONF_VALUE_MINUTES,
    CONF_WAIT,
    CONF_WAITS,
    CONF_WAKE_LAN,
    CONF_WAKE_SWITCH,
    CONF_WATTS,
    CONF_WEEKS,
    CONF_WHOLE,
    CONF_WORD,
    CYCLE_FROM,
    CYCLE_OFF,
    CYCLE_ON,
    DEFAULT_AWAY_MINUTES,
    DEFAULT_BOOT_DELAY,
    DEFAULT_ESCALATE_MINUTES,
    DEFAULT_GONE_MINUTES,
    DEFAULT_IDLE_HOURS,
    DEFAULT_MINUTES,
    DEFAULT_MISSING_MINUTES,
    DEFAULT_NOT_BACK_MINUTES,
    DEFAULT_NUMBER_MINUTES,
    DEFAULT_ROOM_MINUTES,
    DEFAULT_STAGGER,
    DEFAULT_STUCK_HOURS,
    DEFAULT_SUMMARY_DAY,
    DEFAULT_SUMMARY_TIME,
    DEFAULT_VALUE_MINUTES,
    DEFAULT_WATTS,
    DOMAIN,
    MAX_ATTRIBUTE_LENGTH,
    MAX_AUTOMATIONS,
    MAX_AWAY_MINUTES,
    MAX_BATTERY_BELOW,
    MAX_CHARGE_DAYS,
    MAX_CHECKLIST,
    MAX_CHECKLIST_LINE,
    MAX_CYCLE_DAYS,
    MAX_ESCALATE_MINUTES,
    MAX_EXERCISE_TEXT_LENGTH,
    MAX_GONE_MINUTES,
    MAX_IDLE_HOURS,
    MAX_KEEP_LOGIN,
    MAX_NO_ANSWER_MINUTES,
    MAX_NOTE_LENGTH,
    MAX_NUMBER_MINUTES,
    MAX_QUIET_HOURS,
    MAX_ROOM_MINUTES,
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
    MAX_WORD_LENGTH,
    MIN_CHARGE_DAYS,
    MIN_ESCALATE_MINUTES,
    MIN_IDLE_HOURS,
    MIN_KEEP_LOGIN,
    MIN_SUN_BELOW,
    NUMBER_DOMAINS,
    ON_FAIL_ALERT,
    ON_FAIL_RELOAD,
    PERSON_DOMAIN,
    PUBLIC_AS_SUNDAY,
    PUBLIC_SKIP,
    ROOM_SENSORS,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_CHECKLISTS,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
    RULE_NO_ANSWER,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SCRIPTS,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TIMES,
    RULES,
    SCRIPT_DOMAIN,
    SWITCH_DOMAINS,
    TODO_DOMAIN,
    TURN_ON_AFTER_OUTAGE,
    TURN_ON_ALWAYS,
    TURNABLE,
    WEEKDAYS,
    WEEKS_EVEN,
    WEEKS_ODD,
)
from .devices import above, refused_away, refused_calendar, refused_entity, refused_follow, siblings
from .groups import members
from .health import battery, quiet_problem
from .hosts import find_host
from .internet import needs_internet
from .pings import clean_host, refused_host
from .reached import refused_gone
from .rooms import refused_room
from .rules import (
    UNSEEN,
    closed,
    each_once,
    everything,
    known_ahead,
    parse_clock,
    parse_cycle,
    parse_month_day,
    parse_waits,
    plain_wait,
    with_waits,
    without_power,
)
from .saved_conditions import filled
from .signal_watch import signal_sensors
from .spare import refused_spare
from .start_order import can_be_first, first_of, refused_order
from .tags import pruned
from .templates import async_check, refused_template
from .visits import update_entities
from .wake_lan import addresses

CONF_DEVICE = "device"
# The other device of a gone rule. The rule keeps it as device, whose label is about a device to follow.
_REACHED = "reached"
# The rule keeps these as start and end. The form needs its own names: their labels are about dates.
CYCLE_FIELDS = {CYCLE_ON: "cycle_on", CYCLE_OFF: "cycle_off", CYCLE_FROM: "cycle_from"}
TIME_FIELDS = {CONF_START: "start_time", CONF_END: "end_time"}


class OffDutyConfigFlow(ConfigFlow, domain=DOMAIN):
    # Change these only together with a step in migrate.py, which says how.
    VERSION = 1
    MINOR_VERSION = 1

    async def async_step_user(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            return self.async_create_entry(
                title="Off Duty",
                data={},
                options={
                    CONF_DEVICES: {},
                    CONF_BOOT_DELAY: DEFAULT_BOOT_DELAY,
                    CONF_MISSING_MINUTES: DEFAULT_MISSING_MINUTES,
                    CONF_SUGGESTIONS: True,
                },
            )
        return self.async_show_form(step_id="user")

    @staticmethod
    @callback
    def async_get_options_flow(config_entry: ConfigEntry) -> OptionsFlow:
        return OffDutyOptionsFlow()


def _boot_delay_field() -> dict:
    return {
        vol.Optional(CONF_BOOT_DELAY): selector.NumberSelector(
            selector.NumberSelectorConfig(min=0, max=900, step=5, unit_of_measurement="s", mode="box")
        )
    }


def _tries_field() -> dict:
    return {
        vol.Optional(CONF_TRIES): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=MAX_TRIES, step=1, mode="box")
        )
    }


def _wait_field(plain: float | None = None) -> dict:
    return {
        vol.Optional(CONF_WAIT, description={"suggested_value": plain}): selector.NumberSelector(
            selector.NumberSelectorConfig(min=0, max=MAX_WAIT, step=1, unit_of_measurement="min", mode="box")
        )
    }


def _trial_field() -> dict:
    return {
        vol.Optional(CONF_TRIAL_DAYS): selector.NumberSelector(
            selector.NumberSelectorConfig(min=1, max=MAX_TRIAL_DAYS, step=1, unit_of_measurement="d", mode="box")
        )
    }


# What somebody does on purpose counts at once: these rules have no wait.
_NO_WAIT = (RULE_MUST_STAY_ON, RULE_SWITCH, RULE_MANUAL)
# These ask for one entity of something else.
_READS_ENTITY = (RULE_PLUG_OFF, RULE_PLUG_POWER, RULE_ENTITY, RULE_NUMBER, RULE_IDLE, RULE_CALENDAR)


class OffDutyOptionsFlow(OptionsFlow):
    """Add a device with its rule, remove devices, or change the defaults."""

    def __init__(self) -> None:
        self._device_id: str | None = None
        self._rule: str | None = None

    def _options(self) -> dict[str, Any]:
        options = dict(self.config_entry.options)
        options[CONF_DEVICES] = dict(options.get(CONF_DEVICES, {}))
        return options

    async def async_step_init(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        menu = ["add_device", "defaults"]
        if self.config_entry.options.get(CONF_DEVICES):
            menu.insert(1, "remove_device")
        return self.async_show_menu(step_id="init", menu_options=menu)

    async def async_step_add_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        errors: dict[str, str] = {}
        if user_input is not None:
            self._device_id = user_input[CONF_DEVICE]
            self._rule = user_input[CONF_RULE]
            old = self.config_entry.options.get(CONF_DEVICES, {}).get(self._device_id)
            if old and len(everything(old)) > 1:
                # A rule made here has one condition: replacing this one would throw the others away.
                errors[CONF_DEVICE] = "several_conditions"
            elif self._rule != RULE_FOLLOWS or self._can_follow():
                return await self.async_step_rule()
            else:
                errors[CONF_RULE] = "follow_none"
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICE): selector.DeviceSelector(),
                vol.Required(CONF_RULE, default=RULE_PLUG_OFF): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=RULES, translation_key="rule", mode="list")
                ),
            }
        )
        return self.async_show_form(step_id="add_device", data_schema=schema, errors=errors)

    def _can_follow(self) -> list[str]:
        """The watched devices this one can be off duty with: not itself, not one that must stay on, no loop."""
        assert self._device_id
        rules = filled(self.config_entry.options)[0]
        return [other for other in rules if not refused_follow(self.hass, rules, self._device_id, other)]

    def _every_rule(self) -> dict[str, dict[str, Any]]:
        """The rule of every watched device, its own or the one of its label or room."""
        own, groups = filled(self.config_entry.options)
        found = members(self.hass, own, groups)
        return {**own, **{device_id: rule for device_id, (rule, _) in found.items()}}

    def _waited_for(self) -> list[str]:
        """The devices this one's rule waits for now. One of them may be gone meanwhile: that is no reason to refuse."""
        return first_of(self.config_entry.options.get(CONF_DEVICES, {}).get(self._device_id, {}))

    def _other_waits(self) -> list[dict[str, Any]]:
        """The waits at other hours this device's rule has now. The panel sets them, and nothing here may drop them."""
        found = self.config_entry.options.get(CONF_DEVICES, {}).get(self._device_id, {}).get(CONF_WAITS) or []
        try:
            parse_waits(found)
        except ValueError:
            return []
        return found

    async def _app_field(self, written: dict[str, Any], user_input: dict[str, Any] | None) -> dict[Any, Any]:
        """The app that is stopped with the device, where there is one that can be, or where the rule has it already."""
        found = await async_choices(self.hass, self.config_entry.runtime_data, self._device_id) or []
        choices = {one["slug"]: one["name"] for one in found}
        if now := written.get(CONF_STOP_APP):
            choices.setdefault(now, now)
        if not choices:
            return {}
        app = {"suggested_value": (written if user_input is None else user_input).get(CONF_STOP_APP)}
        options = [selector.SelectOptionDict(value=slug, label=name) for slug, name in choices.items()]
        return {
            vol.Optional(CONF_STOP_APP, description=app): selector.SelectSelector(
                selector.SelectSelectorConfig(options=options, mode="dropdown")
            )
        }

    def _visit_fields(self, written: dict[str, Any], user_input: dict[str, Any] | None) -> dict[Any, Any]:
        """The minute at night for its login and its updates, where it can work, or where the rule has it already."""
        fields: dict[Any, Any] = {}
        powered = not without_power({CONF_RULE: self._rule})
        if written.get(CONF_KEEP_LOGIN) or powered or needs_internet(self.hass, self._device_id):
            days = {"suggested_value": (written if user_input is None else user_input).get(CONF_KEEP_LOGIN)}
            fields[vol.Optional(CONF_KEEP_LOGIN, description=days)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_KEEP_LOGIN, max=MAX_KEEP_LOGIN, step=1, unit_of_measurement="d", mode="box"
                )
            )
        looks = bool(written.get(CONF_UPDATE_CHECK))
        if powered and (looks or update_entities(self.hass, [self._device_id])):
            fields[vol.Required(CONF_UPDATE_CHECK, default=looks)] = selector.BooleanSelector()
        return fields

    def _texts(self) -> dict[str, int]:
        """The texts this rule can have, and how long they can be. A device that must stay on is never packed away."""
        note = {CONF_NOTE: MAX_NOTE_LENGTH}
        if self._rule == RULE_MUST_STAY_ON:
            return note
        return {CONF_EXERCISE_TEXT: MAX_EXERCISE_TEXT_LENGTH, **note, CONF_STORED_AT: MAX_STORED_AT_LENGTH}

    def _read_checklists(self, user_input: dict[str, Any], rule: dict[str, Any], errors: dict[str, str]) -> None:
        """What to put on a to-do list. As the panel: lines without a list say nothing, nor does a list without lines."""
        lists = {key: found for key in RULE_CHECKLISTS if (found := each_once(user_input.get(key) or []))}
        if not lists or not user_input.get(CONF_CHECKLIST):
            return
        rule.update({CONF_CHECKLIST: user_input[CONF_CHECKLIST], **lists})
        if refused := refused_entity(self.hass, self._device_id, rule[CONF_CHECKLIST]):
            errors[CONF_CHECKLIST] = refused
        for key, lines in lists.items():
            if len(lines) > MAX_CHECKLIST or any(len(line) > MAX_CHECKLIST_LINE for line in lines):
                errors[key] = "checklist_long"

    async def async_step_rule(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        """The rule's own settings. Rules without settings still ask for the boot delay."""
        assert self._device_id and self._rule
        errors: dict[str, str] = {}
        # What an error text about a template names.
        about = {"error": "", "entity": ""}
        if user_input is not None:
            rule: dict[str, Any] = {CONF_RULE: self._rule}
            if self._rule in _READS_ENTITY:
                rule[CONF_ENTITY] = user_input[CONF_ENTITY]
                check = refused_calendar if self._rule == RULE_CALENDAR else refused_entity
                if refused := check(self.hass, self._device_id, rule[CONF_ENTITY]):
                    errors[CONF_ENTITY] = refused
            if self._rule == RULE_MUST_STAY_ON and user_input.get(CONF_ENTITY):
                rule[CONF_ENTITY] = user_input[CONF_ENTITY]
                if refused := refused_entity(self.hass, self._device_id, rule[CONF_ENTITY], unloads=False):
                    errors[CONF_ENTITY] = refused
                if user_input[CONF_TURN_ON] != "never":
                    rule[CONF_TURN_ON] = user_input[CONF_TURN_ON]
                    if user_input.get(CONF_ON_FAIL) == ON_FAIL_RELOAD:
                        rule[CONF_ON_FAIL] = ON_FAIL_RELOAD
            if self._rule == RULE_MUST_STAY_ON and user_input.get(CONF_SPARE):
                rule[CONF_SPARE] = user_input[CONF_SPARE]
                if refused := refused_spare(self.hass, self._device_id, rule, self._every_rule()):
                    errors[CONF_SPARE] = refused
            if self._rule == RULE_MUST_STAY_ON:
                # Empty: no such warning. Each is only asked about for a device it can work for.
                for key in (CONF_BATTERY_BELOW, CONF_QUIET_HOURS):
                    if user_input.get(key):
                        rule[key] = int(user_input[key])
                # 0 is a limit too.
                keys = (CONF_VALUE_ABOVE, CONF_VALUE_BELOW)
                limits = {key: float(user_input[key]) for key in keys if user_input.get(key) is not None}
                if user_input.get(CONF_VALUE_ENTITY):
                    rule |= {CONF_VALUE_ENTITY: user_input[CONF_VALUE_ENTITY], **limits}
                    rule[CONF_VALUE_MINUTES] = int(user_input.get(CONF_VALUE_MINUTES) or DEFAULT_VALUE_MINUTES)
                    if refused := refused_entity(self.hass, self._device_id, rule[CONF_VALUE_ENTITY], unloads=False):
                        errors[CONF_VALUE_ENTITY] = refused
                    if not limits or (len(limits) == 2 and limits[CONF_VALUE_BELOW] >= limits[CONF_VALUE_ABOVE]):
                        errors[CONF_VALUE_ABOVE] = "value_limits"
                elif limits:
                    # Without the entity it would be an alert somebody counts on and never gets.
                    errors[CONF_VALUE_ENTITY] = "value_entity"
                if user_input.get(CONF_STUCK_ENTITY):
                    rule[CONF_STUCK_ENTITY] = user_input[CONF_STUCK_ENTITY]
                    rule[CONF_STUCK_HOURS] = int(user_input.get(CONF_STUCK_HOURS) or DEFAULT_STUCK_HOURS)
                    if refused := refused_entity(self.hass, self._device_id, rule[CONF_STUCK_ENTITY], unloads=False):
                        errors[CONF_STUCK_ENTITY] = refused
                elif user_input.get(CONF_STUCK_HOURS):
                    errors[CONF_STUCK_ENTITY] = "value_entity"
                if user_input.get(CONF_SIGNAL_ENTITY):
                    rule[CONF_SIGNAL_ENTITY] = user_input[CONF_SIGNAL_ENTITY]
                if user_input.get(CONF_CAN_WAIT):
                    rule[CONF_CAN_WAIT] = True
            if self._rule == RULE_ENTITY:
                wanted = {state.strip().casefold(): state.strip() for state in reversed(user_input[CONF_STATE])}
                states = list(reversed(wanted.values()))
                if not states or not wanted.keys().isdisjoint({"", *UNSEEN}):
                    errors[CONF_STATE] = "state"
                elif len(states) > MAX_STATES:
                    errors[CONF_STATE] = "states_too_many"
                elif len(states) > 1:
                    rule[CONF_STATES] = states
                else:
                    rule[CONF_STATE] = states[0]
            if self._rule == RULE_IDLE:
                rule[CONF_HOURS] = float(user_input[CONF_HOURS])
                # Empty: every change is use.
                wanted = {state.strip().casefold(): state.strip() for state in reversed(user_input.get("used", []))}
                states = [state for state in reversed(wanted.values()) if state]
                if not wanted.keys().isdisjoint(UNSEEN):
                    errors["used"] = "state"
                elif len(states) > MAX_STATES:
                    errors["used"] = "states_too_many"
                elif states:
                    rule[CONF_STATES] = states
            if self._rule == RULE_NUMBER:
                # The sun rule has a field "below" with a label of its own, so this form asks in another way.
                rule[CONF_BELOW if user_input["number_is"] == "under" else CONF_ABOVE] = float(user_input["limit"])
                rule[CONF_MINUTES] = float(user_input[CONF_MINUTES])
            if self._rule in (RULE_ENTITY, RULE_NUMBER) and (name := (user_input.get(CONF_ATTRIBUTE) or "").strip()):
                rule[CONF_ATTRIBUTE] = name[:MAX_ATTRIBUTE_LENGTH]
            if self._rule == RULE_CALENDAR and (word := (user_input.get(CONF_WORD) or "").strip()):
                rule[CONF_WORD] = word[:MAX_WORD_LENGTH]
            if self._rule == RULE_FOLLOWS:
                rule[CONF_FOLLOWED] = user_input[CONF_FOLLOWED]
                if refused := refused_follow(
                    self.hass, filled(self.config_entry.options)[0], self._device_id, rule[CONF_FOLLOWED]
                ):
                    errors[CONF_FOLLOWED] = refused
            if self._rule == RULE_GONE:
                rule[CONF_FOLLOWED] = user_input[_REACHED]
                rule[CONF_MINUTES] = float(user_input[CONF_MINUTES])
                rules = filled(self.config_entry.options)[0]
                if refused := refused_gone(self.hass, rules, self._device_id, rule[CONF_FOLLOWED]):
                    errors[_REACHED] = refused
            if self._rule == RULE_AWAY:
                if user_input.get(CONF_PERSON):
                    rule[CONF_PERSON] = user_input[CONF_PERSON]
                rule[CONF_MINUTES] = float(user_input[CONF_MINUTES])
                if refused := refused_away(self.hass, self._device_id, rule):
                    errors[CONF_PERSON] = refused
            if self._rule == RULE_ROOM:
                rule[CONF_ROOM] = user_input[CONF_ROOM]
                rule[CONF_MINUTES] = float(user_input[CONF_MINUTES])
                if refused := refused_room(self.hass, self._device_id, rule[CONF_ROOM]):
                    errors[CONF_ROOM] = refused
            if self._rule == RULE_NO_ANSWER:
                rule[CONF_HOST] = clean_host(user_input[CONF_HOST])
                rule[CONF_MINUTES] = float(user_input[CONF_MINUTES])
                if refused := refused_host(rule[CONF_HOST]):
                    errors[CONF_HOST] = refused
            if self._rule == RULE_TEMPLATE:
                rule[CONF_TEMPLATE] = user_input[CONF_TEMPLATE].strip()
                if not 0 < len(rule[CONF_TEMPLATE]) <= MAX_TEMPLATE_LENGTH:
                    errors[CONF_TEMPLATE] = "template_long"
                elif refused := refused_template(
                    self.hass, self._device_id, await async_check(self.hass, rule[CONF_TEMPLATE])
                ):
                    errors[CONF_TEMPLATE] = refused[0]
                    about["error"] = about["entity"] = refused[1]
            if self._rule == RULE_PLUG_POWER:
                rule[CONF_WATTS] = float(user_input[CONF_WATTS])
                rule[CONF_MINUTES] = float(user_input[CONF_MINUTES])
            if self._rule == RULE_TIMES:
                for key, field in TIME_FIELDS.items():
                    rule[key] = parse_clock(user_input[field]).strftime("%H:%M")
                days = [day for day in WEEKDAYS if day in user_input[CONF_DAYS]]
                if not days:
                    errors[CONF_DAYS] = "no_days"
                elif days != WEEKDAYS:
                    rule[CONF_DAYS] = days
                if user_input.get(CONF_ON_DUTY):
                    rule[CONF_ON_DUTY] = True
                pattern = {name: user_input.get(field) for name, field in CYCLE_FIELDS.items()}
                if user_input.get(CONF_WEEKS):
                    rule[CONF_WEEKS] = user_input[CONF_WEEKS]
                if any(value is not None for value in pattern.values()):
                    try:
                        # The number fields give 14.0 for 14.
                        whole = {
                            name: int(v) if isinstance(v, float) and v.is_integer() else v
                            for name, v in pattern.items()
                        }
                        parse_cycle(whole)
                        rule[CONF_CYCLE] = whole
                    except ValueError:
                        errors[CYCLE_FIELDS[CYCLE_ON]] = "cycle"
                if user_input.get(CONF_PUBLIC_HOLIDAYS):
                    rule[CONF_PUBLIC_HOLIDAYS] = user_input[CONF_PUBLIC_HOLIDAYS]
                if CONF_WEEKS in rule and CONF_CYCLE in rule:
                    errors[CONF_WEEKS] = "weeks_mix"
            if self._rule == RULE_DATES:
                for key in (CONF_START, CONF_END):
                    try:
                        parse_month_day(user_input[key])
                        rule[key] = user_input[key].strip()
                    except ValueError:
                        errors[key] = "month_day"
            if self._rule == RULE_SUN_DOWN:
                offsets = {
                    key: int(user_input[key]) for key in (CONF_START_OFFSET, CONF_END_OFFSET) if user_input.get(key)
                }
                if user_input.get(CONF_BELOW) is None:
                    rule.update(offsets)
                elif offsets:
                    errors[CONF_BELOW] = "sun_mix"
                else:
                    rule[CONF_BELOW] = float(user_input[CONF_BELOW])
            if user_input.get(CONF_BOOT_DELAY) is not None:
                rule[CONF_BOOT_DELAY] = int(user_input[CONF_BOOT_DELAY])
            if self._rule != RULE_MUST_STAY_ON and user_input.get(CONF_TRIES) is not None:
                rule[CONF_TRIES] = int(user_input[CONF_TRIES])
            if self._rule not in _NO_WAIT and user_input.get(CONF_WAIT):
                rule[CONF_WAIT] = float(user_input[CONF_WAIT])
            if self._rule not in _NO_WAIT and (others := self._other_waits()):
                rule = with_waits({**rule, CONF_WAITS: others})
            if self._rule not in _NO_WAIT and user_input.get(CONF_TRIAL_DAYS):
                # On trial: nothing is unloaded for this rule until somebody makes it real in the panel.
                until = dt_util.utcnow().replace(microsecond=0) + timedelta(days=int(user_input[CONF_TRIAL_DAYS]))
                rule[CONF_TRIAL_UNTIL] = until.isoformat()
            if user_input.get(CONF_WHOLE):
                rule[CONF_WHOLE] = True
            if self._rule != RULE_MUST_STAY_ON and user_input.get(CONF_MARK_ONLY):
                rule[CONF_MARK_ONLY] = True
            if self._rule != RULE_MUST_STAY_ON and (wanted := user_input.get(CONF_AUTOMATIONS)):
                # As the panel: only automations that are there, and not more than a rule may have.
                if len(wanted) > MAX_AUTOMATIONS:
                    errors[CONF_AUTOMATIONS] = "automations_too_many"
                elif refused := next(filter(None, (refused_automation(self.hass, e) for e in wanted)), None):
                    errors[CONF_AUTOMATIONS] = refused
                else:
                    rule[CONF_AUTOMATIONS] = list(dict.fromkeys(wanted))
            if self._rule != RULE_MUST_STAY_ON and user_input.get(CONF_WAKE_SWITCH):
                rule[CONF_WAKE_SWITCH] = user_input[CONF_WAKE_SWITCH]
                if refused := refused_entity(self.hass, self._device_id, rule[CONF_WAKE_SWITCH]):
                    errors[CONF_WAKE_SWITCH] = refused
            if user_input.get(CONF_WAKE_LAN):
                rule[CONF_WAKE_LAN] = True
            if self._rule != RULE_MUST_STAY_ON:
                rule.update({key: user_input[key] for key in RULE_SCRIPTS if user_input.get(key)})
                self._read_checklists(user_input, rule, errors)
            if self._rule != RULE_MUST_STAY_ON:
                rule.update({key: int(user_input[key]) for key in REMINDERS.values() if user_input.get(key)})
            if user_input.get(CONF_BOOT_ANSWER):
                rule[CONF_BOOT_ANSWER] = True
            if user_input.get(CONF_BOOT_AUTO):
                rule[CONF_BOOT_AUTO] = True
                if CONF_BOOT_ANSWER in rule:
                    errors[CONF_BOOT_AUTO] = "answer_and_auto"
            if user_input.get(CONF_START_EARLY) and known_ahead(rule):
                rule[CONF_START_EARLY] = int(user_input[CONF_START_EARLY])
            if self._rule != RULE_MUST_STAY_ON:
                if user_input.get(CONF_KEEP_LOGIN):
                    rule[CONF_KEEP_LOGIN] = int(user_input[CONF_KEEP_LOGIN])
                # As the panel: a device without power says nothing about its updates.
                if user_input.get(CONF_UPDATE_CHECK) and not without_power(rule):
                    rule[CONF_UPDATE_CHECK] = True
            if self._rule != RULE_MUST_STAY_ON and (app := user_input.get(CONF_STOP_APP)):
                rule[CONF_STOP_APP] = app
                if app != self.config_entry.options.get(CONF_DEVICES, {}).get(self._device_id, {}).get(
                    CONF_STOP_APP
                ) and (
                    refused := await async_refused(self.hass, self.config_entry.runtime_data, self._device_id, rule)
                ):
                    errors[CONF_STOP_APP] = refused
            if self._rule != RULE_MUST_STAY_ON and (first := user_input.get(CONF_START_AFTER)):
                rule[CONF_START_AFTER] = first
                every = {**self._every_rule(), self._device_id: rule}
                if len(first) > MAX_START_AFTER:
                    errors[CONF_START_AFTER] = "start_after_too_many"
                elif refused := refused_order(self.hass, every, self._device_id, self._waited_for()):
                    errors[CONF_START_AFTER] = refused
            for key, longest in self._texts().items():
                if text := (user_input.get(key) or "").strip():
                    rule[key] = text
                    if len(text) > longest:
                        errors[key] = "text_long"
            if CONF_EXERCISE not in rule:
                # As the panel: what to do says nothing without when.
                rule.pop(CONF_EXERCISE_TEXT, None)
            if self._rule in TURNABLE and user_input.get(CONF_NEGATE):
                rule[CONF_NEGATE] = True
            if not errors:
                options = self._options()
                options[CONF_DEVICES][self._device_id] = closed(rule)
                return self.async_create_entry(data=pruned(self.hass, options))

        written = self.config_entry.options.get(CONF_DEVICES, {}).get(self._device_id, {})
        fields: dict[Any, Any] = {}
        if self._rule == RULE_PLUG_OFF:
            fields[vol.Required(CONF_ENTITY)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=SWITCH_DOMAINS)
            )
        elif self._rule == RULE_MUST_STAY_ON:
            fields[vol.Optional(CONF_ENTITY)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=SWITCH_DOMAINS)
            )
            fields[vol.Required(CONF_TURN_ON, default="never")] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=["never", TURN_ON_AFTER_OUTAGE, TURN_ON_ALWAYS], translation_key="turn_on", mode="list"
                )
            )
            # A reload is something new on somebody's system: here it is chosen, never the default.
            fields[vol.Required(CONF_ON_FAIL, default=ON_FAIL_ALERT)] = selector.SelectSelector(
                selector.SelectSelectorConfig(
                    options=[ON_FAIL_ALERT, ON_FAIL_RELOAD], translation_key="on_fail", mode="list"
                )
            )
            spare = {"suggested_value": (written if user_input is None else user_input).get(CONF_SPARE)}
            fields[vol.Optional(CONF_SPARE, description=spare)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=SWITCH_DOMAINS)
            )
            if battery(self.hass, self._device_id).found:
                fields[vol.Optional(CONF_BATTERY_BELOW)] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=MAX_BATTERY_BELOW, step=1, unit_of_measurement="%", mode="box"
                    )
                )
            if not quiet_problem(self.hass, self._device_id):
                fields[vol.Optional(CONF_QUIET_HOURS)] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=MAX_QUIET_HOURS, step=1, unit_of_measurement="h", mode="box"
                    )
                )
            fields[vol.Optional(CONF_VALUE_ENTITY)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=NUMBER_DOMAINS)
            )
            for key in (CONF_VALUE_ABOVE, CONF_VALUE_BELOW):
                fields[vol.Optional(key)] = selector.NumberSelector(
                    selector.NumberSelectorConfig(step="any", mode="box")
                )
            fields[vol.Optional(CONF_VALUE_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=MAX_VALUE_MINUTES, step=1, unit_of_measurement="min", mode="box"
                )
            )
            fields[vol.Optional(CONF_STUCK_ENTITY)] = selector.EntitySelector()
            fields[vol.Optional(CONF_STUCK_HOURS)] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=1, max=MAX_STUCK_HOURS, step=1, unit_of_measurement="h", mode="box")
            )
            if signals := [entity.entity_id for entity in signal_sensors(self.hass, self._device_id)]:
                fields[vol.Optional(CONF_SIGNAL_ENTITY)] = selector.EntitySelector(
                    selector.EntitySelectorConfig(include_entities=signals)
                )
            fields[vol.Required(CONF_CAN_WAIT, default=False)] = selector.BooleanSelector()
        elif self._rule == RULE_PLUG_POWER:
            fields[vol.Required(CONF_ENTITY)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain="sensor", device_class="power")
            )
            fields[vol.Required(CONF_WATTS, default=DEFAULT_WATTS)] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=1000, step=0.1, unit_of_measurement="W", mode="box")
            )
            fields[vol.Required(CONF_MINUTES, default=DEFAULT_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(min=0, max=240, step=1, unit_of_measurement="min", mode="box")
            )
        elif self._rule == RULE_ENTITY:
            fields[vol.Required(CONF_ENTITY)] = selector.EntitySelector()
            fields[vol.Optional(CONF_ATTRIBUTE)] = selector.TextSelector()
            fields[vol.Required(CONF_STATE, default=["off"])] = selector.TextSelector(
                selector.TextSelectorConfig(multiple=True)
            )
        elif self._rule == RULE_NUMBER:
            fields[vol.Required(CONF_ENTITY)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=NUMBER_DOMAINS)
            )
            fields[vol.Optional(CONF_ATTRIBUTE)] = selector.TextSelector()
            fields[vol.Required("number_is", default="under")] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=["under", "over"], translation_key="number_is", mode="dropdown")
            )
            fields[vol.Required("limit")] = selector.NumberSelector(
                selector.NumberSelectorConfig(step="any", mode="box")
            )
            fields[vol.Required(CONF_MINUTES, default=DEFAULT_NUMBER_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=0, max=MAX_NUMBER_MINUTES, step=1, unit_of_measurement="min", mode="box"
                )
            )
        elif self._rule == RULE_IDLE:
            fields[vol.Required(CONF_ENTITY)] = selector.EntitySelector()
            fields[vol.Required(CONF_HOURS, default=DEFAULT_IDLE_HOURS)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_IDLE_HOURS, max=MAX_IDLE_HOURS, step=0.5, unit_of_measurement="h", mode="box"
                )
            )
            fields[vol.Optional("used")] = selector.TextSelector(selector.TextSelectorConfig(multiple=True))
        elif self._rule == RULE_CALENDAR:
            fields[vol.Required(CONF_ENTITY)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=CALENDAR_DOMAIN)
            )
            fields[vol.Optional(CONF_WORD)] = selector.TextSelector()
        elif self._rule == RULE_FOLLOWS:
            choices = [
                selector.SelectOptionDict(value=other, label=self._device_name(other)) for other in self._can_follow()
            ]
            fields[vol.Required(CONF_FOLLOWED)] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=choices, mode="dropdown")
            )
        elif self._rule == RULE_GONE:
            # The device this one is reached through, when Home Assistant knows it.
            device = dr.async_get(self.hass).async_get(self._device_id)
            via = {"suggested_value": above(device)} if device else {}
            fields[vol.Required(_REACHED, description=via)] = selector.DeviceSelector()
            fields[vol.Required(CONF_MINUTES, default=DEFAULT_GONE_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=MAX_GONE_MINUTES, step=1, unit_of_measurement="min", mode="box"
                )
            )
        elif self._rule == RULE_AWAY:
            fields[vol.Optional(CONF_PERSON)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=PERSON_DOMAIN)
            )
            fields[vol.Required(CONF_MINUTES, default=DEFAULT_AWAY_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=MAX_AWAY_MINUTES, step=1, unit_of_measurement="min", mode="box"
                )
            )
        elif self._rule == RULE_ROOM:
            fields[vol.Required(CONF_ROOM)] = selector.AreaSelector(
                selector.AreaSelectorConfig(entity={"domain": "binary_sensor", "device_class": sorted(ROOM_SENSORS)})
            )
            fields[vol.Required(CONF_MINUTES, default=DEFAULT_ROOM_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=MAX_ROOM_MINUTES, step=1, unit_of_measurement="min", mode="box"
                )
            )
        elif self._rule == RULE_NO_ANSWER:
            fields[vol.Required(CONF_HOST)] = selector.TextSelector()
            fields[vol.Required(CONF_MINUTES, default=DEFAULT_MINUTES)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=1, max=MAX_NO_ANSWER_MINUTES, step=1, unit_of_measurement="min", mode="box"
                )
            )
        elif self._rule == RULE_TEMPLATE:
            # With what was typed: a refused template is there to put right, not to type again.
            typed = {"suggested_value": (user_input or {}).get(CONF_TEMPLATE)}
            fields[vol.Required(CONF_TEMPLATE, description=typed)] = selector.TemplateSelector()
        elif self._rule == RULE_TIMES:
            fields[vol.Required(CONF_ON_DUTY, default=False)] = selector.BooleanSelector()
            fields[vol.Required(TIME_FIELDS[CONF_START], default="23:00:00")] = selector.TimeSelector()
            fields[vol.Required(TIME_FIELDS[CONF_END], default="07:00:00")] = selector.TimeSelector()
            fields[vol.Required(CONF_DAYS, default=WEEKDAYS)] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=WEEKDAYS, translation_key="days", multiple=True, mode="list")
            )
            fields[vol.Optional(CONF_WEEKS)] = selector.SelectSelector(
                selector.SelectSelectorConfig(options=[WEEKS_ODD, WEEKS_EVEN], translation_key="weeks", mode="dropdown")
            )
            for name in (CYCLE_ON, CYCLE_OFF):
                fields[vol.Optional(CYCLE_FIELDS[name])] = selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=MAX_CYCLE_DAYS, step=1, mode="box")
                )
            fields[vol.Optional(CYCLE_FIELDS[CYCLE_FROM])] = selector.DateSelector()
            if self.config_entry.options.get(CONF_PUBLIC_FROM):
                # Nobody says which days those are without the setting.
                ways = selector.SelectSelectorConfig(
                    options=[PUBLIC_AS_SUNDAY, PUBLIC_SKIP], translation_key="public_holidays", mode="dropdown"
                )
                fields[vol.Optional(CONF_PUBLIC_HOLIDAYS)] = selector.SelectSelector(ways)
        elif self._rule == RULE_DATES:
            fields[vol.Required(CONF_START, default="11-01")] = selector.TextSelector()
            fields[vol.Required(CONF_END, default="03-31")] = selector.TextSelector()
        elif self._rule == RULE_SUN_DOWN:
            for key in (CONF_START_OFFSET, CONF_END_OFFSET):
                fields[vol.Required(key, default=0)] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=-MAX_SUN_OFFSET, max=MAX_SUN_OFFSET, step=1, unit_of_measurement="min", mode="box"
                    )
                )
            fields[vol.Optional(CONF_BELOW)] = selector.NumberSelector(
                selector.NumberSelectorConfig(
                    min=MIN_SUN_BELOW, max=MAX_SUN_BELOW, step=0.5, unit_of_measurement="°", mode="box"
                )
            )
        if self._rule in TURNABLE:
            fields[vol.Required(CONF_NEGATE, default=False)] = selector.BooleanSelector()
        if self._rule != RULE_MUST_STAY_ON:
            if siblings(self.hass, self._device_id):
                fields[vol.Required(CONF_WHOLE, default=False)] = selector.BooleanSelector()
            fields[vol.Required(CONF_MARK_ONLY, default=False)] = selector.BooleanSelector()
            fields[vol.Optional(CONF_AUTOMATIONS)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=AUTOMATION_DOMAIN, multiple=True)
            )
            fields[vol.Optional(CONF_WAKE_SWITCH)] = selector.EntitySelector(
                selector.EntitySelectorConfig(domain=SWITCH_DOMAINS)
            )
            # Also without an address now, when the rule has it: a rule that is changed here keeps it.
            wakes = bool(written.get(CONF_WAKE_LAN))
            if wakes or addresses(self.hass, self._device_id):
                fields[vol.Required(CONF_WAKE_LAN, default=wakes)] = selector.BooleanSelector()
            for key in RULE_SCRIPTS:
                # With the one of now: a rule that is changed here keeps it, unless it is emptied.
                script = {"suggested_value": (written if user_input is None else user_input).get(key)}
                fields[vol.Optional(key, description=script)] = selector.EntitySelector(
                    selector.EntitySelectorConfig(domain=SCRIPT_DOMAIN)
                )
            fields.update(await self._app_field(written, user_input))
            for key in (CONF_CHECKLIST, *RULE_CHECKLISTS):
                kept = {"suggested_value": (written if user_input is None else user_input).get(key)}
                fields[vol.Optional(key, description=kept)] = (
                    selector.EntitySelector(selector.EntitySelectorConfig(domain=TODO_DOMAIN))
                    if key == CONF_CHECKLIST
                    else selector.TextSelector(selector.TextSelectorConfig(multiple=True))
                )
            if self._rule not in _NO_WAIT:
                # A rule with other waits at some hours keeps those, so the one that is asked for here is shown.
                fields.update(_wait_field(plain_wait(written) if self._other_waits() else None))
                fields.update(_trial_field())
            fields.update(_boot_delay_field())
            # Also without an address now, when the rule has it: a rule that is changed here keeps it.
            answer = bool(written.get(CONF_BOOT_ANSWER))
            if answer or find_host(self.hass, self._device_id):
                fields[vol.Required(CONF_BOOT_ANSWER, default=answer)] = selector.BooleanSelector()
            learns = bool(written.get(CONF_BOOT_AUTO))
            fields[vol.Required(CONF_BOOT_AUTO, default=learns)] = selector.BooleanSelector()
            if known_ahead({CONF_RULE: self._rule}):
                fields[vol.Optional(CONF_START_EARLY)] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=1, max=MAX_START_EARLY, step=1, unit_of_measurement="min", mode="box"
                    )
                )
            every = self._every_rule()
            can = can_be_first(self.hass, {**every, self._device_id: written}, self._device_id)
            if can or self._waited_for():
                first = {"suggested_value": (written if user_input is None else user_input).get(CONF_START_AFTER)}
                choices = [
                    selector.SelectOptionDict(value=other, label=self._device_name(other))
                    for other in dict.fromkeys([*can, *self._waited_for()])
                ]
                fields[vol.Optional(CONF_START_AFTER, description=first)] = selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices, multiple=True, mode="dropdown")
                )
            fields.update(_tries_field())
            for key in REMINDERS.values():
                days = {"suggested_value": (written if user_input is None else user_input).get(key)}
                fields[vol.Optional(key, description=days)] = selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_CHARGE_DAYS, max=MAX_CHARGE_DAYS, step=1, unit_of_measurement="d", mode="box"
                    )
                )
            fields.update(self._visit_fields(written, user_input))
        # What somebody wrote about the device: a rule that is changed here keeps it, unless it is emptied.
        for key in self._texts():
            text = {"suggested_value": (written if user_input is None else user_input).get(key)}
            fields[vol.Optional(key, description=text)] = selector.TextSelector(
                selector.TextSelectorConfig(multiline=key == CONF_NOTE)
            )
        return self.async_show_form(
            step_id="rule",
            data_schema=vol.Schema(fields),
            errors=errors,
            description_placeholders={"device": self._device_name(self._device_id), **about},
        )

    async def async_step_remove_device(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        devices = self.config_entry.options.get(CONF_DEVICES, {})
        if user_input is not None:
            options = self._options()
            for device_id in user_input[CONF_DEVICES]:
                options[CONF_DEVICES].pop(device_id, None)
            return self.async_create_entry(data=pruned(self.hass, options))
        choices = [
            selector.SelectOptionDict(value=device_id, label=self._device_name(device_id)) for device_id in devices
        ]
        schema = vol.Schema(
            {
                vol.Required(CONF_DEVICES): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=choices, multiple=True, mode="list")
                )
            }
        )
        return self.async_show_form(step_id="remove_device", data_schema=schema)

    async def async_step_defaults(self, user_input: dict[str, Any] | None = None) -> ConfigFlowResult:
        if user_input is not None:
            options = self._options()
            options[CONF_BOOT_DELAY] = int(user_input[CONF_BOOT_DELAY])
            options[CONF_STAGGER] = int(user_input[CONF_STAGGER])
            options[CONF_MISSING_MINUTES] = float(user_input[CONF_MISSING_MINUTES])
            options[CONF_NOT_BACK_MINUTES] = float(user_input[CONF_NOT_BACK_MINUTES])
            options[CONF_NOTIFY] = user_input[CONF_NOTIFY]
            options[CONF_NOTIFY_REPEAT] = float(user_input[CONF_NOTIFY_REPEAT])
            options[CONF_ESCALATE_TO] = user_input[CONF_ESCALATE_TO]
            options[CONF_ESCALATE_MINUTES] = float(user_input[CONF_ESCALATE_MINUTES])
            options[CONF_SUGGESTIONS] = user_input[CONF_SUGGESTIONS]
            options[CONF_SHOW_REASON] = user_input[CONF_SHOW_REASON]
            options[CONF_GROUP_ALERTS] = user_input[CONF_GROUP_ALERTS]
            options[CONF_ALERT_BUTTONS] = user_input[CONF_ALERT_BUTTONS]
            options[CONF_POWER_REPORT] = user_input[CONF_POWER_REPORT]
            options[CONF_HOLIDAY_REPORT] = user_input[CONF_HOLIDAY_REPORT]
            options[CONF_BATTERY_FORECAST] = user_input[CONF_BATTERY_FORECAST]
            options[CONF_SEASON_CHECK] = int(user_input[CONF_SEASON_CHECK])
            options[CONF_DND] = user_input[CONF_DND]
            for key in (CONF_DND_FROM, CONF_DND_TO):
                options[key] = str(user_input[key])[:5]
            options[CONF_SUMMARY] = user_input[CONF_SUMMARY]
            options[CONF_SUMMARY_DAY] = user_input[CONF_SUMMARY_DAY]
            options[CONF_SUMMARY_TIME] = str(user_input[CONF_SUMMARY_TIME])[:5]
            return self.async_create_entry(data=options)
        current = self.config_entry.options
        dnd_from, dnd_to = disturb.times(current)
        places = [selector.SelectOptionDict(value=t["id"], label=t["name"]) for t in targets(self.hass)]
        schema = vol.Schema(
            {
                vol.Required(
                    CONF_BOOT_DELAY, default=current.get(CONF_BOOT_DELAY, DEFAULT_BOOT_DELAY)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=900, step=5, unit_of_measurement="s", mode="box")
                ),
                vol.Required(CONF_STAGGER, default=current.get(CONF_STAGGER, DEFAULT_STAGGER)): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=MAX_STAGGER, step=1, unit_of_measurement="s", mode="box")
                ),
                vol.Required(
                    CONF_MISSING_MINUTES, default=current.get(CONF_MISSING_MINUTES, DEFAULT_MISSING_MINUTES)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=1, max=1440, step=1, unit_of_measurement="min", mode="box")
                ),
                vol.Required(
                    CONF_NOT_BACK_MINUTES, default=current.get(CONF_NOT_BACK_MINUTES, DEFAULT_NOT_BACK_MINUTES)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=1440, step=1, unit_of_measurement="min", mode="box")
                ),
                vol.Required(CONF_NOTIFY, default=current.get(CONF_NOTIFY, [])): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=places, multiple=True, custom_value=True)
                ),
                vol.Required(CONF_NOTIFY_REPEAT, default=current.get(CONF_NOTIFY_REPEAT, 0)): selector.NumberSelector(
                    selector.NumberSelectorConfig(min=0, max=168, step=1, unit_of_measurement="h", mode="box")
                ),
                vol.Required(CONF_ESCALATE_TO, default=current.get(CONF_ESCALATE_TO, [])): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=places, multiple=True, custom_value=True)
                ),
                vol.Required(
                    CONF_ESCALATE_MINUTES, default=current.get(CONF_ESCALATE_MINUTES, DEFAULT_ESCALATE_MINUTES)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=MIN_ESCALATE_MINUTES,
                        max=MAX_ESCALATE_MINUTES,
                        step=1,
                        unit_of_measurement="min",
                        mode="box",
                    )
                ),
                vol.Required(
                    CONF_ALERT_BUTTONS, default=current.get(CONF_ALERT_BUTTONS, True)
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_POWER_REPORT, default=current.get(CONF_POWER_REPORT, True)
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_HOLIDAY_REPORT, default=current.get(CONF_HOLIDAY_REPORT, True)
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_BATTERY_FORECAST, default=current.get(CONF_BATTERY_FORECAST, False)
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_SEASON_CHECK, default=current.get(CONF_SEASON_CHECK, season_start.DEFAULT_DAYS)
                ): selector.NumberSelector(
                    selector.NumberSelectorConfig(
                        min=0, max=season_start.MAX_DAYS, step=1, unit_of_measurement="d", mode="box"
                    )
                ),
                vol.Required(CONF_DND, default=current.get(CONF_DND, False)): selector.BooleanSelector(),
                vol.Required(CONF_DND_FROM, default=f"{dnd_from}:00"): selector.TimeSelector(),
                vol.Required(CONF_DND_TO, default=f"{dnd_to}:00"): selector.TimeSelector(),
                vol.Required(CONF_SUGGESTIONS, default=current.get(CONF_SUGGESTIONS, True)): selector.BooleanSelector(),
                vol.Required(
                    CONF_SHOW_REASON, default=current.get(CONF_SHOW_REASON, False)
                ): selector.BooleanSelector(),
                vol.Required(
                    CONF_GROUP_ALERTS, default=current.get(CONF_GROUP_ALERTS, True)
                ): selector.BooleanSelector(),
                vol.Required(CONF_SUMMARY, default=current.get(CONF_SUMMARY, False)): selector.BooleanSelector(),
                vol.Required(
                    CONF_SUMMARY_DAY, default=current.get(CONF_SUMMARY_DAY, DEFAULT_SUMMARY_DAY)
                ): selector.SelectSelector(
                    selector.SelectSelectorConfig(options=WEEKDAYS, translation_key="days", mode="dropdown")
                ),
                vol.Required(
                    CONF_SUMMARY_TIME, default=f"{current.get(CONF_SUMMARY_TIME, DEFAULT_SUMMARY_TIME)}:00"
                ): selector.TimeSelector(),
            }
        )
        return self.async_show_form(step_id="defaults", data_schema=schema)

    def _device_name(self, device_id: str) -> str:
        device = dr.async_get(self.hass).async_get(device_id)
        if device is None:
            return device_id
        return device.name_by_user or device.name or device_id
