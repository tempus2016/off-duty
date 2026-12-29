"""Constants for Off Duty."""

from __future__ import annotations

from typing import Final

DOMAIN: Final = "off_duty"

PLATFORMS: Final = ["binary_sensor", "button", "calendar", "sensor", "switch"]

# The files in translations/.
LANGUAGES: Final = tuple("cs da de en es fi fr hu it ja ko nb nl pl pt pt-BR ru sv tr uk zh-Hans".split())

PANEL_URL_PATH: Final = "off-duty"
PANEL_ELEMENT: Final = "off-duty-panel"
PANEL_STATIC_URL: Final = "/off_duty_static"

# Change these only together with a step in migrate.py, which says how.
STORAGE_VERSION: Final = 1
STORAGE_MINOR_VERSION: Final = 1
STORAGE_KEY: Final = DOMAIN

# Options keys
CONF_DEVICES: Final = "devices"
CONF_BOOT_DELAY: Final = "boot_delay"
CONF_MISSING_MINUTES: Final = "missing_minutes"
CONF_NOT_BACK_MINUTES: Final = "not_back_minutes"
CONF_NOTIFY: Final = "notify"
CONF_NOTIFY_REPEAT: Final = "notify_repeat"
# The second places, and after how many minutes without a reaction they get an alert. See escalation.py.
CONF_ESCALATE_TO: Final = "escalate_to"
CONF_ESCALATE_MINUTES: Final = "escalate_minutes"
DEFAULT_ESCALATE_MINUTES: Final = 15
MIN_ESCALATE_MINUTES: Final = 5
MAX_ESCALATE_MINUTES: Final = 240
CONF_SUGGESTIONS: Final = "suggestions"
CONF_SHOW_REASON: Final = "show_reason"
# One alert for one cause: must-stay-on devices that went missing for the same reason share an alert. On
# unless the options say otherwise. See causes.py.
CONF_GROUP_ALERTS: Final = "group_alerts"
CONF_ALERT_BUTTONS: Final = "alert_buttons"
# One message after a power cut that took Home Assistant down as well. On unless the options say otherwise. See power.py.
CONF_POWER_REPORT: Final = "power_report"
# One message when a holiday of a day or more is over. On unless the options say otherwise. See holiday_report.py.
CONF_HOLIDAY_REPORT: Final = "holiday_report"
# Tell of a battery that probably runs out within two weeks. Off by default. See forecast.py.
CONF_BATTERY_FORECAST: Final = "battery_forecast"
# How many days before a device comes back from a season Off Duty looks whether it will start. 0: not at all. See
# season_start.py.
CONF_SEASON_CHECK: Final = "season_check"
# Do not disturb: between two times of day ("HH:MM", local time, the end may be on the next day) only what cannot
# wait is sent. Off without the key. See disturb.py. Not CONF_QUIET_HOURS, which is about a silent device.
CONF_DND: Final = "do_not_disturb"
CONF_DND_FROM: Final = "do_not_disturb_from"
CONF_DND_TO: Final = "do_not_disturb_to"
DEFAULT_DND_FROM: Final = "22:30"
DEFAULT_DND_TO: Final = "07:00"
# Once a week, one notification about the week, to the places the alerts go to. Off without the key. The
# weekday is one of WEEKDAYS, the time of day "HH:MM", both in local time. See summary.py.
CONF_SUMMARY: Final = "summary"
CONF_SUMMARY_DAY: Final = "summary_day"
CONF_SUMMARY_TIME: Final = "summary_time"
DEFAULT_SUMMARY_DAY: Final = "sun"
DEFAULT_SUMMARY_TIME: Final = "18:00"
# Holiday mode by itself. All off without the keys. See holidays.py.
# Start it once everybody has been away for some hours: on or off, the hours, and the persons that count
# (person entity ids; none means everybody Home Assistant can locate).
CONF_HOLIDAY_AWAY: Final = "holiday_away"
CONF_HOLIDAY_HOURS: Final = "holiday_hours"
# What a kWh costs, in the currency of Home Assistant. Not there or 0: no money is shown. See energy.py.
CONF_ENERGY_PRICE: Final = "energy_price"
MAX_ENERGY_PRICE: Final = 1000
# The users who are not administrators and may look at the panel, by user id. They can change nothing. See access.py.
CONF_READERS: Final = "readers"
# Whether the actions and switches are for administrators only. See access.py.
CONF_ADMINS_CONTROL: Final = "admins_control"
# With that one: other users cannot wake a device either, and ask an administrator for it. See asking.py.
CONF_ASK_TO_WAKE: Final = "ask_to_wake"
MAX_READERS: Final = 100
CONF_HOLIDAY_PERSONS: Final = "holiday_persons"
DEFAULT_HOLIDAY_HOURS: Final = 24
MIN_HOLIDAY_HOURS: Final = 1
MAX_HOLIDAY_HOURS: Final = 720
MAX_HOLIDAY_PERSONS: Final = 50
# How many devices can be named for a holiday in one message.
MAX_HOLIDAY_DEVICES: Final = 5000
# Start it during the events of a calendar (an entity id; empty means off), or only the events with a word.
CONF_HOLIDAY_CALENDAR: Final = "holiday_calendar"
CONF_HOLIDAY_WORD: Final = "holiday_word"
# End a holiday that started by itself when the first person is home. On unless the options say otherwise.
CONF_HOLIDAY_END_HOME: Final = "holiday_end_home"
# And already when somebody is on the way home and within this many kilometres. Not there or 0: off. See coming_home.py.
CONF_HOLIDAY_NEAR: Final = "holiday_near"
MIN_HOLIDAY_NEAR: Final = 1
MAX_HOLIDAY_NEAR: Final = 50
# Modes beside holiday mode: a list, each with an id, a name, an icon, what it does and its devices. See modes.py.
CONF_MODES: Final = "modes"
# Conditions with a name that several rules use: a list, each with an id, a name and the condition itself. See
# saved_conditions.py.
CONF_SAVED_CONDITIONS: Final = "saved_conditions"
MAX_SAVED: Final = 20
# What a scan of an NFC tag does: a list, each with the tag, the device and what. See tags.py.
CONF_TAGS: Final = "tags"
# Devices that went missing within this many seconds of each other went missing together.
CAUSE_WINDOW_SECONDS: Final = 120
# "Everything went missing at once" needs at least this many devices, from at least two integrations.
CAUSE_EVERYTHING_DEVICES: Final = 3
# Rules for a label or a room: a list of rules that each also have a "label" or an "area" key. See groups.py.
CONF_GROUPS: Final = "groups"
CONF_LABEL: Final = "label"
CONF_AREA: Final = "area"

# Per-device rule keys
CONF_RULE: Final = "rule"
CONF_ENTITY: Final = "entity"
CONF_STATE: Final = "state"
# Instead of that one state: a list of them, any of which will do. Read both through `states_of` in rules.py.
CONF_STATES: Final = "states"
# Of an entity or number condition: look at this attribute of the entity, and not at its state.
CONF_ATTRIBUTE: Final = "attribute"
MAX_ATTRIBUTE_LENGTH: Final = 100
MAX_SAID_LENGTH: Final = 50  # what an attribute has to say is not in a reason when it is longer
CONF_WATTS: Final = "watts"
CONF_MINUTES: Final = "minutes"
# How long a rule has to hold before its device goes off duty, in minutes. Without it: at once.
CONF_WAIT: Final = "wait"
MAX_WAIT: Final = 120
# Other minutes at some hours: a list of {"from", "to", "minutes"} in local time. What `wait` and `wait_else` are for a
# rule that has it: see `with_waits` in rules.py.
CONF_WAITS: Final = "waits"
CONF_WAIT_ELSE: Final = "wait_else"
WAIT_FROM: Final = "from"
WAIT_TO: Final = "to"
WAIT_MINUTES: Final = "minutes"
MAX_WAITS: Final = 3
# How many times Off Duty tries to set up an integration that does not start, the first try included. 1: no more
# tries. Before the second try it waits a minute, and before each next one twice as long as before.
CONF_TRIES: Final = "tries"
DEFAULT_TRIES: Final = 4
MAX_TRIES: Final = 6
TRY_WAIT_SECONDS: Final = 60
# The boot delay ends as soon as the device answers on its address. The boot delay itself is the longest it waits.
# Without the key, or while nobody knows the address: the whole boot delay. See `Arrival` in pings.py.
CONF_BOOT_ANSWER: Final = "boot_answer"
# Optional on such a rule: its boot delay grows by itself when the device needs longer. `boot_delay` is what it
# begins with. Not together with the one above. See boot.py.
CONF_BOOT_AUTO: Final = "boot_auto"
# The devices that have to be back before this one starts, by device id. Not of a rule for a label or a room.
CONF_START_AFTER: Final = "start_after"
MAX_START_AFTER: Final = 3
# How long an integration waits for them at most. Then it starts anyway.
START_AFTER_MINUTES: Final = 10
# The setting: how many seconds there are at least between two starts. 0: they may start at the same moment.
CONF_STAGGER: Final = "stagger"
DEFAULT_STAGGER: Final = 0
MAX_STAGGER: Final = 30
# A rule on trial: until when. While the key is there nothing is unloaded for the rule, also after that moment:
# somebody has to make the rule real. `trial_days` is only how the panel asks for a trial of so many days.
CONF_TRIAL_UNTIL: Final = "trial_until"
CONF_TRIAL_DAYS: Final = "trial_days"
DEFAULT_TRIAL_DAYS: Final = 7
MAX_TRIAL_DAYS: Final = 30
CONF_START: Final = "start"
CONF_END: Final = "end"
CONF_DAYS: Final = "days"
CONF_ON_DUTY: Final = "on_duty"
# Times that do not count every week: only in the odd or the even weeks of the year, or so many days on and so many
# days off, counted from a day.
CONF_WEEKS: Final = "weeks"
WEEKS_ODD: Final = "odd"
WEEKS_EVEN: Final = "even"
CONF_CYCLE: Final = "cycle"
CYCLE_ON: Final = "on"
CYCLE_OFF: Final = "off"
CYCLE_FROM: Final = "from"
MAX_CYCLE_DAYS: Final = 180
# What such times do on a public holiday, such as Christmas: as on a Sunday, or they do not count. Which days those are
# is a setting, and nothing to do with holiday mode (CONF_HOLIDAY_...), which is about somebody being away.
CONF_PUBLIC_HOLIDAYS: Final = "public_holidays"
PUBLIC_AS_SUNDAY: Final = "sunday"
PUBLIC_SKIP: Final = "skip"
# The setting: a calendar with the public holidays, or a sensor of Home Assistant's Workday integration. See
# public_holidays.py.
CONF_PUBLIC_FROM: Final = "public_holidays_from"
# The binary sensor that is on while the internet is there. "" is none. See internet.py.
CONF_INTERNET: Final = "internet_entity"
# The address something outside the house gave: private as a password. See watchdog.py.
CONF_WATCHDOG: Final = "watchdog_url"
# The other Home Assistants to look at, each with a name, an address and a token: private as passwords. See houses.py.
CONF_HOUSES: Final = "houses"
# For the sun rule: minutes after (or, below zero, before) sunset and sunrise, or a height of the sun instead.
CONF_START_OFFSET: Final = "start_offset"
CONF_END_OFFSET: Final = "end_offset"
CONF_BELOW: Final = "below"
# With CONF_BELOW, which has the same name for the sun: the limit of a number rule. One of the two.
CONF_ABOVE: Final = "above"
MAX_SUN_OFFSET: Final = 240
MIN_SUN_BELOW: Final = -30
MAX_SUN_BELOW: Final = 60
# For the follows rule: the id of the watched device this one is off duty with.
CONF_FOLLOWED: Final = "device"
# For the away rule: the person to wait for. Without the key: everybody, so nobody is home.
CONF_PERSON: Final = "person"
# For the calendar rule: only events whose name has this word in it. Without the key: every event.
CONF_WORD: Final = "word"
MAX_WORD_LENGTH: Final = 100
# For the no_answer rule: an address or a name of the home network, asked with a ping once a minute.
CONF_HOST: Final = "host"
MAX_HOST_LENGTH: Final = 253
MAX_NO_ANSWER_MINUTES: Final = 1440
MAX_NUMBER_MINUTES: Final = 1440
# How long nobody has to have used an entity, for the idle rule.
CONF_HOURS: Final = "hours"
DEFAULT_IDLE_HOURS: Final = 3
MIN_IDLE_HOURS: Final = 0.5
MAX_IDLE_HOURS: Final = 720
# For the room rule: the id of a room (area), and for how many minutes nobody has to be there. Not under "area": the
# rule of a room has that key beside its own (groups.py).
CONF_ROOM: Final = "room"
MAX_ROOM_LENGTH: Final = 255
DEFAULT_ROOM_MINUTES: Final = 30
MAX_ROOM_MINUTES: Final = 240
# For the rule about an access point: for how many minutes that device, under "device", has to be gone. One that starts
# again after an update is back sooner.
DEFAULT_GONE_MINUTES: Final = 10
MAX_GONE_MINUTES: Final = 240
# The binary sensors that say whether somebody is in a room.
ROOM_SENSORS: Final = frozenset({"motion", "occupancy", "presence"})
# For the template rule: a template of Home Assistant. The device is off duty while it gives true.
CONF_TEMPLATE: Final = "template"
MAX_TEMPLATE_LENGTH: Final = 5000
CONF_JOIN: Final = "join"
CONF_SECOND: Final = "second"
# A rule with more than two conditions, or with groups: its items, each a condition or a group. A group has
# its own "join" and "conditions", and no group inside it.
CONF_CONDITIONS: Final = "conditions"
# A condition that is turned round: its "rule" is "not" and the condition itself is under "condition". Everything
# that reads a rule through `conditions` gets the condition itself with "negate" in it instead.
CONF_CONDITION: Final = "condition"
# The exceptions of a rule: a list of conditions. See RULE_UNLESS.
CONF_UNLESS: Final = "unless"
# In a condition of the kind "saved": the id of the saved condition it stands for.
CONF_SAVED: Final = "saved"
MAX_EXCEPTIONS: Final = 3
CONF_NEGATE: Final = "negate"
MAX_STATES: Final = 10  # that one entity condition waits for
MAX_CONDITIONS: Final = 6
MAX_GROUPS: Final = 3
CONF_TURN_ON: Final = "turn_on"
# The rule also counts for the devices of the same integration entry that have none of their own.
CONF_WHOLE: Final = "whole_integration"
# The device is only marked off duty: its integration is never unloaded for it. Not for a device that must stay on.
CONF_MARK_ONLY: Final = "mark_only"
# Automations that are switched off while the device is off duty, and on again when it is back. See automations.py.
CONF_AUTOMATIONS: Final = "automations"
AUTOMATION_DOMAIN: Final = "automation"
# The switch that is turned on when somebody wakes the device, when it is off. Never turned off. Not for a device
# that must stay on (that one has a switch of its own), nor in the rule of a label or a room.
CONF_WAKE_SWITCH: Final = "wake_switch"
# Whether that switch is also turned on, by itself, for an event: when an exception with a calendar begins, or at the
# early start before it. Only with a switch and such an exception. See `OffDutyManager._look_at_event`.
CONF_EVENT_SWITCH: Final = "event_switch"
# How long a switch that is unavailable at that moment gets, in minutes: after a restart it may be the last to come.
EVENT_SWITCH_MINUTES: Final = 5
# A signal over the network that starts the device (Wake-on-LAN), when it is woken or comes back and nothing says that it
# is on. Only on or off: its address is never kept. Not for a device that must stay on. In the rule of a label or a
# room each device has its own. See wake_lan.py.
CONF_WAKE_LAN: Final = "wake_lan"
# How long a wake waits for that switch to report on, in seconds. Then it goes on without.
WAKE_SWITCH_SECONDS: Final = 10
# In the rule of a must-stay-on device: the switch that is turned on once when the device is gone. See spare.py.
CONF_SPARE: Final = "spare"
# A script that is started just before the device goes off duty, and one once it is back. Not for a device that must
# stay on, nor in the rule of a label or a room. See scripts.py.
CONF_RUN_BEFORE: Final = "run_before"
CONF_RUN_AFTER: Final = "run_after"
RULE_SCRIPTS: Final = (CONF_RUN_BEFORE, CONF_RUN_AFTER)
SCRIPT_DOMAIN: Final = "script"
# An app of Home Assistant that is stopped while the device is off duty, by the slug the Supervisor knows it by. Only for
# the rule of one device that may go off duty. See apps.py.
CONF_STOP_APP: Final = "stop_app"
# What to do when the device goes off duty for long, and when it is back: the to-do list the items go on, and the lines
# of each. Not for a device that must stay on, nor in the rule of a label or a room. The lines are private: see
# RULE_TEXTS. See checklist.py.
CONF_CHECKLIST: Final = "checklist"
CONF_CHECKLIST_OFF: Final = "checklist_off"
CONF_CHECKLIST_BACK: Final = "checklist_back"
RULE_CHECKLISTS: Final = (CONF_CHECKLIST_OFF, CONF_CHECKLIST_BACK)
MAX_CHECKLIST: Final = 10
MAX_CHECKLIST_LINE: Final = 100
TODO_DOMAIN: Final = "todo"
# So many minutes before the known end of the rule its integration is set up. The device stays off duty until then.
CONF_START_EARLY: Final = "start_early"
# While the device stays off duty its integration is loaded for a minute at night: every so many days so that its login
# does not expire, and once a month to read whether an update waits. See visits.py.
CONF_KEEP_LOGIN: Final = "keep_login"
MIN_KEEP_LOGIN: Final = 7
MAX_KEEP_LOGIN: Final = 60
CONF_UPDATE_CHECK: Final = "update_check"
# Optional on every rule but must stay on: ask to charge the battery of the device after so many days off duty, and
# again after as many. See charge.py.
CONF_CHARGE: Final = "charge_reminder"
MIN_CHARGE_DAYS: Final = 7
MAX_CHARGE_DAYS: Final = 365
# The same count for another reminder: to run the device, because it suffers from standing still. With what to do then
# in somebody's own words, which is private: see RULE_TEXTS. Off Duty never turns the device on for it.
CONF_EXERCISE: Final = "exercise_reminder"
CONF_EXERCISE_TEXT: Final = "exercise_text"
MAX_EXERCISE_TEXT_LENGTH: Final = 100
MAX_START_EARLY: Final = 60
# An end that moves up to this many minutes further away than that does not unload the integration again.
START_EARLY_SLACK: Final = 10
# And one that is not certain any more has this many seconds to be so again: a plug that drops out for a moment.
START_EARLY_LOST_SECONDS: Final = 60
# The texts somebody wrote about the device: why it has this rule, where it is kept while it is packed away, and what
# to do when it is time to run it (CONF_EXERCISE_TEXT), or when it goes off duty for long and is back (RULE_CHECKLISTS,
# which are lists of texts). They are for administrators who look at the panel, and for nothing else: never in a reason,
# the log, a notification, a calendar, an answer by voice, the diagnostics or what a reader gets. All but the place are
# in a file of rules. The lines of a checklist also go on the to-do list that was chosen for them, and nowhere else.
CONF_NOTE: Final = "note"
CONF_STORED_AT: Final = "stored_at"
RULE_TEXTS: Final = (CONF_NOTE, CONF_STORED_AT, CONF_EXERCISE_TEXT, *RULE_CHECKLISTS)
MAX_NOTE_LENGTH: Final = 500
MAX_STORED_AT_LENGTH: Final = 100
MAX_AUTOMATIONS: Final = 20
# Why a rule cannot name an automation.
AUTOMATION_GONE: Final = "automation_gone"
AUTOMATION_DISABLED: Final = "automation_disabled"

# When Off Duty turns the switch of a must-stay-on device on again. Without the key it never does.
TURN_ON_AFTER_OUTAGE: Final = "after_outage"
TURN_ON_ALWAYS: Final = "always"
SWITCH_DOMAINS: Final = ["switch", "light", "input_boolean"]

# How long the switch has to be off first: a plug that comes back may report twice.
TURN_ON_WAIT_SECONDS: Final = 10
TURN_ON_RETRY_SECONDS: Final = 60
# A plug that keeps switching itself off may do so for safety, so there is an end to it.
TURN_ON_PER_HOUR: Final = 3
# What Off Duty does when every try to turn the switch on failed, and the switch never reported on in between
# (a plug that hangs). Without the key, or with "alert", it only alerts. A plug that goes on and switches itself
# off again is never reloaded: that would not help, and it may do so for safety.
CONF_ON_FAIL: Final = "on_fail"
ON_FAIL_RELOAD: Final = "reload"
ON_FAIL_ALERT: Final = "alert"
# How long the reload and the switch get to answer again, before Off Duty stops waiting for them.
RELOAD_WAIT_SECONDS: Final = 60
# The integration of one switch is reloaded at most once in this time, whatever happens.
RELOAD_EVERY_MINUTES: Final = 60
# Why Off Duty does not reload the integration of a switch.
NO_RELOAD_HUB: Final = "hub"
NO_RELOAD_NO_ENTRY: Final = "no_entry"
# Two warnings about a must-stay-on device that still shows as available. See health.py.
# Alert when its battery is under this many percent. Without the key: no alert.
CONF_BATTERY_BELOW: Final = "battery_below"
MAX_BATTERY_BELOW: Final = 99
# The alert ends when the battery is this many percent above the limit, so one that hovers around it tells once.
BATTERY_CLEAR_MARGIN: Final = 5
# Alert when nothing was received from it for this many hours. Without the key: no alert.
CONF_QUIET_HOURS: Final = "quiet_hours"
MAX_QUIET_HOURS: Final = 168
# An alert about a must-stay-on device that answers, but reports a number that is not right: a freezer at -9 °C.
# Which entity gives the number, and the limits it has to be past for so many minutes. Without the entity: no alert.
CONF_VALUE_ENTITY: Final = "value_entity"
CONF_VALUE_ABOVE: Final = "value_above"
CONF_VALUE_BELOW: Final = "value_below"
CONF_VALUE_MINUTES: Final = "value_minutes"
DEFAULT_VALUE_MINUTES: Final = 30
MAX_VALUE_MINUTES: Final = 1440
# An alert about a must-stay-on device that answers, but whose entity has said exactly the same for so many hours:
# a thermometer that hangs. Any entity will do. Without the entity: no alert.
CONF_STUCK_ENTITY: Final = "stuck_entity"
CONF_STUCK_HOURS: Final = "stuck_hours"
DEFAULT_STUCK_HOURS: Final = 48
MAX_STUCK_HOURS: Final = 720
# A warning about a must-stay-on device whose signal got clearly weaker for days: the sensor of the device that says how
# strong it is. Without the key: no warning. See signal_watch.py.
CONF_SIGNAL_ENTITY: Final = "signal_entity"
# Why it cannot be watched: no such sensor, only one that somebody has to enable first, or one without statistics.
NO_SIGNAL: Final = "no_signal"
SIGNAL_DISABLED: Final = "signal_disabled"
SIGNAL_NO_STATISTICS: Final = "signal_no_statistics"
# In the rule of a must-stay-on device: during Do not disturb its alerts wait as well. Without the key they never do.
CONF_CAN_WAIT: Final = "can_wait"
# The warnings about the battery, the silence and the signal are told again once a day at most, however often the other alerts are repeated.
ATTENTION_REPEAT_HOURS: Final = 24
# When Home Assistant starts it writes every state again, and a Zigbee hub sends the last values it has. For
# this long after a start that does not count as a sign of life from a device that was quiet before it.
QUIET_RESTART_MINUTES: Final = 5
# Why a rule cannot watch the battery: the device has no battery sensor.
NO_BATTERY: Final = "no_battery"
# Why a rule cannot tell when the device last sent something: its integration only passes on values that
# changed, and the device has no "Last seen" sensor that is in use.
NO_LAST_SEEN: Final = "no_last_seen"
# Integrations that write a state only when it changed, so a device that sends the same value again is not
# heard. Checked on Home Assistant 2026.12 for MQTT, which is how Zigbee2MQTT devices get there.
CHANGES_ONLY: Final = frozenset({"mqtt"})
# Which entities tell whether a device is there (`devices.telling_entities`). An MQTT discovery message that
# gives one of these about the device describes it; one that gives only identifiers, connections or a name
# refers to a device some other tool described. Checked on Home Assistant 2026.10 and 2026.12.
MQTT_DOMAIN: Final = "mqtt"
MQTT_DESCRIBES: Final = frozenset(
    {
        "manufacturer",
        "model",
        "model_id",
        "hw_version",
        "sw_version",
        "serial_number",
        "via_device",
        "configuration_url",
        "suggested_area",
    }
)
# Work on a must-stay-on device that has no end: Off Duty reminds of it after this long, and again every so long.
MAINTENANCE_REMIND_HOURS: Final = 24
# How long "I am on it" holds. When the problem is still there after that, the alert is sent again.
SEEN_HOURS: Final = 24

# As in Home Assistant's own time condition. Without the "days" key a rule counts every day.
WEEKDAYS: Final = ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]

JOIN_AND: Final = "and"
JOIN_OR: Final = "or"

RULE_PLUG_OFF: Final = "plug_off"
RULE_PLUG_POWER: Final = "plug_power"
RULE_DATES: Final = "dates"
RULE_TIMES: Final = "times"
RULE_SUN_DOWN: Final = "sun_down"
RULE_ENTITY: Final = "entity"
RULE_NUMBER: Final = "number"
RULE_IDLE: Final = "idle"
RULE_ROOM: Final = "room"
RULE_FOLLOWS: Final = "follows"
RULE_GONE: Final = "gone"
RULE_AWAY: Final = "away"
RULE_CALENDAR: Final = "calendar"
RULE_NO_ANSWER: Final = "no_answer"
RULE_TEMPLATE: Final = "template"
RULE_SWITCH: Final = "switch"
RULE_MANUAL: Final = "manual"
RULE_MUST_STAY_ON: Final = "must_stay_on"
# Not a condition: the "rule" of a rule that keeps its conditions under "conditions". One or two conditions
# without a group are never kept like this, but as ever: the first one as the rule itself, the other as "second".
# The name is one that Off Duty 0.3.0 and older do not know, so they leave such a device on duty.
RULE_COMBINED: Final = "combined"
# The "rule" of a condition that is turned round. A name of its own, and not only one more key, because of older
# versions: 1.0.1 would leave a key it does not know out and do the opposite, while a kind it does not know never
# holds, so the device stays on duty.
RULE_NOT: Final = "not"
# The "rule" of a condition that looks at an attribute, for the same reason: 1.0.1 would look at the state of the
# entity instead. With "above" or "below" it is a number condition, and else an entity condition: `conditions`
# gives it as that, with "attribute" in it.
RULE_ATTRIBUTE: Final = "attribute"
# The "rule" of times that do not count every week, for the same reason: 1.0.1 would unload in the other weeks too.
# `conditions` gives it as a times condition, with "weeks" or "cycle", "public_holidays", or both in it.
RULE_WEEKS: Final = "weeks"
# The "rule" of a rule with exceptions, for the same reason: 1.0.1 would leave a key it does not know out, and unload
# during an exception. The rule itself is under "condition", in one of the shapes above, and under "unless" are one to
# three conditions. While one of those holds, the device is on duty whatever the rule says.
RULE_UNLESS: Final = "unless"
# The "rule" of a condition that is kept once, with a name, for several rules. 1.0.1 does not know it, so it leaves the
# device on duty. In the options it has only an id; the condition itself is put in it when the rules are read
# (`OffDutyManager.watched`), and `conditions` gives that one, as if it was written in the rule.
RULE_SAVED: Final = "saved"

RULES: Final = [
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_TIMES,
    RULE_DATES,
    RULE_SUN_DOWN,
    RULE_ENTITY,
    RULE_NUMBER,
    RULE_IDLE,
    RULE_ROOM,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_NO_ANSWER,
    RULE_TEMPLATE,
    RULE_SWITCH,
    RULE_MANUAL,
    RULE_MUST_STAY_ON,
]

# The conditions that can be turned round. Not the times: "on duty between" is that already. Not a plug, its power
# or a ping: a plug that is on or a host that answers says that the device is there, so it is no reason to unload it.
# Not "not used for a while" either: its count is too short rather than too long, after a crash for example. Turned
# round, too short would unload a device for a use nobody saw. The same goes for an empty room, and for an access
# point: that it is there is no reason to unload what is behind it.
TURNABLE: Final = frozenset(
    {
        RULE_DATES,
        RULE_SUN_DOWN,
        RULE_ENTITY,
        RULE_NUMBER,
        RULE_FOLLOWS,
        RULE_AWAY,
        RULE_CALENDAR,
        RULE_TEMPLATE,
    }
)

# What an exception can look at: what can be turned round, and the times of day. Not a plug, its power or a ping, for
# the same reason.
EXCEPTIONS: Final = TURNABLE | {RULE_TIMES}

# What can be saved with a name for several rules: what an exception can look at, an empty room, and an access point.
# Not what is about one device: its plug, the power it uses, its address, or an entity of it that nobody uses.
SAVABLE: Final = EXCEPTIONS | {RULE_ROOM, RULE_GONE}

# Why a saved condition, or a rule with one, is refused. See saved_conditions.py.
SAVED_GONE: Final = "saved_gone"
SAVED_NOT_HERE: Final = "saved_not_here"
SAVED_NAME: Final = "saved_name"
SAVED_TOO_MANY: Final = "saved_too_many"
SAVED_USED: Final = "saved_used"
SAVED_CHANGED: Final = "saved_changed"

# Why a deleted rule cannot be put back. See undo.py.
UNDO_GONE: Final = "undo_gone"
UNDO_OTHER_RULE: Final = "undo_other_rule"
# An import can only be undone while the rules and settings are as it left them.
UNDO_CHANGED: Final = "undo_changed"
UNDO_DEVICE_GONE: Final = "undo_device_gone"

# Why an earlier version of a rule cannot be used again. See versions.py and go_back.py.
VERSION_GONE: Final = "version_gone"
VERSION_CHANGED: Final = "version_changed"
# The advice to give a room or label one rule is not the one that was shown any more. See tidy.py.
TIDY_CHANGED: Final = "tidy_changed"
VERSION_UNKNOWN: Final = "version_unknown"
VERSION_MISSING: Final = "version_missing"

# Why several rules at once are not changed: one of the chosen devices cannot have the change.
SEVERAL_NOT_WATCHED: Final = "several_not_watched"
# A device of the first time guide that is not suggested with a rule any more.
NOT_SUGGESTED: Final = "not_suggested"
# How many suggestions can be accepted in one go. The first time guide shows 3.
MAX_ACCEPTED: Final = 20
SEVERAL_GROUP_RULE: Final = "several_group_rule"
SEVERAL_NO_BOOT_DELAY: Final = "several_no_boot_delay"

# Why a follows rule cannot work. Refused when a rule is saved; one that breaks later leaves its device on duty.
FOLLOW_SELF: Final = "follow_self"
FOLLOW_GONE: Final = "follow_gone"
FOLLOW_MUST_STAY_ON: Final = "follow_must_stay_on"
FOLLOW_LOOP: Final = "follow_loop"

# Why a device cannot start after another one. Refused when a rule is saved; one that breaks later does not wait.
ORDER_GONE: Final = "order_gone"
ORDER_TOGETHER: Final = "order_together"
ORDER_LOOP: Final = "order_loop"

# Why an away rule cannot work. Refused when a rule is saved; one that breaks later leaves its device on duty.
AWAY_GONE: Final = "away_gone"
AWAY_UNTRACKED: Final = "away_untracked"
AWAY_NOBODY: Final = "away_nobody"
AWAY_OWN_TRACKER: Final = "away_own_tracker"

# Why a calendar rule cannot work: its calendar is not in Home Assistant any more. The device stays on duty.
CALENDAR_GONE: Final = "calendar_gone"

# Why a room rule cannot work: the room is gone, or it has no sensor that says whether somebody is there, or only ones
# that go away with the device. Refused when a rule is saved; one that breaks later leaves its device on duty.
ROOM_GONE: Final = "room_gone"
ROOM_NO_SENSOR: Final = "room_no_sensor"
ROOM_OWN_SENSOR: Final = "room_own_sensor"

# Why a rule about an access point cannot work: it is the device itself, its own rule waits for this one, it is not in Home
# Assistant any more, or nothing says whether it is there, or only what goes away with the device.
GONE_SELF: Final = "gone_self"
GONE_LOOP: Final = "gone_loop"
GONE_DEVICE: Final = "gone_device"
GONE_NOTHING: Final = "gone_nothing"
GONE_OWN: Final = "gone_own"

# Why the times of a rule treat a public holiday as an ordinary day: nobody says which days those are.
PUBLIC_UNKNOWN: Final = "public_holidays_unknown"
CALENDAR_DOMAIN: Final = "calendar"

# What a number rule and the value of a must-stay-on device can read.
NUMBER_DOMAINS: Final = ["sensor", "input_number", "number"]

# Why the host of a no_answer rule is refused when a rule is saved.
HOST_INVALID: Final = "host_invalid"
HOST_OUTSIDE: Final = "host_outside"
# Why a no_answer rule cannot work: no ping could be sent yet. The device stays on duty.
PING_NO_NAME: Final = "ping_no_name"
PING_OUTSIDE: Final = "ping_outside"
PING_NO_PERMISSION: Final = "ping_no_permission"
PING_FAILED: Final = "ping_failed"

# Why a template rule is refused when it is saved. One that breaks later leaves its device on duty, except
# for an error: then the last answer stands, as with a plug that is unavailable.
TEMPLATE_ERROR: Final = "template_error"
TEMPLATE_OWN_ENTITY: Final = "template_own_entity"
TEMPLATE_OFF_DUTY_ENTITY: Final = "template_off_duty_entity"
TEMPLATE_OWN_DOMAIN: Final = "template_own_domain"
TEMPLATE_ALL_STATES: Final = "template_all_states"
# Refused when saved only: it reads no entity and no clock, or takes too long to work out.
TEMPLATE_NOTHING: Final = "template_nothing"
TEMPLATE_SLOW: Final = "template_slow"

DEFAULT_BOOT_DELAY: Final = 60  # seconds
DEFAULT_MISSING_MINUTES: Final = 5
DEFAULT_NOT_BACK_MINUTES: Final = 10
DEFAULT_WATTS: Final = 3.0
DEFAULT_MINUTES: Final = 2
# How long somebody has to be away first: a phone that drops off the Wi-Fi for a moment is not away.
DEFAULT_AWAY_MINUTES: Final = 5
DEFAULT_NUMBER_MINUTES: Final = 5
MAX_AWAY_MINUTES: Final = 1440
PERSON_DOMAIN: Final = "person"
ZONE_DOMAIN: Final = "zone"
ZONE_HOME: Final = "zone.home"
STATE_HOME: Final = "home"

# How often every rule is evaluated, on top of evaluating on each state change.
TICK_SECONDS: Final = 15

# Lines the log keeps. Each is about 200 bytes in the store, so the whole log stays near 100 kB.
LOG_SIZE: Final = 500

# A device with this label (named "Off Duty") is suggested whatever its history says.
SUGGESTION_LABEL: Final = DOMAIN

# Integrations Off Duty never unloads, whatever the rule.
NEVER_UNLOAD: Final = frozenset(
    {
        DOMAIN,
        "homeassistant",
        "hassio",
        "backup",
        "cloud",
        "recorder",
        "mqtt",
        "zha",
        "hue",
        "zwave_js",
        "matter",
        "thread",
        "otbr",
        "deconz",
        "sun",
    }
)

SUN_ENTITY: Final = "sun.sun"

SIGNAL_UPDATE: Final = f"{DOMAIN}_update"
# Who is off duty was worked out, and nothing was unloaded or started for it yet.
SIGNAL_DECIDED: Final = f"{DOMAIN}_decided"

EVENT_CHANGED: Final = f"{DOMAIN}_changed"
EVENT_MISSING: Final = f"{DOMAIN}_missing"
EVENT_SWITCHED_OFF: Final = f"{DOMAIN}_switched_off"
EVENT_NOT_BACK: Final = f"{DOMAIN}_not_back"
EVENT_BATTERY_LOW: Final = f"{DOMAIN}_battery_low"
EVENT_QUIET: Final = f"{DOMAIN}_quiet"
EVENT_VALUE: Final = f"{DOMAIN}_value"
EVENT_STUCK: Final = f"{DOMAIN}_stuck"
EVENT_SIGNAL: Final = f"{DOMAIN}_signal"
EVENT_SCRIPT: Final = f"{DOMAIN}_script"

SERVICE_SET: Final = "set"
SERVICE_CLEAR: Final = "clear"
SERVICE_WAKE: Final = "wake"
SERVICE_START_HOLIDAY: Final = "start_holiday"
SERVICE_END_HOLIDAY: Final = "end_holiday"
SERVICE_PAUSE: Final = "pause"
SERVICE_RESUME: Final = "resume"
SERVICE_START_MAINTENANCE: Final = "start_maintenance"
SERVICE_END_MAINTENANCE: Final = "end_maintenance"
SERVICE_SEEN: Final = "seen"
SERVICE_PLAN: Final = "plan"
SERVICE_CANCEL_PLAN: Final = "cancel_plan"

ATTR_DEVICE_ID: Final = "device_id"
ATTR_START: Final = "start"
ATTR_UNTIL: Final = "until"
ATTR_UNTIL_SEEN: Final = "until_seen"
ATTR_MINUTES: Final = "minutes"
ATTR_UNTIL_TIME: Final = "until_time"

# Why an integration stays loaded for now. Not for readers: see access.py and update_guard.py.
NOTE_INSTALLING = "Kept loaded while an update is being installed"
