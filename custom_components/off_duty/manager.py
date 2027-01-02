"""The Off Duty manager: evaluates every watched device's rule and unloads or sets up its integration."""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Collection, Iterable, Mapping
from dataclasses import dataclass, field, replace
from datetime import date, datetime, time, timedelta
from functools import partial
from typing import Any

from homeassistant.config_entries import (
    SOURCE_REAUTH,
    ConfigEntry,
    ConfigEntryState,
    ConfigFlowResult,
    OperationNotAllowed,
    UnknownEntry,
)
from homeassistant.const import (
    ATTR_ENTITY_ID,
    ATTR_UNIT_OF_MEASUREMENT,
    EVENT_HOMEASSISTANT_STOP,
    STATE_UNAVAILABLE,
    UnitOfPower,
)
from homeassistant.core import (
    CALLBACK_TYPE,
    CoreState,
    Event,
    EventStateChangedData,
    HassJob,
    HomeAssistant,
    State,
    callback,
)
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.debounce import Debouncer
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.event import (
    async_call_later,
    async_track_state_change_event,
    async_track_time_interval,
)
from homeassistant.helpers.start import async_at_started
from homeassistant.helpers.storage import UnsupportedStorageVersionError
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

from . import (
    boot,
    checklist,
    disturb,
    leaving,
    loans,
    planned_off,
    power_check,
    sample,
    saved_conditions,
    scripts,
    season_start,
    tags,
    unused,
    wake_lan,
)
from . import seasonal as seasons
from .access import PRIVATE, admins_control, readers
from .alerts import (
    ASKED_CHARGED,
    ASKED_HANDLED,
    ASKED_OFF_DUTY,
    ASKED_ON,
    ASKED_ON_PURPOSE,
    ASKED_REFUSED,
    ASKED_SEEN,
    ASKED_STILL_OFF,
    ASKED_WORKING,
    ATTENTION,
    BATTERY_LOW,
    CRITICAL,
    HELD,
    KINDS,
    MISSING,
    NEW,
    NOT_BACK,
    OVER,
    QUIET,
    SEEN_KINDS,
    SIGNAL_WEAK,
    STUCK,
    SWITCHED_OFF,
    VALUE_WRONG,
    WORKED_ON,
    Alerts,
    targets,
)
from .apps import Apps
from .asking import asking
from .auto_modes import AutoModes
from .automations import NOT_OFF, SWITCHED_ON, Automations, wanted_of
from .automations import SWITCHED_OFF as AUTOMATIONS_OFF
from .automations import choices as automation_choices
from .better_rule import KEEP, NEEDED, Wakes
from .better_rule import limit as limit_wakes
from .buttons import ON_PURPOSE as BUTTON_ON_PURPOSE
from .buttons import SEEN as BUTTON_SEEN
from .buttons import TURN_ON as BUTTON_TURN_ON
from .buttons import WORKING as BUTTON_WORKING
from .calendars import CalendarEvents
from .causes import HUB, INTERNET, Cause, Found, Group, hub_gone, is_gone
from .causes import find as find_causes
from .charge import CHARGE, DUE, EXERCISE, IN_USE, REMINDERS, Count
from .coming import Coming
from .const import (
    AUTOMATION_DOMAIN,
    CALENDAR_GONE,
    CONF_ASK_TO_WAKE,
    CONF_ATTRIBUTE,
    CONF_BATTERY_BELOW,
    CONF_BELOW,
    CONF_BOOT_ANSWER,
    CONF_BOOT_AUTO,
    CONF_BOOT_DELAY,
    CONF_CHECKLIST,
    CONF_DEVICES,
    CONF_DND,
    CONF_DND_FROM,
    CONF_DND_TO,
    CONF_END_OFFSET,
    CONF_ENTITY,
    CONF_EVENT_SWITCH,
    CONF_FOLLOWED,
    CONF_GROUP_ALERTS,
    CONF_GROUPS,
    CONF_HOLIDAY_REPORT,
    CONF_HOST,
    CONF_INTERNET,
    CONF_LABEL,
    CONF_MARK_ONLY,
    CONF_MISSING_MINUTES,
    CONF_NEGATE,
    CONF_NOT_BACK_MINUTES,
    CONF_ON_FAIL,
    CONF_PERSON,
    CONF_POWER_REPORT,
    CONF_PUBLIC_HOLIDAYS,
    CONF_QUIET_HOURS,
    CONF_ROOM,
    CONF_RULE,
    CONF_RUN_AFTER,
    CONF_RUN_BEFORE,
    CONF_SAVED_CONDITIONS,
    CONF_SEASON_CHECK,
    CONF_SHOW_REASON,
    CONF_SIGNAL_ENTITY,
    CONF_SPARE,
    CONF_STAGGER,
    CONF_START_EARLY,
    CONF_START_OFFSET,
    CONF_STUCK_ENTITY,
    CONF_STUCK_HOURS,
    CONF_TEMPLATE,
    CONF_TRIAL_UNTIL,
    CONF_TURN_ON,
    CONF_VALUE_ENTITY,
    CONF_VALUE_MINUTES,
    CONF_WAIT,
    CONF_WAIT_ELSE,
    CONF_WAITS,
    CONF_WAKE_LAN,
    CONF_WAKE_SWITCH,
    CONF_WHOLE,
    CONF_WORD,
    DEFAULT_BOOT_DELAY,
    DEFAULT_MISSING_MINUTES,
    DEFAULT_NOT_BACK_MINUTES,
    DEFAULT_STUCK_HOURS,
    DEFAULT_VALUE_MINUTES,
    DOMAIN,
    EVENT_BATTERY_LOW,
    EVENT_CHANGED,
    EVENT_MISSING,
    EVENT_NOT_BACK,
    EVENT_QUIET,
    EVENT_SIGNAL,
    EVENT_STUCK,
    EVENT_SWITCH_MINUTES,
    EVENT_SWITCHED_OFF,
    EVENT_VALUE,
    GONE_LOOP,
    GONE_SELF,
    LOG_SIZE,
    MAINTENANCE_REMIND_HOURS,
    MAX_WAIT,
    NEVER_UNLOAD,
    NOTE_INSTALLING,
    ON_FAIL_RELOAD,
    PING_FAILED,
    PUBLIC_UNKNOWN,
    QUIET_RESTART_MINUTES,
    RELOAD_EVERY_MINUTES,
    RELOAD_WAIT_SECONDS,
    ROOM_GONE,
    RULE_AWAY,
    RULE_CALENDAR,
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
    RULE_SAVED,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    SAVED_GONE,
    SEEN_HOURS,
    SIGNAL_DECIDED,
    SIGNAL_UPDATE,
    START_EARLY_LOST_SECONDS,
    START_EARLY_SLACK,
    SUN_ENTITY,
    TEMPLATE_ERROR,
    TICK_SECONDS,
    TURN_ON_AFTER_OUTAGE,
    TURN_ON_ALWAYS,
    TURN_ON_PER_HOUR,
    TURN_ON_RETRY_SECONDS,
    TURN_ON_WAIT_SECONDS,
    WAKE_SWITCH_SECONDS,
)
from .daily import daily
from .devices import (
    away_people,
    calendar_gone,
    condition_unit,
    device_entities,
    device_name,
    devices_of_entry,
    plug_entry,
    reading,
    refused_away,
    refused_entity,
    refused_follow,
    siblings,
    telling_entities,
    unit_of,
)
from .diary import Diary
from .diary import merged as merged_diary
from .energy import Energy
from .entries import async_in_time, busy_entries
from .escalation import Escalation, Step
from .failing import FailingEntries
from .figures import Figures
from .forecast import BatteryForecast
from .forgotten import Forgotten, reminder_near, seasonal
from .groups import Source, members, name_of, rule_of, target
from .health import battery, battery_low, fingerprint, last_heard, limit_passed, quiet_problem, value_texts
from .holiday_report import HolidayReport
from .holidays import LEAVING_TOLD, AutoHoliday
from .hosts import find_host, find_tracker
from .houses import Houses
from .idle import IdleTrack, look_at, same_use
from .internet import is_up, may_follow, needs_internet
from .known_devices import hints
from .migrate import OPTIONS, OffDutyStore, updates
from .modes import Mode, Modes
from .names import EntryNames, suffix, why
from .new_devices import NewDevices
from .noisy import NoisyEntries
from .pings import Arrival, Pings
from .planned_off import PlannedOff
from .power import Power, async_power
from .public_holidays import PublicHolidays
from .reached import Seen, gone_targets, look, refused_gone, sources
from .reached import choices as reached_choices
from .rooms import RoomTrack, refused_room, room_name, room_track, sensors_in
from .rooms import choices as room_choices
from .rule_health import (
    ENTITY_UNAVAILABLE,
    NEVER_AGAIN,
    NO_CONDITION,
    Problem,
    attribute_problem,
    attributes_of,
    entity_problem,
    gone_wait,
    inputs,
    note_gone,
    note_unseen,
    renamed,
    shown_inputs,
)
from .rules import (
    PowerTrack,
    all_unavailable,
    any_seen,
    combine,
    conditions,
    early_of,
    ends_at,
    event_now,
    events_of,
    everything,
    exception_holds,
    exceptions,
    follow_order,
    holding,
    last_stands,
    leans_on,
    not_told,
    parts,
    reads_of,
    rule_says_off,
    to_float,
    tries_of,
    try_wait,
    wait_at,
    wait_of,
    without_exceptions,
    without_texts,
)
from .scanner import SuggestionScanner
from .signal_watch import Signal, SignalWatch, fall_of, is_back, recent_of, signal_problem, signal_sensors, since_work
from .spare import Spare, Spares, key_of
from .start_order import StartOrder, can_be_first
from .summary import Summary, unloaded_again
from .sun import SunEvents, SunTimes, sun_events
from .templates import Templates, refused_listens
from .timeline import BAD, OFF, ON, Timeline
from .trial import Trial, on_trial
from .trial import is_over as trial_is_over
from .trial import until_of as trial_until
from .twins import twins_of
from .update_guard import UpdateGuard, waiting_now
from .uptime import Uptime
from .versions import history
from .visits import Visited, Visits, wants_visits
from .watchdog import Watchdog

_LOGGER = logging.getLogger(__name__)

# An entity that has said the same for this long is written to the store. Before that it may be one that changes
# every few seconds.
STUCK_KEPT = timedelta(minutes=10)
# Off for longer than this is no restart. While nothing happens the last look is written to the store once an hour.
STUCK_AWAY = timedelta(hours=2)

# Where the reload of a switch's integration is. See `DeviceState.reload_step`.
_RELOADING = "reloading"
_WAITING = "waiting"
_TRIED = "tried"

# States in which an entry is running or trying to run, so unloading it changes something.
_ACTIVE = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY, ConfigEntryState.SETUP_ERROR)
# After a start that failed. In these states Home Assistant tries again by itself, after 5 s, 10 s, 20 s and so
# on up to every 10 minutes, for as long as it takes. Off Duty leaves that alone: a try of its own would only
# start that row of waits from the beginning.
_RETRIED = (ConfigEntryState.SETUP_RETRY, ConfigEntryState.SETUP_IN_PROGRESS)
# And in these nothing happens any more until somebody reloads the entry. These are the ones Off Duty tries again.
_STUCK = (ConfigEntryState.SETUP_ERROR, ConfigEntryState.NOT_LOADED)


# What a pass did with a condition: it could be judged, there was nothing to go by so its last answer stands, or
# it cannot work and counts as not true.
ANSWERED = "answered"
LAST_STANDS = "stands"
CANNOT_WORK = "broken"


@dataclass
class Check:
    """What one condition of a rule last said."""

    off: bool = False
    reason: str = ""
    track: PowerTrack = field(default_factory=PowerTrack)
    # Since when it says that, or None while nobody saw it change. `known`: it had an answer before, so that a
    # rule that was just saved does not say its plug has been off since then. For why_not.py.
    since: datetime | None = None
    known: bool = False
    # What the last pass did with it: ANSWERED, LAST_STANDS (there was nothing to go by) or CANNOT_WORK. Never stored.
    how: str = LAST_STANDS
    # Of a gone rule: since when nothing says whether its access point is there, which may be only for a moment. Never stored.
    without: datetime | None = None

    def answer(self, off: bool, reason: str, now: datetime) -> None:
        """It could be judged."""
        if self.known and off != self.off:
            self.since = now
        self.off, self.reason, self.known, self.how = off, reason, True, ANSWERED

    def fail(self, now: datetime) -> None:
        """It cannot work, so it counts as not true."""
        self.answer(False, "", now)
        self.track.reset()
        self.how = CANNOT_WORK


def _check(condition: dict) -> Check:
    """A condition that was not looked at yet. An idle one and a room have more to remember than the others."""
    if condition.get(CONF_RULE) == RULE_ROOM:
        return Check(track=room_track(condition))
    return Check(track=IdleTrack()) if condition.get(CONF_RULE) == RULE_IDLE else Check()


@dataclass
class DeviceState:
    """What Off Duty knows about one watched device right now."""

    device_id: str
    name: str
    rule: dict
    off_duty: bool = False
    reason: str = ""
    since: datetime | None = None
    entry_id: str | None = None
    unloaded: bool = False
    note: str = ""
    # Why its rule cannot work, as a key (FOLLOW_GONE, ...), or empty. Worked out on every pass, never stored.
    problem: str = ""
    # Everything that is wrong with its rule or with what the rule reads. See rule_health.py. Worked out on
    # every pass once Home Assistant has started, never stored.
    health: list[Problem] = field(default_factory=list)
    # The label or the room its rule is from, or None for a rule of its own. Worked out at every start.
    source: Source | None = None
    switch_on: bool = False
    # Since when the rule has said "off duty" without a break, whatever was set by hand. For the rule's wait.
    held_since: datetime | None = None
    # How many seconds the wait that began then lasts. It is kept, because a rule can have another one by now.
    held_wait: float | None = None
    # While the rule holds but not long enough yet: when the device goes off duty, and why. Never stored.
    waiting_until: datetime | None = None
    waiting_reason: str = ""
    woken: bool = False
    woken_base: bool = False
    # When a wake for a while ends, or None for one that holds until the rule next changes.
    woken_until: datetime | None = None
    # A wake is turning its switch on at this moment: until that is over its integration is not set up, and the
    # wake holds. And when it was turned on: its boot delay counts from there. Neither is stored.
    switching: bool = False
    powered_at: datetime | None = None
    # A signal over the network was sent for the return that is going on (wake_lan.py). Not stored.
    called: bool = False
    # The start of the event its switch was turned on for (`event_switch`), until that event is over: once for each.
    event_at: datetime | None = None
    # An event wants the switch on, and that was not done yet: the start of the event, and until when it is tried. Not
    # stored: see `_look_at_event`.
    event_due: tuple[datetime, datetime] | None = None
    missing: bool = False
    # While it is missing: the key of the cause whose alert stands for it, instead of one of its own. See
    # causes.py.
    cause: str | None = None
    unavailable_since: datetime | None = None
    expected_since: datetime | None = None  # back on duty, and not seen since
    not_back: bool = False
    notified_at: datetime | None = None
    # The open alerts of this device somebody is on, by kind, each with the moment that was said. They are not
    # repeated for a day. See `OffDutyManager.async_seen`.
    seen: dict[str, datetime] = field(default_factory=dict)
    # While its integration did not start after the boot delay: how many tries there have been, and when the
    # next one is. Without a next one, Home Assistant is trying again by itself. The same for every device of
    # one integration.
    tries: int = 0
    try_at: datetime | None = None
    # In the last minutes before its rule ends, for a rule that starts its integration early: that end. The
    # device is still off duty in every way, its integration runs, or is being tried. See `_look_ahead`.
    early_until: datetime | None = None
    # Since when the rule does not seem to end then after all, and the end an early start was called off for:
    # there is no second one for it.
    early_lost: datetime | None = None
    early_skip: datetime | None = None
    # Its integration had an early start, and what came of it was not looked at yet: that is done when one of
    # its devices is on duty. The same for every device of one integration.
    early_started: bool = False
    # The switch of a must-stay-on device.
    switched_off: bool = False
    off_since: datetime | None = None
    switch_gone: bool = False  # it was unavailable when last looked at
    was_on: bool = False  # on when last seen, and nobody has switched it off since
    turn_ons: list[datetime] = field(default_factory=list)  # when Off Duty tried, in the last hour
    # How many of those tries the switch did not answer: it has not reported on since. A plug that goes on
    # and switches itself off again starts at 0 each time, so this never counts it.
    turn_on_fails: int = 0
    # The integration of the switch was reloaded since the switch was last on, and when Off Duty last did so.
    reload_tried: bool = False
    reloaded_at: datetime | None = None
    # Where that reload is: being done, done and waiting for the switch to answer, or the one try after it
    # was made. Never stored: after a reload of Off Duty or a restart there is no last try, only the alert.
    reload_step: str = ""
    fail_told: bool = False  # the log has the line about the last try that failed. Never stored.
    # Somebody is working on a must-stay-on device: no alerts, and Off Duty does not turn it on. Since when,
    # until when (None: until somebody says it is done), and when Off Duty last reminded of one without an end.
    maintenance_since: datetime | None = None
    maintenance_until: datetime | None = None
    maintenance_reminded: datetime | None = None
    # The work ends by itself when the device is back: somebody said "it is off on purpose" for this once.
    maintenance_until_back: bool = False
    # What was done with its spare in the outage that goes on. See spare.py.
    spare: Spare | None = None
    # A must-stay-on device that is there, but may not be for long. See health.py. Its battery is low, the
    # level it last gave (None: only a sensor that says "low"), and when that was last told.
    battery_low: bool = False
    battery: float | None = None
    battery_low_told_at: datetime | None = None
    # It sent nothing for hours, when it last did, and when that was last told. `quiet_from`: not counted
    # before this moment, because somebody worked on it until then.
    quiet: bool = False
    last_heard: datetime | None = None
    quiet_told_at: datetime | None = None
    quiet_from: datetime | None = None
    # A value it reports is past its limit: since when, also before the alert, the last number it gave, and when
    # the alert was last told. See health.py.
    value_wrong: bool = False
    value: float | None = None
    value_since: datetime | None = None
    value_wrong_told_at: datetime | None = None
    # An entity of it says the same all the time: the alert, a fingerprint of what it says, since when it says
    # that, not counted before `stuck_from` (somebody worked on it until then), and when the alert was last told.
    stuck: bool = False
    stuck_mark: str = ""
    stuck_since: datetime | None = None
    stuck_from: datetime | None = None
    stuck_told_at: datetime | None = None
    # It said something else since the last pass, and whether the store may still have what it said before.
    stuck_moved: bool = False
    stuck_unsaved: bool = False
    # Its signal got much weaker, and when that was last told. See signal_watch.py.
    signal: Signal = field(default_factory=Signal)
    signal_weak_told_at: datetime | None = None
    # How its last starts went, for the boot delay it seems to need. See boot.py.
    starts: list[dict[str, Any]] = field(default_factory=list)
    # The suggested boot delay somebody did not want to hear of again, or 0.
    boot_ignored: int = 0
    # For a rule whose boot delay follows the starts: the seconds it is now (0 for none learned), the delay it began
    # with, and when it last changed. With another one to begin with it counts for nothing.
    boot_learned: int = 0
    boot_learned_from: int = 0
    boot_learned_at: datetime | None = None
    # A start that is being timed: when its rule ended, when the first try to set its integration up was made,
    # and whether that try failed. Never stored: a reload or a restart in between says nothing about the device.
    boot_from: datetime | None = None
    boot_tried: datetime | None = None
    boot_failed: bool = False
    # Whether the script of its rule for going off duty, or for coming back, is still to be started. See scripts.py.
    # `loaded_at`: since when its integration runs while it is coming back. Never stored.
    turn: str = scripts.HERE
    loaded_at: datetime | None = None
    # How long it has been off duty since its battery was charged, for a rule that reminds of that. See charge.py.
    charge: Count = field(default_factory=Count)
    # The same since somebody ran it, for a rule that reminds of that.
    exercise: Count = field(default_factory=Count)
    # Since when it is off duty without a break, and what was said about that. See forgotten.py.
    forgotten: Forgotten = field(default_factory=Forgotten)
    # This time off duty, for its next start and for a rule with lines for a to-do list. See checklist.py.
    # `season_asked`: when it was last asked whether it is certain that it lasts. Never stored.
    season: checklist.Season = field(default_factory=checklist.Season)
    season_asked: datetime | None = None
    # What is known about its next start. See season_start.py.
    season_start: season_start.SeasonStart = field(default_factory=season_start.SeasonStart)
    # The nights its integration ran for a minute, for its login or its updates. See visits.py.
    visited: Visited = field(default_factory=Visited)
    # The updates that wait for it now, as its entities say. Never stored. See update_guard.py.
    updates_now: list[dict[str, str]] = field(default_factory=list)
    # The off duty times that are planned once, beside its rule, the first one first. See planned_off.py.
    planned: list[PlannedOff] = field(default_factory=list)
    # What a rule on trial would have done so far. Empty for a rule that is real. See trial.py.
    trial: Trial = field(default_factory=Trial)
    # While Off Duty is paused: the device would be off duty now, and why. It is on duty. Never stored.
    paused_off: bool = False
    paused_reason: str = ""
    # How much of the last 30 days a must-stay-on device was there. See uptime.py.
    uptime: Uptime = field(default_factory=Uptime)
    # The outages it had while it had to stay on, with what somebody wrote about them. PRIVATE: see diary.py.
    diary: Diary = field(default_factory=Diary)
    # For pointing out a rule nobody needs any more. See unused.py. Since when the device has the rule it has
    # now, and whether that moment is the real one (False: the rule is older than Off Duty's record of it).
    rule_since: datetime | None = None
    rule_since_known: bool = True
    # When its rule last had it off duty, or None when that never happened on record.
    used_at: datetime | None = None
    # When somebody said "keep it" to the suggestion, and what `unused_paused` was then.
    unused_kept_at: datetime | None = None
    unused_kept_paused: float = 0.0
    # The seconds Off Duty was paused since the rule was last used, or since the device has it.
    unused_paused: float = 0.0
    # In that time the rule said "off duty" at some moment, though the device did not go off duty by it.
    unused_held: bool = False
    # Off duty by its rule right now, not by hand or for a holiday. Never stored.
    by_rule: bool = False
    # When people woke it while its rule had it off duty, for a rule that fits better. PRIVATE: see better_rule.py.
    wakes: Wakes = field(default_factory=lambda: Wakes(dt_util.utcnow()))
    checks: list[Check] = field(init=False)  # one for each of `everything(rule)`: its conditions, then its exceptions

    # What waits for the end of Do not disturb, by the kind of the alert. See `Alerts.release`.
    held: dict[str, str] = field(default_factory=dict)
    # How far each alert is on its way to the second places. See escalation.py.
    steps: dict[str, Step] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.checks = [_check(condition) for condition in everything(self.rule)]

    @property
    def idles(self) -> list[tuple[dict, IdleTrack]]:
        """The conditions of its rule that wait for an entity nobody uses or an empty room, each with its count. See idle.py."""
        found = zip(everything(self.rule), self.checks, strict=True)
        return [(condition, check.track) for condition, check in found if isinstance(check.track, IdleTrack)]

    @property
    def verdict(self) -> tuple[bool, str]:
        """What the rule alone last said, before anything set by hand."""
        return combine(self.rule, [(check.off, check.reason) for check in self.checks])

    @property
    def tried_turning_on(self) -> bool:
        """Off Duty tried to turn the switch on since it went off."""
        return bool(self.turn_ons and self.off_since and self.turn_ons[-1] >= self.off_since)

    @property
    def reloading(self) -> bool:
        """The integration of its switch is being reloaded, or the switch has not answered yet after it."""
        return self.reload_step in (_RELOADING, _WAITING)

    def seen_on(self) -> None:
        """The switch reports on: whatever was tried, it is over."""
        self.was_on, self.switch_gone, self.off_since = True, False, None
        self.answered()

    def answered(self) -> None:
        """The switch reported on since the last try, so it does not hang."""
        self.turn_on_fails, self.reload_tried, self.reload_step, self.fail_told = 0, False, "", False

    @property
    def wait(self) -> timedelta:
        """How long the wait that goes on lasts."""
        return wait_of(self.rule) if self.held_wait is None else timedelta(seconds=self.held_wait)

    @property
    def must_stay_on(self) -> bool:
        return self.rule.get(CONF_RULE) == RULE_MUST_STAY_ON

    @property
    def signal_weak(self) -> bool:
        """The warning about its signal is open."""
        return self.signal.fall is not None

    @property
    def maintenance(self) -> bool:
        """Somebody is working on it: a must-stay-on device that is not watched for now."""
        return self.maintenance_since is not None

    @property
    def maintenance_reason(self) -> str:
        """What the log says about how long it is worked on."""
        if self.maintenance_until_back:
            return "Until it is back"
        if self.maintenance_until is None:
            return "Until you say it is done"
        return f"Until {dt_util.as_local(self.maintenance_until).strftime('%H:%M')}"

    def end_timing(self) -> None:
        self.boot_from, self.boot_tried, self.boot_failed = None, None, False

    def end_learned(self) -> None:
        self.boot_learned, self.boot_learned_from, self.boot_learned_at = 0, 0, None

    def end_wake(self) -> None:
        self.woken = False
        self.woken_until = None

    @property
    def woken_reason(self) -> str:
        """What the log says about the wake."""
        if self.woken_until is None:
            return "Woken by hand"
        return f"Woken by hand until {dt_util.as_local(self.woken_until).strftime('%H:%M')}"

    @property
    def planned_now(self) -> PlannedOff | None:
        """The planned time that is going on, as of the last pass."""
        return next((one for one in self.planned if one.begun), None)

    def end_planned(self, now: datetime) -> None:
        """Somebody wants the device back: what is planned for now goes, also when no pass has seen it begin."""
        self.planned = [one for one in self.planned if not (one.begun or one.covers(now))]

    @property
    def on_trial(self) -> bool:
        return on_trial(self.rule)

    @property
    def mark_only(self) -> bool:
        """Its rule says: only mark it. Its integration is never unloaded for this device."""
        return bool(self.rule.get(CONF_MARK_ONLY)) and not self.must_stay_on

    @property
    def reminders(self) -> dict[str, Count]:
        """The counts its rule asks for, by the name of the reminder. See charge.py."""
        return {kind: getattr(self, kind) for kind, key in REMINDERS.items() if key in self.rule}

    @property
    def _plain_turn(self) -> str:
        return scripts.AWAY if self.off_duty else scripts.HERE

    def saved(self) -> dict[str, Any]:
        """What has to survive Off Duty's own reload and a Home Assistant restart."""
        return {
            # Only for a rule on trial: a store without it is one from before, or of a rule that is real.
            **({"trial": self.trial.saved()} if self.on_trial else {}),
            # Only for a must-stay-on device, or one that was: a store without it is one from before, and starts
            # counting now.
            **({"uptime": self.uptime.saved()} if self.must_stay_on or self.uptime.days or self.uptime.months else {}),
            # Only once it had an outage. Also with a rule that does not look for them: it is about the device.
            **({"diary": self.diary.saved()} if self.diary.outages else {}),
            # Only while somebody works on a must-stay-on device: a store without it is one from before, or of
            # a device that is watched.
            **(
                {
                    "maintenance": {
                        "since": _iso(self.maintenance_since),
                        "until": _iso(self.maintenance_until),
                        "reminded": _iso(self.maintenance_reminded),
                        # Only when it is so: a store without it is one from before, or of work that ends
                        # by the clock or by hand.
                        **({"until_back": True} if self.maintenance_until_back else {}),
                    }
                }
                if self.maintenance
                else {}
            ),
            # Only while a must-stay-on device has a low battery or went quiet: a store without it is one from
            # before, or of a device that is fine.
            **(
                {
                    "attention": {
                        "battery_low": self.battery_low,
                        "battery": self.battery if self.battery_low else None,
                        "battery_low_told_at": _iso(self.battery_low_told_at),
                        "quiet": self.quiet,
                        "last_heard": _iso(self.last_heard) if self.quiet else None,
                        "quiet_told_at": _iso(self.quiet_told_at),
                        "quiet_from": _iso(self.quiet_from),
                    }
                }
                if self.battery_low or self.quiet or self.quiet_from
                else {}
            ),
            # Only while its value is past a limit, also before the alert: the time goes on through a restart.
            **(
                {
                    "value": {
                        "wrong": self.value_wrong,
                        "last": self.value,
                        "since": _iso(self.value_since),
                        "told_at": _iso(self.value_wrong_told_at),
                    }
                }
                if self.value_since
                else {}
            ),
            # Since when an entity says the same. Not one that has just changed: many change all the time, and
            # for so short a time Home Assistant's own `last_changed` does.
            **(
                {
                    "stuck": {
                        "alert": self.stuck,
                        "mark": self.stuck_mark,
                        "since": _iso(self.stuck_since),
                        "from": _iso(self.stuck_from),
                        "told_at": _iso(self.stuck_told_at),
                    }
                }
                if self.stuck_from or (self.stuck_since and dt_util.utcnow() - self.stuck_since >= STUCK_KEPT)
                else {}
            ),
            # Only for a rule that watches its signal, once that was looked at.
            **(
                {"signal": {**self.signal.saved(), "told_at": _iso(self.signal_weak_told_at)}}
                if CONF_SIGNAL_ENTITY in self.rule and (self.signal.looked or self.signal.since)
                else {}
            ),
            # Only while a cause's alert stands for it: a store without it is one from before, or of a device
            # with an alert of its own.
            **({"cause": self.cause} if self.cause else {}),
            # Only while somebody is on one of its alerts: a store without it is one from before, or has none.
            **({"seen": {kind: _iso(at) for kind, at in self.seen.items()}} if self.seen else {}),
            # Only while something waits for the end of Do not disturb.
            **({"held": dict(self.held)} if self.held else {}),
            # Only while an alert is open that is sent on when nobody reacts, or was.
            **({"steps": steps} if (steps := self._steps_saved()) else {}),
            # Not for a must-stay-on device: its rule is never "used". A store without them is one from before.
            **(
                {}
                if self.must_stay_on
                else {
                    "rule_since": _iso(self.rule_since),
                    "rule_since_known": self.rule_since_known,
                    "used_at": _iso(self.used_at),
                    "unused_kept_at": _iso(self.unused_kept_at),
                    "unused_kept_paused": self.unused_kept_paused,
                    "unused_paused": self.unused_paused,
                    "unused_held": self.unused_held,
                    "wakes": self.wakes.saved(),
                }
            ),
            "rule": self.rule,
            "off_duty": self.off_duty,
            "reason": self.reason,
            "since": _iso(self.since),
            "checks": [
                {
                    "off": c.off,
                    "reason": c.reason,
                    "below_since": _iso(c.track.below_since),
                    "since": _iso(c.since),
                    "known": c.known,
                    # Only for a condition that waits for an entity nobody uses, once that lasted a while.
                    **_idle_saved(c.track),
                }
                for c in self.checks
            ],
            "held_since": _iso(self.held_since),
            **({"held_wait": self.held_wait} if self.held_wait is not None else {}),
            "woken": self.woken,
            "woken_base": self.woken_base,
            "woken_until": _iso(self.woken_until),
            "missing": self.missing,
            "unavailable_since": _iso(self.unavailable_since),
            "expected_since": _iso(self.expected_since),
            "not_back": self.not_back,
            "notified_at": _iso(self.notified_at),
            "tries": self.tries,
            "try_at": _iso(self.try_at),
            # Only around an early start: a store without it is one from before, or of a device without one.
            **(
                {
                    "early": {
                        "until": _iso(self.early_until),
                        "lost": _iso(self.early_lost),
                        "skip": _iso(self.early_skip),
                        "started": self.early_started,
                    }
                }
                if self.early_until or self.early_skip or self.early_started
                else {}
            ),
            # Only around an event that turned its switch on.
            **({"event_at": _iso(self.event_at)} if self.event_at else {}),
            # Only for a rule that reminds of its battery, or to run it: a store without it is one from before, and starts counting
            # when the device last went off duty.
            **{kind: count.saved() for kind, count in self.reminders.items()},
            # Only when there is something to know. A store from before this has when it last went off duty.
            **({"forgotten": found} if not self.must_stay_on and (found := self.forgotten.saved()) else {}),
            # Only when something is planned. A device that must stay on has nothing.
            **({"planned_off": [one.saved() for one in self.planned]} if self.planned else {}),
            # Only while it is off duty, or a list still has to be put on its to-do list.
            **({"season": found} if not self.must_stay_on and (found := self.season.saved()) else {}),
            # Only what needs a look before it is back.
            **({"season_start": found} if not self.must_stay_on and (found := self.season_start.saved()) else {}),
            # Only for a rule that asks for it.
            **({"visited": found} if wants_visits(self.rule) and (found := self.visited.saved()) else {}),
            # Only when it is not what its duty says: a store without it is one from before, or of most devices.
            **({} if self.turn == self._plain_turn else {"turn": self.turn}),
            "switched_off": self.switched_off,
            "off_since": _iso(self.off_since),
            "switch_gone": self.switch_gone,
            "was_on": self.was_on,
            "turn_ons": [_iso(at) for at in self.turn_ons],
            "turn_on_fails": self.turn_on_fails,
            "reload_tried": self.reload_tried,
            "reloaded_at": _iso(self.reloaded_at),
            # Only in an outage, of a device with a spare: a store without it is one from before, or of any other.
            **({"spare": self.spare.saved()} if self.spare else {}),
            "starts": self.starts,
            "boot_ignored": self.boot_ignored,
            "boot_learned": {
                "seconds": self.boot_learned,
                "from": self.boot_learned_from,
                "at": _iso(self.boot_learned_at),
            }
            if self.boot_learned
            else None,
        }

    def restore(self, saved: dict[str, Any], reloading: bool) -> None:
        """Carry on from what `saved` returned, so a reload is not logged as a change."""
        self.diary = Diary.restored(saved.get("diary"))
        self.uptime = Uptime.restored(saved.get("uptime"), reloading, dt_util.utcnow())
        if not self.must_stay_on:
            self.diary.unwatched()
            self.uptime.stop()
        if self.must_stay_on:
            # Somebody may still have their hands in it, whatever Off Duty or Home Assistant did meanwhile.
            work = saved.get("maintenance")
            if isinstance(work, dict) and (since := _parse(work.get("since"))):
                self.maintenance_since = since
                self.maintenance_until = _parse(work.get("until"))
                self.maintenance_reminded = _parse(work.get("reminded"))
                self.maintenance_until_back = work.get("until_back") is True
            # A warning that was told is not told again after a reload or a restart, as long as the rule still
            # asks for it. A store from before these has no such key.
            care = saved.get("attention")
            care = care if isinstance(care, dict) else {}
            if CONF_BATTERY_BELOW in self.rule and care.get("battery_low"):
                self.battery_low = True
                self.battery = to_float(str(care.get("battery"))) if care.get("battery") is not None else None
                self.battery_low_told_at = _parse(care.get("battery_low_told_at"))
            if CONF_QUIET_HOURS in self.rule:
                self.quiet = bool(care.get("quiet"))
                self.quiet_told_at = _parse(care.get("quiet_told_at")) if self.quiet else None
                self.last_heard = _parse(care.get("last_heard")) if self.quiet else None
                self.quiet_from = _parse(care.get("quiet_from"))
            past = saved.get("value")
            entity = self.rule.get(CONF_VALUE_ENTITY)
            if entity and isinstance(past, dict) and (saved.get("rule") or {}).get(CONF_VALUE_ENTITY) == entity:
                # With other limits as well: the next number decides, and a longer wait does not end an alert.
                self.value = to_float(str(past.get("last")))
                if self.value is not None and (since := _parse(past.get("since"))):
                    self.value_since = since
                    self.value_wrong = past.get("wrong") is True
                    self.value_wrong_told_at = _parse(past.get("told_at")) if self.value_wrong else None
            same = saved.get("stuck")
            entity = self.rule.get(CONF_STUCK_ENTITY)
            if entity and isinstance(same, dict) and (saved.get("rule") or {}).get(CONF_STUCK_ENTITY) == entity:
                self.stuck_from = _parse(same.get("from"))
                mark, since = same.get("mark"), _parse(same.get("since"))
                if mark and isinstance(mark, str) and since:
                    self.stuck_mark = mark
                    # Nobody knows what it said while Home Assistant was off. Over a restart that is the same,
                    # but days are not counted.
                    tally = saved.get("uptime")
                    looked = _parse(tally.get("at")) if isinstance(tally, dict) else None
                    away = dt_util.utcnow() - looked if looked else timedelta(0)
                    self.stuck_since = since + away if away > STUCK_AWAY else since
                    # More hours in the rule do not end an alert: only another value does.
                    self.stuck = same.get("alert") is True
                    self.stuck_told_at = _parse(same.get("told_at")) if self.stuck else None
            weak = saved.get("signal")
            entity = self.rule.get(CONF_SIGNAL_ENTITY)
            if entity and isinstance(weak, dict) and (saved.get("rule") or {}).get(CONF_SIGNAL_ENTITY) == entity:
                self.signal = Signal.restored(weak)
                self.signal_weak_told_at = _parse(weak.get("told_at")) if self.signal_weak else None
            self.missing = bool(saved.get("missing"))
            cause = saved.get("cause")
            self.cause = cause if self.missing and isinstance(cause, str) else None
            if saved.get("rule", {}).get(CONF_ENTITY) == self.rule.get(CONF_ENTITY):
                self.switched_off = bool(saved.get("switched_off"))
                self.off_since = _parse(saved.get("off_since"))
                self.was_on = bool(saved.get("was_on"))
                self.turn_ons = [at for text in saved.get("turn_ons", []) if (at := _parse(text))]
                # A store from before Off Duty could reload has none of these.
                self.turn_on_fails = _count(saved.get("turn_on_fails"))
                self.reload_tried = bool(saved.get("reload_tried"))
                self.reloaded_at = _parse(saved.get("reloaded_at"))
                # A power cut takes Home Assistant down as well: what was on before should be on after it.
                self.switch_gone = bool(saved.get("switch_gone")) or not reloading
            self.notified_at = _parse(saved.get("notified_at")) if self.missing or self.switched_off else None
            # After a restart every device starts out unavailable: only a reload, or a device
            # that was already missing, continues the count.
            if reloading or self.missing:
                self.unavailable_since = _parse(saved.get("unavailable_since"))
            self._restore_seen(saved.get("seen"))
            self._restore_held(saved.get("held"))
            self._restore_steps(saved.get("steps"))
            return
        self.off_duty = bool(saved.get("off_duty"))
        self.reason = saved.get("reason") or ""
        self.turn = saved.get("turn") if saved.get("turn") in scripts.TURNS else self._plain_turn
        if self.turn == scripts.LEAVING and not reloading:
            # Home Assistant stopped before its script was started: after a restart it is too late for that.
            self.turn = scripts.AWAY
        for kind in self.reminders:
            # About the device as well: with other days, or another condition, the count goes on.
            setattr(self, kind, Count.restored(saved.get(kind)))
        self.forgotten = Forgotten.restored(saved.get("forgotten"))
        if not self.must_stay_on:
            since = self.forgotten.since or _parse(saved.get("since")) or dt_util.utcnow()
            gone = since if self.turn == scripts.AWAY else None
            self.season = checklist.Season.restored(saved.get("season"), gone)
            new = CONF_CHECKLIST in self.rule and CONF_CHECKLIST not in (saved.get("rule") or {})
            if new and self.season.since and not self.season.going:
                # Off duty already when its rule got a list: too late for the first one.
                self.season.going = checklist.MISSED
            self.season_start = season_start.SeasonStart.restored(saved.get("season_start"))
            if wants_visits(self.rule):
                self.visited = Visited.restored(saved.get("visited"))
            # About the device, whatever its rule is now. What was missed goes on the first pass.
            self.planned = planned_off.restored(saved.get("planned_off"))
        # What was measured is about the device, whatever its rule is now.
        self.starts = boot.kept(saved.get("starts"))
        self.boot_ignored = _count(saved.get("boot_ignored"))
        learned = saved.get("boot_learned")
        if isinstance(learned, dict) and boot.SHORTEST <= _count(learned.get("seconds")) <= boot.LONGEST:
            self.boot_learned, self.boot_learned_from = _count(learned["seconds"]), _count(learned.get("from"))
            self.boot_learned_at = _parse(learned.get("at"))
        self.since = _parse(saved.get("since"))
        # The tries go on whatever changed in the rule: its integration is still not running.
        self.tries = _count(saved.get("tries"))
        self.try_at = _parse(saved.get("try_at")) if self.tries else None
        # So does an early start. Whether the rule still ends then is looked at again on the first pass.
        early = saved.get("early")
        if isinstance(early, dict):
            self.early_until = _parse(early.get("until"))
            self.early_lost = _parse(early.get("lost")) if self.early_until and reloading else None
            self.early_skip = _parse(early.get("skip"))
            self.early_started = early.get("started") is True
        self.event_at = _parse(saved.get("event_at"))
        # Each condition carries on from what the same condition last said, wherever it is in the rule now: a
        # condition that was added, moved or taken away leaves the waits of the others as they were. The
        # stored answers are in the order of the stored rule. An exception is one of them, turned round.
        before = list(zip(everything(saved.get("rule") or {}), saved.get("checks") or [], strict=False))
        # Of an entity nobody used the count goes on with other hours too: it is about the entity.
        counts = [(old, one["idle"]) for old, one in before if one.get("idle")]
        for condition, track in self.idles:
            track.restore(next((count for old, count in counts if same_use(old, condition)), None), reloading)
        for condition, check in zip(everything(self.rule), self.checks, strict=True):
            at = next((index for index, (old, _) in enumerate(before) if old == condition), None)
            if at is None:
                continue
            old = before.pop(at)[1]
            check.off = bool(old.get("off"))
            check.reason = old.get("reason") or ""
            if not isinstance(check.track, IdleTrack):
                check.track.below_since = _parse(old.get("below_since"))
            # A store from before these were kept has neither: since when is not known until it changes.
            check.since, check.known = _parse(old.get("since")), old.get("known") is True
        # The wait of the rule goes on through a reload and a restart, as long as the rule says the same things.
        # How long it has to hold, the boot delay and the like may change meanwhile.
        old_rule = saved.get("rule") or {}
        if parts(old_rule) == parts(self.rule) and exceptions(old_rule) == exceptions(self.rule):
            self.held_since = _parse(saved.get("held_since"))
            # A wait that began keeps its minutes, unless somebody changed what the rule says about them.
            if all(old_rule.get(key) == self.rule.get(key) for key in (CONF_WAIT, CONF_WAITS, CONF_WAIT_ELSE)):
                self.held_wait = _held_wait(saved.get("held_wait"))
                # And the wakes by hand are about when this rule has the device off duty.
                self.wakes = Wakes.restored(saved.get("wakes"))
            # What a trial has seen is about these conditions: with others it starts again.
            if self.on_trial and on_trial(saved.get("rule") or {}):
                self.trial = Trial.restored(saved.get("trial"), reloading)
                # A trial that was made longer goes on.
                self.trial.over = self.trial.over and trial_is_over(self.rule, dt_util.utcnow())
            # When the rule was last used is about these conditions too. A trial that was made real starts
            # counting from there: on trial the rule could not be used.
            if self.on_trial == on_trial(saved.get("rule") or {}):
                self.rule_since = _parse(saved.get("rule_since"))
                # A store from before this was kept has no such moment: the rule is older than what is known.
                self.rule_since_known = self.rule_since is not None and saved.get("rule_since_known") is not False
                self.used_at = _parse(saved.get("used_at"))
                self.unused_kept_at = _parse(saved.get("unused_kept_at"))
                self.unused_kept_paused = _seconds(saved.get("unused_kept_paused"))
                self.unused_paused = _seconds(saved.get("unused_paused"))
                self.unused_held = bool(saved.get("unused_held"))
        # A note about the device is no other rule: writing one does not end a wake.
        if without_texts(saved.get("rule") or {}) == without_texts(self.rule):
            self.woken = bool(saved.get("woken"))
            self.woken_base = bool(saved.get("woken_base"))
            self.woken_until = _parse(saved.get("woken_until")) if self.woken else None
            self.not_back = bool(saved.get("not_back"))
            self.notified_at = _parse(saved.get("notified_at")) if self.not_back else None
            if saved.get("expected_since"):
                # A restart makes every device unavailable for a moment: count from here again.
                started = reloading or self.not_back
                self.expected_since = _parse(saved["expected_since"]) if started else dt_util.utcnow()
        self._restore_seen(saved.get("seen"))
        self._restore_held(saved.get("held"))

    def over_held(self, kind: str) -> bool:
        """That this alert is over is still to be told, at the end of Do not disturb."""
        return self.held.get(kind) == OVER

    def _steps_saved(self) -> dict[str, Any]:
        return {kind: step.saved() for kind, step in self.steps.items() if step != Step()}

    def _restore_steps(self, saved: Any) -> None:
        """An alert that is still open goes on where it was: the minutes do not begin again, and it is sent on once."""
        for kind, about in (saved if isinstance(saved, dict) else {}).items():
            if kind in CRITICAL and (self.alert_open(kind) or self.over_held(kind)) and (step := Step.restored(about)):
                self.steps[kind] = step

    def _restore_seen(self, saved: Any) -> None:
        """Somebody is still on it, for the alerts that are still open. Never for one that is not."""
        now = dt_util.utcnow()
        for kind, text in (saved if isinstance(saved, dict) else {}).items():
            if kind in SEEN_KINDS and self.alert_open(kind) and isinstance(text, str) and (at := _parse(text)):
                # A clock that was wrong must not make it last longer.
                self.seen[kind] = min(at, now)

    def _restore_held(self, saved: Any) -> None:
        """What waited goes on waiting: an alert that is still open, or that one is solved."""
        for kind, what in (saved if isinstance(saved, dict) else {}).items():
            if kind == WORKED_ON:
                keep = what == NEW and self.maintenance
            else:
                keep = kind in SEEN_KINDS and what in HELD and self.alert_open(kind) == (what != OVER)
            if keep:
                self.held[kind] = what

    def alert_open(self, kind: str) -> bool:
        """This device has an open alert of this kind of its own: not one that its cause stands for."""
        return bool(getattr(self, kind)) and not (kind == MISSING and self.cause)


@dataclass
class Boot:
    """The boot delay of an integration that runs now, for the devices that may end it sooner by answering."""

    # When it began, when it ends if no device answers, and the seconds each of its devices has to wait. One that
    # answered is not in the last any more.
    begun: datetime
    due: datetime
    waits: dict[str, float]
    # The devices that did not answer since it began.
    silent: set[str] = field(default_factory=set)
    # When each device answered that was silent before, and the moment the integration is set up because of that.
    answers: dict[str, datetime] = field(default_factory=dict)
    ready: datetime | None = None

    @property
    def end(self) -> datetime:
        return self.begun + timedelta(seconds=max(self.waits.values(), default=0))


def unloaded_entries(hass: HomeAssistant) -> dict[str, dict[str, Any]]:
    """Entries Off Duty has unloaded: entry_id -> {"setup_at": datetime | None, "since": datetime}.

    And "boot" (`Boot`) once its boot delay began. "setup_at" is the end of that. When it starts later, because of
    another device or the time between two starts, start_order.py keeps that here ("turn", "shown"), and that somebody
    asked for it ("by_hand").

    Kept in hass.data so it survives Off Duty's own reload (after an options change), when the
    entries it unloaded must stay unloaded.
    """
    return hass.data.setdefault(DOMAIN, {}).setdefault("unloaded", {})


@callback
def _tell_of_checklist(hass: HomeAssistant, device_id: str, entity: str, put: int, still: int, complete: bool) -> None:
    """Tell the manager of now: Off Duty may have started again since."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        entry.runtime_data.checklist_done(device_id, entity, put, still, complete)


class OffDutyManager:
    """Evaluates rules, keeps the log and acts on config entries."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry) -> None:
        self.hass = hass
        self.entry = entry
        self.devices: dict[str, DeviceState] = {}
        # The names the devices had at the start: Off Duty's entities are named after them.
        self._first_names: dict[str, str] = {}
        self.log: list[dict[str, Any]] = []
        self.overrides: dict[str, dict[str, Any]] = {}
        # What the NFC tags do, by device. The options do not change while a manager runs. See tags.py.
        self._tags: dict[str, list[dict[str, str]]] = {}
        for link in tags.saved(entry.options):
            self._tags.setdefault(link["device"], []).append(link)
        # The devices that should be back from a loan, as of the last pass. See loans.py.
        self._lent_due: set[str] = set()
        # A message about the next start of a device is out. See season_start.py.
        self._season_told = False
        # Since when that is looked at: the start of Home Assistant, or of Off Duty.
        self._season_from: datetime | None = None
        self.holiday_devices: list[str] | None = None  # the last choice; None before the first
        # Somebody saw the first time guide, or had rules before there was one. See `async_start`.
        self.guide_seen = False
        # Paused: nothing is unloaded, for whatever reason. With an end (UTC), or until somebody resumes.
        self.paused = False
        self.paused_until: datetime | None = None
        self.paused_since: datetime | None = None
        self._store = OffDutyStore(hass)
        self._lock = asyncio.Lock()
        # Off Duty is being reloaded, turned off or deleted: this manager does nothing any more.
        self._closed = False
        self._unsubs: list[Any] = []
        self._started = False
        # After a start of Home Assistant: until when what is received says nothing about a quiet device.
        self._restarted = False
        self._settled_at: datetime | None = None
        self._stopping = False
        self._rejoining = False
        self._rules: dict[str, dict] = {}
        self._order: list[str] = []
        # For each device that waits for its rule to hold long enough: until when, and how to cancel the timer.
        self._wait_timers: dict[str, tuple[datetime, Any]] = {}
        # The same for each device that was woken for a while.
        self._wake_timers: dict[str, tuple[datetime, Any]] = {}
        # And for each integration that did not start: when its next try is.
        self._try_timers: dict[str, tuple[datetime, Any]] = {}
        # And for each device whose integration starts early: when it starts, and when its rule ends.
        self._early_timers: dict[str, tuple[datetime, Any]] = {}
        # The switches that are being turned on for an event at this moment, and when that was last done.
        self._turned_on_at: dict[str, datetime] = {}
        self._turning_on: dict[str, asyncio.Task[tuple[str, datetime | None]]] = {}
        # And for each device with something planned: when the next of it begins or ends.
        self._planned_timers: dict[str, tuple[datetime, Any]] = {}
        # And for the end of a pause.
        self._pause_timers: dict[str, tuple[datetime, Any]] = {}
        # And for each must-stay-on device somebody is working on for a while.
        self._maintenance_timers: dict[str, tuple[datetime, Any]] = {}
        # The earlier versions of the rules. Not this manager's own: it outlives a reload.
        self.history = history(hass)
        # How long each device was off duty on each day. It outlives a reload as well. See daily.py.
        self.daily = daily(hass)
        self.names = EntryNames(hass, self._save_now)
        self.automations = Automations(hass)
        self.alerts = Alerts(hass, self)
        # The alerts about a cause that are open, by the key of the cause. See causes.py.
        self.causes: dict[str, Group] = {}
        # The sensor that says whether the internet is there, or "". See internet.py.
        self.internet = str(entry.options.get(CONF_INTERNET) or "")
        # Tells something outside the house that all is well. See watchdog.py.
        self.watchdog = Watchdog(hass, self)
        # What Off Duty says in another house, to look at. See houses.py.
        self.houses = Houses(hass, self, self._save)
        self.apps = Apps(self)
        # What the causes are in this pass, once somebody asked.
        self._found: dict[str, Found] | None = None
        self.sun_times = SunTimes(hass)
        self.calendars = CalendarEvents(hass, entry, self._calendar_changed)
        self._word_calendars: set[str] = set()
        self.public_holidays = PublicHolidays(hass, entry, self._calendar_changed)
        # Whether there was a power cut before this start of Home Assistant. See power.py.
        self.power = Power(hass, "")
        # The conditions that wait for an entity nobody uses, with their count, by that entity. See idle.py.
        self._idles: dict[str, list[tuple[dict, IdleTrack]]] = {}
        # The sensors of the rooms and the access points the rules go by, and what stops listening to them. See rooms.py
        # and reached.py.
        self._room_sensors: set[str] = set()
        self._unsub_rooms: CALLBACK_TYPE | None = None
        self.pings = Pings(hass, entry, self._calendar_changed, self._save)
        self.templates = Templates(hass, self._calendar_changed)
        self.scanner = SuggestionScanner(hass, self, self._suggestions_changed)
        # What was found about the seasons of a device, and for which day. See _season.
        self._habits: dict[str, tuple[Any, dict[str, Any] | None]] = {}
        # The integrations that cannot connect right now, for devices without a rule. See failing.py.
        self.failing = FailingEntries(hass, self, self._suggestions_changed)
        # The devices that are new in Home Assistant, to ask about once. See new_devices.py.
        self.new_devices = NewDevices(hass, self, self._suggestions_changed)
        # The integrations that fill the log while their device is away. See noisy.py.
        self.noisy = NoisyEntries(hass, self, self._suggestions_changed)
        # One notification a week about the week. See summary.py.
        self.summary = Summary(hass, self, self._save)
        # Holiday mode that starts and ends by itself. See holidays.py.
        self.holiday = AutoHoliday(hass, self)
        # The rules of the options they were last opened for. See `_filled`.
        self._filled_from: Mapping[str, Any] | None = None
        self._filled_rules: tuple[dict[str, dict], list[dict]] = ({}, [])
        # The modes beside holiday mode, and which are on. See modes.py.
        self.modes = Modes(entry.options)
        # The ones that start and end by themselves. See auto_modes.py.
        self.auto_modes = AutoModes(hass, self)
        # One message about a holiday that is over. See holiday_report.py.
        self.holiday_report = HolidayReport(hass, self)
        # Today's count for the figures at the top of the overview. See figures.py.
        self.figures = Figures()
        # About how long the batteries last. See forecast.py.
        self.forecast = BatteryForecast(hass, self)
        # Whether the signal of a device gets weaker. See signal_watch.py.
        self.signals = SignalWatch(hass, self)
        self.escalation = Escalation(self)
        self.spares = Spares(self, self._save_now)
        # Which integration starts first when several devices come back, and how far apart. See start_order.py.
        self.order = StartOrder(self)
        self._order_timers: dict[str, tuple[datetime, Any]] = {}
        # Loads an integration for a minute at night while its devices stay off duty. See visits.py.
        self.visits = Visits(self)
        # The updates that are being installed: their integrations are left alone. See update_guard.py.
        self.updating = UpdateGuard(hass)
        self._visit_timers: dict[str, tuple[datetime, Any]] = {}
        # The requests to wake a device, which outlive this manager, and when the next one ends. See asking.py.
        self.asking = asking(hass)
        self._ask_timers: dict[str, tuple[datetime, Any]] = {}
        # The last 7 days as bars, read from the recorder when the panel asks. See timeline.py.
        self.timeline = Timeline(hass, self)
        # What is going to change in the next days, worked out when the panel asks. See coming.py.
        self.coming = Coming(hass, self)
        # About how much energy the devices did not use while off duty this month. See energy.py.
        self.energy = Energy(hass, self, self._suggestions_changed)
        # Since when each entity a rule reads says nothing: unavailable, unknown or not loaded. See rule_health.py.
        self.unseen_since: dict[str, datetime] = {}
        # And since when each of them is gone: no state, and not in the entity registry.
        self.gone_since: dict[str, datetime] = {}
        # Of a rule that was deleted and is put back: what the next manager has to find in the store. See undo.py.
        self._returning: dict[str, dict[str, dict[str, Any]]] = {"states": {}, "overrides": {}, "switches": {}}
        self._debouncer = Debouncer(
            hass, _LOGGER, cooldown=1.0, immediate=True, function=self.async_evaluate, background=True
        )

    # ------------------------------------------------------------------ options

    @property
    def unloaded(self) -> dict[str, dict[str, Any]]:
        return unloaded_entries(self.hass)

    @property
    def boot_delay(self) -> int:
        return int(self.entry.options.get(CONF_BOOT_DELAY, DEFAULT_BOOT_DELAY))

    @property
    def missing_minutes(self) -> float:
        return float(self.entry.options.get(CONF_MISSING_MINUTES, DEFAULT_MISSING_MINUTES))

    @property
    def not_back_minutes(self) -> float:
        return float(self.entry.options.get(CONF_NOT_BACK_MINUTES, DEFAULT_NOT_BACK_MINUTES))

    @property
    def settled_at(self) -> datetime | None:
        """When the devices had their first minutes after a start of Home Assistant. None: there was no start."""
        return self._settled_at

    @property
    def season_check(self) -> int:
        """How many days before a season ends the next start is looked at. 0: not at all."""
        return int(self.entry.options.get(CONF_SEASON_CHECK, season_start.DEFAULT_DAYS))

    @property
    def group_alerts(self) -> bool:
        """One alert for one cause, unless somebody wants one for every device."""
        return bool(self.entry.options.get(CONF_GROUP_ALERTS, True))

    @property
    def power_report(self) -> bool:
        """One message after a power cut, unless somebody turned it off."""
        return bool(self.entry.options.get(CONF_POWER_REPORT, True))

    @property
    def show_reason(self) -> bool:
        return bool(self.entry.options.get(CONF_SHOW_REASON, False))

    @property
    def watched(self) -> dict[str, dict]:
        """The devices with a rule of their own, as the options have them, with what is saved for several rules put in."""
        return dict(self._filled()[0])

    @property
    def groups(self) -> list[dict]:
        """The rules for a label or a room, as the options have them, with what is saved put in. See groups.py."""
        return list(self._filled()[1])

    def _filled(self) -> tuple[dict[str, dict], list[dict]]:
        """The rules, with each saved condition opened. See saved_conditions.py. Worked out once for these options."""
        options = self.entry.options
        if self._filled_from is not options:
            self._filled_from, self._filled_rules = options, saved_conditions.filled(options)
        return self._filled_rules

    @property
    def rules(self) -> dict[str, dict]:
        """The rule of every watched device, its own or the one of its label or room."""
        return dict(self._rules)

    def follows_a_rule(self, device: dr.DeviceEntry) -> bool:
        """True when the rule of another device of the same integration includes this one."""
        dev_reg = dr.async_get(self.hass)
        return any(
            rule.get(CONF_WHOLE) and (d := dev_reg.async_get(k)) and d.config_entry_id == device.config_entry_id
            for k, rule in self.watched.items()
        )

    # ------------------------------------------------------------------ lifecycle

    async def async_start(self) -> None:
        stored = await self._store.async_load() or {}
        self.log = list(stored.get("log", []))[-LOG_SIZE:]
        self.overrides = dict(stored.get("overrides", {}))
        # With a device whose rule was deleted since: the message about it is to be taken away.
        self._lent_due = {k for k, override in self.overrides.items() if loans.is_due(override)}
        switches = dict(stored.get("switches", {}))
        saved = dict(stored.get("states", {}))
        self._season_told = any(
            season_start.SeasonStart.restored(one.get("season_start")).told
            for one in saved.values()
            if isinstance(one, dict)
        )
        self.visits.out = any(
            Visited.restored(one.get("visited")).told for one in saved.values() if isinstance(one, dict)
        )
        self.holiday_devices = stored.get("holiday_devices")
        # A store from before the pause has no such key. An end that passed while Home Assistant was down
        # takes effect on the first pass.
        pause = stored.get("pause")
        self.paused = isinstance(pause, dict)
        self.paused_until = _parse(pause.get("until")) if self.paused else None
        # Since when: a pause from before that was kept counts from now.
        self.paused_since = (_parse(pause.get("since")) or dt_util.utcnow()) if self.paused else None
        # A store from before the first time guide has no such key. Whoever has a rule is not here for the
        # first time: an update must never bring the guide. And once there was a rule, the guide stays away
        # when the last one is deleted.
        self.guide_seen = bool(stored.get("guide_seen")) or bool(self.watched or self.groups)
        self.scanner.restore(stored.get("suggestions", {}))
        # A store from before failing integrations were suggested has no such key.
        self.failing.restore(stored.get("failing"))
        self.new_devices.restore(stored.get("new_devices"))
        self.noisy.restore(stored.get("noisy"))
        # A store from before the weekly summary has no such key.
        self.summary.restore(stored.get("summary"))
        # A store from before holiday mode could start by itself has no such key.
        self.holiday.restore(stored.get("holiday_auto"))
        # A store from before the modes has no such key, nor has one while none is on.
        self.modes.restore(stored.get("modes"))
        # Nor has one from before apps could be stopped, or while none is.
        self.apps.restore(stored.get("apps"))
        self.auto_modes.restore(stored.get("modes_auto"))
        # Only there while a house is not tried any more.
        self.houses.restore(stored.get("houses"))
        # A store from before the holiday report has no such key: a holiday that goes on has no known beginning.
        self.holiday_report.restore(stored)
        # A store from before public holidays has no such key.
        self.public_holidays.restore(stored.get("public_holidays"))
        # A store from before the figures has no such key.
        self.figures.restore(stored.get("figures"))
        # A store from before the energy that was not used has no such key.
        self.energy.restore(stored.get("energy"))
        # A store from before the forecast of the batteries has no such key.
        self.forecast.restore(stored.get("forecast"))
        self.names.added = dict(stored.get("names", {}))
        self.pings.addresses = dict(stored.get("pings", {}))
        # A store from before automations could be switched off has no such key.
        self.automations.restore(stored.get("automations"))
        # A store from before the rules were checked has no such key.
        self.unseen_since = _moments(stored.get("inputs"))
        self.gone_since = _moments(stored.get("gone"))
        # A store from before alerts could be shared has no such key. With sharing turned off, each device
        # of an open one gets its own alert on the first pass.
        found = stored.get("causes") if self.group_alerts else None
        for saved_group in (found if isinstance(found, dict) else {}).values():
            if group := Group.restored(saved_group):
                self.causes[group.cause.key] = group
        # Left over from a crash: after a normal stop, every entry has its own name.
        for entry_id in [e for e in self.names.added if e not in unloaded_entries(self.hass)]:
            self.names.restore(entry_id)
        reloading = self.hass.state is CoreState.running
        self._restarted = not reloading
        # A store from before power cuts were looked for has no such key: then nothing is known, and nothing is told.
        self.power = await async_power(self.hass, reloading, stored.get("power"))

        # Every way to change a rule ends in a start with other rules: what they were is kept. See versions.py.
        # As the options have them: another content of a saved condition is no other rule.
        await self.history.async_look(self.entry.options.get(CONF_DEVICES, {}), self.entry.options.get(CONF_GROUPS, []))
        await self.daily.async_load()

        dev_reg = dr.async_get(self.hass)
        own: dict[str, tuple[dict, Source | None]] = {k: (rule, None) for k, rule in self.watched.items()}
        for device_id, (rule, source) in (own | members(self.hass, self.watched, self.groups)).items():
            device = dev_reg.async_get(device_id)
            name = device_name(device) if device else device_id
            state = DeviceState(device_id=device_id, name=name, rule=dict(rule), source=source)
            state.switch_on = bool(switches.get(device_id, False))
            if device_id in saved:
                state.restore(saved[device_id], reloading)
                if state.must_stay_on:
                    state.spare = Spare.restored(saved[device_id].get("spare"), key_of(self.hass, rule))
            if state.rule_since is None:
                # A new rule, or one with other conditions than before, has not gone unused yet. A rule from
                # before Off Duty kept this (`rule_since_known` is False) counts from now as well, unless the
                # log still has the last time it was used.
                state.rule_since = dt_util.utcnow()
                if not state.rule_since_known:
                    state.used_at = self._last_use_logged(device_id)
            self.devices[device_id] = state
        self._first_names = {device_id: state.name for device_id, state in self.devices.items()}
        self._rules = {device_id: state.rule for device_id, state in self.devices.items()}
        # A device that follows another one comes after it: it needs that one's answer of the same pass.
        self._order = follow_order(self._rules)
        # The calendars whose events have to be read: the state of a calendar does not say which event is going on.
        self._word_calendars = {
            condition[CONF_ENTITY]
            for rule in self._rules.values()
            for condition in everything(rule)
            if condition.get(CONF_RULE) == RULE_CALENDAR
            and condition.get(CONF_ENTITY)
            # Without a word its state says enough, but not when the event ends that is going on.
            and (condition.get(CONF_WORD) or rule.get(CONF_START_EARLY))
        }
        if self.holiday.calendar:
            # Holiday mode by itself knows an event by its start and end, with or without a word.
            self._word_calendars.add(self.holiday.calendar)
        self._word_calendars |= self.auto_modes.calendars()
        # The hosts that are asked whether they answer. They are asked whatever their device is: an unloaded
        # integration cannot say that its device is back, the ping can.
        self.pings.start(
            {
                condition[CONF_HOST]
                for rule in self._rules.values()
                for condition in everything(rule)
                if condition.get(CONF_RULE) == RULE_NO_ANSWER and condition.get(CONF_HOST)
            }
        )
        # Home Assistant works a template out again when something it reads changes, and tells.
        self.templates.start(
            {
                (device_id, index): condition[CONF_TEMPLATE]
                for device_id, rule in self._rules.items()
                for index, condition in enumerate(everything(rule))
                if condition.get(CONF_RULE) == RULE_TEMPLATE and condition.get(CONF_TEMPLATE)
            }
        )
        self._look_rooms()
        self._read_idles()
        # Overrides for devices that are no longer watched are dropped.
        self.overrides = {k: v for k, v in self.overrides.items() if k in self.devices}
        # A store from before Do not disturb has no such key.
        self.alerts.restore(stored.get("held"))
        self.alerts.restore_issues()
        self._log_updates()

        self._unsubs.append(async_track_time_interval(self.hass, self._tick, timedelta(seconds=TICK_SECONDS)))
        tracked = self._tracked_entities()
        if tracked:
            self._unsubs.append(async_track_state_change_event(self.hass, tracked, self._state_changed))
        self._unsubs.append(async_at_started(self.hass, self._started_cb))
        self._unsubs.append(self.hass.bus.async_listen(EVENT_HOMEASSISTANT_STOP, self._stop_cb))
        if self.groups:
            self._unsubs.append(self.hass.bus.async_listen(dr.EVENT_DEVICE_REGISTRY_UPDATED, self._registry_changed))
        self._unsubs.append(self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._entity_changed))
        self._unsubs.append(self.hass.async_add_shutdown_job(HassJob(self._leaving, "off_duty orderly stop")))
        self.failing.async_start()
        self.new_devices.async_start()
        self.noisy.async_start()
        # Until this is written, a power cut would look like an orderly stop.
        self._save()

    async def _leaving(self) -> None:
        """Home Assistant is about to stop. Written now: whoever stops it may not wait for the last writes."""
        self.power.leaving = True
        await self._save_now()
        await self.daily.async_save()

    async def async_backing_up(self, backing_up: bool) -> None:
        """A backup is about to be made, or is made. What it has of the store must not look like a power cut."""
        self.power.backing_up = backing_up
        await self._save_now()
        if backing_up:
            await self.daily.async_save()

    async def async_stop(self, restore: bool) -> None:
        """Stop listening. With `restore`, set up again every entry Off Duty unloaded."""
        self._closed = True
        self._cancel_timers()
        self.spares.drop()
        self.scanner.async_stop()
        self.failing.async_stop()
        self.new_devices.async_stop()
        self.noisy.async_stop()
        self.summary.async_stop()
        self.energy.async_stop()
        self.pings.stop()
        self.templates.stop()
        self.houses.stop()
        async with self._lock:
            # A pass that was still going on may have planned another one.
            self._cancel_timers()
            self._stop_idles()
            if restore:
                # Before their integrations, as when a device comes back.
                await self.apps.async_release_all()
                for entry_id in list(unloaded_entries(self.hass)):
                    await self._setup(entry_id, "Off Duty was turned off", None)
                    self._runs_again(entry_id)
                unloaded_entries(self.hass).clear()
                # After their integrations, as when a device comes back.
                await self.automations.async_release_all()
                self.names.restore_all()
                for device_id in self.devices:
                    for kind in (*KINDS, *ATTENTION, WORKED_ON):
                        self.alerts.delete_issue(device_id, kind)
                for key in self.causes:
                    self.alerts.delete_issue(key, "cause")
                self.alerts.rule_issues({})
                # What happens from here on is not watched, and what waited is nobody's any more.
                self.power.cut = self.power.told = None
            self.power.leaving = True
            # Written now, not later: on a reload the next manager reads it straight away.
            await self._store.async_save(self._data())
            self.daily.async_save_later()

    @callback
    def _cancel_timers(self) -> None:
        for unsub in self._unsubs:
            unsub()
        self._unsubs.clear()
        if self._unsub_rooms:
            self._unsub_rooms()
            self._unsub_rooms = None
        for timers in (
            self._wait_timers,
            self._wake_timers,
            self._try_timers,
            self._order_timers,
            self._visit_timers,
            self._ask_timers,
            self._early_timers,
            self._planned_timers,
            self._pause_timers,
            self._maintenance_timers,
        ):
            for _, cancel in timers.values():
                cancel()
            timers.clear()
        self._debouncer.async_cancel()

    async def async_restore_names(self) -> None:
        """Undo what an earlier manager did to the names, before Off Duty is gone."""
        try:
            stored = await self._store.async_load() or {}
        except UnsupportedStorageVersionError:
            # Written by a newer Off Duty. That one gave every name back when Home Assistant stopped.
            return
        self.names.added = dict(stored.get("names", {}))
        self.names.restore_all()

    async def async_restore_automations(self) -> None:
        """Switch on again the automations an earlier manager switched off, before Off Duty is gone.

        Called when Off Duty is removed, after the integrations it unloaded were set up again. Not when Home
        Assistant stops: then they stay off, and the next start carries on from the store.
        """
        try:
            stored = await self._store.async_load() or {}
        except UnsupportedStorageVersionError:
            return
        self.automations.restore(stored.get("automations"))
        await self.automations.async_release_all()

    async def async_restore_apps(self) -> None:
        """Start again the apps an earlier manager stopped, before Off Duty is gone."""
        try:
            stored = await self._store.async_load() or {}
        except UnsupportedStorageVersionError:
            stored = {}
        self.apps.restore(stored.get("apps"))
        await self.apps.async_release_all()

    async def async_remove_store(self) -> None:
        await self._store.async_remove()

    @callback
    def _stop_cb(self, _event: Event) -> None:
        """Every integration is set up at the next start, with its own name."""
        self._stopping = self.power.leaving = True
        # Off Duty is not unloaded at a stop, and what is written from here on says nothing.
        self.noisy.async_stop()
        self.pings.stop_arrivals()
        self.houses.stop()
        self.names.restore_all()
        # For the figures: what is unloaded ends here. The time Home Assistant is down is not counted.
        for entry_id in list(unloaded_entries(self.hass)):
            self._runs_again(entry_id, keep=True)
        self._stop_idles()
        # An entity that was gone for a moment only begins again after the start: it may be one whose
        # integration is slow then, and the time Home Assistant is down says nothing.
        now = dt_util.utcnow()
        longest = max((gone_wait(self._delay(state)) for state in self.devices.values()), default=timedelta(0))
        self.gone_since = {entity: at for entity, at in self.gone_since.items() if now - at >= longest}
        self._save()

    @callback
    def _started_cb(self, _hass: HomeAssistant) -> None:
        self._started = True
        self.power.started()
        if self._restarted:
            self._settled_at = dt_util.utcnow() + timedelta(minutes=QUIET_RESTART_MINUTES)
        self.scanner.async_start()
        # Every integration had its first try by now.
        self.failing.async_look()
        self.summary.async_start()
        self.energy.async_start()
        self.houses.start()
        self._debouncer.async_schedule_call()

    @callback
    def _tick(self, _now: datetime) -> None:
        self._debouncer.async_schedule_call()

    @callback
    def _state_changed(self, event: Event[EventStateChangedData]) -> None:
        new = event.data["new_state"]
        if new is not None and new.domain == AUTOMATION_DOMAIN and new.state == "on":
            # Somebody switched it on: from here it is theirs, whatever happens before the next pass.
            if self.automations.forget(new.entity_id):
                self._save()
        if new is not None and new.state == "on":
            # Noted here and now: a plug that goes on and off again at once may be off when Off Duty next looks.
            for state in self.devices.values():
                if state.must_stay_on and state.rule.get(CONF_ENTITY) == new.entity_id and state.turn_on_fails:
                    state.turn_on_fails = 0
        for state in self.devices.values():
            # Here and now as well: a value that changes and changes back would look the same in the next pass.
            if state.rule.get(CONF_STUCK_ENTITY) == event.data["entity_id"]:
                self._note_said(state, new, dt_util.utcnow())
        if self._started and not self._stopping:
            # The same for one that waits for an entity nobody uses: a short use is use.
            for condition, track in self._idles.get(event.data["entity_id"], ()):
                if isinstance(track, RoomTrack):
                    track.look_in(self.hass, dt_util.utcnow(), new)
                else:
                    look_at(track, condition, new, dt_util.utcnow())
        if event.data["entity_id"] in self._word_calendars:
            # An event was added, changed or removed, or one began or ended.
            self.calendars.stale(event.data["entity_id"])
        self.public_holidays.stale(event.data["entity_id"])
        self._debouncer.async_schedule_call()

    @callback
    def _calendar_changed(self) -> None:
        """The events of a calendar were read, and they are not the ones from before. Or a host answers, or stopped.

        Or a template gives another answer, or reads other entities than before.
        """
        self._debouncer.async_schedule_call()

    @callback
    def _registry_changed(self, event: Event[dr.EventDeviceRegistryUpdatedData]) -> None:
        """A device got or lost a label, moved to another room, or was added, removed or disabled."""
        if event.data["action"] == "update" and not {"labels", "area_id", "disabled_by"} & set(event.data["changes"]):
            return
        if self._rejoining or self._sources() == self._sources(members(self.hass, self.watched, self.groups)):
            self.scanner.async_look_tidy()
            return
        # Once for all the changes of this moment: a label that is deleted is taken off each of its devices.
        self._rejoining = True
        self.hass.async_create_task(self._async_rejoin(), "off_duty label or room changed")

    @callback
    def _entity_changed(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """An entity a rule reads was removed, disabled or enabled: look now, not on the next tick.

        One that got another id is followed in renames.py, which listens for as long as Home Assistant
        runs: this manager is gone during every reload of Off Duty.
        """
        if event.data.get("old_entity_id") in (None, event.data["entity_id"]):
            if event.data["entity_id"] in self._read_entities():
                self._debouncer.async_schedule_call()

    @callback
    def names_changed(self) -> bool:
        """True when a device has another name than Off Duty's entities for it were made with. See renames.py."""
        dev_reg = dr.async_get(self.hass)
        return any(
            (device := dev_reg.async_get(device_id)) is not None and device_name(device) != name
            for device_id, name in self._first_names.items()
        )

    @callback
    def entity_renamed(self, old: str, new: str) -> None:
        """An entity got another id: what is in memory about it moves along, at once.

        Since when it is unavailable or gone, an automation Off Duty switched off, and the rules as this
        manager holds them, so that the waits and answers that are saved on the way to the reload carry on.
        The options are rewritten a moment later, for all the renames of that moment at once: see renames.py.
        """
        moved = self.automations.rename(old, new) | self.public_holidays.renamed(old, new)
        moved |= self.auto_modes.renamed(old, new)
        if self.internet == old:
            self.internet = new
        for since in (self.unseen_since, self.gone_since):
            # Also of its attributes, which are kept as "old (source)".
            for key in [key for key in since if key == old or key.startswith(f"{old} (")]:
                since[new + key.removeprefix(old)] = since.pop(key)
                moved = True
        for device_id, state in self.devices.items():
            rule = renamed(state.rule, old, new)
            if rule != state.rule:
                state.rule = self._rules[device_id] = rule
                moved = True
        # Before the state of the new id comes: the count of a room goes on with it.
        self._look_rooms()
        if moved:
            self._read_idles()
            self._save()

    @callback
    def _read_idles(self) -> None:
        """Which counts of an entity nobody uses, or of an empty room, each entity is for. Asked on every change of one."""
        self._idles = {}
        for state in self.devices.values():
            for condition, track in state.idles:
                reads = track.sensors if isinstance(track, RoomTrack) else [condition.get(CONF_ENTITY, "")]
                for entity in reads:
                    self._idles.setdefault(entity, []).append((condition, track))

    @callback
    def _look_rooms(self) -> None:
        """Look up which sensors each room has now: one was added, moved, disabled or removed, or got another id. And what
        says whether an access point is there.

        On every pass, which is every 15 seconds at least. Nothing is read or written for it but the registries.
        """
        if self._closed:
            return
        resting = unloaded_entries(self.hass)
        found: set[str] = set()
        changed = False
        for device_id in self.devices:
            for other in gone_targets(self._rules[device_id]):
                # What says whether an access point is there: a change of that is looked at now, not in the next pass.
                found.update(sources(self.hass, device_id, other))
            for condition, track in self._rooms_of(device_id):
                sensors = sensors_in(self.hass, device_id, condition.get(CONF_ROOM, ""), resting)
                changed |= sensors != track.sensors
                track.sensors = sensors
                found.update(sensors)
        if changed:
            self._read_idles()
        if found != self._room_sensors:
            self._room_sensors = found
            if self._unsub_rooms:
                self._unsub_rooms()
            self._unsub_rooms = (
                async_track_state_change_event(self.hass, sorted(found), self._state_changed) if found else None
            )

    @callback
    def _stop_idles(self) -> None:
        now = dt_util.utcnow()
        for state in self.devices.values():
            for _, track in state.idles:
                track.stop(now)

    @callback
    def log_rename(self, old: str, new: str, device_ids: list[str], groups: list[dict]) -> None:
        """Write in the log that the rules of these devices, labels and rooms now read `new`."""
        reason = f"{old} is now {new}"
        for device_id in device_ids:
            state = self.devices.get(device_id)
            # Who only looks is not told which switch a wake turns on, or which sensor says its signal, unless the rule reads it as well.
            private = state is not None and new not in shown_inputs(state.rule) | set(wanted_of(state.rule))
            self._log_raw(device_id, state.name if state else device_id, "rule_updated", reason, private)
        for group in groups:
            kind, group_id = target(group)
            self._log_raw(None, name_of(self.hass, kind, group_id) or group_id, "rule_updated", reason)

    def _sources(self, found: dict[str, tuple[dict, Source]] | None = None) -> dict[str, Source]:
        """Which label or room each device has its rule from: as this manager started with, or as found now."""
        if found is None:
            return {device_id: state.source for device_id, state in self.devices.items() if state.source}
        return {device_id: source for device_id, (_, source) in found.items()}

    async def _async_rejoin(self) -> None:
        """Log who got a rule and who lost one, then start again with the devices of now.

        A reload, as after every change of the options: the entities of a device that joins are made, those of
        one that left are removed, and its integration is set up again if it was unloaded. What Off Duty knows
        about the other devices is in the store, so they carry on as they were.
        """
        before, now = self._sources(), self._sources(members(self.hass, self.watched, self.groups))
        dev_reg = dr.async_get(self.hass)
        for device_id, source in now.items():
            device = dev_reg.async_get(device_id)
            if before.get(device_id) == source or device is None:
                continue
            if source.kind == CONF_LABEL:
                reason = f"It got the label {source.name}"
            else:
                reason = f"It is in the room {source.name}"
            action = "rule_changed" if device_id in before else "rule_added"
            self._log_raw(device_id, device_name(device), action, reason)
        for device_id, source in before.items():
            if device_id in now:
                continue
            device = dev_reg.async_get(device_id)
            if device is None:
                reason = "It was removed from Home Assistant"
            elif device.disabled_by is not None:
                reason = "It was disabled in Home Assistant"
            elif source.kind == CONF_LABEL:
                reason = f"It lost the label {source.name}"
            else:
                reason = f"It left the room {source.name}"
            self._log_raw(device_id, self.devices[device_id].name, "rule_removed", reason)
        try:
            await self.hass.config_entries.async_reload(self.entry.entry_id)
        except (OperationNotAllowed, UnknownEntry):
            # Off Duty was disabled or removed meanwhile.
            return
        # What was sent during the reload came before Off Duty counted as loaded, so the panel missed it.
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _tracked_entities(self) -> list[str]:
        ent_reg = er.async_get(self.hass)
        ids: set[str] = {SUN_ENTITY}
        for device_id, state in self.devices.items():
            ids.update(c[CONF_ENTITY] for c in everything(state.rule) if c.get(CONF_ENTITY))
            for condition in everything(state.rule):
                if condition.get(CONF_RULE) == RULE_AWAY:
                    # Everybody: a person who is added later is seen on the next tick.
                    named = [condition[CONF_PERSON]] if condition.get(CONF_PERSON) else []
                    ids.update(named or (person.entity_id for person in away_people(self.hass, condition)))
            ids.update(e.entity_id for e in device_entities(ent_reg, device_id))
            ids.update(
                state.rule[key]
                for key in (CONF_VALUE_ENTITY, CONF_STUCK_ENTITY, CONF_SIGNAL_ENTITY)
                if state.rule.get(key)
            )
            # To see at once when somebody switches one on that Off Duty switched off.
            ids.update(wanted_of(state.rule))
        ids.update(self.automations.remembered)
        # Somebody who comes home ends a holiday that started by itself at once, not on the next tick.
        ids.update(self.holiday.entities())
        ids.update(self.auto_modes.entities())
        if self.public_holidays.source:
            ids.add(self.public_holidays.source)
        if self.internet:
            ids.add(self.internet)
        return sorted(ids)

    # ------------------------------------------------------------------ evaluation

    async def async_evaluate(self) -> None:
        async with self._lock:
            if self._closed:
                # It waited for the pass in which Off Duty was stopped. The next manager looks, if there is one.
                return
            now = dt_util.utcnow()
            local = dt_util.as_local(now)
            changed = False
            if self.paused and self.paused_until and now >= self.paused_until:
                self._end_pause("The time is up")
                changed = True
            self._plan(self._pause_timers, "pause", self.paused_until if self.paused else None, now)
            self.updating.look(now)
            self.calendars.refresh(self._word_calendars, now)
            changed |= self.public_holidays.look(now, self._started)
            self._found = None
            self._look_rooms()
            if self._started and not self._stopping:
                # Before the devices: a holiday that starts or ends now is done in this pass.
                changed |= self.holiday.look(now)
                changed |= self.auto_modes.look(now)
            if self._started:
                # While Home Assistant starts every entity is still to come: what is kept from before stands.
                read = self._read_entities()
                # An entity of an integration Off Duty keeps unloaded says nothing on purpose.
                attributes = {key: c for rule in self._rules.values() for key, c in attributes_of(rule).items()}
                changed |= note_unseen(self.hass, read, self.unseen_since, now, unloaded_entries(self.hass), attributes)
                changed |= note_gone(self.hass, read, self.gone_since, now)
            for device_id in self._order:
                changed |= self._evaluate_device(self.devices[device_id], now, local)
            if self._started and not self._stopping:
                self.daily.look(now, {device_id: _kind(state) for device_id, state in self.devices.items()})
            changed = self._evaluate_causes(now) or changed
            changed = self._evaluate_seen(now) or changed
            changed = self._evaluate_reminders(now) or changed
            changed = self._evaluate_loans(now) or changed
            changed = self._evaluate_forgotten(now) or changed
            if self._started and not self._stopping:
                # After the causes, and before what waited for the end of Do not disturb: it may say the same.
                changed = self.power.look(self, now) or changed
            settled = not (self._settled_at and now < self._settled_at)
            if self._started and not self._stopping and (report := self.holiday_report.look(now, settled)):
                # Before it is sent: a restart in between must not send it again. And it says that the holiday is over,
                # so what waited for the end of Do not disturb does not have to.
                self.alerts.holiday_told()
                await self._save_now()
                self.hass.async_create_task(self.holiday_report.tell(report), "off_duty holiday report")
            if self._started and not self._stopping and settled:
                # After a start of Home Assistant only once every device had the time to say how it is.
                changed = self.alerts.release(now) or changed
                changed = self.forecast.look(now) or changed
                self.signals.look(now)
            if self._started and not self._stopping:
                # After the alerts: what they told of a spare is not told again.
                changed = await self.spares.look(now) or changed
                # Last: it counts from when somebody was told, also in this pass.
                changed = self.escalation.look(now, settled=settled) or changed
            if self._started and not self._stopping:
                # Before anything is unloaded for the holiday: after that a plug may say nothing any more.
                changed |= await self._evaluate_leaving(now)
            if self._started:
                self._rule_issues()
                # Before their entities are unavailable: whoever leaves out what is off on purpose has to know first.
                async_dispatcher_send(self.hass, SIGNAL_DECIDED)
                changed |= await self._act(now)
                changed |= await self._evaluate_checklists(now)
                changed |= await self._evaluate_season_starts(now)
                changed |= self.visits.tell(now)
                if not self._stopping:
                    changed |= self.asking.look(self, now)
                    self._plan(self._ask_timers, "ask", self.asking.next_end, now)
                    await self._show_reasons()
                    if await self._switch_automations(now):
                        # Now: an automation that is off stays off through a restart, so what Off Duty
                        # knows about it must not be lost in one either.
                        await self._save_now()
            if changed:
                self._save()
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)
            if self._started and not self._stopping:
                # Last of all: it says that this pass got to its end.
                self.watchdog.passed(now)

    def _evaluate_device(self, state: DeviceState, now: datetime, local: datetime) -> bool:
        """Work out whether the device is off duty now. Returns True when something changed.

        What decides, the first that has something to say:

        1. A wake: on duty. Until the rule next changes, or for a while.
        2. Set by hand or a holiday: off duty, at once.
        3. A time that is planned once (planned_off.py) and is going on: off duty, at once.
        4. A mode that is on (modes.py): off duty or on duty, at once. On duty when two of them disagree.
        5. An exception of the rule that holds: on duty (`combine` in rules.py).
        6. The conditions of the rule: off duty while they hold.
        7. The wait of the rule: on duty until it is over.

        Only a pause goes before all of these, and only for what is unloaded.

        2 and 3 both say off duty, so the device stays off duty until the last of them is over, and the first
        one gives the reason. A holiday that ends leaves a planned time as it is.
        A device that is lent out (loans.py) is set by hand: a planned time changes nothing about the loan.

        A planned time and a wake: the last thing somebody asked for wins.
        - A wake without an end during a planned time ends that time (`async_wake`), so no later pass can undo it.
        - A wake for a while only pauses it. What is left of it goes on at the end of the wake.
        - A planned time that begins while the device was woken without an end is a change like one of the rule, and
          ends that wake. One that was woken for a while stays awake for as long as was said.

        A mode and a wake: as with a planned time. A wake without an end during a mode leaves the mode on, for its
        other devices, and lasts until the mode or the rule changes. One for a while
        goes on when a mode is turned on.
        While a mode is on the rule is still worked out, and the time it holds counts for its wait: when the mode is
        turned off, the rule decides at once.
        """
        changed = False
        # Only the entities that tell whether the device is there: one somebody disabled has no state, and one
        # that another tool added to the device stays available when the device is dead.
        entity_states = [_state(self.hass, e.entity_id) for e in telling_entities(self.hass, state.device_id)]

        if state.must_stay_on:
            if state.maintenance_until and now >= state.maintenance_until:
                self._end_maintenance(state, "The time is up", now)
                changed = True
            self._plan(self._maintenance_timers, state.device_id, state.maintenance_until, now)
            if state.maintenance:
                # Somebody is working on it: Off Duty only looks, so the overview can say how the device is.
                changed = self._watch_quietly(state, entity_states, now) or changed
                if state.maintenance_until_back and self._is_back(state, entity_states):
                    # It was off on purpose, and now it is on again: from here on it is watched as before.
                    self._end_maintenance(state, "It is back", now)
                    changed = True
            else:
                changed |= self._evaluate_switch(state, now)
                changed = self._evaluate_missing(state, entity_states, now) or changed
                changed = self._evaluate_battery(state, now) or changed
                changed = self._evaluate_quiet(state, entity_states, now) or changed
                changed = self._evaluate_value(state, now) or changed
                changed = self._evaluate_stuck(state, now) or changed
                changed = self._evaluate_signal(state, now) or changed
            # While somebody works on it, its switch may be pulled out as well: nothing is pointed out.
            state.health = [] if state.maintenance else self._switch_health(state, now)
            changed |= self._note_outage(state, entity_states, now)
            return self._note_uptime(state, entity_states, now) or changed

        changed |= self._count_reminders(state, now)
        off, reason = self._rule_verdict(state, now, local)
        for condition, track in state.idles:
            changed |= track.worth_saving(condition, now)
        rule_off = off
        changed |= self._end_event(state, now)
        # The rule itself has just stopped holding: the plug went on, the time is up.
        rule_ended = state.held_since is not None and not off and not state.problem
        # The wait counts what the rule says, also while something set by hand is in charge.
        held_since = (state.held_since or now) if off else None
        if held_since != state.held_since:
            state.held_since = held_since
            state.held_wait = None
            changed = True
        if held_since and state.held_wait is None and CONF_WAITS in state.rule:
            state.held_wait = wait_at(state.rule, held_since, dt_util.get_default_time_zone()).total_seconds()
            changed = True
        if self._started:
            # They do not decide anything, so nothing changes for the device.
            started = scripts.scripts_of(state.rule)
            for entity in [*started, state.rule[CONF_CHECKLIST]] if CONF_CHECKLIST in state.rule else started:
                if wrong := self.entity_problem(state, entity, now):
                    state.health.append(Problem(wrong[0], NO_CONDITION, entity, wrong[1]))
        waits = True
        by_hand = False
        mode = self.modes.of(state.device_id)

        override = self.overrides.get(state.device_id)
        if override:
            until = override.get("until")
            if until and date.fromisoformat(until) < local.date():
                self.overrides.pop(state.device_id)
                self.log_action(state, "override_ended", _override_reason(override))
                changed = True
            elif override.get("until_seen") and any_seen(entity_states):
                self.overrides.pop(state.device_id)
                self.log_action(state, "seen_again", "Set by hand until seen again")
                state.called = True
                changed = True
            else:
                off = True
                reason = _override_reason(override)
                # Set by hand, or on holiday: at once.
                waits = False
                by_hand = True
        changed |= self._look_at_planned(state, now)
        # When it ends is known, unlike when something set by hand does.
        only_planned = not by_hand and state.planned_now is not None
        if only_planned:
            off, reason = True, _planned_until(state.planned_now.end)
            waits = False
            by_hand = True
        if mode and not by_hand:
            off, reason = mode.off, mode.reason if mode.off else ""
            waits = False
            by_hand = mode.off

        if state.woken:
            if state.woken_until and now >= state.woken_until:
                # The time is up: the rule decides again, and so does what was set by hand. A rule that held all
                # the while has held long enough (`held_since` went on counting), so nothing waits again.
                if off:
                    self.log_action(state, "wake_ended", state.woken_reason)
                state.end_wake()
                changed = True
            elif (by_hand or mode) and state.woken_until:
                # A wake for a while only pauses a holiday or what was set by hand: it comes back at the end.
                off, reason = False, ""
            elif state.planned_now:
                # It began after the wake: a wake without an end during one ends it.
                state.end_wake()
                changed = True
            elif off != state.woken_base and not state.switching:
                # The rule changed since the wake: it is in charge again.
                state.end_wake()
                changed = True
            else:
                off, reason = False, ""
        self._plan(self._wake_timers, state.device_id, state.woken_until, now)

        # A rule may have to hold for some minutes first, so that a plug that drops out for a moment unloads
        # nothing. Until then the device is on duty in every way. One that is off duty already stays so, and one
        # whose integration is still unloaded goes off duty again at once: there is nothing to unload.
        state.waiting_until, state.waiting_reason = None, ""
        if off and waits and not state.off_duty and not state.unloaded and state.held_since:
            until = state.held_since + state.wait
            if now < until:
                state.waiting_until, state.waiting_reason = until, reason
                off, reason = False, ""
        self._plan(self._wait_timers, state.device_id, state.waiting_until, now)

        # A rule on trial does nothing: what it would have done is noted, and the device stays on duty. What
        # somebody sets by hand, and a holiday, are done for real as for any device: that was asked for now, and
        # is not what is being tried out.
        would = False
        if state.on_trial:
            would = off and not by_hand
            changed |= self._try_out(state, would, reason, entity_states, now)
            if not by_hand:
                off, reason = False, ""

        # While Off Duty is paused nothing is unloaded: a device that would be off duty is on duty in every
        # way, and what says so (its rule, something set by hand, a holiday) is kept for when the pause ends.
        # A device that is only marked has nothing to pause: it stays as it is.
        was_paused_off = state.paused_off
        state.paused_off, state.paused_reason = False, ""
        if self.paused and off and self._entry_for(state)[0] is not None:
            state.paused_off, state.paused_reason = True, reason
            off, reason = False, ""
        if was_paused_off and not state.paused_off and not off and not state.woken:
            # Its rule ended during the pause, so it should be there now.
            state.expected_since = now
            changed = True
            entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
            if entry is not None and entry.disabled_by is None and entry.state in _STUCK:
                # Its start for the pause failed in a way Home Assistant leaves alone: Off Duty tries now.
                state.tries, state.try_at = 1, now

        if off != state.off_duty:
            state.off_duty = off
            before, state.reason = state.reason, reason
            state.since = now
            # Somebody who wakes a device by hand may know that it is still off.
            if not off and not state.woken:
                state.expected_since = now
            # From here the boot delay counts, and so does the time the device takes to answer. Only when the
            # rule ended by itself and Off Duty will set the integration up: after a wake, or something set by
            # hand that ended, the device may have been on or off for hours.
            state.end_timing()
            unloaded = state.unloaded or self._early_failed(state)
            excepted = exception_holds(state.rule, [check.off for check in state.checks])
            # Not for an exception: the device may have been on for hours before that began.
            if not off and rule_ended and not excepted and unloaded and self._started and not state.mark_only:
                state.boot_from = now
            ended = state.woken_reason if state.woken else "Rule no longer applies"
            if not off and state.paused_off:
                ended = "Off Duty is paused"
            elif not off and not state.woken and mode:
                ended = mode.reason
            elif not off and not state.woken and before.startswith(_BY_MODE):
                ended = "Its mode is off"
            elif not off and not state.woken and state.problem:
                ended = "Its rule no longer works"
            elif not off and not state.woken and would:
                ended = "Its rule is on trial"
            elif not off and not state.woken and excepted:
                ended = "An exception of its rule holds"
            self.log_action(state, "off_duty" if off else "on_duty", reason or ended)
            if off:
                state.called = False
            elif (
                not state.woken
                and not would
                and not state.paused_off
                and self._event(state)
                and self._wants(state, now)
            ):
                # An event has begun, and its switch goes first: the signal comes after that.
                state.event_due = now, now + timedelta(minutes=EVENT_SWITCH_MINUTES)
            elif not state.woken and self._calls_for(state, before, excepted, would):
                self._call(state, "Back on duty")
            # For the weekly summary: this is a change. Unloading it again after a restart is not.
            self.summary.changed(state.device_id, off)
            self.hass.bus.async_fire(
                EVENT_CHANGED,
                {"device_id": state.device_id, "name": state.name, "off_duty": off, "reason": reason},
            )
            changed = True
        elif off and reason != state.reason:
            state.reason = reason
            changed = True
        turn = scripts.next_turn(state.turn, off, state.paused_off, would)
        if turn != state.turn:
            state.turn, state.loaded_at = turn, None
            changed = True
        early = state.early_until
        # Nor is it known when a mode ends, so the end of a planned time during one may not be the end.
        unknown = (by_hand and not only_planned) or (mode is not None and mode.off)
        changed |= self._look_ahead(state, unknown, now)
        if state.event_at and early == state.event_at and state.early_until:
            # The event its switch was turned on for begins a little sooner or later: it is still that one.
            state.event_at = state.early_until
        if early is None and state.early_until is not None:
            # The device needs its time as well, so it is woken together with its integration.
            if self._event(state, state.early_until) and self._wants(state, state.early_until):
                state.event_due = state.early_until, now + timedelta(minutes=EVENT_SWITCH_MINUTES)
            elif self._calls_for(state, state.reason, early=self._ends_by_exception(state, now)):
                self._call(state, "Its rule ends soon")
        changed |= self._look_at_event(state, now)
        changed |= self._note_use(state, state.off_duty and not by_hand, rule_off, now)
        if state.health and state.off_duty and not by_hand:
            # Off duty by a condition that cannot be worked out now: it is held there by an old answer. Not one that
            # takes a public holiday for an ordinary day: its answer is of now.
            held = holding(state.rule, [check.off for check in state.checks])
            found = everything(state.rule)
            state.health = [
                Problem(p.key, p.index, p.entity, p.since, _stuck(p) and found[p.index] in held) for p in state.health
            ]
        return self._evaluate_return(state, entity_states, now) or changed

    def _look_at_planned(self, state: DeviceState, now: datetime) -> bool:
        """Delete the planned times that are over, and note the one that goes on. True when something changed."""
        before = state.planned
        for one in before:
            if one.end <= now:
                missed = "Home Assistant or Off Duty was off all that time"
                self.log_action(state, "plan_ended", _planned_until(one.end) if one.begun else missed)
        state.planned = [replace(one, begun=one.start <= now) for one in before if one.end > now]
        self._plan(self._planned_timers, state.device_id, planned_off.next_change(state.planned, now), now)
        return state.planned != before

    def _event(self, state: DeviceState, at: datetime | None = None) -> bool:
        """Whether an event an exception is about is going on now, or will be at a moment that is still to come.

        Only when its calendar says so now. An answer from before, or a calendar that is gone, may keep the device on
        duty, but that is no reason to turn anything on.
        """
        for index, exception in events_of(state.rule):
            if at is None:
                check = state.checks[index]
                if check.how == ANSWERED and not check.off:
                    return True
            else:
                events = self.calendars.events(exception[CONF_ENTITY], dt_util.utcnow()) or []
                if event_now(events, at, exception.get(CONF_WORD)):
                    return True
        return False

    def _wants(self, state: DeviceState, at: datetime) -> bool:
        """Whether the switch of this device is still to be turned on for the event that begins at `at`."""
        if not state.rule.get(CONF_EVENT_SWITCH) or not state.rule.get(CONF_WAKE_SWITCH) or state.on_trial:
            return False
        # What was done for an event that goes on is not done again, whatever somebody did with the switch since.
        return state.event_at is None or dt_util.utcnow() < state.event_at < at

    def _end_event(self, state: DeviceState, now: datetime) -> bool:
        """Forget the event its switch was turned on for, once it is over. True when it was."""
        if state.event_at is None or now < state.event_at:
            return False
        # A calendar that says nothing for a moment does not end an event.
        if any(not (check := state.checks[i]).off and check.how != CANNOT_WORK for i, _ in events_of(state.rule)):
            return False
        state.event_at = None
        return True

    def _look_at_event(self, state: DeviceState, now: datetime) -> bool:
        """Turn on the switch of a device for an event, once, when that is still to be done. True when it was.

        An exception that begins with an event brings a device back on duty, but a device without power cannot come
        back. With `event_switch` its switch is turned on, at the early start before the event or when it begins.

        - Only for a device that was off duty until then. During a pause, for a holiday, by hand and on trial nothing is.
        - Once for each event: whoever turns it off again meant that. An event that is moved to later is a new one.
        - One that is going on after a restart counts as one that begins, if the device was still off duty before.
        - A switch that is unavailable gets some minutes. Nothing is turned on before Home Assistant has started.

        This is no wake by hand: the integration keeps its place in the start order, and its boot delay.
        """
        if state.event_due is None or not self._started or self._stopping or state.switching:
            return False
        at, until = state.event_due
        wanted = state.early_until is not None if state.off_duty else self._event(state)
        if not wanted or state.woken or state.paused_off or state.on_trial:
            state.event_due = None
            return False
        switch = state.rule[CONF_WAKE_SWITCH]
        value = _state(self.hass, switch)
        if value not in ("on", "off") and now < until:
            return False
        state.event_due = None
        if value not in ("on", "off"):
            self.log_action(state, "turn_on_failed", "Its plug does not answer")
            return True
        state.event_at = at
        if value == "on":
            # Perhaps only just, for another device on the same plug: then this one has to start as well.
            state.powered_at = self._turned_on_at.get(switch)
            if state.rule.get(CONF_WAKE_LAN) and not state.called:
                self._call(state, FOR_AN_EVENT)
            return True
        state.switching = True
        # Not again when the switch itself ends the rule.
        state.called = True
        if switch not in self._turning_on:
            # Several devices can hang on one plug: it is turned on once.
            self._turned_on_at[switch] = now
            self._turning_on[switch] = self.hass.async_create_task(self.power_on(switch), "off_duty event")
        self.hass.async_create_task(self._power_for_event(state, switch), "off_duty event")
        return True

    async def _power_for_event(self, state: DeviceState, switch: str) -> None:
        """What comes after the switch was turned on for an event: the boot delay, and the signal over the network."""
        try:
            problem, powered_at = await self._turning_on[switch]
        finally:
            state.switching = False
            self._turning_on.pop(switch, None)
        if self._closed:
            return
        state.powered_at = powered_at
        self.log_action(state, "turn_on_failed" if problem else "turned_on", problem or FOR_AN_EVENT)
        if powered_at is None:
            # At the early start: tried once more when the event begins.
            state.event_at, state.called = None, False
        elif state.rule.get(CONF_WAKE_LAN):
            self._call(state, FOR_AN_EVENT, min(wake_lan.POWER_SECONDS, self._delay(state) / 2))
        info = unloaded_entries(self.hass).get(state.entry_id or "")
        if powered_at and info is not None and info.get("setup_at"):
            # Counted anew in the pass that follows, from the moment the switch was on.
            info["setup_at"] = None
        self._save()
        if starting := self._starting(state, dt_util.utcnow()):
            self._unsubs.append(async_call_later(self.hass, starting + 0.5, self._setup_due))
        await self.async_evaluate()

    def _ends_by_exception(self, state: DeviceState, now: datetime) -> bool:
        """The early start is for an exception: without those the rule would still hold when `early_until` comes."""
        if not exceptions(state.rule) or state.early_until is None:
            return False
        end = self._rule_end(state, now, state.early_until + timedelta(seconds=1), without_exceptions(state.rule))[1]
        return end is None

    def _rule_end(
        self, state: DeviceState, now: datetime, until: datetime, rule: dict[str, Any] | None = None
    ) -> tuple[bool, datetime | None]:
        """When the rule of this device ends, if that is before `until`: (whether that can be told now, the end).

        What is planned once counts as well: the end is when neither has the device off duty any more.

        By the clock, the dates, the sunsets and the events of its calendars. What nobody can know ahead (a plug,
        a person, another device) counts as it is at this moment, so this is asked again on every pass. It cannot
        be told while the events of one of its calendars were not read yet.

        `rule` is for its rule without the exceptions.
        """
        rule = rule or state.rule
        members = everything(rule)
        calendars = {c[CONF_ENTITY] for c in members if c.get(CONF_RULE) == RULE_CALENDAR and c.get(CONF_ENTITY)}
        planned = {entity: self.calendars.events(entity, now) for entity in calendars}
        known = {entity: events for entity, events in planned.items() if events is not None}
        sunny = any(c.get(CONF_RULE) == RULE_SUN_DOWN for c in members)
        end = ends_at(
            rule,
            now,
            until,
            dt_util.get_default_time_zone(),
            # Those of its exceptions come after the ones of its conditions.
            [check.off for check in state.checks[: len(members)]],
            self.sun_times.events(now) if sunny else ([], []),
            known,
            self.public_holidays.days,
            planned_off.clipped(state.planned, now, until),
        )
        return len(known) == len(planned), end

    def _look_ahead(self, state: DeviceState, by_hand: bool, now: datetime) -> bool:
        """Whether the integration of a device starts now because its rule ends in some minutes. True when that changed.

        Nothing here touches the integration, `_act` does that: while `early_until` is there it is set up, or
        left loaded. The device itself stays off duty until its rule ends.

        A rule that does not end then after all gets a minute to be certain again, because a plug can drop out for
        a moment. Then the integration is unloaded, and there is no second early start for that same end: at
        most one start and one unloading for each end of a rule, whatever the plug does. An end that moved a
        little further away changes nothing.

        Not for a device that is off duty by hand or for a holiday: when that ends its rule says nothing about. The end
        of a planned time is known, so there it does, unless the rule has the device off duty then as well.
        """
        before = state.early_until, state.early_lost, state.early_skip
        early = early_of(state.rule)
        at: datetime | None = None
        if not self._started and state.off_duty:
            # Nothing is certain while Home Assistant starts.
            return False
        if not state.off_duty:
            state.early_until = state.early_lost = state.early_skip = None
        elif by_hand or not early or self._entry_for(state)[0] is None:
            state.early_until = state.early_lost = None
        else:
            known, end = self._rule_end(state, now, now + early + timedelta(minutes=START_EARLY_SLACK))
            if state.early_until is None:
                if end and not (state.early_skip and end <= state.early_skip):
                    at = end - early
                    if now >= at:
                        state.early_until = at = end
            elif end:
                state.early_until, state.early_lost = end, None
                at = end
            elif known or now >= state.early_until:
                state.early_lost = state.early_lost or now
                at = state.early_lost + timedelta(seconds=START_EARLY_LOST_SECONDS)
                if now >= at:
                    state.early_skip, at = max(state.early_until, now), None
                    state.early_until = state.early_lost = None
            else:
                at = state.early_until
        self._plan(self._early_timers, state.device_id, at, now)
        return before != (state.early_until, state.early_lost, state.early_skip)

    def _early_failed(self, state: DeviceState) -> bool:
        """Its integration had an early start and does not run."""
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        return state.early_started and entry is not None and entry.state in (*_RETRIED, *_STUCK)

    def _read_entities(self) -> set[str]:
        """Every entity a rule reads: by its id, or in a template. And what it uses: what is wrong with that is told too."""
        read = {entity for device_id in self._rules for entity in self._read_by(device_id)}
        read |= {
            rule[key]
            for rule in self._rules.values()
            for key in (CONF_SPARE, CONF_CHECKLIST, CONF_WAKE_SWITCH)
            if rule.get(key)
        }
        return read | {script for rule in self._rules.values() for script in scripts.scripts_of(rule)}

    def _read_by(self, device_id: str, skip_rooms: bool = False) -> set[str]:
        """The entities the rule of this device reads."""
        rule = self._rules[device_id]
        found = {entity for _, entity in inputs(rule)}
        for index, condition in enumerate(everything(rule)):
            if condition.get(CONF_RULE) == RULE_TEMPLATE and (said := self.templates.answer(device_id, index)):
                found |= said.listens.entities
        return found if skip_rooms else found.union(*(track.sensors for _, track in self._rooms_of(device_id)))

    def _rooms_of(self, device_id: str) -> list[tuple[dict, RoomTrack]]:
        """The conditions of this device that wait for an empty room."""
        return [(c, track) for c, track in self.devices[device_id].idles if isinstance(track, RoomTrack)]

    def _switch_health(self, state: DeviceState, now: datetime) -> list[Problem]:
        """What is wrong with the rule of a must-stay-on device: its switch, a value, or its Last seen sensor."""
        found: list[Problem] = []
        if not self._started:
            return found
        values = {
            state.rule[key] for key in (CONF_VALUE_ENTITY, CONF_STUCK_ENTITY, CONF_SIGNAL_ENTITY) if state.rule.get(key)
        }
        own = {e.entity_id for e in device_entities(er.async_get(self.hass), state.device_id)} if values else set()
        for index, entity in inputs(state.rule):
            wrong = self.entity_problem(state, entity, now)
            if wrong and wrong[0] == ENTITY_UNAVAILABLE and state.missing and entity in values & own:
                # The device itself is gone, and has an alert that says so.
                continue
            if wrong:
                found.append(Problem(wrong[0], index, entity, wrong[1]))
        spare = state.rule.get(CONF_SPARE)
        if spare and (wrong := self.entity_problem(state, spare, now)):
            found.append(Problem(wrong[0], NO_CONDITION, spare, wrong[1]))
        if state.problem:
            found.append(Problem(state.problem))
        return found

    def entity_problem(self, state: DeviceState, entity: str, now: datetime) -> tuple[str, datetime | None] | None:
        """What is wrong with an entity the rule of this device reads. See rule_health.py."""
        return entity_problem(
            self.hass,
            entity,
            self.unseen_since,
            now,
            gone=self.gone_since,
            wait=gone_wait(self._delay(state)),
            resting=unloaded_entries(self.hass),
        )

    def _look_in(self, state: DeviceState, condition: dict, check: Check, index: int, now: datetime) -> bool:
        """Have a room rule look at its sensors. False when there is nothing to judge: it cannot work, or the last
        answer stands."""
        track, room = check.track, condition.get(CONF_ROOM, "")
        assert isinstance(track, RoomTrack)
        if problem := refused_room(self.hass, state.device_id, room):
            track.without = track.without or now
            if problem != ROOM_GONE and now - track.without < gone_wait(self._delay(state)):
                # Perhaps only for a moment: MQTT discovery deletes an entity and makes it again.
                track.look_in(self.hass, now)
                return False
            state.problem = state.problem or problem
            state.health.append(Problem(problem, index))
            check.fail(now)
            return False
        track.without = None
        for sensor in track.sensors:
            if wrong := self.entity_problem(state, sensor, now):
                state.health.append(Problem(wrong[0], index, sensor, wrong[1]))
        return track.look_in(self.hass, now)

    def _look_at_other(
        self, state: DeviceState, condition: dict, check: Check, index: int, now: datetime
    ) -> bool | None:
        """Whether the access point a gone rule looks at is there. None when the last answer stands, or it cannot work."""
        if not self._started or self._stopping:
            seen = Seen(None)
        elif problem := refused_gone(self.hass, self._rules, state.device_id, condition.get(CONF_FOLLOWED, "")):
            check.without = check.without or now
            # Perhaps only for a moment: MQTT discovery deletes an entity and makes it again.
            if problem in (GONE_SELF, GONE_LOOP) or now - check.without >= gone_wait(self._delay(state)):
                state.problem = state.problem or problem
                state.health.append(Problem(problem, index))
                check.fail(now)
                return None
            seen = Seen(None)
        else:
            check.without = None
            seen = self._other_now(state.device_id, condition[CONF_FOLLOWED])
        if seen.gone is None and not check.off:
            # It may have been there meanwhile, so its minutes begin again.
            check.track.reset()
        return None if seen.gone is None else not seen.gone

    def _name_of(self, device_id: str) -> str:
        device = dr.async_get(self.hass).async_get(device_id)
        return device_name(device) if device else device_id

    def _other_now(self, device_id: str, target: str) -> Seen:
        """Whether `target` is there, for a rule of this device."""
        other = self.devices.get(target)
        # During a pause: what it would be, so that this rule holds on as well.
        off = other is not None and not other.must_stay_on and (other.off_duty or other.paused_off)
        return look(self.hass, device_id, target, unloaded_entries(self.hass), off)

    def others_now(self, device_id: str, wanted: list[str]) -> dict[str, dict[str, Any]]:
        """Whether these devices are there now, for the rule editor. `since` is from when on that counts for this device."""
        state = self.devices.get(device_id)
        tracks = {}
        if state:
            pairs = zip(everything(state.rule), state.checks, strict=True)
            tracks = {c.get(CONF_FOLLOWED): check.track for c, check in pairs if c.get(CONF_RULE) == RULE_GONE}
        found: dict[str, dict[str, Any]] = {}
        for other in wanted:
            problem = refused_gone(self.hass, self._rules, device_id, other) or ""
            seen = Seen(None) if problem else self._other_now(device_id, other)
            since = tracks[other].below_since if other in tracks and seen.gone else None
            if seen.gone and since is None and (said := self.hass.states.get(seen.entity or "")):
                since = said.last_changed
            found[other] = {
                "gone": seen.gone,
                "entity": seen.entity,
                "problem": problem,
                "since": _iso(since),
            }
        return found

    def group_health(self, key: str) -> list[Problem]:
        """What is wrong with what the rule of a label or a room reads. The same for each of its devices."""
        for state in self.devices.values():
            if state.source and state.source.key == key:
                if found := [problem for problem in state.health if problem.shared]:
                    return found
        return []

    def _rule_issues(self) -> None:
        """One Repairs issue for each device whose rule cannot work, and one for the rule of a label or a room.

        Nobody opens the panel to look for this. A warning, without a notification: nothing is on fire, and
        the device is left on duty or as it was. It clears itself when the rule works again.
        """
        wanted: dict[str, tuple[str, Problem]] = {}
        for state in self.devices.values():
            for problem in state.health:
                if state.source and problem.shared:
                    name = name_of(self.hass, state.source.kind, state.source.id) or state.source.name
                    wanted.setdefault(f"rule_{state.source.kind}_{state.source.id}", (name, problem))
                else:
                    wanted.setdefault(f"rule_{state.device_id}", (state.name, problem))
        self.alerts.rule_issues(wanted)

    def _note_use(self, state: DeviceState, by_rule: bool, rule_off: bool, now: datetime) -> bool:
        """Keep when the rule of a device last had it off duty. Returns True when that was written.

        `by_rule` is: off duty now, and not by hand or for a holiday. The moment is written when that begins,
        when it ends (so "last used" is the end of the last time) and once a day in between. See unused.py.
        """
        stale = by_rule and (state.used_at is None or now - state.used_at >= unused.NOTE_EVERY)
        if by_rule != state.by_rule or stale:
            state.by_rule = by_rule
            state.used_at = now
            state.unused_kept_at, state.unused_kept_paused = None, 0.0
            state.unused_paused, state.unused_held = 0.0, False
            return True
        if rule_off and not by_rule and not state.unused_held:
            # Its rule holds, and something keeps the device on duty: a wait, a wake, a pause, a trial.
            state.unused_held = True
            return True
        return False

    def _last_use_logged(self, device_id: str) -> datetime | None:
        """When the log last has this device going off duty by its rule, for a rule from before `used_at` was kept."""
        for line in reversed(self.log):
            by_hand = str(line.get("reason") or "").startswith(_BY_HAND)
            if line.get("device_id") == device_id and line.get("action") == "off_duty" and not by_hand:
                return _parse(line.get("at"))
        return None

    def _rule_verdict(self, state: DeviceState, now: datetime, local: datetime) -> tuple[bool, str]:
        """What the device's rule says, leaving out anything set by hand.

        Its exceptions are worked out with its conditions, turned round (`everything`), so all of the below goes for
        them as well: what says nothing leaves the last answer, and what cannot work leaves the device on duty.

        A condition that looks at an attribute goes by that as another by a state: while the attribute is not there,
        its entity counts as unavailable (`reading`).

        While the plug, the entity, the number or the sun has no usable state (it is unavailable, or Home Assistant is
        still starting), the last answer stands: that outage says nothing about the device. The same goes for
        a calendar, and for a calendar rule with a word while the events of its calendar are not known.
        A calendar that is not in Home Assistant any more leaves the device on duty.

        An idle rule has its count of how long nobody used its entity in `check.track` (idle.py). While the entity
        has no usable state the count stands still.

        A room rule has its count in there as well (rooms.py). While one of its sensors has no usable state, and none
        of the others is on, the count stands still and the last answer stands. A room that is gone leaves the device on
        duty, and so does one without a sensor, once that lasted a while (`gone_wait`).

        A follows rule takes the answer the other device got just before, in the same pass (`_order`). That
        device counts as on duty from the moment its rule ends, so while it is still waiting for its boot
        delay: this one starts its own delay at the same time. A follows rule that cannot work (the other
        device is not watched any more, must stay on, or follows this one) leaves the device on duty.

        So does an away rule that cannot work (its person is gone or has no device tracker). While Home
        Assistant starts, the persons may not be there yet: until it has started, the last answer stands.

        A no_answer rule reads what the last ping to its host said (`pings`). Until the first ping after a
        start, the stored answer stands. A host no ping could be sent to yet (the name is not known, there is
        no permission) leaves the device on duty, so a typing mistake unloads nothing; once a ping has been
        sent, one that cannot be sent changes nothing. Nor does one that fails because Home Assistant has no
        network.

        A gone rule reads whether the access point it names is there (reached.py). While nobody can tell, the last
        answer stands. One that is not in Home Assistant any more, or that nothing says anything about, leaves the
        device on duty once that lasted a while (`gone_wait`).

        A template rule reads what its template last said (`templates`). An answer only counts when nothing
        is in its way: while the template has an error, or an entity it names is not there, unavailable or
        unknown, the last answer stands, so a new rule leaves its device on duty. A template that has come
        to read an entity of the integration Off Duty would unload, or every entity in the house, leaves the
        device on duty: unloaded, that integration could never make it false again.

        Times that treat public holidays in their own way need to know which days those are (public_holidays.py).
        After a start, and after midnight, the source of that gets five minutes to answer: until then the last
        answer stands. When nobody says it then, or the setting is empty, every day is an ordinary day, and the
        rule is pointed out.
        """
        state.problem = ""
        state.health = []

        def broken(key: str, index: int, entity: str = "", since: datetime | None = None) -> None:
            state.health.append(Problem(key, index, entity, since))

        if state.source and (found := self._member_problem(state)):
            state.problem = found[0]
            broken(*found)
            for check in state.checks:
                check.fail(now)
            return False, ""
        for index, (condition, check) in enumerate(zip(everything(state.rule), state.checks, strict=True)):
            kind, entity = condition.get(CONF_RULE), condition.get(CONF_ENTITY)
            # Until it is judged below. Whatever goes on to the next condition before that leaves the last answer.
            check.how = LAST_STANDS
            if kind == RULE_SAVED:
                # The saved condition is not there any more. Nobody knows what it said, so it never holds.
                state.problem = state.problem or SAVED_GONE
                broken(SAVED_GONE, index)
                check.fail(now)
                continue
            followed_off = (False, "")
            if kind == RULE_FOLLOWS:
                target = condition.get(CONF_FOLLOWED, "")
                if problem := refused_follow(self.hass, self._rules, state.device_id, target):
                    state.problem = state.problem or problem
                    broken(problem, index)
                    if condition.get(CONF_NEGATE):
                        # Turned round, a device that is not there to follow would be one that is on duty.
                        check.fail(now)
                        continue
                else:
                    # During a pause: what the other device would be, so that this rule holds on as well.
                    other = self.devices[target]
                    followed_off = (other.off_duty or other.paused_off, other.name)
            if CONF_PUBLIC_HOLIDAYS in condition:
                if not self._started or self.public_holidays.waiting(now):
                    continue
                if self.public_holidays.unknown(now):
                    broken(PUBLIC_UNKNOWN, index)
            people: list[State] = []
            if kind == RULE_AWAY:
                if problem := refused_away(self.hass, state.device_id, condition):
                    if self._started:
                        state.problem = state.problem or problem
                        broken(problem, index, condition.get(CONF_PERSON, ""))
                        check.fail(now)
                    continue
                people = away_people(self.hass, condition)
            if kind == RULE_CALENDAR and calendar_gone(self.hass, entity):
                # While Home Assistant starts, its integration may not have made it yet.
                if self._started:
                    state.problem = state.problem or CALENDAR_GONE
                    broken(CALENDAR_GONE, index, entity or "")
                    check.fail(now)
                continue
            # The entity this condition reads, when it reads one. While Home Assistant starts nothing is
            # judged: an entity may not have been made yet.
            reads = {
                RULE_PLUG_OFF: entity,
                RULE_PLUG_POWER: entity,
                RULE_ENTITY: entity,
                RULE_NUMBER: entity,
                RULE_IDLE: entity,
                RULE_CALENDAR: entity,
                RULE_AWAY: condition.get(CONF_PERSON),
                RULE_SUN_DOWN: SUN_ENTITY,
            }.get(kind)
            wrong = self.entity_problem(state, reads, now) if reads and self._started else None
            if wrong:
                broken(wrong[0], index, reads, wrong[1])
                if wrong[0] in NEVER_AGAIN:
                    # It was deleted or disabled, so it will never say anything again. The last answer must
                    # not stand for ever: a device whose plug was thrown away would stay unloaded for good.
                    # The condition counts as not true, as for a calendar that is gone. Gone only counts
                    # once it has lasted (`gone_wait`): until then the last answer stands, as for unavailable.
                    state.problem = state.problem or wrong[0]
                    check.fail(now)
                    continue
            elif condition.get(CONF_ATTRIBUTE) and self._started:
                resting = unloaded_entries(self.hass)
                if missing := attribute_problem(self.hass, condition, self.unseen_since, now, resting):
                    broken(ENTITY_UNAVAILABLE, index, reads_of(condition), missing)
            if isinstance(check.track, RoomTrack):
                if not self._started or self._stopping or not self._look_in(state, condition, check, index, now):
                    continue
            elif isinstance(check.track, IdleTrack):
                if not self._started or self._stopping:
                    # An entity that is still to come would look as if somebody used it.
                    continue
                look_at(check.track, condition, self.hass.states.get(entity) if entity else None, now)
            answers: bool | None = None
            if kind == RULE_GONE and (answers := self._look_at_other(state, condition, check, index, now)) is None:
                continue
            if kind == RULE_NO_ANSWER:
                if (answer := self.pings.answer(condition.get(CONF_HOST, ""))) is None:
                    continue
                if answer.answers is None:
                    state.problem = state.problem or answer.problem
                    # Not one that passes by itself: Home Assistant without a network for a moment.
                    if answer.problem and answer.problem != PING_FAILED:
                        broken(answer.problem, index)
                    # Home Assistant without a network, just after a start for example, says nothing: the
                    # stored answer stands. A name nobody has, or no permission, will not get better by itself.
                    if answer.problem != PING_FAILED:
                        check.fail(now)
                    continue
                answers = answer.answers
            template_true = False
            if kind == RULE_TEMPLATE:
                if (said := self.templates.answer(state.device_id, index)) is None:
                    continue
                if refused := refused_listens(self.hass, state.device_id, said.listens):
                    state.problem = state.problem or refused[0]
                    broken(refused[0], index, refused[1] if "." in refused[1] else "")
                    check.fail(now)
                    continue
                if self._started:
                    # What the template reads is not rewritten when an entity gets another id, and nothing
                    # changes in what the template does. It is only said.
                    for read in sorted(said.listens.entities):
                        if found := self.entity_problem(state, read, now):
                            broken(found[0], index, read, found[1])
                if said.true is None:
                    state.problem = state.problem or TEMPLATE_ERROR
                    if not any(p.index == index for p in state.health):
                        broken(TEMPLATE_ERROR, index)
                    continue
                if said.unseen(self.hass):
                    continue
                template_true = said.true
            read = SUN_ENTITY if kind == RULE_SUN_DOWN else entity
            if (read or kind == RULE_NUMBER) and last_stands(
                condition, _state(self.hass, read) if kind == RULE_SUN_DOWN else reading(self.hass, condition)
            ):
                continue
            # With a word the state of the calendar is not enough: it shows one event, and events can overlap.
            events = self.calendars.events(entity, now) if kind == RULE_CALENDAR and condition.get(CONF_WORD) else []
            if events is None:
                continue
            calendar = self.hass.states.get(entity) if kind == RULE_CALENDAR else None
            sun = self.hass.states.get(SUN_ENTITY) if kind == RULE_SUN_DOWN else None
            elevation = to_float(str(sun.attributes.get("elevation"))) if sun else None
            if kind == RULE_SUN_DOWN and CONF_BELOW in condition and elevation is None:
                continue
            offsets = kind == RULE_SUN_DOWN and (condition.get(CONF_START_OFFSET) or condition.get(CONF_END_OFFSET))
            off, reason = rule_says_off(
                condition,
                entity_state=_watts(self.hass, entity) if kind == RULE_PLUG_POWER else reading(self.hass, condition),
                sun_state=_state(self.hass, SUN_ENTITY),
                switch_on=state.switch_on,
                local=local,
                now=now,
                track=check.track,
                followed_off=followed_off,
                sun_elevation=elevation,
                sun_events=self.sun_times.events(now) if offsets else ([], []),
                people=[person.state for person in people],
                person_name=people[0].name if people else "",
                events=events,
                calendar_name=calendar.name if kind == RULE_CALENDAR and calendar else "",
                room_name=room_name(self.hass, condition.get(CONF_ROOM)) if kind == RULE_ROOM else "",
                gone_name=self._name_of(condition.get(CONF_FOLLOWED, "")) if kind == RULE_GONE else "",
                answers=answers,
                template_true=template_true,
                unit=condition_unit(self.hass, condition) if kind == RULE_NUMBER else "",
                public=self.public_holidays.days if CONF_PUBLIC_HOLIDAYS in condition else None,
            )
            if not_told(condition, off, check.known, check.track, [person.state for person in people]):
                check.how = ANSWERED
                continue
            check.answer(off, reason, now)
        return state.verdict

    def _try_out(
        self, state: DeviceState, would: bool, reason: str, entity_states: list[str | None], now: datetime
    ) -> bool:
        """Note what a rule on trial would have done. Returns True when a period began or ended.

        `would` is what the rule says after its wait, as for a rule that is real. Whether the device was
        really off in a period is read from its own entities, which keep working because its integration
        stays loaded: see trial.py. Nothing can be said while Home Assistant starts, or about a device
        without entities.
        """
        trial = state.trial
        until = trial_until(state.rule)
        if until is None or now >= until:
            if trial.over:
                return False
            # Nothing more is noted. The rule still unloads nothing: somebody has to make it real.
            if trial.start is not None:
                trial.end(max(trial.start, min(now, until or now)))
            trial.over = True
            self.log_action(state, "trial_over", "Nothing is unloaded until you decide")
            return True
        # Nor while its integration is still unloaded after something set by hand: then every entity is gone.
        known = bool(entity_states) and self._started and not state.unloaded
        gone = all_unavailable(entity_states) if known else None
        if trial.start is None:
            if not would:
                return False
            trial.begin(now, reason)
            trial.look(now, gone)
            self.log_action(state, "trial_off", reason)
            return True
        trial.look(now, gone)
        if would:
            return False
        period = trial.end(now)
        if self.asked(state):
            # Off duty for real from here, by hand, for a holiday or a mode: the log has that line.
            return True
        share = period["off"] if period else None
        if share is None:
            ended = "Rule no longer applies"
        else:
            ended = f"It was unavailable {round(share * 100)}% of that time"
        self.log_action(state, "trial_on", ended)
        return True

    def _plan(
        self, timers: dict[str, tuple[datetime, Any]], device_id: str, until: datetime | None, now: datetime
    ) -> None:
        """Evaluate again at the moment a wait or a wake of this device ends, not up to a tick later."""
        planned = timers.get(device_id)
        if planned and planned[0] == until:
            return
        if planned:
            timers.pop(device_id)[1]()
        if until:
            delay = max(0.0, (until - now).total_seconds()) + 0.1
            timers[device_id] = (until, async_call_later(self.hass, delay, self._wait_due))

    @callback
    def _wait_due(self, _now: datetime) -> None:
        """A rule has held long enough, the time of a wake is up, or the next try of an integration is due."""
        self._debouncer.async_schedule_call()

    def _member_problem(self, state: DeviceState) -> tuple[str, int, str] | None:
        """Why the rule of a label or a room cannot work for this device: a key, which condition and its entity.

        A rule of a device's own is checked when it is saved. This one was saved before the device got the
        label or moved to the room, so it may read an entity of the very integration Off Duty would unload
        for it. Such a device stays on duty: unloaded, that entity could never say "back on".
        """
        for index, condition in enumerate(everything(state.rule)):
            if entity := condition.get(CONF_ENTITY):
                if refused := refused_entity(self.hass, state.device_id, entity):
                    return refused, index, entity
        return None

    def _evaluate_missing(self, state: DeviceState, entity_states: list[str | None], now: datetime) -> bool:
        if not self._started and not state.missing and all_unavailable(entity_states):
            # Its integration may still have to start: the time counts from when Home Assistant has.
            state.unavailable_since = now
            return False
        if not all_unavailable(entity_states):
            state.unavailable_since = None
            if state.missing:
                state.missing = False
                # One whose alert was the one of a cause was never told about by itself: the cause says it is back.
                state.cause = None
                self.alerts.end(state, MISSING, back=True)
                self.log_action(state, "found", "Back online")
                self.hass.bus.async_fire(
                    EVENT_MISSING, {"device_id": state.device_id, "name": state.name, "missing": False}
                )
                return True
            return False
        if state.unavailable_since is None:
            state.unavailable_since = now
        if state.missing and state.cause:
            if state.cause in self.causes:
                # The alert about its cause is repeated for all its devices at once.
                return False
            # That alert is gone: sharing was turned off. From here on it has its own.
            state.cause = None
            self.alerts.start(state, MISSING, now)
            return True
        if state.missing:
            return self.alerts.repeat(state, MISSING, now)
        if now - state.unavailable_since < timedelta(minutes=self.missing_minutes):
            return False
        if _state(self.hass, state.rule.get(CONF_ENTITY)) == "off":
            # It has no power: the alert about its switch says so.
            return False
        if self._awaits_internet(state, state.unavailable_since + timedelta(minutes=self.missing_minutes), now):
            return False
        if state.switched_off:
            # From here on it is missing: one alert at a time.
            self.alerts.replaced(state, SWITCHED_OFF)
            self._end_switched_off(state, back=False)
        # Looked at before this one counts as missing: a device that has an alert of its own shares none.
        self._causes_now(now)
        state.missing = True
        self.log_action(state, "missing", f"Unavailable for {self.missing_minutes:g} min")
        # First, so that the alert says what came of it.
        self.spares.begin(state, now)
        cause = self._alert_missing(state, now)
        self.hass.bus.async_fire(
            EVENT_MISSING,
            {
                "device_id": state.device_id,
                "name": state.name,
                "missing": True,
                # What it went missing with, when Home Assistant's own data says so: {"kind", "name"}, or None.
                "cause": cause.shown if cause else None,
            },
        )
        return True

    # ------------------------------------------------------------------ one alert for one cause

    def _causes_now(self, now: datetime) -> dict[str, Found]:
        """The causes as they are in this pass. Worked out once, and only when a device needs it."""
        if not self.group_alerts:
            return {}
        if self._found is None:
            self._found = self._find_causes(now)
        return self._found

    def _find_causes(self, now: datetime, again: frozenset[str] = frozenset()) -> dict[str, Found]:
        return find_causes(self.hass, self.devices, now, again, offline=self.internet_up is False)

    @property
    def internet_up(self) -> bool | None:
        """Whether the internet is there, or None when nobody says: no sensor was chosen, or it says nothing."""
        return is_up(self.hass, self.internet)

    def _awaits_internet(self, state: DeviceState, due: datetime, now: datetime) -> bool:
        """Whether the alert of this device waits a moment, because the internet may turn out to be down."""
        if not self.group_alerts or not self.internet or not needs_internet(self.hass, state.device_id):
            return False
        return may_follow(self.hass, self.internet, state.unavailable_since or now, due, now)

    def _alert_missing(self, state: DeviceState, now: datetime) -> Cause | None:
        """Raise the alert for a device that is missing: its own, or the one of the cause it shares.

        The first device of a cause whose time is up sends the one alert, which names every device that is
        gone with it now. The others join it without a word when their time is up.
        """
        found = self._causes_now(now).get(state.device_id)
        if found is None and (cause := self._follows_internet(state)):
            return cause
        if found is None:
            self.alerts.start(state, MISSING, now)
            return None
        cause = found.cause
        state.cause = cause.key
        group = self.causes.get(cause.key)
        if group is None:
            group = self.causes[cause.key] = Group(cause, list(found.members), found.behind)
            count = len(found.members)
            reason = f"Devices that must stay on and are missing with it: {count}"
            if cause.kind == INTERNET:
                # The line has no name that says so.
                reason = f"The internet is down. Devices that must stay on and are missing with it: {count}"
            self.log_cause(cause, "cause", reason)
            self.alerts.start_cause(group, now)
            return cause
        group.over_at = None
        group.members += [device_id for device_id in found.members if device_id not in group.members]
        group.behind = found.behind
        self.alerts.cause_issue(group)
        if group.seen_at and state.device_id not in group.seen_for:
            # Whoever is on it does not know about this one.
            group.end_seen()
            self.log_cause(cause, "seen_over", "Another device went missing with it")
            self.alerts.again_cause(group, now)
        return cause

    def _follows_internet(self, state: DeviceState) -> Cause | None:
        """The internet, when it is back, the alert about it named this device, and the time to follow runs."""
        for group in self.causes.values():
            if group.cause.kind == INTERNET and group.over_at and state.device_id in group.members:
                state.cause = group.cause.key
                return group.cause
        return None

    def cause_members(self, group: Group) -> list[str]:
        """The devices an alert about a cause stands for now, by name: its own, and those about to join."""
        key = group.cause.key
        found = {d for d, f in (self._found or {}).items() if f.cause.key == key}
        members = [d for d in group.members if d in self.devices and (self.devices[d].cause == key or d in found)]
        return sorted(members, key=lambda d: (self.devices[d].name.casefold(), d))

    def cause_of(self, state: DeviceState) -> dict[str, str] | None:
        """The cause whose alert stands for this device, as its sensor shows it."""
        group = self.causes.get(state.cause or "")
        return group.cause.shown if group else None

    def _evaluate_causes(self, now: datetime) -> bool:
        """Repeat or end the alerts about a cause. Returns True when something changed."""
        if not self.causes or not self._started:
            return False
        changed = False
        for key, group in list(self.causes.items()):
            cause = group.cause
            joined = [s for d in group.members if (s := self.devices.get(d)) and s.cause == key]
            back = [
                d
                for d in group.members
                if (s := self.devices.get(d)) and s.must_stay_on and not s.maintenance and not is_gone(self.hass, d)
            ]
            # A hub says so itself. An integration, or everything, is back when one of its devices is.
            over = not hub_gone(self.hass, cause.id) if cause.kind == HUB else bool(back)
            if cause.kind == INTERNET and self.internet_up is not None:
                over = self.internet_up
            if not joined or (cause.kind == INTERNET and not self.internet):
                # Nobody left: they are back, or somebody works on them. Or nobody says any more whether the
                # internet is there, because the setting was cleared.
                self._end_cause(group, back, joined, over, now)
                changed = True
            elif not over:
                if group.over_at:
                    # It went again before its devices were back: the same alert goes on.
                    group.over_at = None
                    changed = True
                found = next((f for f in self._causes_now(now).values() if f.cause.key == key), None)
                if found and found.behind != group.behind:
                    group.behind = found.behind
                    self.alerts.cause_issue(group)
                    changed = True
                changed = self.alerts.repeat_cause(group, now) or changed
            elif group.over_at is None:
                # Its devices get the usual time to follow.
                group.over_at = now
                changed = True
            elif now - group.over_at >= timedelta(minutes=self.missing_minutes):
                self._end_cause(group, back, joined, True, now)
                changed = True
        return changed

    def _end_cause(self, group: Group, back: list[str], still: list[DeviceState], over: bool, now: datetime) -> None:
        """End the alert about a cause. A device that is missing all the same is a fault of its own now."""
        del self.causes[group.cause.key]
        self.alerts.end_cause(group, back, [s.device_id for s in still], over)
        # Whoever was told of a power cut now reads that each of these gets an alert of its own.
        self.power.uncover([s.device_id for s in still])
        self.log_cause(group.cause, "cause_over", "Back online" if over else "No device is missing with it any more")
        for state in still:
            state.cause = None
        if still and self.group_alerts:
            # They may share another cause by now: a hub that came back and went again.
            self._found = self._find_causes(now, frozenset(s.device_id for s in still))
        for state in still:
            self._alert_missing(state, now)

    def log_cause(self, cause: Cause, action: str, reason: str) -> None:
        """A line about a cause: it has the name of the hub or the integration, and no device."""
        self._log_raw(None, cause.name or self.entry.title, action, reason)

    # ------------------------------------------------------------------ a battery to charge, a device to run

    def _count_reminders(self, state: DeviceState, now: datetime) -> bool:
        """Count the time since the last pass, as what the device was in it: see charge.py. True: worth saving."""
        # Its turn, not `off_duty`: a pause says "on duty" of a device that is as off as before.
        away = {scripts.HERE: False, scripts.RETURNING: None}.get(state.turn, True)
        changed = False
        for kind, count in state.reminders.items():
            changed |= count.at is None
            if count.add(now, away, state.since) == IN_USE:
                self._reminder_over(state, kind, "It was on duty for a day")
                changed = True
        return changed

    def _evaluate_reminders(self, now: datetime) -> bool:
        """Once a day: remind of the batteries to charge and the devices to run. One message for all of them."""
        if not self._started or self._stopping:
            return False
        changed = False
        reminds = [(state, kind, count) for state in self.devices.values() for kind, count in state.reminders.items()]
        for state, kind, count in reminds:
            looked = count.looked
            if count.look(now, state.rule[REMINDERS[kind]]) == DUE:
                self.log_action(state, kind + "_due", f"Off duty for {count.days} days")
            changed |= count.looked != looked
        # During Do not disturb it waits here: the first pass after the end finds it again. So does a start of Home
        # Assistant, until the phones are there.
        settling = self._settled_at and now < self._settled_at
        if any(count.to_tell for *_, count in reminds) and not settling and self.alerts.quiet_window is None:
            for *_, count in reminds:
                count.to_tell = False
            self.alerts.remind([(state, kind) for state, kind, count in reminds if count.due], now)
            changed = True
        return changed

    def _reminder_over(self, state: DeviceState, kind: str, reason: str) -> None:
        self.log_action(state, kind + "_over", reason)
        left = any(count.due for other in self.devices.values() for count in other.reminders.values())
        self.alerts.reminded(state, kind, left)

    @callback
    def async_charged(self, device_id: str, kind: str = CHARGE) -> bool:
        """Somebody charged the battery of this device, or ran it: that reminder is over, and its days are counted again.

        Returns False when there was no such reminder.
        """
        state = self.devices.get(device_id)
        count = state.reminders.get(kind) if state else None
        if state is None or count is None or not count.due:
            return False
        count.again()
        # Whoever did that has it: nobody needs to ask for the device itself.
        state.forgotten.answered = dt_util.utcnow()
        self._reminder_over(state, kind, "Somebody charged it" if kind == CHARGE else "Somebody ran it")
        self._suggestions_changed()
        return True

    @callback
    def forecast_read(self) -> None:
        """The history of the batteries was read: what came of it is sent in the next pass."""
        self._save()
        if not self._closed:
            self._debouncer.async_schedule_call()

    @callback
    def signal_read(self) -> None:
        """The history of the signal was read: what came of it is judged in the next pass."""
        if not self._closed:
            self._debouncer.async_schedule_call()

    # ------------------------------------------------------------------ lent out

    def _evaluate_loans(self, now: datetime) -> bool:
        """On the day a device should be back: one reminder, for all of them together. Nothing is woken."""
        if not self._started or self._stopping:
            return False
        changed = False
        for device_id, override in list(self.overrides.items()):
            if (due := loans.look(override, now)) is not None:
                self.overrides[device_id] = due
                self.log_action(self.devices[device_id], "lent_due", "")
                changed = True
        now_due = {device_id for device_id, override in self.overrides.items() if loans.is_due(override)}
        if self._lent_due and not now_due:
            # The last one is back, or lent for longer.
            self.alerts.lent_over()
        self._lent_due = now_due
        # During Do not disturb it waits here, and after a start of Home Assistant until the phones are there.
        settling = self._settled_at and now < self._settled_at
        waits = any(loans.to_tell(self.overrides[device_id]) for device_id in now_due)
        if waits and not settling and self.alerts.quiet_window is None:
            due = [state for device_id, state in self.devices.items() if device_id in now_due]
            for state in due:
                self.overrides[state.device_id] = loans.told(self.overrides[state.device_id])
            self.alerts.lent([state.name for state in due])
            changed = True
        return changed

    async def async_lend(self, device_ids: list[str], to: str, back: date) -> None:
        """Off duty by hand until somebody says it is back. A device that is lent already is lent for longer."""
        now = dt_util.utcnow()
        for device_id in device_ids:
            state = self.devices[device_id]
            self.overrides[device_id] = loans.lend(self.overrides.get(device_id), to, back, now)
            state.end_wake()
        # A device that was off duty by hand already changes nothing a pass would save.
        self._save()
        await self.async_evaluate()

    @callback
    def rule_replaced(self, device_id: str, must_stay_on: bool) -> None:
        """The device gets another kind of rule: what was set by hand, or a holiday, ends.

        A loan does not: another rule does not bring the device back. Only one that must stay on cannot be away.
        """
        if must_stay_on or loans.loan(self.overrides.get(device_id)) is None:
            self.overrides.pop(device_id, None)

    # ------------------------------------------------------------------ a device nobody has any more

    def _evaluate_forgotten(self, now: datetime) -> bool:
        """Follow how long each device is off duty without a break. See forgotten.py."""
        changed = False
        for state in self.devices.values():
            if state.must_stay_on:
                continue
            # Its turn, not `off_duty`: a pause is no break.
            away = state.turn in (scripts.LEAVING, scripts.AWAY)
            changed |= state.forgotten.look(away, state.since if state.off_duty else None, now)
            if self._forgotten(state, now):
                changed |= state.forgotten.note(now)
        return changed

    def _forgotten(self, state: DeviceState, now: datetime, kept: bool = False) -> dict[str, Any] | None:
        """The question whether anybody still has this device, or None. With `kept`: also when that was answered."""
        found = state.forgotten
        if not self.scanner.enabled or state.must_stay_on or state.source is not None or state.on_trial:
            return None
        if found.since is None or (found.kept and not kept) or state.device_id in self.scanner.ignored:
            return None
        override = self.overrides.get(state.device_id) or {}
        if override.get("holiday") or loans.loan(override) or state.health or seasonal(state.rule):
            return None
        if self.modes.of(state.device_id):
            # It is about the house, as a holiday is.
            return None
        if state.planned_now:
            # Somebody said until when: it comes back by itself.
            return None
        if any(reminder_near(count, state.rule[REMINDERS[kind]], now) for kind, count in state.reminders.items()):
            return None
        if not (Forgotten(found.since) if kept else found).due(now):
            return None
        return {"days": (now - found.since).days}

    def answer_forgotten(self, device_id: str, keep: bool) -> None:
        """Somebody still has this device: ask again after as long, or with `keep` never."""
        state = self.devices.get(device_id)
        now = dt_util.utcnow()
        if state and self._forgotten(state, now):
            state.forgotten.answer(now, keep)
            self._suggestions_changed()

    @property
    def forgotten_kept(self) -> int:
        """How many devices would be asked about, had nobody answered."""
        now = dt_util.utcnow()
        return sum(
            1
            for s in self.devices.values()
            if (s.forgotten.kept or s.forgotten.answered)
            and self._forgotten(s, now) is None
            and self._forgotten(s, now, kept=True)
        )

    def forget_forgotten_kept(self) -> None:
        for state in self.devices.values():
            state.forgotten.answered, state.forgotten.kept = None, False

    # ------------------------------------------------------------------ somebody is on it

    @callback
    def async_seen(self, device_ids: list[str], kinds: Collection[str] = SEEN_KINDS, place: str | None = None) -> bool:
        """Somebody is on the open alerts of these devices: they are not repeated for a day, and the others are told.

        Nothing else changes: the device is watched, its Repairs issue stays, the message that it is solved
        still comes, and an alert that starts from here on is told. Said again, it changes nothing: the day
        counts from the first time. Returns False when there was nothing to say it about.

        `kinds`: only these alerts. `place`: where the button was pressed, when that is known.
        """
        now, done = dt_util.utcnow(), False
        for device_id in device_ids:
            state = self.devices.get(device_id)
            if state is None:
                continue
            for kind in SEEN_KINDS:
                if kind not in kinds or not getattr(state, kind) or kind in state.seen:
                    continue
                if kind == MISSING and state.cause:
                    # Its alert is the one of its cause.
                    done = self.async_seen_cause(state.cause, place) or done
                    continue
                state.seen[kind] = now
                self.log_action(state, "seen", f"Not repeated for {SEEN_HOURS} h")
                self.alerts.seen(state, kind, place)
                done = True
        if done:
            self._suggestions_changed()
        return done

    @callback
    def async_seen_cause(self, key: str, place: str | None = None) -> bool:
        """Somebody is on the alert that several devices share. It holds for the devices that are gone now."""
        group = self.causes.get(key)
        if group is None or group.seen_at:
            return False
        group.seen_at = dt_util.utcnow()
        group.seen_for = [d for d in group.members if self._gone_with(group, d)]
        self.log_cause(group.cause, "seen", f"Not repeated for {SEEN_HOURS} h")
        self.alerts.seen_cause(group, place)
        self._suggestions_changed()
        return True

    def _gone_with(self, group: Group, device_id: str) -> bool:
        """A device a shared alert has named, and that is still gone. Not one somebody works on."""
        state = self.devices.get(device_id)
        if state is None or not state.must_stay_on or state.maintenance:
            return False
        return state.cause == group.cause.key or is_gone(self.hass, device_id)

    def _evaluate_seen(self, now: datetime) -> bool:
        """End "somebody is on it" after a day, and send an alert that is still open again. Never for a new outage."""
        if not self._started or self._stopping:
            return False
        changed, day = False, timedelta(hours=SEEN_HOURS)
        for state in self.devices.values():
            for kind, at in list(state.seen.items()):
                still = state.alert_open(kind)
                if still and now - at < day:
                    continue
                del state.seen[kind]
                changed = True
                if still:
                    self.log_action(state, "seen_over", f"Not solved after {SEEN_HOURS} h")
                    self.alerts.again(state, kind, now)
        for group in self.causes.values():
            if group.seen_at is None:
                continue
            # One that was back and goes again is a new outage of that device.
            gone = [device_id for device_id in group.seen_for if self._gone_with(group, device_id)]
            changed |= gone != group.seen_for
            group.seen_for = gone
            if now - group.seen_at >= day:
                group.end_seen()
                changed = True
                self.log_cause(group.cause, "seen_over", f"Not solved after {SEEN_HOURS} h")
                self.alerts.again_cause(group, now)
        return changed

    def _evaluate_battery(self, state: DeviceState, now: datetime) -> bool:
        """Warn when the battery of a must-stay-on device is low. See health.py."""
        below = state.rule.get(CONF_BATTERY_BELOW)
        if below is None or not self._started:
            return False
        read = battery(self.hass, state.device_id)
        low = battery_low(read, below, state.battery_low)
        if low is None:
            # It cannot be told now: the last answer stands.
            return state.battery_low and self.alerts.repeat_attention(state, BATTERY_LOW, now)
        if read.level is not None or not low:
            state.battery = read.level
        if low and state.battery_low:
            return self.alerts.repeat_attention(state, BATTERY_LOW, now)
        if low:
            state.battery_low = True
            if read.level is None:
                self.log_action(state, "battery_low", "Its battery sensor says low")
            else:
                self.log_action(state, "battery_low", f"Battery {read.level:g}% (under {below:g}%)")
            self.alerts.start_attention(state, BATTERY_LOW, now)
            self._fire_battery(state)
            return True
        if state.battery_low:
            # A device that lost its battery sensor has nothing to say any more, good or bad.
            self._end_battery(state, back=read.found)
            if read.level is None:
                self.log_action(state, "battery_ok", "Its battery is no longer low")
            else:
                self.log_action(state, "battery_ok", f"Battery {read.level:g}%")
            return True
        return False

    def _end_battery(self, state: DeviceState, back: bool) -> None:
        state.battery_low = False
        self.alerts.end_attention(state, BATTERY_LOW, back=back)
        self._fire_battery(state)

    def _fire_battery(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_BATTERY_LOW,
            {
                "device_id": state.device_id,
                "name": state.name,
                "battery_low": state.battery_low,
                "battery": state.battery,
            },
        )

    def _evaluate_quiet(self, state: DeviceState, entity_states: list[str | None], now: datetime) -> bool:
        """Warn when a must-stay-on device sent nothing for hours, although it shows as available. See health.py.

        A device that is unavailable or switched off is not this warning's business: the alert about that
        says it, and one alert about one device is enough.
        """
        hours = state.rule.get(CONF_QUIET_HOURS)
        if hours is None or not self._started:
            return False
        # Its "Last seen" sensor was removed or disabled since the rule was saved: nothing can be told.
        problem = quiet_problem(self.hass, state.device_id) or ""
        changed = problem != state.problem
        state.problem = problem
        if problem:
            if state.quiet:
                self._end_quiet(state, back=False)
                self.log_action(state, "alert_ended", "Its Last seen sensor is gone")
                return True
            return changed
        if state.missing or state.switched_off or state.off_since:
            if state.quiet:
                self._end_quiet(state, back=False)
                self.log_action(state, "alert_ended", "Another alert says more")
                return True
            return changed
        if all_unavailable(entity_states):
            return changed
        heard = last_heard(self.hass, state.device_id, now)
        if heard is None:
            # Nothing to go by: the last answer stands.
            return changed
        if state.quiet and self._settled_at and heard <= self._settled_at:
            # Home Assistant has just started and wrote every state again: that is not the device speaking.
            return changed
        state.last_heard = heard
        if state.quiet_from and heard >= state.quiet_from:
            state.quiet_from = None
            changed = True
        # After work on it the count starts again, as for the other alerts.
        since = max(heard, state.quiet_from) if state.quiet_from else heard
        quiet = now - since >= timedelta(hours=hours)
        if quiet and state.quiet:
            return self.alerts.repeat_attention(state, QUIET, now)
        if quiet:
            state.quiet = True
            self.log_action(state, "quiet", f"Nothing received for {hours:g} h")
            self.alerts.start_attention(state, QUIET, now)
            self._fire_quiet(state)
            return True
        if state.quiet:
            self._end_quiet(state, back=True)
            self.log_action(state, "heard_again", "It sent something again")
            return True
        return changed

    def _end_quiet(self, state: DeviceState, back: bool) -> None:
        state.quiet = False
        self.alerts.end_attention(state, QUIET, back=back)
        self._fire_quiet(state)

    def _fire_quiet(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_QUIET,
            {
                "device_id": state.device_id,
                "name": state.name,
                "quiet": state.quiet,
                "last_heard": _iso(state.last_heard),
            },
        )

    def _evaluate_value(self, state: DeviceState, now: datetime) -> bool:
        """Alert when a value of a must-stay-on device has been past its limit for so many minutes. See health.py.

        Whatever else is wrong with the device: one that goes missing while its value is wrong keeps this alert,
        because nothing says that the value is right again.
        """
        entity = state.rule.get(CONF_VALUE_ENTITY)
        if not entity or not self._started or self._stopping:
            return False
        value = to_float(_state(self.hass, entity))
        if value is None:
            # It says nothing: no alert starts by it and none ends, and the time goes on.
            return state.value_wrong and self.alerts.repeat_attention(state, VALUE_WRONG, now)
        state.value = value
        if limit_passed(state.rule, value) is None:
            began, state.value_since = state.value_since, None
            if state.value_wrong:
                text = value_texts(self.hass, state.rule, value)["value"]
                self.log_action(state, "value_ok", f"Back within the limit: {text}")
                self._end_value(state, back=True)
            return began is not None
        began = state.value_since is None
        state.value_since = state.value_since or now
        if state.value_wrong:
            return self.alerts.repeat_attention(state, VALUE_WRONG, now)
        if now - state.value_since < timedelta(minutes=state.rule.get(CONF_VALUE_MINUTES, DEFAULT_VALUE_MINUTES)):
            # Kept at once: a restart does not start the count again.
            return began
        state.value_wrong = True
        about = value_texts(self.hass, state.rule, value)
        self.log_action(state, "value_wrong", f"{entity}: {about['value']} (limit {about['limit']})")
        self.alerts.start_attention(state, VALUE_WRONG, now)
        self._fire_value(state)
        return True

    def _end_value(self, state: DeviceState, back: bool) -> None:
        state.value_wrong = False
        self.alerts.end_attention(state, VALUE_WRONG, back=back)
        self._fire_value(state)

    def _fire_value(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_VALUE,
            {
                "device_id": state.device_id,
                "name": state.name,
                "value_wrong": state.value_wrong,
                "entity_id": state.rule[CONF_VALUE_ENTITY],
                "value": state.value,
            },
        )

    @callback
    def _note_said(self, state: DeviceState, said: State | None, now: datetime) -> None:
        """Remember since when the entity of a stuck alert says what it says now. See health.py.

        `last_changed` is never too long ago, so that is where the count begins. While the entity says nothing, what
        it said last stands.
        """
        if said is None or state.maintenance or not self._started or self._stopping:
            return
        mark = fingerprint(said.state)
        if not mark or mark == state.stuck_mark:
            return
        if state.stuck_mark:
            state.stuck_moved = True
            state.stuck_unsaved |= state.stuck_since is not None and now - state.stuck_since >= STUCK_KEPT
        state.stuck_mark = mark
        since = min(said.last_changed, now)
        state.stuck_since = max(since, state.stuck_from) if state.stuck_from else since

    def _evaluate_stuck(self, state: DeviceState, now: datetime) -> bool:
        """Alert when an entity of a must-stay-on device has said exactly the same for so many hours. See health.py."""
        entity = state.rule.get(CONF_STUCK_ENTITY)
        if not entity or not self._started or self._stopping:
            return False
        self._note_said(state, self.hass.states.get(entity), now)
        # The store must not go on saying that it was the same all along.
        changed, state.stuck_unsaved = state.stuck_unsaved, False
        moved, state.stuck_moved = state.stuck_moved, False
        if state.stuck and moved:
            self.log_action(state, "stuck_ok", f"{entity} says something else again")
            self._end_stuck(state, back=True)
            return True
        if state.stuck:
            return self.alerts.repeat_attention(state, STUCK, now)
        if state.stuck_since is None or not fingerprint(_state(self.hass, entity)):
            # It says nothing now, and that is another problem.
            return changed
        lasted = now - state.stuck_since
        if lasted < timedelta(hours=state.rule.get(CONF_STUCK_HOURS, DEFAULT_STUCK_HOURS)):
            return changed
        state.stuck = True
        # Without what it says: the log is kept in the store, and readers see it.
        self.log_action(state, "stuck", f"{entity} has said the same for {lasted // timedelta(hours=1)} h")
        self.alerts.start_attention(state, STUCK, now)
        self._fire_stuck(state)
        return True

    def _end_stuck(self, state: DeviceState, back: bool) -> None:
        state.stuck = False
        self.alerts.end_attention(state, STUCK, back=back)
        self._fire_stuck(state)

    def _fire_stuck(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_STUCK,
            {
                "device_id": state.device_id,
                "name": state.name,
                "stuck": state.stuck,
                "entity_id": state.rule[CONF_STUCK_ENTITY],
                "since": _iso(state.stuck_since),
            },
        )

    def _evaluate_signal(self, state: DeviceState, now: datetime) -> bool:
        """Warn when the signal of a must-stay-on device got much weaker for days. See signal_watch.py.

        Judged once a day, when its days were read. A device that is gone keeps the warning: it may say why.
        """
        if CONF_SIGNAL_ENTITY not in state.rule or not self._started or self._stopping:
            return False
        reading = self.signals.read.pop(state.device_id, None)
        if reading is None:
            return state.signal_weak and self.alerts.repeat_attention(state, SIGNAL_WEAK, now)
        signal = state.signal
        signal.looked = now
        reading = since_work(reading, signal.since)
        if signal.fall is None:
            signal.fall = fall_of(reading)
            if signal.fall:
                self.log_action(state, "signal_weak", self._signal_reason(state))
                self.alerts.start_attention(state, SIGNAL_WEAK, now)
                self._fire_signal(state)
            return True
        level = recent_of(reading)
        if level is None:
            # Nothing on record for days: the last answer stands.
            self.alerts.repeat_attention(state, SIGNAL_WEAK, now)
            return True
        signal.fall = replace(signal.fall, now=level)
        if is_back(reading.scale, signal.fall, level):
            self.log_action(state, "signal_ok", self._signal_reason(state))
            self._end_signal(state, back=True)
            return True
        self.alerts.signal_moved(state)
        self.alerts.repeat_attention(state, SIGNAL_WEAK, now)
        return True

    def signal_shown(self, state: DeviceState) -> dict[str, Any] | None:
        """The signal now and before, while the warning is open."""
        return state.signal.shown(unit_of(self.hass, state.rule.get(CONF_SIGNAL_ENTITY)))

    def _signal_reason(self, state: DeviceState) -> str:
        said = state.signal.texts(unit_of(self.hass, state.rule[CONF_SIGNAL_ENTITY]))
        return f"Signal {said['now']} (it was {said['usual']})"

    def _end_signal(self, state: DeviceState, back: bool) -> None:
        # First: the message that it is over says what the signal is now.
        self.alerts.end_attention(state, SIGNAL_WEAK, back=back)
        state.signal.fall = None
        self._fire_signal(state)

    def _fire_signal(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_SIGNAL,
            {
                "device_id": state.device_id,
                "name": state.name,
                "signal_weak": state.signal_weak,
                "signal": self.signal_shown(state),
            },
        )

    def _note_uptime(self, state: DeviceState, entity_states: list[str | None], now: datetime) -> bool:
        """Add the time since the last look to the uptime of a must-stay-on device. See uptime.py.

        Down is what would raise an alert: every entity unavailable, or its switch off. Not while Home
        Assistant starts or stops: then every device is unavailable for a moment, which says nothing.
        """
        if not self._started or self._stopping:
            return False
        return state.uptime.note(now, self._is_down(state, entity_states), state.maintenance)

    def is_down(self, state: DeviceState) -> bool:
        """Whether a must-stay-on device is gone or switched off now."""
        return self._is_down(
            state, [_state(self.hass, e.entity_id) for e in telling_entities(self.hass, state.device_id)]
        )

    def settled(self, now: datetime) -> bool:
        """Every device had the time to say how it is since Home Assistant started, and nothing is stopping."""
        ready = self._started and not self._stopping and not self._closed
        return ready and not (self._settled_at and now < self._settled_at)

    def _is_down(self, state: DeviceState, entity_states: list[str | None]) -> bool:
        return all_unavailable(entity_states) or _state(self.hass, state.rule.get(CONF_ENTITY)) == "off"

    def _note_outage(self, state: DeviceState, entity_states: list[str | None], now: datetime) -> bool:
        """Keep the diary of a must-stay-on device: an outage begins with its alert, and ends when it is there again."""
        if not self._started or self._stopping:
            return False
        kind = MISSING if state.missing else SWITCHED_OFF if state.switched_off else None
        since = state.unavailable_since if state.missing else state.off_since
        return state.diary.look(now, kind, since, self._is_down(state, entity_states))

    @callback
    def write_outage(self, device_id: str, start: str, note: str) -> bool:
        """What somebody wrote about an outage of this device. False when that outage is not kept (any more)."""
        state = self.devices.get(device_id)
        written = state.diary.write(start, note) if state else None
        if written:
            self._save()
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)
        return written is not None

    def _watch_quietly(self, state: DeviceState, entity_states: list[str | None], now: datetime) -> bool:
        """Note how a device is that somebody is working on. No alert, no event, and nothing is turned on.

        Only one thing is said: work without an end that goes on for a day, and again every day after it,
        so that nobody forgets a freezer for ever.
        """
        before = state.saved()
        entity = state.rule.get(CONF_ENTITY)
        if entity and self._started:
            value = _state(self.hass, entity)
            if value == "on":
                state.seen_on()
            elif value == "off":
                if state.off_since is None:
                    state.off_since = now
                    if not state.switch_gone:
                        # It was there all the time, so somebody switched it off.
                        state.was_on = False
                state.switch_gone = False
            else:
                state.switch_gone = True
                state.off_since = None
        if not all_unavailable(entity_states):
            state.unavailable_since = None
        elif state.unavailable_since is None:
            state.unavailable_since = now
        if state.maintenance_until is None:
            last = state.maintenance_reminded or state.maintenance_since
            if last and now - last >= timedelta(hours=MAINTENANCE_REMIND_HOURS):
                state.maintenance_reminded = now
                self.log_action(state, "maintenance_reminder", "Still marked as being worked on")
                self.alerts.still_worked_on(state, now)
        return state.saved() != before

    def _is_back(self, state: DeviceState, entity_states: list[str | None]) -> bool:
        """A must-stay-on device is there again: its switch says on, if it has one, and it is not unavailable."""
        if not self._started:
            return False
        entity = state.rule.get(CONF_ENTITY)
        if entity and _state(self.hass, entity) != "on":
            return False
        return bool(entity_states) and not all_unavailable(entity_states)

    def _end_maintenance(self, state: DeviceState, reason: str, now: datetime) -> None:
        """Watch the device again, from this moment: it gets the usual time before an alert."""
        state.maintenance_since = state.maintenance_until = state.maintenance_reminded = None
        state.maintenance_until_back = False
        state.held.pop(WORKED_ON, None)
        self.alerts.delete_issue(state.device_id, WORKED_ON)
        if state.off_since:
            # Also for turning it on again: a usual try, after the usual wait.
            state.off_since = now
        if state.unavailable_since:
            state.unavailable_since = now
        if CONF_QUIET_HOURS in state.rule:
            state.quiet_from = now
        if CONF_STUCK_ENTITY in state.rule:
            state.stuck_from = now
        # It may hang in another place now, so the days before this do not count.
        state.signal.since = now
        self.log_action(state, "maintenance_ended", reason)

    def _evaluate_switch(self, state: DeviceState, now: datetime) -> bool:
        """Alert when the switch of a must-stay-on device is off, and turn it on when that was asked for."""
        entity = state.rule.get(CONF_ENTITY)
        if not entity or not self._started:
            return False
        before = state.saved()
        value = _state(self.hass, entity)
        if value == "on":
            # Long after the last try, it was somebody else.
            by_us = state.tried_turning_on and now - state.turn_ons[-1] < timedelta(seconds=2 * TURN_ON_RETRY_SECONDS)
            # Or it came back on from the reload alone.
            by_us = by_us or state.reloading
            if by_us:
                why = "It was off after it had been unavailable" if state.was_on else "It was switched off"
                if state.reload_step:
                    why = "After the reload"
                self.log_action(state, "turned_on", why)
                self.alerts.turned_on(state)
            if state.switched_off:
                self._end_switched_off(state, back=not by_us)
            if state.off_since and state.unavailable_since and not state.missing:
                # What is behind the switch has only just got its power back.
                state.unavailable_since = now
            state.seen_on()
        elif value == "off":
            if state.off_since is None:
                state.off_since = now
                if not state.switch_gone:
                    # It was there all the time, so somebody or something switched it off.
                    state.was_on = False
            state.switch_gone = False
            self._turn_on(state, entity, now)
            self._alert_when_off(state, entity, now)
        else:
            state.switch_gone = True
            self._reload_took_too_long(state, now)
            if state.reload_tried and state.off_since:
                # It was off, Off Duty reloaded its integration, and now it does not answer at all: the
                # alert about the switch still comes, at its usual time.
                self._alert_when_off(state, entity, now)
            elif not state.switched_off:
                state.off_since = None
        return state.saved() != before

    def _alert_when_off(self, state: DeviceState, entity: str, now: datetime) -> None:
        if state.switched_off:
            self.alerts.repeat(state, SWITCHED_OFF, now)
        elif state.reloading:
            # Not in the middle of it: the alert says how it ended. It waits a minute at most.
            return
        elif not state.missing and now - state.off_since >= timedelta(minutes=self.missing_minutes):
            state.switched_off = True
            self.log_action(state, "switched_off", f"Off for {self.missing_minutes:g} min ({entity})")
            # First, so that the alert says what came of it.
            self.spares.begin(state, now)
            self.alerts.start(state, SWITCHED_OFF, now)
            self._fire_switched_off(state)

    def _turn_on(self, state: DeviceState, entity: str, now: datetime) -> None:
        wanted = state.rule.get(CONF_TURN_ON)
        if wanted != TURN_ON_ALWAYS and not (wanted == TURN_ON_AFTER_OUTAGE and state.was_on):
            return
        state.turn_ons = [at for at in state.turn_ons if now - at < timedelta(hours=1)]
        if state.reload_step == _WAITING:
            # The reload is done and the switch answers again: one more try, and only this one. The switch
            # never reported on in all the tries before, so this is not a plug that keeps switching itself off.
            state.reload_step = _TRIED
            self._try_turn_on(state, entity, now)
            return
        self._reload_took_too_long(state, now)
        waited = not state.turn_ons or now - state.turn_ons[-1] >= timedelta(seconds=TURN_ON_RETRY_SECONDS)
        if state.reload_step == _TRIED and waited:
            state.reload_step = ""
            self.log_action(state, "turn_on_failed", "Still off after the reload")
        if waited and state.turn_on_fails >= TURN_ON_PER_HOUR and not state.reload_step:
            # Before anything else is tried: it did not answer three times, so one more try says nothing new.
            self._tries_failed(state, entity, now)
            if state.reload_step:
                return
        if len(state.turn_ons) >= TURN_ON_PER_HOUR or now - state.off_since < timedelta(seconds=TURN_ON_WAIT_SECONDS):
            return
        if not waited:
            return
        self._try_turn_on(state, entity, now)

    def _try_turn_on(self, state: DeviceState, entity: str, now: datetime) -> None:
        state.turn_ons.append(now)
        state.turn_on_fails += 1
        # Not awaited: a plug that does not answer must not hold up the other devices.
        self.hass.async_create_task(self._call_turn_on(state, entity), "off_duty turn on")

    async def _call_turn_on(self, state: DeviceState, entity: str) -> None:
        try:
            await self.hass.services.async_call(
                entity.split(".")[0], "turn_on", {ATTR_ENTITY_ID: entity}, blocking=True
            )
        except Exception as err:  # noqa: BLE001 - whatever its integration raises must not stop Off Duty
            _LOGGER.warning("Could not turn on %s: %s", entity, err)
            self.log_action(state, "turn_on_failed", str(err))

    def _tries_failed(self, state: DeviceState, entity: str, now: datetime) -> None:
        """Every try was made and the switch never reported on: it hangs. Reload its integration when asked to.

        Once for each time the switch is off, and once an hour for an integration, whatever happens.
        """
        if not state.fail_told:
            state.fail_told = True
            self.log_action(state, "turn_on_failed", f"Try {TURN_ON_PER_HOUR} of {TURN_ON_PER_HOUR}")
        if state.rule.get(CONF_ON_FAIL) != ON_FAIL_RELOAD or state.reload_tried:
            return
        entry, _ = plug_entry(self.hass, entity)
        if entry is None or entry.state is not ConfigEntryState.LOADED or self.updating.holds(entry.entry_id):
            return
        recently = timedelta(minutes=RELOAD_EVERY_MINUTES)
        for other in self.devices.values():
            if not other.reloaded_at or now - other.reloaded_at >= recently:
                continue
            if plug_entry(self.hass, other.rule.get(CONF_ENTITY) or "")[0] is entry:
                return
        state.reload_tried, state.reloaded_at, state.reload_step = True, now, _RELOADING
        self.log_action(state, "plug_reloaded", f"Turning it on failed {TURN_ON_PER_HOUR} times")
        # Not awaited: an integration that hangs must not hold up the other devices.
        self.hass.async_create_task(self._reload_plug(state, entry), "off_duty reload plug")

    async def _reload_plug(self, state: DeviceState, entry: ConfigEntry) -> None:
        try:
            await self.hass.config_entries.async_reload(entry.entry_id)
        except Exception as err:  # noqa: BLE001 - whatever its integration raises must not stop Off Duty
            _LOGGER.warning("Could not reload %s: %s", entry.title, err)
        if state.reload_step != _RELOADING or self.devices.get(state.device_id) is not state:
            # It took too long, the switch came on meanwhile, or Off Duty was reloaded itself.
            return
        state.reload_step = _WAITING
        await self.async_evaluate()

    def _reload_took_too_long(self, state: DeviceState, now: datetime) -> None:
        if not state.reloading or not state.reloaded_at:
            return
        if now - state.reloaded_at < timedelta(seconds=RELOAD_WAIT_SECONDS):
            return
        state.reload_step = ""
        self.log_action(state, "turn_on_failed", "No answer after the reload")

    def _end_switched_off(self, state: DeviceState, back: bool) -> None:
        state.switched_off = False
        self.alerts.end(state, SWITCHED_OFF, back=back)
        self._fire_switched_off(state)

    def _fire_switched_off(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_SWITCHED_OFF,
            {"device_id": state.device_id, "name": state.name, "switched_off": state.switched_off},
        )

    def _evaluate_return(self, state: DeviceState, entity_states: list[str | None], now: datetime) -> bool:
        """Alert when a device that is back on duty is not seen again."""
        if state.expected_since is None:
            return False
        if state.mark_only and not state.not_back:
            # Nothing was unloaded for it, so there is nothing to wait for: its own entities say how it is.
            state.expected_since = None
            return True
        if (state.waiting_until or state.trial.start) and not state.not_back:
            # Its rule holds again: while that lasts, nobody expects the device back.
            state.expected_since = None
            return True
        seen = not all_unavailable(entity_states)
        # During a pause a device that would be off duty is loaded, and nobody expects it to answer.
        if seen or state.off_duty or state.paused_off or state.woken or not self.not_back_minutes:
            state.expected_since = None
            if state.not_back:
                state.not_back = False
                self.alerts.end(state, NOT_BACK, back=seen)
                ended = "Off Duty is paused" if state.paused_off else "Off duty again"
                self.log_action(state, "found" if seen else "alert_ended", "Back online" if seen else ended)
                self._fire_not_back(state)
            return True
        if state.not_back:
            return self.alerts.repeat(state, NOT_BACK, now)
        if state.try_at:
            # Off Duty will try to start its integration again: the alert comes after the last try.
            return False
        if self.order.held(state):
            # Its integration waits for its turn. The time counts from when it really starts.
            return False
        wait = timedelta(seconds=self._delay(state), minutes=self.not_back_minutes)
        if now - state.expected_since < wait:
            return False
        state.not_back = True
        self.log_action(state, "not_back", f"Still unavailable {self.not_back_minutes:g} min after it should be back")
        self.alerts.start(state, NOT_BACK, now)
        self._fire_not_back(state)
        return True

    def _fire_not_back(self, state: DeviceState) -> None:
        self.hass.bus.async_fire(
            EVENT_NOT_BACK, {"device_id": state.device_id, "name": state.name, "not_back": state.not_back}
        )

    def _delay(self, state: DeviceState) -> int:
        return self.delay_of(state.device_id, state.rule)

    def delay_of(self, device_id: str, rule: dict[str, Any]) -> int:
        """The boot delay of a device with this rule: the one of the rule or the settings, or what it learned since."""
        begin = int(rule.get(CONF_BOOT_DELAY, self.boot_delay))
        state = self.devices.get(device_id)
        if state and _learns(rule) and state.boot_learned and state.boot_learned_from == begin:
            return state.boot_learned
        return begin

    def _learn(self, state: DeviceState, now: datetime) -> bool:
        """Make the boot delay longer when the starts ask for it and the rule lets it. True when something changed.

        Not in the middle of a start, and at most once a day. What was learned began with the boot delay of the rule
        or the settings: when somebody changes that, it begins again from there.
        """
        begin = int(state.rule.get(CONF_BOOT_DELAY, self.boot_delay))
        if state.boot_learned and (not _learns(state.rule) or state.boot_learned_from != begin):
            state.end_learned()
            return True
        if not _learns(state.rule) or state.mark_only or state.boot_from is not None:
            return False
        if state.boot_learned_at and timedelta(0) <= now - state.boot_learned_at < boot.CHANGE_EVERY:
            return False
        delay = self._delay(state)
        if (found := boot.longer(state.starts, delay)) is None:
            return False
        state.boot_learned, needed = found
        state.boot_learned_from, state.boot_learned_at = begin, now
        self.log_action(state, "boot_changed", f"{delay} s to {state.boot_learned} s: it needed about {needed} s")
        return True

    # ------------------------------------------------------------------ acting on entries

    async def _act(self, now: datetime) -> bool:
        """Unload or set up config entries to match the devices' off-duty state."""
        changed = False
        by_entry: dict[str, list[DeviceState]] = {}
        for state in self.devices.values():
            entry_id, note = self._entry_for(state)
            state.entry_id = entry_id
            state.note = note
            if entry_id and not state.must_stay_on:
                by_entry.setdefault(entry_id, []).append(state)

        changed |= await self._start_scripts(scripts.LEAVING, now)
        # Before anything is set up: an integration waits for the app it needs.
        changed |= self.apps.look_start(now)
        unloaded = unloaded_entries(self.hass)
        dev_reg = dr.async_get(self.hass)
        self.order.begin(now)
        for entry_id, states in self.order.in_order(by_entry):
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None:
                continue
            of_entry = {d.id for d in devices_of_entry(dev_reg, entry_id, self.devices)}
            all_off = not self.in_use(entry_id)
            mark_only = any(self._mark_only(s) for s in states)
            # Unloaded, it could never be set up again.
            needed = all_off and not mark_only and self._needs_itself(entry_id, states)
            want_unloaded = all_off and not mark_only and not needed

            if len(of_entry) > 1 and not all_off:
                for s in states:
                    # On duty, a rule that includes the others says nothing yet about unloading.
                    if s.off_duty or not s.rule.get(CONF_WHOLE):
                        s.note = "Shares its integration with other devices: marked only"
            elif needed:
                for s in states:
                    s.note = "Kept loaded because a rule reads it: marked only"
            elif all_off and mark_only:
                seen = any(self._until_seen(s) for s in states)
                for s in states:
                    if seen:
                        s.note = "Kept loaded so it can be seen again: marked only"
                    else:
                        s.note = "Kept loaded for another device: marked only"
            for s in states:
                if s.off_duty and s.mark_only:
                    s.note = "Marked only, integration stays loaded"

            if entry_id in busy_entries(self.hass):
                # It is still starting or stopping: what has to happen to it is decided when that is over.
                continue
            if self.visits.on(entry_id):
                if want_unloaded and not any(s.early_until for s in states):
                    changed |= await self.visits.go_on(entry, states)
                    continue
                changed = True
                if not await self.visits.give_way(entry, states):
                    continue
            if want_unloaded and any(s.early_until for s in states):
                changed |= await self._run_early(entry, states, now)
                continue
            if not want_unloaded and any(s.early_started for s in states):
                changed |= await self._early_over(entry, states)
                if entry_id in busy_entries(self.hass):
                    continue
            if want_unloaded:
                # Off duty again: nothing has to start any more.
                changed |= self._end_tries(states)
                for s in states:
                    s.early_started = False
                if entry_id in unloaded:
                    unloaded[entry_id]["setup_at"] = None
                    self.order.forget(unloaded[entry_id])
                if self.updating.holds(entry_id):
                    for s in states:
                        s.note = NOTE_INSTALLING
                elif entry.state in _ACTIVE and entry.disabled_by is None and not self._script_first(states):
                    if await self._unload(entry, states):
                        unloaded[entry_id] = {"setup_at": None, "since": dt_util.utcnow()}
                        changed = True
            elif entry_id in unloaded and any(s.switching for s in states):
                # Its plug is being turned on: what happens next is decided when that is over.
                continue
            elif entry_id in unloaded:
                pending = unloaded[entry_id].get("setup_at")
                if self.paused and (pending is None or pending > now):
                    # Somebody is fault finding and wants it loaded now, not after the boot delay.
                    pending = unloaded[entry_id]["setup_at"] = now
                delay = max(self._delay(s) for s in states)
                if pending and pending - now > timedelta(seconds=delay):
                    # The clock was set back, or the boot delay is shorter now: count again.
                    pending = None
                if pending is None:
                    if any(s.woken for s in states):
                        # Woken while it was being unloaded: a wake skips the boot delay.
                        delay = 0
                    # But one that has only just got its power still has to start.
                    waits = {s.device_id: max(self._delay(s) if delay else 0, self._starting(s, now)) for s in states}
                    delay = max(waits.values())
                    due = now + timedelta(seconds=delay)
                    self.order.forget(unloaded[entry_id], by_hand=False)
                    unloaded[entry_id] |= {"setup_at": due, "boot": Boot(now, due, waits)}
                    self._unsubs.append(async_call_later(self.hass, delay + 0.5, self._setup_due))
                elif now >= pending and not self.apps.holds(entry_id, now) and self.order.may_start(entry_id, states):
                    sooner, kept = _sooner(unloaded[entry_id], now), self.order.kept(unloaded[entry_id])
                    turn = kept.get("turn")
                    waited = (dt_util.utcnow() - pending).total_seconds() if turn else 0
                    if turn:
                        for s in states:
                            if s.expected_since:
                                # It could not be back before now.
                                s.expected_since = dt_util.utcnow() - timedelta(seconds=self._delay(s))
                            if turn.waited and s.called and s.rule.get(CONF_WAKE_LAN) and not s.off_duty:
                                # The first signal was lost if the network switch it waited for was still off.
                                self._call(s, "Back on duty")
                    started = await self._start(entry_id)
                    self._runs_again(entry_id)
                    if started and sooner and await self._answered_too_soon(entry, states, sooner):
                        # The device answers, its integration does not start yet: the rest of the boot delay.
                        unloaded[entry_id] |= kept
                        changed = True
                        continue
                    for s in states:
                        if started and s.boot_from:
                            s.boot_tried, s.boot_failed = dt_util.utcnow(), entry.state is not ConfigEntryState.LOADED
                            if waited >= 3 and (turn.waited or not s.boot_failed):
                                # It had more time than its boot delay: that says nothing about the delay.
                                s.end_timing()
                        else:
                            # Somebody else set it up meanwhile: when the device was ready is not known.
                            s.end_timing()
                    if started and any(s.paused_off for s in states):
                        # Set up for the pause, while its device is as off as before. A start that fails is
                        # what to expect: no tries of Off Duty's own, and nothing is learned from it.
                        ok = entry.state is ConfigEntryState.LOADED
                        for s in states:
                            s.end_timing()
                            self.log_action(s, "set_up" if ok else "not_started", "Off Duty is paused")
                        self._end_tries(states)
                    elif started:
                        self._tried(entry, states, 1, now, sooner)
                    changed = True
            elif any(s.tries for s in states):
                changed |= await self._try_again(entry, states, now)

        for entry_id, states in by_entry.items():
            self._plan(self._try_timers, entry_id, next((s.try_at for s in states if s.try_at), None), now)
        for entry_id in [e for e in self._try_timers if e not in by_entry]:
            self._try_timers.pop(entry_id)[1]()
        self.order.plan(by_entry)
        self._plan(self._order_timers, "next", self.order.look_at, dt_util.utcnow())

        # Entries unloaded for devices that are no longer watched (or no longer on that entry).
        for entry_id in [e for e in unloaded if e not in by_entry and not self.apps.holds(e, now)]:
            await self._setup(entry_id, "No longer watched", None)
            self._runs_again(entry_id)
            changed = True

        changed |= await self._start_scripts(scripts.RETURNING, dt_util.utcnow())
        changed |= await self.visits.look(by_entry)
        self.apps.look_stop(dt_util.utcnow())
        self._plan(self._visit_timers, "visit", self.visits.look_at, dt_util.utcnow())
        self._ask_for_answers(by_entry, dt_util.utcnow())
        for state in self.devices.values():
            changed |= self._time_start(state)
            changed |= self._learn(state, dt_util.utcnow())
            state.unloaded = state.entry_id in unloaded
            changed |= self._look_for_updates(state)
            if state.unloaded:
                setup_at, waits_for = self.order.shown(state.entry_id)
                if setup_at is None:
                    state.note = "Integration unloaded"
                elif waits_for:
                    state.note = f"Waiting for {', '.join(self.devices[d].name for d in waits_for)}"
                else:
                    state.note = f"Setting up again at {dt_util.as_local(setup_at).strftime('%H:%M:%S')}"
        return changed

    async def _start_scripts(self, turn: str, now: datetime) -> bool:
        """Start the scripts of the devices that just went off duty (LEAVING), or that came back (RETURNING).

        Nobody waits for one here. The integration of a device that goes off duty does, a little: `_script_first`.
        """
        if self._closed or self._stopping:
            # Kept as it is: the next manager does it.
            return False
        due: list[tuple[DeviceState, str]] = []
        changed = False
        for state in self.devices.values():
            if state.turn != turn or state.must_stay_on:
                continue
            if turn == scripts.RETURNING and not self._came_back(state, now):
                continue
            leaving = turn == scripts.LEAVING
            if leaving and state.rule.get(CONF_RUN_BEFORE) and self._installs(state):
                # It may cut the power.
                continue
            state.turn = scripts.AWAY if leaving else scripts.HERE
            changed = True
            key = CONF_RUN_BEFORE if leaving else CONF_RUN_AFTER
            if state.rule.get(key):
                due.append((state, key))
        if due:
            # Before they start: a crash must not make one run twice.
            await self._save_now()
        for state, key in due:
            script = state.rule[key]
            if not scripts.is_there(self.hass, script):
                _LOGGER.warning("Could not start %s for %s: it is not there", script, state.name)
                self.log_action(state, "script_failed", f"Could not start {script}")
                continue
            before = key == CONF_RUN_BEFORE
            said = f"Before it goes off duty: {script}" if before else f"Now that it is back: {script}"
            self.log_action(state, "script_started", said)
            scripts.async_run(self.hass, script, state.device_id, state.name, key)
        return changed

    def _installs(self, state: DeviceState) -> bool:
        return self.updating.holds(state.entry_id) or self.updating.holds_device(state.device_id)

    async def _evaluate_checklists(self, now: datetime) -> bool:
        """Follow the season of each device, and put the lines of its rule on its to-do list: when the device went off duty
        for long, or is back from that."""
        if self._closed or self._stopping:
            return False
        due: list[tuple[DeviceState, list[str]]] = []
        changed = False
        for state in self.devices.values():
            if state.must_stay_on:
                continue
            season, entity = state.season, state.rule.get(CONF_CHECKLIST)
            if state.on_trial:
                # Nothing real: what is set by hand meanwhile is not followed either.
                changed |= season != checklist.Season()
                state.season = checklist.Season()
                continue
            away = state.turn in (scripts.LEAVING, scripts.AWAY)
            if not away and state.problem:
                # On duty because its rule is broken: that says nothing about the device.
                continue
            lasts = False
            asked = state.season_asked
            if (
                entity
                and away
                and season.ask(now)
                and not (asked and timedelta(0) <= now - asked < checklist.ASK_EVERY)
            ):
                state.season_asked = now
                until = (season.since or now) + checklist.LASTS
                lasts = await checklist.async_will_last(self.hass, self, state, now, until)
            changed |= season.look(now, away, lasts, not state.woken and not self._excepted(state))
            if not away:
                state.season_asked = None
            if not (kind := season.now_due):
                continue
            lines = (state.rule.get(checklist.LISTS[kind]) or []) if entity else []
            failed = checklist.give_up(self.hass, entity, season, now) if entity and lines else True
            if failed is None:
                continue
            season.done(not failed)
            changed = True
            if entity and lines and failed:
                self.checklist_done(state.device_id, entity, 0, 0, False)
            elif lines:
                due.append((state, lines))
        if due:
            # Before the first item: a crash must not put a list on it twice.
            await self._save_now()
        for state, lines in due:
            entity = state.rule[CONF_CHECKLIST]
            done = partial(_tell_of_checklist, self.hass, state.device_id, entity)
            checklist.async_put(self.hass, entity, state.name, lines, done)
        return changed

    async def _evaluate_leaving(self, now: datetime) -> bool:
        """A holiday started by itself: tell once what is worth a look, when there is something. See leaving.py."""
        holiday = self.holiday
        if not holiday.leaving:
            return False
        if not self.on_holiday:
            if holiday.leaving == LEAVING_TOLD:
                self.alerts.leaving_over()
            holiday.leaving = ""
            return True
        if holiday.leaving == LEAVING_TOLD:
            return False
        if holiday.by is None:
            # Somebody changed it: they saw the panel.
            holiday.leaving = ""
            return True
        if (self._settled_at and now < self._settled_at) or self.alerts.quiet_window:
            return False
        holiday.leaving = ""
        # Before it is sent: a restart in between must not send it again.
        await self._save_now()
        if self.alerts.notify:
            found, chosen, until = leaving.look(self.hass, self), set(self.on_holiday), holiday.last_day(now)
            self.hass.async_create_task(self._async_tell_leaving(found, chosen, until, now), "off_duty leaving")
        return False

    async def _async_tell_leaving(
        self, found: list[leaving.Item], chosen: set[str], until: date | None, now: datetime
    ) -> None:
        """Not in the pass: the recorder may take a moment."""
        if self.forecast.enabled and until:
            found = found + await leaving.async_batteries(self, found, now)
        # Only what is about a device: a pause or a place that is gone is nothing to tell there.
        found = [item for item in leaving.fitting(found, chosen, until) if "id" in item]
        if found and self.on_holiday and not self._closed:
            self.holiday.leaving = LEAVING_TOLD
            self._save()
            self.alerts.leaving(found)

    async def _evaluate_season_starts(self, now: datetime) -> bool:
        """Some days before a device comes back from a season: look whether it will start, and tell of what is in the way."""
        if not self._started or self._closed or self._stopping:
            return False
        changed = False
        days = self.season_check
        due: list[tuple[DeviceState, list[dict[str, Any]]]] = []
        for state in self.devices.values():
            if state.must_stay_on:
                continue
            start = state.season_start
            if start.login and self._signed_in(state):
                start.login = False
                changed = True
            if state.season.since is None:
                changed |= start.over()
                continue
            if not days or state.turn != scripts.AWAY or state.on_trial:
                start.back = start.asked = None
                continue
            # Overrides are replaced, never changed: another one is another end.
            override = self.overrides.get(state.device_id) or self.modes.of(state.device_id)
            asked = start.asked
            if not asked or start.asked_for is not override or not timedelta(0) <= now - asked < season_start.ASK_EVERY:
                start.asked, start.asked_for = now, override
                start.back = await season_start.async_back(self.hass, self, state, now, days)
            if (found := self._season_look(state, now)) and not start.found:
                start.found = True
                self.log_action(state, "season_check", f"Back on {dt_util.as_local(start.back).date()}")
                changed = True
            told = state.visited.told and all(one["key"] == season_start.LOGIN for one in found)
            if found and not start.told and not told:
                # Not once more when a visit at night told of the same login (visits.py).
                due.append((state, found))
        # During Do not disturb it waits here, and after a start of Home Assistant until the phones are there.
        # And until an entity that is gone counts as gone, or that one would miss the only message there is.
        self._season_from = self._season_from or now
        judged = max((gone_wait(self._delay(state)) for state in self.devices.values()), default=timedelta(0))
        settling = (self._settled_at and now < self._settled_at) or now - self._season_from <= judged
        if due and not settling and self.alerts.quiet_window is None:
            for state, _found in due:
                state.season_start.told = True
            self.alerts.season_starts([(s.name, dt_util.as_local(s.season_start.back).date(), what) for s, what in due])
            self._season_told = True
            changed = True
        told = [s for s in self.devices.values() if s.season_start.told]
        if self._season_told and not settling and not any(self._season_look(s, now) for s in told):
            # Solved, done, or the devices are back.
            self._season_told = False
            self.alerts.season_starts_over()
        return changed

    def _season_look(self, state: DeviceState, now: datetime) -> list[dict[str, Any]]:
        """What needs a look before this device is back. Empty when it is not time for that, or somebody had that look."""
        start = state.season_start
        if start.done or not season_start.is_time(state.season, start.back, now, self.season_check):
            return []
        return season_start.look(self.hass, self, state, now)

    def _signed_in(self, state: DeviceState) -> bool:
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        return (
            entry is not None
            and entry.state is ConfigEntryState.LOADED
            and entry.entry_id not in busy_entries(self.hass)
            and not self._asks_to_sign_in(entry)
        )

    @callback
    def async_season_done(self, device_id: str) -> None:
        """Somebody looked at what is in the way of the next start of this device: not said again this season."""
        state = self.devices.get(device_id)
        if state and state.season_start.found and not state.season_start.done:
            state.season_start.done = True
            self.log_action(state, "season_check_over", "")
            self._suggestions_changed()
            self._debouncer.async_schedule_call()

    def _excepted(self, state: DeviceState) -> bool:
        """The device is on duty for an exception of its rule, and would be off duty without that."""
        offs = [check.off for check in state.checks]
        if not exceptions(state.rule) or not exception_holds(state.rule, offs):
            return False
        rule = without_exceptions(state.rule)
        return combine(rule, [(off, "") for off in offs[: len(everything(rule))]])[0]

    @callback
    def checklist_done(self, device_id: str, entity: str, put: int, still: int, complete: bool) -> None:
        """The lines of a rule were put on its to-do list, or not all of them."""
        if self._closed or (state := self.devices.get(device_id)) is None:
            return
        if not complete:
            self.log_action(state, "checklist_failed", f"Could not put everything on {entity}")
        elif still:
            self.log_action(state, "checklist_added", f"Put on {entity}: {put}, still on it: {still}")
        else:
            self.log_action(state, "checklist_added", f"Put on {entity}: {put}")
        self._save()

    def _script_first(self, states: list[DeviceState]) -> bool:
        """A script that runs before one of these devices goes off duty is not done yet, and its time is not up."""
        waiting = scripts.held(self.hass)
        return any(s.turn == scripts.LEAVING or s.device_id in waiting for s in states)

    def _came_back(self, state: DeviceState, now: datetime) -> bool:
        """A device that is on duty again can be used: its integration runs, and it answers or had a minute for that."""
        if not self._runs(state):
            state.loaded_at = None
            return False
        state.loaded_at = state.loaded_at or now
        return self._answered(state) is not None or now - state.loaded_at >= timedelta(seconds=scripts.ANSWER_SECONDS)

    def _runs(self, state: DeviceState) -> bool:
        """Nothing of this device is still to be started: not its plug, not its script, not its integration."""
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        if state.switching or state.device_id in scripts.held(self.hass):
            return False
        return entry is None or (
            entry.state is ConfigEntryState.LOADED and entry.entry_id not in busy_entries(self.hass)
        )

    @callback
    def script_failed(self, device_id: str, script: str) -> None:
        """A script of its rule stopped with an error, perhaps long after it was started."""
        if (state := self.devices.get(device_id)) is not None and not self._closed:
            self.log_action(state, "script_failed", f"{script} stopped with an error")
            self._save()

    @callback
    def look_soon(self) -> None:
        """Something this manager waits for is over."""
        if not self._closed:
            self._debouncer.async_schedule_call()

    def _ask_for_answers(self, by_entry: dict[str, list[DeviceState]], now: datetime) -> None:
        """Ask the devices whose boot delay runs whether they answer yet, for the ones whose rule says so.

        Only a device whose answer changes something: not while another one on the same integration, which is not
        asked, has to wait as long. Every other device is not asked (any more).
        """
        wanted: set[str] = set()
        for entry_id, states in by_entry.items():
            info = unloaded_entries(self.hass).get(entry_id, {})
            boot, setup_at = info.get("boot"), info.get("setup_at")
            if boot is None or setup_at is None or setup_at <= now or setup_at != boot.end or self._stopping:
                continue
            asked = {
                s.device_id: s
                for s in states
                if s.rule.get(CONF_BOOT_ANSWER) and not s.off_duty and boot.waits.get(s.device_id)
            }
            rest = max((wait for device_id, wait in boot.waits.items() if device_id not in asked), default=0)
            for device_id in asked:
                if boot.waits[device_id] <= rest:
                    continue
                wanted.add(device_id)
                old = self.pings.arrivals.get(device_id)
                if old is None or old.about is not boot:
                    if old:
                        old.stop()
                    arrival = Arrival(
                        self.pings,
                        boot,
                        partial(find_host, self.hass, device_id),
                        device_id in boot.silent,
                        partial(self._went_silent, boot, device_id),
                        partial(self._arrived, entry_id, boot, device_id),
                    )
                    self.pings.arrivals[device_id] = arrival
                    arrival.start()
        self.pings.stop_arrivals(wanted)

    def waits_answer(self, state: DeviceState) -> bool:
        """Its boot delay runs, and ends as soon as this device answers. Not for one that answers all the time."""
        arrival = self.pings.arrivals.get(state.device_id)
        return arrival is not None and arrival.silent

    @callback
    def _went_silent(self, boot: Boot, device_id: str) -> None:
        """It does not answer: from now on an answer counts. Kept with the boot delay, so also through a reload."""
        boot.silent.add(device_id)
        self._debouncer.async_schedule_call()

    @callback
    def _arrived(self, entry_id: str, boot: Boot, device_id: str, answered: datetime) -> None:
        """A device answers that did not before: the boot delay does not have to wait for it any longer."""
        info = unloaded_entries(self.hass).get(entry_id)
        if self._closed or self._stopping or info is None or info.get("boot") is not boot or not info.get("setup_at"):
            # It came too late: that boot delay is over, or its rule holds again.
            return
        boot.answers[device_id] = answered
        boot.waits.pop(device_id, None)
        now = dt_util.utcnow()
        ready = max(now, boot.end)
        if ready < info["setup_at"]:
            info["setup_at"] = boot.ready = ready
            if ready > now:
                wait = (ready - now).total_seconds()
                self._unsubs.append(async_call_later(self.hass, wait + 0.5, self._setup_due))
        self._debouncer.async_schedule_call()

    async def _answered_too_soon(self, entry: ConfigEntry, states: list[DeviceState], boot: Boot) -> bool:
        """An integration that was set up sooner because its device answered did not start: it waits after all.

        Many devices answer on the network before the rest of them is ready. This was a try nobody asked for, so it
        counts for nothing: the integration rests until the boot delay would have ended, and then everything goes as
        without an answer, with all its tries. Home Assistant's own next try could be later than that. False when
        there is nothing to wait for: it runs, it is still starting, or somebody has to sign in.
        """
        if (
            entry.state in (ConfigEntryState.LOADED, ConfigEntryState.SETUP_IN_PROGRESS)
            or entry.disabled_by is not None
            or entry.entry_id in busy_entries(self.hass)
            or self._asks_to_sign_in(entry)
        ):
            return False
        if entry.state is not ConfigEntryState.NOT_LOADED:
            try:
                # Nothing of it runs: this only ends the wait for Home Assistant's own next try.
                await async_in_time(self.hass, entry.entry_id, self.hass.config_entries.async_unload(entry.entry_id))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not set up %s (%s) again: %s", entry.title, entry.domain, err)
            if entry.state is not ConfigEntryState.NOT_LOADED:
                return False
        now = dt_util.utcnow()
        # Without a `Boot`: nobody is asked a second time in the same boot delay.
        unloaded_entries(self.hass)[entry.entry_id] = {"setup_at": boot.due, "since": now}
        wait = max(0.0, (boot.due - now).total_seconds())
        self._unsubs.append(async_call_later(self.hass, wait + 0.5, self._setup_due))
        for s in states:
            self.log_action(s, "not_started", "Tried again when its boot delay is over")
        return True

    async def _run_early(self, entry: ConfigEntry, states: list[DeviceState], now: datetime) -> bool:
        """Have an integration running although its devices are off duty: the rule of one of them ends soon.

        One that was unloaded is set up, once, when it is its turn. One that is loaded, because its device only just
        went off duty or because Home Assistant was restarted, stays so. A start that fails is tried again as any other.
        """
        if entry.entry_id in unloaded_entries(self.hass) and self.apps.holds(entry.entry_id, now):
            # Its app is being started first.
            return False
        if entry.entry_id in unloaded_entries(self.hass) and not self.order.may_start(entry.entry_id, states):
            # Still waiting when the rule ends: then it starts as without an early start.
            return False
        if entry.entry_id in unloaded_entries(self.hass) and any(
            s.switching or s.event_due or self._starting(s, now) for s in states
        ):
            # Its switch is only just being turned on for an event: the device needs its boot delay first.
            return False
        changed = not all(s.early_started for s in states)
        for s in states:
            s.early_started = True
        if entry.entry_id in unloaded_entries(self.hass):
            started = await self._start(entry.entry_id)
            self._runs_again(entry.entry_id)
            for s in states:
                # How long the device takes is only learned from a start after its rule ended.
                s.end_timing()
            if started:
                self._tried(entry, states, 1, now)
            changed = True
        elif any(s.tries for s in states):
            changed |= await self._try_again(entry, states, now)
        for s in states:
            if s.early_until:
                at = dt_util.as_local(s.early_until).strftime("%H:%M")
                if entry.state is ConfigEntryState.LOADED:
                    s.note = f"Running early: its rule ends at {at}"
                else:
                    s.note = f"Not started yet: its rule ends at {at}"
        return changed

    async def _early_over(self, entry: ConfigEntry, states: list[DeviceState]) -> bool:
        """The first device of an integration that had an early start is on duty: is there anything left to do?

        Not when it runs. When it does not, most likely because the device only got its power now, everything goes
        as without an early start: it counts as unloaded, so it gets the boot delay and then all its tries.
        Otherwise it would have to wait for Home Assistant's own next try, which can be minutes away.
        """
        if entry.state is ConfigEntryState.SETUP_IN_PROGRESS:
            # A try of Home Assistant at this very moment: looked at again when it is over.
            return False
        failed = entry.disabled_by is None and any(not s.off_duty and self._early_failed(s) for s in states)
        for s in states:
            s.early_started = False
            if not failed:
                s.end_timing()
        if not failed:
            return True
        if self._asks_to_sign_in(entry):
            # Every try would be one more login with a password that is wrong.
            self._tried(entry, states, 1, dt_util.utcnow())
            for s in states:
                s.end_timing()
            return True
        if entry.state is not ConfigEntryState.NOT_LOADED:
            try:
                # Nothing of it runs: this only ends the wait for Home Assistant's own next try.
                unload = self.hass.config_entries.async_unload(entry.entry_id)
                ok = await async_in_time(self.hass, entry.entry_id, unload)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not set up %s (%s) again: %s", entry.title, entry.domain, err)
                ok = False
            if ok is False:
                # Then the tries that were going on go on.
                for s in states:
                    s.end_timing()
                return True
        self._end_tries(states)
        unloaded_entries(self.hass)[entry.entry_id] = {"setup_at": None, "since": dt_util.utcnow()}
        return True

    def in_use(self, entry_id: str) -> list[str]:
        """The devices of an entry that are not off duty, by device id: with one of them it stays loaded.

        A device without a rule only counts as off duty when the rule of another one includes it.
        """
        entry_devices = [d.id for d in devices_of_entry(dr.async_get(self.hass), entry_id, self.devices)]
        watched = [s for d in entry_devices if (s := self.devices.get(d))]
        others_off = any(s.off_duty and not s.must_stay_on and s.rule.get(CONF_WHOLE) for s in watched)
        return [
            d
            for d in entry_devices
            if not (
                (self.devices[d].off_duty and not self.devices[d].must_stay_on) if d in self.devices else others_off
            )
        ]

    def may_unload(self, entry_id: str) -> list[str]:
        """The devices of this entry whose rules together let Off Duty unload it, or nothing when it always stays loaded.

        Not about now: it can be that one of them is on duty. Nothing either while a rule is on trial, because that
        one does not unload.
        """
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.disabled_by is not None or entry_id == self.entry.entry_id:
            return []
        if entry.domain in NEVER_UNLOAD:
            return []
        devices = [d.id for d in devices_of_entry(dr.async_get(self.hass), entry_id, self.devices)]
        states = [state for d in devices if (state := self.devices.get(d))]
        if not states or any(s.must_stay_on or s.mark_only or s.on_trial for s in states):
            return []
        if len(states) < len(devices) and not any(s.rule.get(CONF_WHOLE) for s in states):
            return []
        return [] if self._needs_itself(entry_id, states) else [s.device_id for s in states]

    def _needs_itself(self, entry_id: str, states: list[DeviceState]) -> bool:
        """True when what would bring this entry back can only be seen while it is loaded.

        A PC that is off duty while its plug draws little, and that plug follows the PC: with the plug's
        integration unloaded nobody sees the power come back, so both would stay unloaded for good. Found by
        going from the devices of this entry to what their rules read, on to the devices those rules follow or look at, and
        to the devices of any other integration Off Duty may unload that is read on the way.

        A room has several sensors. With one that Off Duty never unloads, somebody who comes in is always seen: two
        cameras in one room may then both be unloaded.
        """
        ent_reg = er.async_get(self.hass)
        internet = ent_reg.async_get(self.internet) if self.internet else None
        if internet is not None and internet.config_entry_id == entry_id:
            # Nobody would say that the internet is down.
            return True
        if any(
            (source := ent_reg.async_get(entity_id)) is not None and source.config_entry_id == entry_id
            for entity_id in self.auto_modes.sources()
        ):
            # Nobody would be seen to arrive, so the mode would never end by itself.
            return True
        for state in self.devices.values():
            # Or the value of a device that must stay on is read from it: unloaded, no alert could ever start.
            for key in (CONF_VALUE_ENTITY, CONF_STUCK_ENTITY, CONF_SIGNAL_ENTITY):
                watched = ent_reg.async_get(state.rule.get(key) or "")
                if watched is not None and watched.config_entry_id == entry_id:
                    return True
        todo, seen = [s.device_id for s in states], set()
        while todo:
            device_id = todo.pop()
            if device_id in seen or device_id not in self.devices:
                continue
            seen.add(device_id)
            todo.extend(leans_on(self._rules[device_id]))
            for entity_id in self._needed_by(device_id):
                entity = ent_reg.async_get(entity_id)
                if entity is None or entity.config_entry_id is None:
                    continue
                if entity.config_entry_id == entry_id:
                    return True
                others = [s for s in self.devices.values() if s.entry_id == entity.config_entry_id]
                if not any(s.must_stay_on or s.mark_only for s in others):
                    todo.extend(s.device_id for s in others)
        return False

    def _needed_by(self, device_id: str) -> set[str]:
        """The entities the rule of this device cannot do without. As `_read_by`, but for its rooms and access points."""
        ent_reg = er.async_get(self.hass)
        unloads = {s.entry_id for s in self.devices.values() if not s.must_stay_on and not s.mark_only}

        def stays(entity_id: str) -> bool:
            entity = ent_reg.async_get(entity_id)
            entry = self.hass.config_entries.async_get_entry(entity.config_entry_id or "") if entity else None
            return entry is None or entry.domain in NEVER_UNLOAD or entry.entry_id not in unloads

        found = self._read_by(device_id, skip_rooms=True)
        for condition, _ in self._rooms_of(device_id):
            # Also the ones that rest now: what is asked is whether they may.
            every = sensors_in(self.hass, device_id, condition.get(CONF_ROOM, ""))
            if not any(stays(sensor) for sensor in every):
                found.update(every)
        for other in gone_targets(self._rules[device_id]):
            every = sources(self.hass, device_id, other)
            if not any(stays(entity) for entity in every):
                found.update(every)
        return found

    def _time_start(self, state: DeviceState) -> bool:
        """Note how long the device took to answer after its rule ended. True when a start was noted.

        It has answered when its integration is loaded and one of its entities is available. The first try
        worked and the device was there: it was ready in time, and how long it really took is not known. The
        first try failed, or the integration started without the device: the time to the first entity that
        is available is what the device needed, or a little more.

        Not noted: a start that is off duty again before it answered, one that ended in the "not back" alert
        or took longer than the longest boot delay (somebody switched the device on later), one that Off
        Duty gave up on, one whose integration somebody disabled, and one that was tried before its boot delay
        was over (the device answered, or somebody woke it) and did not work at once.
        """
        if state.boot_from is None:
            return False
        now = dt_util.utcnow()
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        if state.off_duty or state.not_back or entry is None or entry.disabled_by is not None:
            state.end_timing()
            return False
        if state.boot_tried is None:
            # Still waiting for the boot delay.
            return False
        too_long = (now - state.boot_from).total_seconds() > boot.LONGEST + boot.GRACE
        if entry.state is not ConfigEntryState.LOADED:
            if too_long or (entry.state not in _RETRIED and not state.tries):
                # No more tries: whenever it starts now, somebody did that by hand.
                state.end_timing()
            return False
        answered = self._answered(state)
        if answered is None:
            if too_long:
                state.end_timing()
            return False
        tried = (state.boot_tried - state.boot_from).total_seconds()
        if not state.boot_failed and answered <= state.boot_tried + timedelta(seconds=boot.GRACE):
            # The wait was the boot delay, give or take the moment Off Duty looked.
            delay = self._delay(state)
            noted = boot.start(now, delay if abs(tried - delay) < 3 else tried, False)
        else:
            seconds = (max(answered, state.boot_tried) - state.boot_from).total_seconds()
            if seconds > boot.LONGEST or self._delay(state) - tried >= 3:
                state.end_timing()
                return False
            noted = boot.start(now, seconds, True)
        state.starts = [*state.starts, noted][-boot.KEEP :]
        state.end_timing()
        return True

    def _answered(self, state: DeviceState) -> datetime | None:
        """Since when the device answers: the first of its entities that is available. None while none is.

        Entities somebody disabled say nothing, and diagnostic ones often have a state without the device
        (the time of the last restart, a firmware version). A device with only such entities is judged by
        them, and one without entities by its integration alone.
        """
        entities = telling_entities(self.hass, state.device_id)
        entities = [e for e in entities if e.entity_category is None] or entities
        if not entities:
            return dt_util.utcnow()
        found = [self.hass.states.get(e.entity_id) for e in entities]
        since = [s.last_changed for s in found if s is not None and s.state != STATE_UNAVAILABLE]
        return min(since) if since else None

    async def _show_reasons(self) -> None:
        """Put the reason behind the names of the entries that are unloaded, if that was asked for."""
        wanted: dict[str, str] = {}
        # One that is waiting for its boot delay has its own name again already.
        # Nor one that asks to sign in again: Home Assistant starts it by itself once somebody did.
        asking = {flow["context"].get("entry_id") for flow in self._sign_ins()} if self.show_reason else set()
        resting = [
            e for e, info in unloaded_entries(self.hass).items() if info.get("setup_at") is None and e not in asking
        ]
        for entry_id in resting if self.show_reason else []:
            reasons = {
                await why(
                    self.hass,
                    holding(s.rule, [check.off for check in s.checks]),
                    self.asked(s),
                    public=self.public_holidays.days,
                )
                for s in self.devices.values()
                if s.entry_id == entry_id and s.off_duty
            }
            wanted[entry_id] = await suffix(self.hass, reasons)
        if not self._stopping:
            await self.names.async_show(wanted)

    async def _switch_automations(self, now: datetime) -> bool:
        """Switch off the automations of devices that went off duty, and on again those of devices that are back.

        True when what is remembered changed. Never while Home Assistant starts or stops: an automation
        keeps its state through a restart, and so does what Off Duty remembers.
        """
        wanted = {
            state.device_id: wanted_of(state.rule)
            for state in self.devices.values()
            if wanted_of(state.rule) and self._holds_automations(state)
        }
        try:
            lines, changed = await self.automations.async_sync(wanted, now)
        except Exception:  # noqa: BLE001 - whatever goes wrong here must not stop the rest of Off Duty
            # What is remembered is kept, and the next pass tries again.
            _LOGGER.exception("Could not switch automations")
            return True
        for device_id, what, entities in lines:
            state = self.devices.get(device_id)
            # A device that is not watched any more has no line of its own.
            name = state.name if state else self.entry.title
            listed, count = ", ".join(entities), len(entities)
            action = what if what in (AUTOMATIONS_OFF, SWITCHED_ON) else "automation_failed"
            if what == AUTOMATIONS_OFF:
                reason = f"{count} switched off: {listed}"
            elif what == SWITCHED_ON:
                reason = f"{count} switched on again: {listed}"
            elif what == NOT_OFF:
                reason = f"Could not switch off {listed}"
            else:
                reason = f"Could not switch on {listed} again"
            self._log_raw(device_id if state else None, name, action, reason)
        return changed or bool(lines)

    def _holds_automations(self, state: DeviceState) -> bool:
        """The device is in an off-duty period, as far as its automations go.

        The period begins when the device goes off duty for real: not on trial, not while it waits, not
        during a pause. It ends when the device can be used again, because its automations most likely
        use its entities: for a device whose integration was unloaded that is when the integration runs
        again, after the boot delay and every try it takes. An integration that does not start keeps them
        off until it does, or until somebody wakes the device, pauses Off Duty or stops watching it. A wake
        that turned its plug on waits for the boot delay, and so do they.
        A device that is only marked is back the moment it is on duty.
        """
        if state.must_stay_on or self.paused:
            return False
        if state.off_duty:
            return True
        if state.device_id not in self.automations.periods or state.mark_only:
            return False
        waits = state.switching or (state.powered_at and state.entry_id in unloaded_entries(self.hass))
        if state.woken and not waits:
            return False
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        if entry is None or entry.disabled_by is not None:
            return False
        # One that refused to unload stays as it is until Home Assistant restarts: nothing to wait for.
        return entry.state not in (ConfigEntryState.LOADED, ConfigEntryState.FAILED_UNLOAD)

    @callback
    def _setup_due(self, _now: datetime) -> None:
        """A boot delay has run out: evaluate now rather than on the next tick."""
        self._debouncer.async_schedule_call()

    def _runs_again(self, entry_id: str, keep: bool = False) -> None:
        """An entry Off Duty unloaded is not unloaded any more, or (`keep`) Home Assistant stops while it is.

        The one place that takes an entry out of the unloaded ones while Off Duty runs: the figures count
        the time it was in there.
        """
        unloaded = unloaded_entries(self.hass)
        info = unloaded.get(entry_id) if keep else unloaded.pop(entry_id, None)
        if not keep:
            self.visits.forget(entry_id)
        if info and info.get("since"):
            self.figures.ended(info.pop("since"), dt_util.utcnow())

    def _mark_only(self, state: DeviceState) -> bool:
        """Devices that are marked off duty but whose integration must keep running.

        "Until seen again" needs the integration loaded, or the device could never be seen. A rule with
        "Only mark it" keeps it loaded whatever puts the device off duty: its rule, something set by hand
        or a holiday.
        """
        return state.mark_only or self._until_seen(state)

    def _until_seen(self, state: DeviceState) -> bool:
        override = self.overrides.get(state.device_id)
        return bool(override and override.get("until_seen"))

    def can_unload(self, state: DeviceState) -> bool:
        return self._entry_for(state)[0] is not None

    def _entry_for(self, state: DeviceState) -> tuple[str | None, str]:
        """The config entry Off Duty may unload for this device, or None and why not."""
        device = dr.async_get(self.hass).async_get(state.device_id)
        if device is None:
            return None, "Device not found"
        state.name = device_name(device)
        # Since HA 2026.10 a device belongs to exactly one config entry.
        entry_id = device.config_entry_id
        if entry_id == self.entry.entry_id:
            return None, "Off Duty's own device: marked only"
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None:
            return None, "Integration not found"
        if entry.domain in NEVER_UNLOAD:
            return None, f"{entry.domain} is never unloaded: marked only"
        return entry_id, ""

    async def _unload(self, entry: ConfigEntry, states: list[DeviceState]) -> bool:
        reason = states[0].reason if len(states) == 1 else "All its devices are off duty"
        for s in states:
            s.season_start.noted(self.hass, entry, s.device_id, s.season.since is None)
        self.visits.leaving(entry, states)

        @callback
        def late() -> None:
            """It took too long, but it is unloaded now."""
            own = self.hass.config_entries.async_get_entry(self.entry.entry_id)
            if own is not None and own.disabled_by is None:
                unloaded_entries(self.hass)[entry.entry_id] = {"setup_at": None, "since": dt_util.utcnow()}
            else:
                self._left_behind(entry)

        try:
            unload = self.hass.config_entries.async_unload(entry.entry_id)
            ok = await async_in_time(self.hass, entry.entry_id, unload, late)
        except Exception as err:  # noqa: BLE001 - any failure is logged and left alone
            _LOGGER.warning("Could not unload %s (%s): %s", entry.title, entry.domain, err)
            for s in states:
                self.log_action(s, "unload_failed", str(err))
            return False
        if ok is None:
            return False
        for s in states:
            self.log_action(s, "unloaded" if ok else "unload_failed", reason)
        return bool(ok)

    @callback
    def _left_behind(self, entry: ConfigEntry) -> None:
        """Off Duty was turned off or deleted while it was being unloaded: nobody else would set it up again."""
        if entry.state is ConfigEntryState.NOT_LOADED and entry.disabled_by is None:
            self.hass.async_create_task(self.hass.config_entries.async_setup(entry.entry_id), "off_duty set up")

    async def take_down(self, entry: ConfigEntry) -> None:
        """Unload an integration after a visit (visits.py). For Off Duty it was unloaded all the time: nothing is noted."""

        @callback
        def late() -> None:
            if entry.entry_id not in unloaded_entries(self.hass):
                self._left_behind(entry)

        await async_in_time(self.hass, entry.entry_id, self.hass.config_entries.async_unload(entry.entry_id), late)

    def taken_over(self, entry: ConfigEntry, states: list[DeviceState]) -> None:
        """One of its devices is wanted in the middle of a visit, and it runs: as after any other start."""
        self._runs_again(entry.entry_id)
        for state in states:
            # It did not start for the device: nothing is learned from it.
            state.end_timing()
        if any(state.paused_off for state in states):
            for state in states:
                self.log_action(state, "set_up", "Off Duty is paused")
            self._end_tries(states)
        else:
            self._tried(entry, states, 1, dt_util.utcnow())

    async def _start(self, entry_id: str) -> bool:
        """Set an entry up. True when that was tried, however it went: the state of the entry says how."""
        # First: some integrations name their devices after it.
        self.names.restore(entry_id)
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is None or entry.disabled_by is not None or entry.state is not ConfigEntryState.NOT_LOADED:
            return False
        self.order.started(dt_util.utcnow())
        try:
            await async_in_time(self.hass, entry_id, self.hass.config_entries.async_setup(entry_id))
        except Exception as err:  # noqa: BLE001
            _LOGGER.warning("Could not set up %s (%s): %s", entry.title, entry.domain, err)
        return True

    def _tried(
        self, entry: ConfigEntry, states: list[DeviceState], done: int, now: datetime, boot: Boot | None = None
    ) -> None:
        """Log how try number `done` to start an integration went, and plan the next one if there is one.

        Only a start that ended in a state Home Assistant leaves alone is tried again: after 1 minute, then
        after 2, then after 4. An integration that asks to sign in again is not: every try would be one
        more login with a password that is wrong.

        With `boot` it was set up before the end of its boot delay, because a device answered.

        Before the end of the rule (an early start) nothing has failed yet: the end brings a start as any other.
        """
        early = _early(states)
        if entry.state is ConfigEntryState.LOADED:
            reason = "Back on duty" if done == 1 else f"On try {done}"
            for s in states:
                said = _answer_reason(s, states, boot, now) if boot else reason
                self.log_action(s, "set_up", _early_reason(s, early) if early else said)
            self._end_tries(states)
            return
        if entry.state in _RETRIED:
            for s in states:
                s.tries, s.try_at = done, None
                self.log_action(s, "not_started", "Home Assistant tries again by itself")
            return
        reason = ""
        if entry.state not in _STUCK or done >= max(tries_of(s.rule) for s in states):
            reason = "Back on duty" if done == 1 else f"Gave up after {done} tries"
        elif self._asks_to_sign_in(entry):
            reason = "It asks to sign in again"
        if reason:
            if early and reason != "It asks to sign in again":
                reason = "Tried again when its rule ends"
            for s in states:
                self.log_action(s, "not_started" if early else "set_up_failed", reason)
            self._end_tries(states)
            return
        wait = try_wait(done)
        reason = f"Try {done + 1} in {wait.total_seconds() / 60:g} min"
        for s in states:
            s.tries, s.try_at = done, now + wait
            self.log_action(s, "not_started", reason)

    async def _try_again(self, entry: ConfigEntry, states: list[DeviceState], now: datetime) -> bool:
        """Follow an integration that did not start, and set it up again when its next try is due."""
        done = max(s.tries for s in states)
        try_at = next((s.try_at for s in states if s.try_at), None)
        if entry.state is ConfigEntryState.LOADED:
            # Somebody reloaded it, or Home Assistant did.
            reason = "It started without another try" if try_at else "Home Assistant tried again"
            early = _early(states)
            for s in states:
                self.log_action(s, "set_up", _early_reason(s, early) if early else reason)
            return self._end_tries(states)
        if entry.disabled_by is not None or entry.state not in (*_RETRIED, *_STUCK):
            return self._end_tries(states)
        if entry.state in _RETRIED:
            if try_at is None and all(s.tries == done for s in states):
                return False
            for s in states:
                s.tries, s.try_at = done, None
            return True
        if try_at is None or self._asks_to_sign_in(entry):
            # What Home Assistant tried by itself ended in an error it does not try again. Or the integration
            # has asked to sign in again since the last try: then there is no next one.
            self._tried(entry, states, done, now)
            return True
        if now < try_at:
            if all((s.tries, s.try_at) == (done, try_at) for s in states):
                return False
            for s in states:
                s.tries, s.try_at = done, try_at
            return True
        if later := self.order.later_try(entry.entry_id, states):
            for s in states:
                s.tries, s.try_at = done, later
            return True
        if entry.state is ConfigEntryState.SETUP_ERROR:
            try:
                # Nothing of it runs: this only makes it an entry that can be set up.
                await async_in_time(self.hass, entry.entry_id, self.hass.config_entries.async_unload(entry.entry_id))
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning("Could not set up %s (%s) again: %s", entry.title, entry.domain, err)
        await self._start(entry.entry_id)
        self._tried(entry, states, done + 1, now)
        return True

    def _sign_ins(self) -> list[ConfigFlowResult]:
        """The questions to sign in again that are open in Home Assistant."""
        flows = self.hass.config_entries.flow.async_progress(include_uninitialized=True)
        return [flow for flow in flows if flow["context"].get("source") == SOURCE_REAUTH]

    def _asks_to_sign_in(self, entry: ConfigEntry) -> bool:
        return season_start.asks_to_sign_in(self.hass, entry)

    def _end_tries(self, states: list[DeviceState]) -> bool:
        """No more tries for these devices. True when there were any."""
        ended = any(s.tries or s.try_at for s in states)
        for s in states:
            s.tries, s.try_at = 0, None
            self.order.asked.discard(s.entry_id)
        return ended

    async def _setup(self, entry_id: str, reason: str, states: list[DeviceState] | None) -> None:
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if not await self._start(entry_id):
            return
        ok = entry.state is ConfigEntryState.LOADED
        targets = states or [s for s in self.devices.values() if s.entry_id == entry_id]
        if not targets:
            self._log_raw(None, entry.title, "set_up" if ok else "set_up_failed", reason)
        for s in targets:
            self.log_action(s, "set_up" if ok else "set_up_failed", reason)

    # ------------------------------------------------------------------ actions

    async def async_set(
        self, device_ids: list[str], until: date | None, until_seen: bool, replace: bool = False
    ) -> None:
        """Off duty by hand. A device that is lent out is that already, and stays lent out: an automation that sets
        it every evening must not lose who has it. Only with `replace`, for a choice made in its editor."""
        for device_id in device_ids:
            state = self.devices.get(device_id)
            if state is None:
                continue
            if replace or loans.loan(self.overrides.get(device_id)) is None:
                self.add_override(device_id, until, until_seen)
            state.end_wake()
        await self.async_evaluate()

    @callback
    def add_override(self, device_id: str, until: date | None, until_seen: bool) -> None:
        self.overrides[device_id] = {"until": until.isoformat() if until else None, "until_seen": until_seen}

    async def async_start_holiday(self, device_ids: list[str], until: date | None) -> None:
        """Put devices off duty for a while. One that was set by hand already stays as it is."""
        self.begin_holiday(device_ids, until)
        # Started or changed by hand: it is not ended by itself. See holidays.py.
        self.holiday.by_hand(dt_util.utcnow())
        self._save()
        await self.async_evaluate()

    @callback
    def begin_holiday(self, device_ids: list[str], until: date | None, chosen: bool = True) -> None:
        """Mark these devices as on holiday. The next look at the devices does the rest.

        `chosen`: somebody chose these devices, so they are the choice for next time. A holiday that starts
        by itself takes the last choice, or every device while there never was one: that stays as it is, so
        a device that gets a rule later is part of the next one.
        """
        if chosen:
            self.holiday_devices = list(device_ids)
        for device_id in device_ids:
            old = self.overrides.get(device_id)
            if old is None or old.get("holiday"):
                self.add_override(device_id, until, False)
                self.overrides[device_id]["holiday"] = True
                self.devices[device_id].end_wake()
        # A holiday that was started before may have had other devices.
        for device_id in self.on_holiday:
            if device_id not in device_ids:
                self.overrides.pop(device_id)

    async def async_end_holiday(self) -> None:
        """Let the rules decide again for every device that is off duty for the holiday."""
        # Ended by hand: one that started by itself does not start again for the same absence or event.
        self.holiday.by_hand(dt_util.utcnow())
        # Not `async_clear`: a planned time that is going on has nothing to do with the holiday.
        self.finish_holiday()
        self._save()
        await self.async_evaluate()

    @callback
    def remember_holiday_devices(self, device_ids: list[str]) -> None:
        """Which devices the next holiday is for, when it starts by itself. Nothing starts by this."""
        self.holiday_devices = list(device_ids)
        self._save()
        # The holiday switch says how many devices it would take.
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    @callback
    def finish_holiday(self) -> None:
        """Take the holiday off every device. The next look at the devices does the rest."""
        for device_id in self.on_holiday:
            self.overrides.pop(device_id)
            self.devices[device_id].end_wake()

    @property
    def holiday_choice(self) -> list[str]:
        """The devices a holiday without a choice of its own is for: the last choice, as far as it still fits.

        Never one that must stay on, and nothing before somebody chose: a switch must not unload a house.
        """
        chosen = [d for d in self.holiday_devices or [] if d in self.devices]
        return [d for d in chosen if not self.devices[d].must_stay_on]

    @property
    def on_holiday(self) -> list[str]:
        return [device_id for device_id, override in self.overrides.items() if override.get("holiday")]

    async def async_end_wake(self, device_id: str) -> None:
        """End only the wake. What had the device off duty before it, by hand or by its rule, decides again."""
        self.devices[device_id].end_wake()
        self._save()
        await self.async_evaluate()

    async def async_clear(self, device_ids: list[str]) -> None:
        """Let the rule decide again. A planned time that is going on ends too; what is planned for later stays."""
        now = dt_util.utcnow()
        for device_id in device_ids:
            self.overrides.pop(device_id, None)
            if device_id in self.devices:
                self.devices[device_id].end_wake()
                self.devices[device_id].end_planned(now)
        self._save()
        await self.async_evaluate()

    def by_hand(self, state: DeviceState) -> dict[str, Any] | None:
        """What has this device off duty whatever its rule says: set by hand, a holiday or a planned time. Or None.

        Everything that wants to know whether the rule is in charge asks this, not `overrides`.
        """
        if (found := self.overrides.get(state.device_id)) is not None:
            return found
        if (one := state.planned_now) is None:
            return None
        return {"until": None, "until_seen": False, "planned": one.end.isoformat()}

    def asked(self, state: DeviceState) -> dict[str, Any] | None:
        """`by_hand`, or else the mode that has this device off duty: {"mode": its name}. Or None."""
        if (found := self.by_hand(state)) is not None:
            return found
        mode = self.modes.of(state.device_id)
        return {"mode": mode.name} if mode and mode.off else None

    # ------------------------------------------------------------------ modes

    async def async_turn_mode(self, mode_id: str, on: bool) -> None:
        """Turn a mode on or off. One that is that already stays as it is."""
        mode = self.modes.get(mode_id)
        if mode is None or (mode_id in self.modes.on) == on:
            return
        # It is theirs from here: it is not ended by itself, nor started again for the same absence or event.
        self.auto_modes.by_hand(mode_id, dt_util.utcnow())
        self.mode_turned(mode, on)
        await self.async_evaluate()

    @callback
    def mode_turned(self, mode: Mode, on: bool, by_itself: bool = False) -> None:
        """Note that a mode is on or off now. The next look at the devices does the rest."""
        if on:
            self.modes.on[mode.id] = dt_util.utcnow()
        else:
            self.modes.on.pop(mode.id, None)
        for device_id in mode.devices:
            state = self.devices.get(device_id)
            if on and mode.off and state and state.woken and state.woken_until is None:
                # It was asked for after the wake, as something set by hand is. One that ends by itself goes on.
                state.end_wake()
        # Not why it did so by itself: that says where somebody is, and the log is not only for administrators.
        action = ("mode_started" if on else "mode_ended") if by_itself else "mode_on" if on else "mode_off"
        self._log_raw(None, self.entry.title, action, mode.name)
        # Has to outlive a restart, also when no device changes.
        self._save()

    def _modes(self) -> list[dict[str, Any]]:
        """The modes as the panel shows them, with the devices they can do something with."""
        return [
            {
                "id": mode.id,
                "name": mode.name,
                "icon": mode.icon,
                "does": mode.does,
                "entity": er.async_get(self.hass).async_get_entity_id(
                    "switch", DOMAIN, f"{self.entry.entry_id}_mode_{mode.id}"
                ),
                "on": mode.id in self.modes.on,
                "since": _iso(self.modes.on.get(mode.id)),
                "devices": self.mode_devices(mode),
                # For administrators: access.py leaves it out for anybody else.
                **self.auto_modes.snapshot(mode.id),
            }
            for mode in self.modes.all
        ]

    def mode_devices(self, mode: Mode) -> list[str]:
        """The devices of a mode it can do something with: they are watched, and need not stay on."""
        return [d for d, state in self.devices.items() if d in mode.devices and not state.must_stay_on]

    # ------------------------------------------------------------------ planned once

    def refused_plan(self, device_ids: list[str], start: datetime, end: datetime) -> tuple[str, str] | None:
        """Why this time cannot be planned for all of these devices: the key, and the device it is about. Or None."""
        now = dt_util.utcnow()
        for device_id in device_ids:
            state = self.devices[device_id]
            if state.must_stay_on:
                return planned_off.PLAN_MUST_STAY_ON, state.name
            if key := planned_off.refused(state.planned, start, end, now):
                return key, state.name
        return None

    async def async_plan(self, device_ids: list[str], start: datetime, end: datetime) -> None:
        """Off duty from one moment to another, once. `refused_plan` was asked first."""
        for device_id in device_ids:
            state = self.devices[device_id]
            one = PlannedOff(start, end)
            state.planned = sorted([*state.planned, one], key=lambda planned: planned.start)
            self.log_action(state, "planned", _planned_span(one))
        self._save()
        await self.async_evaluate()

    async def async_cancel_plan(self, device_ids: list[str], start: datetime | None = None) -> bool:
        """Take back what is planned: the one that begins then, or everything. False when there was nothing like it."""
        found = False
        for device_id in device_ids:
            state = self.devices[device_id]
            gone = [one for one in state.planned if start is None or one.start == start]
            for one in gone:
                self.log_action(state, "plan_removed", _planned_span(one))
            state.planned = [one for one in state.planned if one not in gone]
            found |= bool(gone)
        if found:
            self._save()
            await self.async_evaluate()
        return found

    async def async_wake(self, device_ids: list[str], until: datetime | None = None, person: bool = False) -> None:
        """Back on duty now, skipping the boot delay, until the device's rule next changes or until a moment.

        A wake without an end clears a holiday, what was set by hand and the planned time that is going on, for
        good. A wake for a while only pauses them: at its end the device is off duty again, as it was.

        A rule can also have a signal sent over the network (`wake_lan`), which gives the device its boot delay as well.
        Whether it was sent or not, the wake goes on.

        A rule can name a switch for this (`wake_switch`), the plug of the device. When that is off it is
        turned on, once, and the integration is set up after the boot delay: a device without power cannot
        answer yet. Only an event can turn it on as well, when that was chosen (`_look_at_event`): any other rule
        that ends by itself never does. Nothing
        turns it off again, not even the end of a wake for a while. The devices are on duty before the call
        is made, and nobody waits for a switch longer than `WAKE_SWITCH_SECONDS`.

        `person`: somebody asked for it, and no automation. Only those count for a better rule (better_rule.py).
        """
        now = dt_util.utcnow()
        local = dt_util.as_local(now)
        unloaded = unloaded_entries(self.hass)
        switches: dict[str, list[DeviceState]] = {}
        for device_id in device_ids:
            state = self.devices.get(device_id)
            if state is None or state.must_stay_on:
                continue
            if until is None:
                self.overrides.pop(device_id, None)
                state.end_planned(now)
            again = state.woken and not state.off_duty
            if person:
                self._note_wake(state, now, until)
            calls = self._calls_now(state)
            if switch := self._switch_to_turn_on(state):
                # Several devices can hang on one plug: it is turned on once.
                switches.setdefault(switch, []).append(state)
                state.switching = True
            verdict, _ = self._rule_verdict(state, now, local)
            mode = self.modes.of(device_id)
            state.woken_base = mode.off if mode else verdict
            state.woken = True
            state.woken_until = until
            if again:
                # No change of duty to log: only the end of the wake moved.
                self.log_action(state, "wake_changed", state.woken_reason)
            called = calls and not state.switching and self._call(state, state.woken_reason)
            if not state.switching:
                # One that is started over the network needs its boot delay, as one that gets its power does.
                state.powered_at = now if called else None
            if state.entry_id in unloaded and called:
                # Counted anew in the pass that follows.
                unloaded[state.entry_id] |= {"setup_at": None, "by_hand": True}
            elif state.entry_id in unloaded:
                # While its plug is being turned on this is only for a reload of Off Duty in between.
                wait = self._delay(state) if state.switching else 0
                # By hand: it waits for no other device, whatever the wake itself does until then.
                unloaded[state.entry_id] |= {"setup_at": now + timedelta(seconds=wait), "by_hand": True}
        # The end of a wake has to outlive a restart, also when nothing else changed.
        self._save()
        if switches:
            await self._wake_with_power(switches)
        await self.async_evaluate()

    def _note_wake(self, state: DeviceState, now: datetime, until: datetime | None) -> None:
        """Somebody wakes this device: remember when, if its rule is what they have to correct."""
        last = state.wakes.at[-1][0] if state.wakes.at else None
        # Off duty for a mode, a holiday or by hand says nothing about the rule, also when that began a moment ago.
        if state.off_duty and state.by_rule and not state.woken and self.asked(state) is None:
            state.wakes.add(now, until)
            limit_wakes(one.wakes for one in self.devices.values())
        elif state.woken and last and state.since and abs(state.since - last) < timedelta(minutes=1):
            state.wakes.prolong(until)

    def _switch_to_turn_on(self, state: DeviceState) -> str | None:
        """The switch of the rule that a wake of this device has to turn on now, or None."""
        entity = state.rule.get(CONF_WAKE_SWITCH)
        if not entity or state.switching:
            return None
        if state.on_trial and not state.off_duty:
            # A rule on trial does nothing.
            return None
        pending = unloaded_entries(self.hass).get(state.entry_id or "", {}).get("setup_at")
        if pending and self._starting(state, dt_util.utcnow()):
            # A wake did that already, and somebody does not want to wait for the boot delay.
            return None
        value = _state(self.hass, entity)
        if value == "on":
            return None
        if value != "off":
            # Unavailable, or not there: nobody can turn it on now, and it may well be on.
            self.log_action(state, "turn_on_failed", "Its plug does not answer")
            return None
        return entity

    def _calls_now(self, state: DeviceState) -> bool:
        """Whether a wake of this device sends a signal over the network, by itself or once its plug is on."""
        if not state.rule.get(CONF_WAKE_LAN) or state.switching or (state.on_trial and not state.off_duty):
            return False
        pending = unloaded_entries(self.hass).get(state.entry_id or "", {}).get("setup_at")
        # Not again for somebody who only does not want to wait for the boot delay.
        return not (pending and self._starting(state, dt_util.utcnow()))

    def _calls_for(
        self, state: DeviceState, before: str, excepted: bool = False, would: bool = False, early: bool = False
    ) -> bool:
        """Whether a device that comes back by itself is woken over the network: nothing says whether it is on.

        `before` is why it was off duty until now. What was set by hand, a holiday and a planned time say nothing
        about the device when they end, unless they ended because it was seen (`called` is set for that).
        A rule says nothing when it only goes by the clock, a person or another device. One that reads a plug or an
        entity ends when that comes on, and mostly the device with it. `early` is for an early start before an
        exception: what is known ahead says nothing about the device.
        """
        if not state.rule.get(CONF_WAKE_LAN) or state.called or state.paused_off or state.problem or would:
            return False
        if early or before.startswith(_BY_HAND):
            return True
        if excepted:
            count = len(conditions(state.rule))
            found = [e for e, check in zip(exceptions(state.rule), state.checks[count:], strict=False) if not check.off]
        else:
            found = conditions(state.rule)
        return all(condition.get(CONF_RULE) in wake_lan.UNSEEN for condition in found)

    def _call(self, state: DeviceState, reason: str, wait: float = 0) -> bool:
        """Send a device the signal that starts it. False when Home Assistant does not know where to: the log says so.

        Not for a rule of a label or a room: that is meant for the devices that can be started this way.
        """
        state.called = True
        if state.source and not wake_lan.addresses(self.hass, state.device_id):
            return False
        wake_lan.async_call(self.hass, state.device_id, reason, wait)
        return bool(wake_lan.addresses(self.hass, state.device_id))

    @callback
    def called(self, device_id: str, problem: str, reason: str) -> None:
        """A signal was sent to a device, or not. Whether it arrived nobody knows."""
        if (state := self.devices.get(device_id)) is not None and not self._closed:
            self.log_action(state, "signal_failed" if problem else "signal_sent", problem or reason)
            self._save()
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def _wake_with_power(self, switches: dict[str, list[DeviceState]]) -> None:
        """Turn these switches on for the devices that were just woken. Whatever comes of it, the wake goes on."""
        calls = [self.hass.async_create_task(self.power_on(entity), "off_duty wake") for entity in switches]
        every = [state for states in switches.values() for state in states]
        try:
            # On duty now, also in the log. For these devices nothing is set up yet.
            await self.async_evaluate()
            answers = await asyncio.gather(*calls)
        finally:
            for state in every:
                state.switching = False
        unloaded = unloaded_entries(self.hass)
        for states, (problem, powered_at) in zip(switches.values(), answers, strict=True):
            for state in states:
                state.powered_at = powered_at
                self.log_action(state, "turn_on_failed" if problem else "turned_on", problem or state.woken_reason)
                if powered_at and state.rule.get(CONF_WAKE_LAN):
                    self._call(state, state.woken_reason, min(wake_lan.POWER_SECONDS, self._delay(state) / 2))
                if state.entry_id in unloaded and not self._closed:
                    # Counted anew in the pass that follows, from the moment the plug was on.
                    unloaded[state.entry_id]["setup_at"] = None if powered_at else dt_util.utcnow()
        self._save()

    async def power_on(self, entity: str) -> tuple[str, datetime | None]:
        """Turn a switch on and wait until it says so. What went wrong, and from when on its devices have power.

        One that did not say so in time may still have come on: its devices get their boot delay. Only for a
        call that failed is there nothing to wait for. A call that hangs is ended, so it does not turn
        something on much later, when nobody expects that any more.
        """
        came_on = asyncio.Event()

        @callback
        def changed(event: Event[EventStateChangedData]) -> None:
            if (new := event.data["new_state"]) is not None and new.state == "on":
                came_on.set()

        async def turn_on() -> None:
            await self.hass.services.async_call(
                entity.split(".")[0], "turn_on", {ATTR_ENTITY_ID: entity}, blocking=True
            )
            if _state(self.hass, entity) != "on":
                await came_on.wait()

        stop = async_track_state_change_event(self.hass, entity, changed)
        call = self.hass.async_create_task(turn_on(), "off_duty turn on")
        try:
            await asyncio.wait({call}, timeout=WAKE_SWITCH_SECONDS)
            err = call.exception() if call.done() and not call.cancelled() else None
            if _state(self.hass, entity) == "on":
                return "", dt_util.utcnow()
            if err is not None:
                _LOGGER.warning("Could not turn on %s: %s", entity, err)
                return str(err) or "Its plug does not answer", None
            _LOGGER.warning("%s did not report on within %s s", entity, WAKE_SWITCH_SECONDS)
            return "Its plug does not answer", dt_util.utcnow()
        finally:
            stop()
            call.cancel()

    def _starting(self, state: DeviceState, now: datetime) -> float:
        """How many seconds of its boot delay a device has left that a wake gave its power. 0 for any other."""
        if state.powered_at is None:
            return 0
        delay = self._delay(state)
        return min(delay, max(0.0, delay - (now - state.powered_at).total_seconds()))

    async def async_pause(self, until: datetime | None = None) -> None:
        """Stop all unloading, until a moment or until somebody resumes. What is unloaded is set up at once.

        The rules are still worked out, and what was set by hand and a holiday are kept: at the end the
        devices they name go off duty again. Devices that must stay on are watched as always.
        """
        if not self.paused:
            self.paused_since = dt_util.utcnow()
        self.paused, self.paused_until = True, until
        if until is None:
            reason = "Until you resume"
        else:
            reason = f"Until {dt_util.as_local(until).strftime('%H:%M')}"
        self._log_raw(None, self.entry.title, "paused", reason)
        for state in self.devices.values():
            # A start in the middle of its boot delay is cut short: that says nothing about the device.
            state.end_timing()
        self._save()
        await self.async_evaluate()

    async def async_resume(self) -> None:
        """End a pause: the rules, what was set by hand and a holiday are in charge again, at once."""
        if self.paused:
            self._end_pause("By hand")
            self._save()
        await self.async_evaluate()

    def _end_pause(self, reason: str) -> None:
        # The time of the pause does not count against a rule that was not used: it could not be.
        now = dt_util.utcnow()
        for state in self.devices.values():
            if state.rule_since and not state.must_stay_on:
                state.unused_paused += unused.pause_part(self.paused_since, state.used_at or state.rule_since, now)
        self.paused, self.paused_until, self.paused_since = False, None, None
        self._log_raw(None, self.entry.title, "resumed", reason)

    @property
    def paused_count(self) -> int:
        """How many devices would be off duty now, were it not for the pause."""
        return sum(1 for s in self.devices.values() if s.paused_off)

    async def async_start_maintenance(
        self, device_ids: list[str], until: datetime | None = None, until_back: bool = False
    ) -> None:
        """Somebody works on these must-stay-on devices: no alerts and no turning on, until a moment or until done.

        An alert that is open is ended, without the message that the device is back. Called again for a
        device that is worked on already, it moves the end.

        `until_back`: it ends by itself when the device is there again (and its switch is on). Without an
        `until` Off Duty reminds of it once a day all the same.
        """
        now = dt_util.utcnow()
        for device_id in device_ids:
            state = self.devices.get(device_id)
            if state is None or not state.must_stay_on:
                continue
            if state.missing:
                state.missing = False
                # Left out of the alert about a cause as well.
                state.cause = None
                self.alerts.end(state, MISSING, back=False)
                self.hass.bus.async_fire(
                    EVENT_MISSING, {"device_id": state.device_id, "name": state.name, "missing": False}
                )
            if state.switched_off:
                self._end_switched_off(state, back=False)
            if state.battery_low:
                self._end_battery(state, back=False)
            if state.quiet:
                self._end_quiet(state, back=False)
            if state.value_wrong:
                self._end_value(state, back=False)
            # Afterwards the value gets its minutes again.
            state.value_since = None
            if state.stuck:
                self._end_stuck(state, back=False)
            # And its hours: see `_end_maintenance`.
            state.stuck_mark, state.stuck_since, state.stuck_moved = "", None, False
            if state.signal_weak:
                self._end_signal(state, back=False)
            self.signals.read.pop(state.device_id, None)
            # Whoever works on it knows more than a count of tries: afterwards everything starts anew.
            state.answered()
            state.maintenance_since = state.maintenance_since or now
            state.maintenance_until = until
            state.maintenance_until_back = until_back
            state.maintenance_reminded = None
            state.held.clear()
            self.alerts.delete_issue(state.device_id, WORKED_ON)
            self.log_action(state, "maintenance_started", state.maintenance_reason)
        # Has to outlive a restart, also when nothing else changed.
        self._save()
        await self.async_evaluate()

    async def async_end_maintenance(self, device_ids: list[str]) -> None:
        """The work is done: these devices are watched again, from now."""
        now = dt_util.utcnow()
        for device_id in device_ids:
            state = self.devices.get(device_id)
            if state is not None and state.maintenance:
                self._end_maintenance(state, "By hand", now)
        self._save()
        await self.async_evaluate()

    async def async_skip_wait(self, device_ids: list[str]) -> None:
        """Off duty now, for devices whose rule holds but has not held long enough yet."""
        now = dt_util.utcnow()
        for device_id in device_ids:
            state = self.devices.get(device_id)
            if state is not None and state.waiting_until:
                # As if the rule had held all that time. A rule that stops holding starts the count again.
                state.held_since = now - state.wait
        await self.async_evaluate()

    async def async_try_now(self, device_ids: list[str]) -> None:
        """Try at once to start the integration of devices that did not start, without waiting for the next try."""
        now = dt_util.utcnow()
        entries = {s.entry_id for d in device_ids if (s := self.devices.get(d)) is not None and s.try_at}
        for state in self.devices.values():
            if state.try_at and state.entry_id in entries:
                state.try_at = now
                self.order.asked.add(state.entry_id)
        await self.async_evaluate()

    async def async_start_again(self, device_id: str) -> str:
        """Start the integration of a device that did not come back once more, because somebody asked for it.

        The answer says what came of it: `back` (it is there again, or was already), `not_started` (its
        integration did not start: the tries go on as after any start that failed), `no_answer` (it started,
        but the device says nothing yet) or `cannot_start` (nothing was tried: Off Duty never unloads this
        integration, it is disabled, or it runs and has devices that are not Off Duty's to restart).
        """
        state = self.devices.get(device_id)
        if state is None or not state.not_back:
            return "back"
        async with self._lock:
            entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
            if entry is None or entry.disabled_by is not None or state.entry_id in unloaded_entries(self.hass):
                return "cannot_start"
            if self._closed or state.entry_id in busy_entries(self.hass):
                return "cannot_start"
            states = [s for s in self.devices.values() if s.entry_id == entry.entry_id and not s.must_stay_on]
            self.updating.look(dt_util.utcnow())
            if self.updating.holds(entry.entry_id):
                # It is silent because it installs an update: starting its integration again could break that off.
                return "no_answer"
            if entry.state is ConfigEntryState.LOADED and not self._may_restart(entry.entry_id, states):
                return "cannot_start"
            if entry.state is not ConfigEntryState.NOT_LOADED:
                try:
                    # Also ends the wait for Home Assistant's own next try.
                    await async_in_time(
                        self.hass, entry.entry_id, self.hass.config_entries.async_unload(entry.entry_id)
                    )
                except Exception as err:  # noqa: BLE001
                    _LOGGER.warning("Could not set up %s (%s) again: %s", entry.title, entry.domain, err)
            if not await self._start(entry.entry_id):
                return "cannot_start"
            # The first try of a new row: one that fails is tried again as after the boot delay.
            self._tried(entry, states, 1, dt_util.utcnow())
            self._save()
        await self.async_evaluate()
        if not state.not_back:
            return "back"
        return "no_answer" if entry.state is ConfigEntryState.LOADED else "not_started"

    def _may_restart(self, entry_id: str, states: list[DeviceState]) -> bool:
        """Whether an integration that runs has only devices Off Duty may unload: the others would go with it."""
        if any(self._mark_only(s) for s in states):
            return False
        whole = any(s.rule.get(CONF_WHOLE) for s in states)
        ours = {s.device_id for s in states}
        found = devices_of_entry(dr.async_get(self.hass), entry_id, self.devices)
        return all(d.id in ours or (whole and d.id not in self.devices) for d in found)

    async def async_end_trial(self, device_id: str) -> bool:
        """Make the rule of this device real: from now on it unloads. False when it has no rule on trial.

        The rule of a label or a room is made real for all its devices. The options change, so Off Duty
        starts again, and a rule that holds at that moment puts its device off duty at once.
        """
        state = self.devices.get(device_id)
        if state is None or not state.on_trial:
            return False
        options = dict(self.entry.options)
        if state.source is None:
            mine = [state]
            rule = {k: v for k, v in self.watched[device_id].items() if k != CONF_TRIAL_UNTIL}
            options[CONF_DEVICES] = {**self.watched, device_id: rule}
        else:
            mine = [s for s in self.devices.values() if s.source and s.source.key == state.source.key]
            options[CONF_GROUPS] = [
                {k: v for k, v in group.items() if k != CONF_TRIAL_UNTIL}
                if "{}:{}".format(*target(group)) == state.source.key
                else group
                for group in self.groups
            ]
        for member in mine:
            self.log_action(member, "trial_real", "From now on its integration is unloaded")
        self.hass.config_entries.async_update_entry(self.entry, options=saved_conditions.bare_options(options))
        return True

    async def async_asked(self, device_id: str, kind: str, action: str, place: str | None = None) -> str:
        """Do what a button on a notification asked for. Returns what came of it: one of `alerts.ASKED_...`.

        `kind` is the alert the button was under. When that alert is over, nothing is done. Nothing here
        changes a rule: a must-stay-on device stays one, whatever is pressed.
        """
        state = self.devices.get(device_id)
        if kind in REMINDERS:
            return ASKED_CHARGED if self.async_charged(device_id, kind) else ASKED_HANDLED
        if state is None or kind not in SEEN_KINDS or not getattr(state, kind):
            return ASKED_HANDLED
        if action == BUTTON_SEEN:
            # A press on an older alert, or somebody was first: the line in the log is only for one that counts.
            return ASKED_SEEN if self.async_seen([device_id], (kind,), place) else ASKED_HANDLED
        if kind not in KINDS:
            return ASKED_HANDLED
        if action == BUTTON_ON_PURPOSE and not state.must_stay_on:
            # Did not come back, and that is fine: off duty by hand, until somebody wakes it.
            self.log_action(state, "button", "It is off on purpose")
            await self.async_set([device_id], None, False)
            return ASKED_OFF_DUTY
        if not state.must_stay_on:
            return ASKED_HANDLED
        if action == BUTTON_ON_PURPOSE:
            # Not a rule of another kind: that would end the watching for good, from a lock screen.
            self.log_action(state, "button", "It is off on purpose")
            await self.async_start_maintenance([device_id], until_back=True)
            return ASKED_ON_PURPOSE
        if action == BUTTON_WORKING:
            self.log_action(state, "button", "Working on it")
            await self.async_start_maintenance([device_id])
            return ASKED_WORKING
        entity = state.rule.get(CONF_ENTITY)
        if action != BUTTON_TURN_ON or not entity or _state(self.hass, entity) != "off":
            return ASKED_HANDLED
        now = dt_util.utcnow()
        state.turn_ons = [at for at in state.turn_ons if now - at < timedelta(hours=1)]
        if len(state.turn_ons) >= TURN_ON_PER_HOUR:
            # The limit is there because a plug may switch itself off for safety. A press is a try like any other.
            reason = f"Turn on again: not done, {TURN_ON_PER_HOUR} tries in the last hour already"
            self.log_action(state, "button", reason)
            return ASKED_REFUSED
        self.log_action(state, "button", "Turn on again")
        if state.off_since is None:
            state.off_since = now
        state.turn_ons.append(now)
        state.turn_on_fails += 1
        self._save()
        # Awaited, unlike the tries Off Duty makes by itself: nothing else waits for this one, and the answer
        # to the phone must not overtake the message that the switch is on.
        await self._call_turn_on(state, entity)
        await self.async_evaluate()
        return ASKED_ON if _state(self.hass, entity) == "on" else ASKED_STILL_OFF

    async def async_set_switch(self, device_id: str, on: bool) -> None:
        state = self.devices.get(device_id)
        if state is None:
            return
        state.switch_on = on
        state.end_wake()
        await self.async_evaluate()

    def _look_for_updates(self, state: DeviceState) -> bool:
        """Read which updates wait for it now. Of one that must stay on Home Assistant tells that by itself all the time."""
        known = not state.unloaded and not state.must_stay_on
        found = waiting_now(self.hass, [state.device_id, *self.included(state)]) if known else []
        changed, state.updates_now = found != state.updates_now, found
        return changed

    # ------------------------------------------------------------------ read side

    @property
    def off_duty_count(self) -> int:
        return sum(1 for s in self.devices.values() if s.off_duty)

    @property
    def missing_count(self) -> int:
        return sum(1 for s in self.devices.values() if s.missing or s.switched_off)

    def attributes(self, state: DeviceState) -> dict[str, Any]:
        setup_at, waits_for = self.order.shown(state.entry_id)
        return {
            "device_id": state.device_id,
            # Of a rule with several conditions: what the first one looks at.
            "rule": next((condition.get(CONF_RULE) for condition in conditions(state.rule)), None),
            "reason": state.reason or None,
            "since": state.since.isoformat() if state.since else None,
            "unloaded": state.unloaded,
            "note": state.note or None,
            "not_back": state.not_back,
            # On duty only because somebody woke it: its rule, a holiday or something set by hand says off duty.
            "woken": self.held_awake(state),
            # When a wake for a while ends, or None.
            "woken_until": _iso(state.woken_until),
            "included_devices": self.included(state),
            # The label or the room its rule is from ("label:seasonal", "area:guest_room"), or None for its own rule.
            "from": state.source.key if state.source else None,
            # Its rule is on trial: the device is never off duty by its rule, only by hand or for a holiday.
            "trial": state.on_trial,
            # Off Duty is paused, and without that this device would be off duty now.
            "paused": state.paused_off,
            # On duty again, and its integration is set up at this moment: the boot delay. None otherwise. With
            # devices it waits for (by device id) that is the latest moment.
            "setup_at": _iso(setup_at),
            "waits_for": waits_for,
            # The automations Off Duty switched off for this device, and will switch on again.
            "automations_off": self.automations.held_by(state.device_id),
        }

    def included(self, state: DeviceState) -> list[str]:
        """The devices without a rule of their own that follow this one, by device id."""
        if not state.rule.get(CONF_WHOLE):
            return []
        return sorted(d.id for d in siblings(self.hass, state.device_id) if d.id not in self.devices)

    def snapshot(self) -> dict[str, Any]:
        """Everything the panel's Overview and Settings show."""
        return {
            "devices": [self._device_snapshot(s) for s in self.devices.values()],
            "boot_delay": self.boot_delay,
            "missing_minutes": self.missing_minutes,
            "not_back_minutes": self.not_back_minutes,
            "notify": self.alerts.notify,
            "notify_repeat": self.alerts.repeat_hours,
            "notify_targets": targets(self.hass),
            "show_reason": self.show_reason,
            "group_alerts": self.group_alerts,
            "alert_buttons": self.alerts.with_buttons,
            "power_report": self.power_report,
            CONF_HOLIDAY_REPORT: self.holiday_report.enabled,
            CONF_STAGGER: int(self.order.gap.total_seconds()),
            "battery_forecast": self.forecast.enabled,
            "season_check": self.season_check,
            "escalate_to": self.escalation.chosen,
            "escalate_minutes": self.escalation.minutes,
            # The last test alert of each place, and whether somebody pressed a button under it. See sample.py.
            "tests": sample.shown(self.hass, dt_util.utcnow()),
            # Do not disturb: on or off, and its two times of day (local).
            CONF_DND: bool(self.entry.options.get(CONF_DND, False)),
            **dict(zip((CONF_DND_FROM, CONF_DND_TO), disturb.times(self.entry.options), strict=True)),
            # The weekly summary: on or off, its weekday and time of day (local), and when the next one is.
            "summary": self.summary.enabled,
            "summary_day": self.summary.day,
            "summary_time": self.summary.time,
            "summary_next": _iso(self.summary.due_at),
            # The alerts that stand for several must-stay-on devices, each with the cause they share.
            "causes": [self._cause_snapshot(group) for group in self.causes.values()],
            "never_unload": sorted(NEVER_UNLOAD - {DOMAIN}),
            "week": self._week(),
            "figures": self._figures(),
            "energy": self.energy.snapshot(),
            "log_size": LOG_SIZE,
            # The users who may look at the panel without being an administrator. See access.py.
            "readers": readers(self.hass),
            # Whether the actions and switches are for administrators only.
            "admins_control": admins_control(self.hass),
            # And whether others ask for a wake. As it is saved: it only counts together with the one before it.
            "ask_to_wake": bool(self.entry.options.get(CONF_ASK_TO_WAKE, False)),
            # True until somebody saw the first time guide: the panel opens it by itself.
            "guide": not self.guide_seen,
            "suggestions": self.scanner.snapshot(),
            "groups": [self._group_snapshot(group) for group in self.groups],
            # The conditions that are kept with a name for several rules. For administrators only.
            CONF_SAVED_CONDITIONS: saved_conditions.saved(self.entry.options),
            "pause": {
                "on": self.paused,
                "until": _iso(self.paused_until),
                "count": self.paused_count,
                "entity": er.async_get(self.hass).async_get_entity_id(
                    "switch", DOMAIN, f"{self.entry.entry_id}_paused"
                ),
            },
            "holiday": {
                "devices": self.on_holiday,
                "until": next((self.overrides[d]["until"] for d in self.on_holiday), None),
                "chosen": self.holiday_devices,
            },
            "modes": self._modes(),
            # Holiday mode by itself: its settings, and what started the holiday that runs.
            "holiday_auto": self.holiday.snapshot(),
            # Where public holidays come from, and what that says of today. For administrators only.
            "public_holidays": self.public_holidays.snapshot(),
            # The sensor that says whether the internet is there, and what it says. For administrators only.
            "internet": {"entity": self.internet, "up": self.internet_up},
            # The outside watchdog: the host it calls and what came of it. For administrators only.
            "watchdog": self.watchdog.shown(),
            # The other houses: how each is reached and what it says. For administrators only, or two houses that show
            # each other would send it round and round.
            "houses": self.houses.shown(),
        }

    def _cause_snapshot(self, group: Group) -> dict[str, Any]:
        members = [self.devices[d] for d in group.members if d in self.devices]
        since = [s.unavailable_since for s in members if s.unavailable_since and not s.maintenance]
        return {
            "key": group.cause.key,
            "kind": group.cause.kind,
            # Of a hub or an integration. Empty for "everything".
            "name": group.cause.name,
            "since": _iso(min(since)) if since else None,
            # Of a hub: how many devices behind it are unavailable, watched or not.
            "behind": group.behind,
            # Every device the alert named. The panel shows those that still need attention.
            "devices": [s.device_id for s in members],
            # The cause is back, and its devices get a while to follow.
            "back": group.over_at is not None,
            # Since when somebody is on it, or None.
            "seen": _iso(group.seen_at),
        }

    def _from(self, source: Source | None) -> dict[str, str] | None:
        """The label or the room a rule is from, with the name it has now."""
        if source is None:
            return None
        name = name_of(self.hass, source.kind, source.id) or source.name
        return {"kind": source.kind, "id": source.id, "name": name}

    def _group_snapshot(self, group: dict) -> dict[str, Any]:
        """A rule for a label or a room. Its name is None when the label or the room was deleted."""
        kind, group_id = target(group)
        key = f"{kind}:{group_id}"
        return {
            "kind": kind,
            "id": group_id,
            "name": name_of(self.hass, kind, group_id),
            "rule": rule_of(group),
            # What is wrong with what the rule reads. Shown here once, not on each of its devices.
            "health": [problem.shown() for problem in self.group_health(key)],
            "devices": [s.device_id for s in self.devices.values() if s.source and s.source.key == key],
            "earlier": self.history.earlier(key),
        }

    def _device_snapshot(self, state: DeviceState) -> dict[str, Any]:
        pending, waits_for = self.order.shown(state.entry_id)
        return {
            "id": state.device_id,
            "name": state.name,
            "rule": state.rule,
            "integration": self.integration(state.device_id)[0],
            "off_duty": state.off_duty,
            "by_hand": self.by_hand(state) is not None,
            # The mode that decides for it, by its id, unless something set by hand goes before that. Or None.
            "mode": mode.id if (mode := self.modes.of(state.device_id)) and not self.by_hand(state) else None,
            # The off duty times that are planned once, also the one that is going on.
            "planned": [one.shown() for one in state.planned],
            # Still held awake against its rule, not just woken once.
            "woken": self.held_awake(state),
            "woken_until": _iso(state.woken_until) if self.held_awake(state) else None,
            "reason": state.reason,
            "since": _iso(state.since),
            # Its rule holds, but not long enough yet: since when, until when, and what the rule says.
            "held_since": _iso(state.held_since) if state.waiting_until else None,
            "waiting_until": _iso(state.waiting_until),
            "waiting_reason": state.waiting_reason,
            "unloaded": state.unloaded,
            "setup_at": _iso(pending),
            # That is the latest moment: it is set up as soon as the device answers. Never where it is asked.
            "waits_answer": self.waits_answer(state),
            # The devices that have to be back first. With any, that is the latest moment too.
            "waits_for": waits_for,
            # The app its rule stops. For administrators only.
            "app": self.apps.shown(state),
            # A wake starts it over the network: its rule says so, and there is somewhere to send it.
            "wake_lan": bool(state.rule.get(CONF_WAKE_LAN) and wake_lan.addresses(self.hass, state.device_id)),
            # Its integration did not start: the tries so far, of how many, and when the next one is. Without a
            # next one Home Assistant is trying again by itself.
            "tries": state.tries,
            "tries_of": self._tries_of(state) if state.tries else None,
            "try_at": _iso(state.try_at),
            "note": state.note,
            "problem": state.problem,
            # Everything that is wrong with its rule: which condition, which entity, since when. See rule_health.py.
            "health": [problem.shown() for problem in state.health],
            "from": self._from(state.source),
            "missing": state.missing,
            "unavailable_since": _iso(state.unavailable_since),
            "switched_off": state.switched_off,
            "off_since": _iso(state.off_since),
            # The integration of its switch is being reloaded, because turning the switch on failed.
            "reloading": state.reloading,
            "not_back": state.not_back,
            "expected_since": _iso(state.expected_since),
            # Somebody is working on it: since when, until when (None: until done), and whether Off Duty has
            # reminded of it. None for a device that is watched.
            "maintenance": (
                {
                    "since": _iso(state.maintenance_since),
                    "until": _iso(state.maintenance_until),
                    "reminded": state.maintenance_reminded is not None,
                    "until_back": state.maintenance_until_back,
                }
                if state.maintenance
                else None
            ),
            # How its last starts went, and the boot delay they ask for. None before the first one.
            "boot": self._boot(state),
            # The boot delay it uses when that follows the starts by itself. None for any other rule.
            "boot_auto": self._boot_auto(state),
            # The whole days it was off duty since its battery was charged, and whether it is time to do that again.
            # None for a rule that does not remind of it.
            "charge": _reminder(state, CHARGE),
            # The same since somebody ran it.
            "exercise": _reminder(state, EXERCISE),
            # Its rule is on trial: until when, and what it would have done so far. None for a rule that is real.
            "trial": state.trial.shown(state.rule, dt_util.utcnow()) if state.on_trial else None,
            # Off Duty is paused: without that the device would be off duty now, and why.
            "paused_off": state.paused_off,
            "paused_reason": state.paused_reason,
            # The automations Off Duty switched off for it, and will switch on again.
            "automations_off": self.automations.held_by(state.device_id),
            # Of a must-stay-on device that is there: its battery is low (and the level, None when only a sensor
            # that says "low" tells), or it sent nothing for hours (and when it last did).
            "battery_low": state.battery_low,
            "battery": state.battery,
            "quiet": state.quiet,
            "last_heard": _iso(state.last_heard),
            # Its open alerts somebody is on, by kind, and since when. Not who.
            "seen": {kind: _iso(at) for kind, at in state.seen.items()},
            # Or a value it reports is past its limit: the number, and since when.
            "value_wrong": state.value_wrong,
            "value": state.value if state.value_wrong else None,
            "value_since": _iso(state.value_since) if state.value_wrong else None,
            # Or an entity has said the same for too long, and since when. Never what it says.
            "stuck": state.stuck,
            "stuck_since": _iso(state.stuck_since) if state.stuck else None,
            # Or its signal got much weaker: what it is now, what it was, and where the device dropped out before.
            "signal_weak": state.signal_weak,
            "signal": self.signal_shown(state),
            # Of a must-stay-on device: the share of the last 30 days it was there, and each of those days.
            "uptime": state.uptime.figures if state.must_stay_on else None,
            # How many outages it had, and the notes on the one that goes on and the last one before it. The panel
            # asks for all of them. PRIVATE: see diary.py. None for a device that never had to stay on.
            "diary": state.diary.brief() if state.must_stay_on or state.diary.outages else None,
            # Its rule was not used for a long time, and is suggested for a look. None for every other device.
            "unused": self._unused(state, dt_util.utcnow()),
            # People wake it again and again at the same hour: a rule that fits better, and when. For administrators.
            "better": self._better(state, dt_util.utcnow()),
            # Somebody sets it off duty for the same season every year: a rule with dates, and which seasons those were.
            # For administrators. See seasonal.py.
            "season": self._season(state, dt_util.utcnow()),
            # What it feeds may stop while it goes on: an alert about its power. For administrators. See power_check.py.
            "power_check": self._check(state),
            # Off duty for half a year without a break: does anybody still have it? None for every other device.
            "forgotten": self._forgotten(state, dt_util.utcnow()),
            # Comes back from a season within days, and something needs a look first: when, and what. For administrators.
            "season_start": self._season_shown(state, dt_util.utcnow()),
            # A visit at night found that its login has expired. Not when the row about its season says so.
            "sign_in": self.visits.expired(state) and not self._season_login(state, dt_util.utcnow()),
            # The versions that waited for it at the last look, while it is unloaded, and when that was. See visits.py.
            "updates": state.visited.updates if state.off_duty and state.unloaded else [],
            "updates_at": _iso(state.visited.looked) if state.off_duty and state.unloaded else None,
            # The updates that wait now, each with its entity: only while its integration runs. See update_guard.py.
            "updates_now": state.updates_now,
            # A user asked an administrator to wake it: who, and since when. PRIVATE: see asking.py.
            "asked": self.asking.shown(state.device_id),
            # Lent out: to whom, since when, and when it should be back. PRIVATE: see loans.py.
            "lent": loans.shown(self.overrides.get(state.device_id)),
            # The NFC tags that do something for it: what, and the name of each, never its id. PRIVATE: see tags.py.
            "tags": [] if state.must_stay_on else tags.shown(self.hass, self._tags.get(state.device_id, [])),
            # How many earlier versions of its own rule there are. The panel asks for them. PRIVATE: see versions.py.
            "earlier": 0 if state.source else self.history.earlier(state.device_id),
        }

    def _season_login(self, state: DeviceState, now: datetime) -> bool:
        return any(one["key"] == season_start.LOGIN for one in self._season_look(state, now))

    def _season_shown(self, state: DeviceState, now: datetime) -> dict[str, Any] | None:
        if state.must_stay_on or not (found := self._season_look(state, now)):
            return None
        return {"back": _iso(state.season_start.back), "look": found}

    def _unused(self, state: DeviceState, now: datetime, kept: bool = False) -> dict[str, Any] | None:
        """What to say about a rule that was not used for 60 days (a year with dates in it). See unused.py.

        Only for a device with a rule of its own that is on duty and whose rule does not hold right now.
        With `kept`: also when somebody said "keep it" less than that long ago.
        """
        if not self.scanner.enabled or state.source is not None or not unused.judged(state.rule):
            return None
        if state.off_duty or state.paused_off or state.held_since is not None or state.rule_since is None:
            return None
        if state.health:
            # A rule that cannot work is not used, and is pointed out as broken: once is enough.
            return None
        if state.forgotten.just_asked(now) and not kept:
            # Somebody was asked about this device less than a week ago.
            return None
        need = timedelta(days=unused.days_needed(state.rule))
        start = state.used_at or state.rule_since

        def rested(since: datetime, paused: float) -> bool:
            paused += unused.pause_part(self.paused_since if self.paused else None, since, now)
            return unused.idle(since, now, paused) >= need

        if not rested(start, state.unused_paused):
            return None
        at = state.unused_kept_at
        if at and not kept and not rested(at, state.unused_paused - state.unused_kept_paused):
            return None
        plug = unused.only_plug(state.rule)
        entity = plug.get(CONF_ENTITY) if plug else None
        return {
            "days": (now - start).days,
            # "Last used N days ago", or never on record: then `known` says whether the N days are all the
            # time it has had the rule (False: the rule is older than what Off Duty has kept).
            "used": state.used_at is not None,
            "known": state.rule_since_known,
            "need": need.days,
            # Why, when that can be said for sure: a rule that is only "its plug is off", whose plug is on
            # and was never seen off in that time.
            "plug": entity if entity and not state.unused_held and _state(self.hass, entity) == "on" else None,
        }

    @property
    def unused_kept(self) -> int:
        """How many rules would be suggested for a look, had somebody not said "keep it"."""
        now = dt_util.utcnow()
        return sum(
            1
            for s in self.devices.values()
            if s.unused_kept_at and self._unused(s, now) is None and self._unused(s, now, kept=True)
        )

    def keep_unused(self, device_id: str) -> None:
        """Keep the rule of this device: suggest it again only after as many unused days again."""
        state = self.devices.get(device_id)
        now = dt_util.utcnow()
        if state and self._unused(state, now):
            state.unused_kept_at, state.unused_kept_paused = now, state.unused_paused
            self._suggestions_changed()

    def forget_unused_kept(self) -> None:
        for state in self.devices.values():
            state.unused_kept_at, state.unused_kept_paused = None, 0.0

    def _better(self, state: DeviceState, now: datetime, ignored: bool = False) -> dict[str, Any] | None:
        """A rule that fits better than the one people wake this device from again and again. See better_rule.py.

        With `ignored`: also when somebody did not want to hear of it.
        """
        if not self.scanner.enabled or state.must_stay_on or state.on_trial or state.health:
            return None
        if len(state.wakes.at) < NEEDED or (state.wakes.ignored and not ignored):
            return None

        def sun() -> SunEvents:
            sunny = any(condition[CONF_RULE] == RULE_SUN_DOWN for condition in everything(state.rule))
            return sun_events(self.hass, now, 3, KEEP.days + 3) if sunny else ([], [])

        early = 0 if state.mark_only else self._delay(state)
        zone = dt_util.get_default_time_zone()
        return state.wakes.better(state.rule, now, zone, sun, self.public_holidays.days, early)

    @property
    def better_ignored(self) -> int:
        """How many devices have a better rule that somebody ignored."""
        now = dt_util.utcnow()
        return sum(1 for s in self.devices.values() if s.wakes.ignored and self._better(s, now, ignored=True))

    def ignore_better(self, device_id: str) -> None:
        """Do not offer another rule for this device again, as long as it has the one it has now."""
        state = self.devices.get(device_id)
        if state and self._better(state, dt_util.utcnow()):
            state.wakes.ignored = True
            self._suggestions_changed()

    def forget_better_ignored(self) -> None:
        for state in self.devices.values():
            state.wakes.ignored = False

    def _season(self, state: DeviceState, now: datetime, ignored: bool = False) -> dict[str, Any] | None:
        """A rule with dates for a device somebody sets off duty for the same season every year. See seasonal.py.

        With `ignored`: also when somebody did not want to hear of it.
        """
        if not self.scanner.enabled or state.must_stay_on or state.on_trial or state.health:
            return None
        if (state.device_id in self.scanner.ignored_seasons) != ignored or not seasons.fits(state.rule):
            return None
        override = self.overrides.get(state.device_id)
        if (override is None) == state.off_duty:
            # Its rule has it off duty, or a mode or a planned time. Or it was woken while it is set off duty.
            return None
        if override and (override.get("holiday") or loans.loan(override)):
            return None
        if override is None and state.rule.get(CONF_RULE) != RULE_MANUAL:
            return None
        today = dt_util.as_local(now).date().toordinal()
        key = today, override is None
        if (known := self._habits.get(state.device_id)) is None or known[0] != key:
            found = seasons.habit(seasons.counted(self.daily.days(state.device_id)), today, back=override is None)
            zone = dt_util.get_default_time_zone()
            known = key, found and seasons.with_chart(found, now.timestamp(), zone)
            self._habits[state.device_id] = known
        found = known[1]
        return found and {**found, "rule": seasons.with_dates(state.rule, found["start"], found["end"])}

    @property
    def season_ignored(self) -> int:
        """How many devices would be offered a rule with dates, had somebody not ignored that."""
        now = dt_util.utcnow()
        return sum(1 for s in self.devices.values() if self._season(s, now, ignored=True))

    def ignore_season(self, device_id: str) -> None:
        """Do not offer a rule with dates for this device again."""
        state = self.devices.get(device_id)
        if state and self._season(state, dt_util.utcnow()):
            self.scanner.ignored_seasons.add(device_id)
            self._suggestions_changed()

    def _check(self, state: DeviceState, ignored: bool = False) -> dict[str, Any] | None:
        """An alert for when what a device that must stay on feeds draws no power any more. See power_check.py.

        With `ignored`: also when somebody did not want to hear of it.
        """
        rule = self.watched.get(state.device_id)
        found = self.scanner.checks.get(state.device_id)
        if not self.scanner.enabled or not state.must_stay_on or rule is None or found is None:
            return None
        if (state.device_id in self.scanner.ignored_checks) != ignored or not power_check.fits(rule):
            return None
        # The day of the look is not today: it can be removed since.
        if self.hass.states.get(found["entity"]) is None:
            return None
        return power_check.suggestion(found, rule)

    @property
    def check_ignored(self) -> int:
        """How many devices would be offered an alert about their power, had somebody not ignored that."""
        return sum(1 for state in self.devices.values() if self._check(state, ignored=True))

    def ignore_check(self, device_id: str) -> None:
        """Do not offer an alert about the power of this device again."""
        state = self.devices.get(device_id)
        if state and self._check(state):
            self.scanner.ignored_checks.add(device_id)
            self._suggestions_changed()

    def _boot(self, state: DeviceState) -> dict[str, Any] | None:
        """What the last starts of a device say about its boot delay. See boot.py.

        `card` is for the overview: the first try failed 3 times in a row, the device has a rule of its own
        (a label or a room has one boot delay for all its devices) and nobody ignored the suggestion.
        """
        if state.must_stay_on or state.mark_only:
            # Nothing is set up for it, so no boot delay is too short.
            return None
        if (found := boot.learned(state.starts, self._delay(state))) is None:
            return None
        hidden = self._boot_hidden(state, found)
        found["ignored"] = hidden
        if _learns(state.rule):
            # Nothing to press: it follows by itself, within a day.
            found |= {"suggest": None, "failing": False}
        found["card"] = found["failing"] and state.source is None and not hidden and self.scanner.enabled
        return found

    def _boot_auto(self, state: DeviceState) -> dict[str, Any] | None:
        """The boot delay of a rule that lets it follow the starts: the seconds now, what it began with, and since when."""
        if state.must_stay_on or not _learns(state.rule):
            return None
        delay, begin = self._delay(state), int(state.rule.get(CONF_BOOT_DELAY, self.boot_delay))
        return {"seconds": delay, "start": begin, "at": _iso(state.boot_learned_at) if delay != begin else None}

    def _boot_hidden(self, state: DeviceState, found: dict[str, Any] | None = None) -> bool:
        """Somebody ignored the boot delay that is suggested for this device. A longer one is suggested again."""
        if found is None:
            found = boot.learned(state.starts, self._delay(state)) or {}
        return bool(found.get("suggest")) and state.boot_ignored >= found["suggest"]

    @property
    def boot_ignored(self) -> int:
        """How many devices have a suggested boot delay that somebody ignored."""
        return sum(1 for s in self.devices.values() if not s.must_stay_on and self._boot_hidden(s))

    def ignore_boot(self, device_id: str) -> None:
        """Do not show the suggested boot delay of this device in the overview again."""
        state = self.devices.get(device_id)
        found = boot.learned(state.starts, self._delay(state)) if state and not state.must_stay_on else None
        if found and found["suggest"]:
            state.boot_ignored = found["suggest"]
            self._suggestions_changed()

    def forget_boot_ignored(self) -> None:
        for state in self.devices.values():
            state.boot_ignored = 0

    def _tries_of(self, state: DeviceState) -> int:
        """How many tries the integration of this device gets: the most that one of its devices asks for."""
        same = [s for s in self.devices.values() if s.entry_id == state.entry_id and not s.must_stay_on]
        return max(tries_of(s.rule) for s in [state, *same])

    def held_awake(self, state: DeviceState) -> bool:
        """Woken, and its rule, a holiday or something set by hand would have it off duty."""
        if not state.woken:
            return False
        if state.woken_until is not None and self.by_hand(state) is not None:
            return True
        return mode.off if (mode := self.modes.of(state.device_id)) else state.verdict[0]

    def _figures(self) -> dict[str, Any]:
        """The figures at the top of the overview that the lists of devices do not give.

        `tries` is an estimate, see figures.py. The rest is counted: how often in the last 7 days a device
        went off duty and its integration was unloaded, and how many of those were set up again. That is
        the count of the weekly summary, so the two say the same. `since` is there while that count is
        younger than 7 days.
        """
        now = dt_util.utcnow()
        going_on = [info.get("since") for info in unloaded_entries(self.hass).values()]
        return {"tries": self.figures.today(going_on, now), **self.summary.week(now)}

    def _week(self) -> dict[str, Any]:
        """What was done in the last 7 days, or since the oldest line of a full log."""
        start = (dt_util.utcnow() - timedelta(days=7)).isoformat()
        # What is unloaded again after a restart is no change: the overview and the weekly summary leave it out too.
        pairs = [pair for pair in zip(self.log, unloaded_again(self.log), strict=True) if pair[0]["at"] >= start]
        lines = [line for line, _ in pairs]
        actions = [line["action"] for line, again in pairs if not again]
        return {
            "unloaded": actions.count("unloaded"),
            "set_up": actions.count("set_up"),
            "failed": actions.count("unload_failed") + actions.count("set_up_failed"),
            "cut_at": lines[0]["at"] if len(lines) == LOG_SIZE else None,
        }

    def integration(self, device_id: str) -> tuple[str, ConfigEntry | None]:
        device = dr.async_get(self.hass).async_get(device_id)
        entry = self.hass.config_entries.async_get_entry(device.config_entry_id) if device else None
        if entry is None:
            return "", None
        try:
            return async_get_loaded_integration(self.hass, entry.domain).name, entry
        except IntegrationNotLoaded:
            return entry.domain, entry

    async def async_pings(self, device_id: str, hosts: list[str]) -> dict[str, dict[str, Any]]:
        """Whether these hosts answer now, for the rule editor. `since` is from when on that counts for this device."""
        state = self.devices.get(device_id)
        waits = (
            dict(zip((c.get(CONF_HOST) for c in everything(state.rule)), state.checks, strict=True)) if state else {}
        )
        found: dict[str, dict[str, Any]] = {}
        for host in hosts:
            answer = await self.pings.async_ask(host)
            # The wait of the device's own rule went on through reloads; the ping only knows this run.
            since = waits[host].track.below_since if host in waits else None
            found[host] = {
                "answers": answer.answers,
                "problem": "" if answer.answers is not None else answer.problem,
                "since": _iso(since or answer.since),
            }
        return found

    def device_info(self, device_id: str) -> dict[str, Any]:
        """Whether Off Duty could unload this device's integration, for the rule editor."""
        name, entry = self.integration(device_id)
        rules = {device_id, *self.devices}
        count = len(devices_of_entry(dr.async_get(self.hass), entry.entry_id, rules)) if entry else 0
        judged = sorted(e.entity_id for e in telling_entities(self.hass, device_id))
        every = (e for e in device_entities(er.async_get(self.hass), device_id) if e.disabled_by is None)
        return {
            # The entities that tell whether the device is there, and those in use that do not count because
            # something else added them to it. The editor shows both, so nobody has to guess what is judged.
            "judged": judged,
            "not_judged": sorted(e.entity_id for e in every if e.entity_id not in judged),
            "integration": name,
            "title": self.names.original(entry) if entry else "",
            "devices": count,
            "others": sorted(
                (device_name(d) for d in siblings(self.hass, device_id) if d.id not in self.devices), key=str.casefold
            ),
            "never_unloaded": entry is None or entry.domain in NEVER_UNLOAD,
            # The same device through another integration, when that one has no rule. See twins.py.
            "twins": [
                {
                    "id": twin.id,
                    "name": device_name(twin),
                    "integration": self.integration(twin.id)[0],
                    "ignored": twin.id in self.scanner.ignored,
                }
                for twin in twins_of(self.hass, device_id)
                if twin.id not in self.rules and not self.follows_a_rule(twin)
            ],
            # What is known about this kind of device, each with its source. See known_devices.py.
            "known": hints(self.hass, device_id, self._rules),
            # The watched devices that can be back before this one starts.
            "can_be_first": can_be_first(self.hass, self._rules, device_id),
            # Filled in when somebody chooses the no_answer rule. None: Home Assistant does not know it.
            "host": find_host(self.hass, device_id),
            # Whether it can be woken over the network. The address itself stays here.
            "wake_lan": bool(wake_lan.addresses(self.hass, device_id)),
            # Whether its integration can run for a minute at night, and what is in the way. See visits.py.
            "visits": self.visits.about(device_id),
            # The rooms with a sensor that says whether somebody is there, for the room rule.
            "rooms": room_choices(self.hass, device_id),
            # The devices it can wait for, for the rule about an access point.
            "reached": reached_choices(self.hass, self._rules, device_id),
            # A router that sees it: one of the ways to tell that it is off, in the editor's help.
            "tracker": find_tracker(self.hass, device_id),
            # For the two warnings of a must-stay-on device: its battery now (None: it has no battery sensor),
            # and when it last sent something (None: that cannot be told).
            "battery": self._battery_now(device_id),
            "last_heard": _iso(last_heard(self.hass, device_id, dt_util.utcnow())),
            # Why that cannot be told for this device, as a key, or None.
            "quiet_problem": quiet_problem(self.hass, device_id),
            # The sensors whose signal can be watched, and why there are none, as a key, or None.
            "signal": {
                "sensors": [entity.entity_id for entity in signal_sensors(self.hass, device_id)],
                "problem": signal_problem(self.hass, device_id),
            },
            # Every automation, for "also switch off": the ones that use this device come first in the editor.
            "automations": automation_choices(self.hass, device_id),
            # The panel cannot work these out: it shows when a sun rule with offsets starts and ends.
            "sun": dict(
                zip(
                    ("sunsets", "sunrises"),
                    ([at.isoformat() for at in times] for times in self.sun_times.events(dt_util.utcnow())),
                    strict=True,
                )
            ),
        }

    def _battery_now(self, device_id: str) -> dict[str, Any] | None:
        read = battery(self.hass, device_id)
        return {"level": read.level, "low": read.low} if read.found else None

    # ------------------------------------------------------------------ log and storage

    def log_action(self, state: DeviceState, action: str, reason: str) -> None:
        self._log_raw(state.device_id, state.name, action, reason)

    def log_app(self, states: Iterable[DeviceState], action: str, reason: str) -> None:
        """A line about an app for each device whose rule names it. Without one (any more) it is about none."""
        about = [(state.device_id, state.name) for state in states]
        for device_id, name in about or [(None, self.entry.title)]:
            self._log_raw(device_id, name, action, reason)

    def _log_raw(self, device_id: str | None, name: str, action: str, reason: str, private: bool = False) -> None:
        now = dt_util.utcnow()
        self.summary.note(device_id, name, action, now)
        self.log.append(
            {
                "at": now.isoformat(),
                "device_id": device_id,
                "name": name,
                "action": action,
                "reason": reason,
                # Its reason is for administrators only: see access.py.
                **({PRIVATE: True} if private else {}),
            }
        )
        del self.log[:-LOG_SIZE]

    def log_holiday(self, action: str, reason: str) -> None:
        """A line about holiday mode starting or ending by itself, which is about no one device."""
        self._log_raw(None, self.entry.title, action, reason)

    def log_summary(self, action: str, reason: str) -> None:
        """A line about the weekly summary, which is about no device."""
        self._log_raw(None, self.entry.title, action, reason)

    def _log_updates(self) -> None:
        """One line for each update of the stored data or the rules that an update of Off Duty brought."""
        done = updates(self.hass)
        count = len(self.watched) + len(self.groups)
        for update in done:
            old, new = update["old"], update["new"]
            if update["what"] == OPTIONS:
                reason = f"Rules and settings from version {old} to {new} · {count} rules kept, a copy of the old ones is saved"
            else:
                reason = f"From version {old} to {new} · {count} rules kept, a copy of the old file is saved"
            self._log_raw(None, self.entry.title, "data_updated", reason)
        if done:
            done.clear()
            self._save()

    @callback
    def async_guide_seen(self) -> None:
        """The first time guide was closed, finished or not. It does not open by itself again."""
        if not self.guide_seen:
            self.guide_seen = True
            self._suggestions_changed()

    @callback
    def _suggestions_changed(self) -> None:
        self._save()
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def save_soon(self) -> None:
        """For a part that keeps something of its own and has nothing to show for it."""
        self._save()

    def _save(self) -> None:
        if self._closed:
            # What it knew was written when it stopped. Written again, it would undo what came after.
            return
        self._store.async_delay_save(self._data, 2)

    async def _save_now(self) -> None:
        await self._store.async_save(self._data())

    @callback
    def bring_back(
        self, states: dict[str, dict[str, Any]], overrides: dict[str, dict[str, Any]], switches: dict[str, bool]
    ) -> None:
        """Hand over what Off Duty knew about the devices of a deleted rule, just before the rule is put back.

        This manager does not watch them, or watches them by another rule. It only writes these to the store
        when it stops, and the manager of the reload that follows carries on from there.

        Work on a device that must stay on now is as it is now, never as the copy has it: it may have been
        started since, and then somebody has their hands in the device. So is what is planned once for a device
        that is watched now: somebody may have planned something since, or taken it back. The outages of both are
        kept, and of one that both have, the note it has now.
        """
        for device_id, state in self.devices.items():
            if device_id in states:
                both = merged_diary(states[device_id].get("diary"), state.diary)
                states[device_id] = {**states[device_id], "diary": both.saved()}
            if device_id in states and not state.must_stay_on:
                rest = {key: value for key, value in states[device_id].items() if key != "planned_off"}
                planned = [one.saved() for one in state.planned]
                states[device_id] = rest | ({"planned_off": planned} if planned else {})
            if device_id in states and state.must_stay_on:
                work = state.saved().get("maintenance")
                rest = {key: value for key, value in states[device_id].items() if key != "maintenance"}
                states[device_id] = rest | ({"maintenance": work} if work else {})
        self._returning = {"states": states, "overrides": overrides, "switches": switches}

    @callback
    def device_replaced(self, old: str, new: str, known: dict[str, Any]) -> None:
        """Hand over what is known about `old` to the device that takes its place, just before the rules change.

        As for an undo: this manager only writes it, and the one of the reload that follows carries on. See replace.py.
        """
        self.log = [{**line, "device_id": new} if line.get("device_id") == old else line for line in self.log]
        if self.holiday_devices:
            self.holiday_devices = list(dict.fromkeys(new if one == old else one for one in self.holiday_devices))
        self.overrides.pop(old, None)
        self._returning = {"states": {new: known}, "overrides": {}, "switches": {}}

    @callback
    def log_replaced(self, new: str, name: str, before: str) -> None:
        self._log_raw(new, name, "rule_updated", f"It took the place of {before}")

    @callback
    def _data(self) -> dict[str, Any]:
        return {
            "log": self.log,
            "overrides": {**self.overrides, **self._returning["overrides"]},
            "holiday_devices": self.holiday_devices,
            "guide_seen": self.guide_seen,
            "pause": {"until": _iso(self.paused_until), "since": _iso(self.paused_since)} if self.paused else None,
            "suggestions": self.scanner.saved(),
            "failing": self.failing.saved(),
            "new_devices": self.new_devices.saved(),
            **({"noisy": noisy} if (noisy := self.noisy.saved()) else {}),
            "summary": self.summary.saved(),
            "holiday_auto": self.holiday.saved(),
            "holiday_report": self.holiday_report.saved(),
            **({"modes": on} if (on := self.modes.saved()) else {}),
            **({"apps": apps} if (apps := self.apps.saved()) else {}),
            **({"modes_auto": auto} if (auto := self.auto_modes.saved()) else {}),
            **({"houses": stopped} if (stopped := self.houses.saved()) else {}),
            "public_holidays": self.public_holidays.saved(),
            "held": self.alerts.saved(),
            "power": self.power.saved(self),
            "figures": self.figures.saved(),
            "energy": self.energy.saved(),
            "forecast": self.forecast.saved(),
            "names": self.names.added,
            "pings": self.pings.addresses,
            "automations": self.automations.saved(),
            "inputs": {entity_id: _iso(at) for entity_id, at in self.unseen_since.items()},
            "gone": {entity_id: _iso(at) for entity_id, at in self.gone_since.items()},
            "causes": {key: group.saved() for key, group in self.causes.items()},
            "states": {**{k: s.saved() for k, s in self.devices.items()}, **self._returning["states"]},
            "switches": {
                **{k: s.switch_on for k, s in self.devices.items() if s.rule.get(CONF_RULE) == RULE_SWITCH},
                **self._returning["switches"],
            },
        }


def _kind(state: DeviceState) -> int:
    """What a device is now, in the words of the timeline: as its two sensors say it."""
    if state.off_duty or state.maintenance:
        return OFF
    return BAD if state.missing or state.switched_off else ON


def wake_end(now: datetime, minutes: int | None, at: time | None) -> datetime | None:
    """The moment a wake ends: after some minutes, or the next time the clock at home shows `at`. In UTC."""
    if minutes is not None:
        return now + timedelta(minutes=minutes)
    if at is None:
        return None
    local = dt_util.as_local(now)
    for days in (0, 1):
        # From the clock at home of that day: the day the clocks change has 23 or 25 hours.
        end = dt_util.as_utc(datetime.combine(local.date() + timedelta(days=days), at, tzinfo=local.tzinfo))
        if end > now:
            return end
    return now + timedelta(days=1)


def _planned_until(end: datetime) -> str:
    """By the clock where Home Assistant is, as every reason with a time in it."""
    return f"Planned until {dt_util.as_local(end).strftime('%Y-%m-%d, %H:%M')}"


def _planned_span(one: PlannedOff) -> str:
    start, end = dt_util.as_local(one.start), dt_util.as_local(one.end)
    return f"From {start.strftime('%Y-%m-%d, %H:%M')} until {end.strftime('%Y-%m-%d, %H:%M')}"


# What the log says of a switch or a signal for an event. Not which one: its name is private.
FOR_AN_EVENT = "For an event in the calendar"
# How the reason of a device begins that is off duty whatever its rule says.
_BY_MODE = "The mode "
_BY_HAND = ("Set by hand", "On holiday", "Planned until", _BY_MODE)


def _override_reason(override: dict[str, Any]) -> str:
    if until := override.get("planned"):
        return _planned_until(_parse(until))
    who = "On holiday" if override.get("holiday") else "Set by hand"
    if override.get("until"):
        return f"{who} until {override['until']}"
    return f"{who} until it is seen again" if override.get("until_seen") else who


def _stuck(problem: Problem) -> bool:
    """Whether the condition this problem is about has an answer that cannot change."""
    return problem.index != NO_CONDITION and problem.key != PUBLIC_UNKNOWN


def _early(states: list[DeviceState]) -> DeviceState | None:
    """The device an integration has its early start for: the one whose rule ends first. None when one is on duty."""
    found = [s for s in states if s.early_until]
    return min(found, key=lambda s: s.early_until) if found and all(s.off_duty for s in states) else None


def _early_reason(state: DeviceState, first: DeviceState) -> str:
    """What the log says of a device whose integration was set up before its rule ends."""
    if state.early_until is None:
        return f"Together with {first.name}"
    return f"Its rule ends at {dt_util.as_local(state.early_until).strftime('%H:%M')}"


def _learns(rule: dict[str, Any]) -> bool:
    """This rule lets its boot delay follow the starts. Not with one that ends when the device answers."""
    return bool(rule.get(CONF_BOOT_AUTO)) and not rule.get(CONF_BOOT_ANSWER)


def _sooner(info: dict[str, Any], now: datetime) -> Boot | None:
    """The boot delay of an unloaded entry, when it ends now because a device answered. None when it just ends."""
    boot = info.get("boot")
    ended = boot is not None and boot.ready == info.get("setup_at") and (boot.due - now).total_seconds() >= 1
    return boot if ended else None


def _answer_reason(state: DeviceState, states: list[DeviceState], boot: Boot, now: datetime) -> str:
    """What the log says of a device whose integration was set up before its boot delay was over."""
    if (at := boot.answers.get(state.device_id)) is None:
        answered = [s for s in states if s.device_id in boot.answers]
        if not answered:
            return "Back on duty"
        last = max(answered, key=lambda s: boot.answers[s.device_id])
        return f"Together with {last.name}"
    after, sooner = (at - boot.begun).total_seconds(), (boot.due - now).total_seconds()
    return f"It answered after {after:.0f} s, {sooner:.0f} s sooner"


def _reminder(state: DeviceState, kind: str) -> dict[str, Any] | None:
    count = state.reminders.get(kind)
    return {"days": count.days, "due": count.due} if count else None


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None


def _idle_saved(track: PowerTrack) -> dict[str, Any]:
    found = track.saved(dt_util.utcnow()) if isinstance(track, IdleTrack) else None
    return {"idle": found} if found else {}


def _seconds(value: Any) -> float:
    """A number of seconds out of whatever the store has."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not value > 0:
        return 0.0
    return float(value)


def _held_wait(value: Any) -> float | None:
    """How long a wait lasts, out of whatever the store has. Without a number that can be, it is worked out again."""
    if isinstance(value, bool) or not isinstance(value, (int, float)) or not 0 <= value <= MAX_WAIT * 60:
        return None
    return float(value)


def _count(value: Any) -> int:
    try:
        return max(0, int(value or 0))
    except (TypeError, ValueError):
        return 0


def _parse(value: str | None) -> datetime | None:
    return dt_util.parse_datetime(value) if value else None


def _moments(saved: Any) -> dict[str, datetime]:
    """Since when, for each entity, as the store has it. Anything that is not what Off Duty wrote is left out."""
    return {
        str(entity_id): at
        for entity_id, text in (saved if isinstance(saved, dict) else {}).items()
        if isinstance(text, str) and (at := _parse(text))
    }


def _watts(hass: HomeAssistant, entity_id: str | None) -> str | None:
    """The power reading in W, whatever power unit the sensor uses."""
    state = hass.states.get(entity_id) if entity_id else None
    if state is None:
        return None
    unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT)
    value = to_float(state.state)
    if value is None or unit == UnitOfPower.WATT or unit not in PowerConverter.VALID_UNITS:
        return state.state
    return str(PowerConverter.convert(value, unit, UnitOfPower.WATT))


def _state(hass: HomeAssistant, entity_id: str | None) -> str | None:
    if not entity_id:
        return None
    state = hass.states.get(entity_id)
    return state.state if state else None
