"""Alerts about a device that should be there and is not: a Repairs issue and a notification."""

from __future__ import annotations

import logging
from collections.abc import Callable
from dataclasses import replace
from datetime import date, datetime, timedelta
from functools import partial
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util
from homeassistant.util.language import matches

from .asking import owners
from .buttons import (
    ACTIONS,
    ARRIVED,
    ASK_NO,
    ASK_RULE,
    ASK_WHILE,
    CAUSE,
    CHARGED,
    MOST,
    ON_PURPOSE,
    SEEN,
    TEST,
    TURN_ON,
    UNLOCKED,
    Buttons,
    buttons,
)
from .causes import EVERYTHING, INTERNET, Group
from .const import (
    ATTENTION_REPEAT_HOURS,
    BATTERY_CLEAR_MARGIN,
    CONF_ALERT_BUTTONS,
    CONF_BATTERY_BELOW,
    CONF_CAN_WAIT,
    CONF_ENTITY,
    CONF_NOTIFY,
    CONF_NOTIFY_REPEAT,
    CONF_QUIET_HOURS,
    CONF_SIGNAL_ENTITY,
    CONF_STUCK_HOURS,
    CONF_VALUE_MINUTES,
    DEFAULT_STUCK_HOURS,
    DEFAULT_VALUE_MINUTES,
    DOMAIN,
    LANGUAGES,
    PANEL_URL_PATH,
    PUBLIC_UNKNOWN,
    SEEN_HOURS,
    SIGNAL_UPDATE,
    TURN_ON_PER_HOUR,
)
from .devices import unit_of
from .disturb import Window, window
from .escalation import Step
from .health import stuck_text, value_texts
from .rule_health import ENTITY_DISABLED, ENTITY_GONE, ENTITY_UNAVAILABLE, Problem
from .sample import samples

if TYPE_CHECKING:
    from .forecast import Forecast
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

NOTIFY = "notify"
_PHONE = "mobile_app_"
_SIDEBAR = "persistent_notification"
# Not a place to send to: one needs an entity, the other is a group of unknown members.
_NOT_TARGETS = frozenset({"send_message", NOTIFY})

MISSING = "missing"
NOT_BACK = "not_back"
SWITCHED_OFF = "switched_off"
KINDS = (MISSING, NOT_BACK, SWITCHED_OFF)
# Warnings about a must-stay-on device that is still there: its battery is low, or it sent nothing for hours.
# Calmer than the alerts above: told once, and again once a day at most.
BATTERY_LOW = "battery_low"
QUIET = "quiet"
# It is there, but a value it reports is past its limit. As urgent as the first three, so repeated as they are.
VALUE_WRONG = "value_wrong"
STUCK = "stuck"
# A warning again, as the first two: its signal got much weaker (signal_watch.py).
SIGNAL_WEAK = "signal_weak"
ATTENTION = (BATTERY_LOW, QUIET, VALUE_WRONG, STUCK, SIGNAL_WEAK)
# As urgent as a device that is gone. The others are warnings, and are told once a day at most.
URGENT = (VALUE_WRONG, STUCK)
# The alerts "I am on it" can be said about, each for itself. The one that devices share has it too.
SEEN_KINDS = (*KINDS, *ATTENTION)
# The buttons for which it matters on which phone they are pressed.
_BY_PLACE = (SEEN, ASK_WHILE, ASK_RULE, ASK_NO)
# What a press of a button led to, as `OffDutyManager.async_asked` returns it. Each but the first has a text
# `asked_<this>` and a title `asked_<this>_title` that go back to the phones.
ASKED_ON = "on"  # the switch is on: the usual message about that says so
ASKED_STILL_OFF = "still_off"
ASKED_REFUSED = "refused"
ASKED_ON_PURPOSE = "on_purpose"
ASKED_OFF_DUTY = "off_duty"
ASKED_WORKING = "working"
ASKED_HANDLED = "handled"
ASKED_SEEN = "seen"  # the others are told, not whoever pressed
ASKED_CHARGED = "charged"  # a reminder is done: it is taken off every phone, which says it
# How many devices a notification about a cause names. Its Repairs issue names them all.
CAUSE_NAMES = 3
# Not an alert about the device: somebody said they work on it, without an end, and that was long ago.
WORKED_ON = "worked_on"
# What waits for the end of Do not disturb, for each alert (`DeviceState.held`, `Group.held`):
NEW = "new"  # the alert itself: nobody was told yet
ANEW = "anew"  # the same, but they were told of one before it, and not that it was over
AGAIN = "again"  # they were told, and it is time to tell again
ON_IT = "on_it"  # they were told, and somebody is on it
OVER = "over"  # they were told, and it is solved
HELD = (NEW, ANEW, AGAIN, ON_IT, OVER)
_FIRST = (NEW, ANEW)
# What `OVER` says of each alert.
_OVER_TITLES = {
    MISSING: "back_title",
    NOT_BACK: "back_title",
    SWITCHED_OFF: "on_again_title",
    BATTERY_LOW: "battery_ok_title",
    QUIET: "heard_again_title",
    VALUE_WRONG: "value_ok_title",
    STUCK: "stuck_ok_title",
    SIGNAL_WEAK: "signal_ok_title",
}
# Only of a must-stay-on device, and these do not wait, nor do their repeats, unless its rule says that they can.
CRITICAL = (MISSING, SWITCHED_OFF, *URGENT)
# How many lines the one message about all that waited has. A phone shows no more, and the panel has them all.
LINES = 10
WAITED_TAG = "off_duty_waited"
TEST_TAG = "off_duty_test"
# Of the one message with every reminder to charge a battery or to run a device.
CHARGE_TAG = "off_duty_charge"
LENT_TAG = "off_duty_lent"
FORECAST_TAG = "off_duty_battery_forecast"
SEASON_TAG = "off_duty_season_start"
SIGN_IN_TAG = "off_duty_sign_in"
LEAVING_TAG = "off_duty_leaving"
# The lines of that message that do not have the title of an alert.
_LEAVING = {"work": "asked_working_title", "battery_empty": "leaving_battery", "plug_on": "leaving_plug"}
# Of a request to wake a device, with its id behind it.
ASK_TAG = "off_duty_ask_"
POWER_TAG = "off_duty_power"
# Beside the message about the power cut, which may name devices that are still not back.
POWER_BACK_TAG = "off_duty_power_back"
# The titles that say a cause is over, and those about holiday mode: what a store may hold.
_CAUSE_OVER = ("cause_some_back_title", "cause_everything_back_title", "cause_internet_back_title", "back_title")
# What a cause without a name of its own is called.
_NAMELESS = {EVERYTHING: "cause_everything_title", INTERNET: "cause_internet_title"}
_BACK_TITLES = {EVERYTHING: "cause_everything_back_title", INTERNET: "cause_internet_back_title"}
_HOLIDAY = ("holiday_started_title", "holiday_ended_title")
# A line of that message: the key of its text, and what is filled in.
type _Line = tuple[str, dict[str, str]]
# The Repairs issues about a rule that cannot work begin with this. See rule_health.py.
RULE = "rule_"


def targets(hass: HomeAssistant) -> list[dict[str, str]]:
    """Where a notification can go: phones first, then the rest."""
    services = [s for s in hass.services.async_services_for_domain(NOTIFY) if s not in _NOT_TARGETS]
    found = [{"id": f"{NOTIFY}.{service}", "name": _name(service)} for service in services]
    registry = er.async_get(hass)
    for state in hass.states.async_all(NOTIFY):
        entity = registry.async_get(state.entity_id)
        # A phone has an action as well, and only that one can open the panel when tapped.
        if entity is None or entity.platform != "mobile_app":
            found.append({"id": state.entity_id, "name": state.name})
    return sorted(found, key=lambda t: (not t["id"].startswith(f"{NOTIFY}.{_PHONE}"), t["name"].casefold()))


def _name(service: str) -> str:
    if service == _SIDEBAR:
        return "Home Assistant's own notifications"
    text = service.removeprefix(_PHONE).replace("_", " ")
    return text[:1].upper() + text[1:]


async def message_text(hass: HomeAssistant, key: str, language: str | None = None, **values: str) -> str:
    """A text for a notification, in Home Assistant's own language. English where it has no translation.

    `language`: another one, for an answer to somebody who asked in it (Assist).
    """
    if language:
        # An assistant can ask in "zh-CN" or "de-CH", which Home Assistant would answer in English.
        language = next(iter(matches(language, LANGUAGES)), language)
    # Not from the cache: that can be empty after Home Assistant's language was changed.
    texts = await async_get_translations(hass, language or hass.config.language, "common", {DOMAIN})
    return texts[f"component.{DOMAIN}.common.{key}"].format(**values)


async def lasted_text(hass: HomeAssistant, minutes: int, language: str | None = None) -> str:
    """How long something has lasted, in words."""
    unit, count = ("minutes", minutes) if minutes < 120 else ("hours", round(minutes / 60))
    return await message_text(hass, unit, language, count=str(count))


async def async_notify(
    hass: HomeAssistant,
    target: str,
    title: str,
    message: str,
    tag: str,
    actions: list[dict[str, Any]] | None = None,
) -> None:
    """Send one notification. A later one with the same tag replaces it.

    `actions`: the buttons under it. Only the apps on a phone know them, so only a phone gets them: a group,
    a mail or a chat gets the text as it always was.
    """
    service = target.removeprefix(f"{NOTIFY}.")
    data: dict[str, Any] = {"title": title, "message": message}
    if not hass.services.has_service(NOTIFY, service):
        await hass.services.async_call(NOTIFY, "send_message", {**data, "entity_id": target}, blocking=True)
        return
    if service.startswith(_PHONE):
        page = f"/{PANEL_URL_PATH}"
        data["data"] = {"tag": tag, "url": page, "clickAction": page}
        if actions:
            data["data"]["actions"] = actions
    elif service == _SIDEBAR:
        data["data"] = {"notification_id": tag}
    await hass.services.async_call(NOTIFY, service, data, blocking=True)


class Alerts:
    """Raises, repeats and ends the alerts of the watched devices."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        # What waits and is about no device or alert that is still there: the causes that are over, by their key,
        # and the title of a message about holiday mode. With `DeviceState.held` and `Group.held` that is all.
        self.causes_over: dict[str, dict[str, Any]] = {}
        self.holiday_held = ""
        # The same for a mode, by its id: whether what waits says that it started, or that it ended.
        self.modes_held: dict[str, bool] = {}
        # When somebody pressed "Turn on again", by device: what comes of it is an answer, and never waits.
        self._asked: dict[str, datetime] = {}

    @property
    def notify(self) -> list[str]:
        return list(self.manager.entry.options.get(CONF_NOTIFY, []))

    @property
    def reaches_somebody(self) -> bool:
        """Whether one of the places alerts go to is there. A phone that was removed is not."""
        has, states = self.hass.services.has_service, self.hass.states
        return any(has(NOTIFY, place.removeprefix(f"{NOTIFY}.")) or states.get(place) for place in self.notify)

    @property
    def buttons(self) -> Buttons:
        return buttons(self.hass)

    @property
    def with_buttons(self) -> bool:
        """Whether the alerts on a phone have buttons, unless somebody turned them off."""
        return bool(self.manager.entry.options.get(CONF_ALERT_BUTTONS, True))

    @property
    def repeat_hours(self) -> float:
        return float(self.manager.entry.options.get(CONF_NOTIFY_REPEAT, 0))

    @property
    def quiet_window(self) -> Window | None:
        """The hours of Do not disturb that are going on, or None. See disturb.py."""
        return window(self.manager.entry.options, dt_util.utcnow())

    # ------------------------------------------------------------------ Repairs

    @callback
    def create_issue(self, state: DeviceState, kind: str) -> None:
        minutes = self.manager.not_back_minutes if kind == NOT_BACK else self.manager.missing_minutes
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{kind}_{state.device_id}",
            # With buttons: see repairs.py. The id stays as it was, so one that somebody ignored stays ignored.
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=kind,
            translation_placeholders={"name": state.name, "minutes": f"{minutes:g}"},
            data={"device_id": state.device_id},
        )

    @callback
    def delete_issue(self, device_id: str, kind: str) -> None:
        ir.async_delete_issue(self.hass, DOMAIN, f"{kind}_{device_id}")

    @callback
    def restore_issues(self) -> None:
        """Show the issues of restored devices, and drop those that are out of date."""
        # A device whose alert is the one of a cause has no issue of its own.
        current = {
            (s.device_id, kind): s
            for s in self.manager.devices.values()
            for kind in KINDS
            if getattr(s, kind) and not (kind == MISSING and s.cause)
        }
        for (_, kind), state in current.items():
            self.create_issue(state, kind)
        ids = {f"{kind}_{device_id}" for device_id, kind in current}
        for state in self.manager.devices.values():
            for kind in ATTENTION:
                if getattr(state, kind):
                    self._create_attention(state, kind)
                    ids.add(f"{kind}_{state.device_id}")
        for state in self.manager.devices.values():
            if state.maintenance_reminded:
                self._create_worked_on(state)
                ids.add(f"{WORKED_ON}_{state.device_id}")
        for group in self.manager.causes.values():
            self.cause_issue(group)
            ids.add(f"cause_{group.cause.key}")
        for domain, issue_id in list(ir.async_get(self.hass).issues):
            # Those about a rule that cannot work are looked at on the first pass after the start: until
            # then it is not known, and one that somebody ignored must stay ignored.
            if domain == DOMAIN and issue_id not in ids and not issue_id.startswith(RULE):
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    # ------------------------------------------------------------------ alerts

    @callback
    def start(self, state: DeviceState, kind: str, now: datetime) -> None:
        self.create_issue(state, kind)
        if kind == MISSING and self.manager.power.covers([state.device_id], now):
            # The message about the power cut has just said it. From here on it is an alert as any other.
            self._note_told(state, kind, self.manager.power.told.at)
            state.steps[kind] = Step(report=True)
            return
        if not self._first_waits(state, kind):
            self._tell(state, kind, now)

    @callback
    def end(self, state: DeviceState, kind: str, back: bool) -> None:
        """Stop alerting. With `back`, say so to whoever got the alert."""
        self.delete_issue(state.device_id, kind)
        self.buttons.close(state.device_id, kind)
        # The next time is a new alert, that nobody has seen.
        state.seen.pop(kind, None)
        to = self.everybody(state, kind)
        told = self._was_told(state, kind)
        if state.held.get(kind) != OVER:
            # What waited is over with it. That Off Duty turned it on again still waits: see `turned_on`.
            state.held.pop(kind, None)
        if back and state.spare:
            state.spare.over = True
        if told and back and not self._over_waits(state, kind):
            still = self._spare_still(state)
            if kind == SWITCHED_OFF:
                self._send(state, "on_again_title", "on_again", to=to, line=still)
            else:
                self._send(state, "back_title", "back", to=to, line=still)
        self._note_told(state, kind, None)
        self._end_step(state, kind)

    @callback
    def turned_on(self, state: DeviceState) -> None:
        """Tell that Off Duty switched the device on again."""
        if state.spare:
            state.spare.over = True
        if self.notify and self.answer_waits(self._last_told(state, SWITCHED_OFF), state.device_id):
            self._hold(state, SWITCHED_OFF, OVER)
            return
        text = "turned_on_after_outage" if state.was_on else "turned_on"
        self._send(state, "on_again_title", text, to=self.everybody(state, SWITCHED_OFF), line=self._spare_still(state))

    @callback
    def still_worked_on(self, state: DeviceState, now: datetime) -> None:
        """Remind that nobody said the work on this device is done: it is not watched all that time."""
        self._create_worked_on(state)
        if self.notify and self.waits(state, WORKED_ON):
            self._hold(state, WORKED_ON, NEW)
            return
        self._tell_worked_on(state, now)

    @callback
    def _tell_worked_on(self, state: DeviceState, now: datetime) -> None:
        since = state.maintenance_since
        self._send(state, "worked_on_title", "worked_on", round((now - since).total_seconds() / 60) if since else 0)

    @callback
    def _create_worked_on(self, state: DeviceState) -> None:
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{WORKED_ON}_{state.device_id}",
            is_fixable=True,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=WORKED_ON,
            translation_placeholders={"name": state.name},
            data={"device_id": state.device_id},
        )

    # ------------------------------------------------------------------ a rule that cannot work

    @callback
    def rule_issues(self, wanted: dict[str, tuple[str, Problem]]) -> None:
        """Make the Repairs issues about rules be these, by issue id: the name of the device or the label, and why.

        One issue stands for one rule and tells its first problem. No notification: see the manager.
        """
        for issue_id, (name, problem) in wanted.items():
            state = self.hass.states.get(problem.entity) if problem.entity else None
            about = {"name": name}
            key = "rule_broken"
            if problem.key in (ENTITY_GONE, ENTITY_DISABLED, ENTITY_UNAVAILABLE) and problem.entity:
                key = f"rule_{problem.key}"
                # By its name when it still has one: the id says little.
                about["entity"] = f"{state.name} ({problem.entity})" if state else problem.entity
            if problem.key == PUBLIC_UNKNOWN:
                key = f"rule_{PUBLIC_UNKNOWN}"
            if key == f"rule_{ENTITY_UNAVAILABLE}":
                since = dt_util.as_local(problem.since) if problem.since else None
                about["since"] = since.strftime("%Y-%m-%d %H:%M") if since else "?"
            ir.async_create_issue(
                self.hass,
                DOMAIN,
                issue_id,
                is_fixable=False,
                is_persistent=False,
                severity=ir.IssueSeverity.WARNING,
                translation_key=key,
                translation_placeholders=about,
            )
        for domain, issue_id in list(ir.async_get(self.hass).issues):
            if domain == DOMAIN and issue_id.startswith(RULE) and issue_id not in wanted:
                ir.async_delete_issue(self.hass, DOMAIN, issue_id)

    # ------------------------------------------------------------------ one alert for one cause

    def _names(self, device_ids: list[str]) -> list[str]:
        devices = self.manager.devices
        return [devices[d].name for d in device_ids if d in devices]

    @callback
    def cause_issue(self, group: Group) -> None:
        """One Repairs issue for the cause, with every device it stands for. Again: it shows who joined."""
        names = self._names(self.manager.cause_members(group))
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"cause_{group.cause.key}",
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=f"cause_{group.cause.kind}",
            translation_placeholders={
                "name": group.cause.name,
                "count": str(group.behind),
                "watched": str(len(names)),
                "names": ", ".join(names),
                "minutes": f"{self.manager.missing_minutes:g}",
            },
        )

    @callback
    def start_cause(self, group: Group, now: datetime) -> None:
        self.cause_issue(group)
        # The last alert about it was over, and nobody was told: this one goes on where that left them.
        unsaid = self.causes_over.pop(group.cause.key, None)
        if unsaid and unsaid.get("to"):
            group.step = Step(to=unsaid["to"])
        if self.manager.power.covers(self.manager.cause_members(group), now):
            group.notified_at = self.manager.power.told.at
            group.step = Step(to=group.step.to if group.step else [], report=True)
        elif self.notify and self.cause_waits(group):
            self._hold_cause(group, ANEW if unsaid else NEW)
        else:
            self._tell_cause(group, now)

    @callback
    def repeat_cause(self, group: Group, now: datetime) -> bool:
        """Send the alert about the cause again when it is time: one for all its devices."""
        if not self.repeat_hours or not self.notify or group.held:
            return False
        if group.notified_at and now - group.notified_at < timedelta(hours=self.repeat_hours):
            return False
        if self.reacted_cause(group):
            return False
        if self.cause_waits(group):
            # Nobody was told when there was no place to send it to.
            self._hold_cause(group, AGAIN if group.notified_at else NEW)
        else:
            self._tell_cause(group, now)
        return True

    @callback
    def _tell_cause(self, group: Group, now: datetime, unanswered: int = 0) -> None:
        """Tell of it. With `unanswered` minutes: only the second places, that nobody reacted for so long."""
        if not self.notify:
            return
        if not unanswered:
            group.notified_at, group.held = now, ""
        kind = group.cause.kind
        names = self._names(self.manager.cause_members(group))
        second = self.manager.escalation.got(group.step)
        ids = self._buttons(group.cause.key, CAUSE, self._seen_button(urgent=True), now, second)
        self._send_cause(
            group,
            f"cause_{kind}_title",
            f"cause_{kind}",
            names,
            buttons=ids,
            to=second if unanswered else None,
            unanswered=unanswered,
            lines=self._spares_told(self.manager.cause_members(group)),
            count=str(group.behind),
        )

    @callback
    def send_on_cause(self, group: Group, now: datetime, minutes: int) -> None:
        self._tell_cause(group, now, max(minutes, 1))

    @callback
    def end_cause(self, group: Group, back: list[str], still: list[str], cause_back: bool) -> None:
        """The alert about a cause is over. Say so once, with who is back and who is not.

        `still`: the devices that are missing all the same. Each gets an alert of its own after this.
        """
        ir.async_delete_issue(self.hass, DOMAIN, f"cause_{group.cause.key}")
        self.buttons.close(group.cause.key, CAUSE)
        told = group.notified_at or group.held in (ANEW, AGAIN, ON_IT)
        if not told or not (back or cause_back):
            return
        second = self.manager.escalation.got(group.step)
        to = [*self.notify, *second]
        title = _BACK_TITLES.get(group.cause.kind, "back_title")
        if not cause_back:
            title = "cause_some_back_title"
        if self.notify and self.answer_waits(self._cause_last_told(group)):
            self.causes_over[group.cause.key] = {"title": title, "name": group.cause.name, "back": back}
            if second:
                self.causes_over[group.cause.key]["to"] = second
            self.log_held(lambda reason: self.manager.log_cause(group.cause, "held_back", reason))
        elif not cause_back:
            # The devices are back, although the hub is not. Or the sensor says that the internet is not.
            still_gone = "cause_internet_still" if group.cause.kind == INTERNET else "cause_hub_still"
            self._send_cause(group, title, still_gone, self._names(back), to=to)
        else:
            message = "cause_back_some" if still else "cause_back"
            self._send_cause(group, title, message, self._names(still), to=to, count=str(len(back)))

    @callback
    def _send_cause(
        self,
        group: Group,
        title: str,
        message: str,
        names: list[str],
        tag: str = "",
        buttons: dict[str, str] | None = None,
        to: list[str] | None = None,
        unanswered: int = 0,
        lines: list[_Line] | None = None,
        **values: str,
    ) -> None:
        """Send the texts with these keys about a cause, to every place alerts go to or `to` these.

        At most a few `names` are written out. `unanswered`: say that nobody reacted for so many minutes. `lines`:
        more lines.
        """
        for target in self.notify if to is None else to:
            self.hass.async_create_task(
                self._send_cause_one(
                    group, target, title, message, names, tag, values, buttons or {}, unanswered, lines or []
                ),
                "off_duty notify",
            )

    async def _send_cause_one(
        self,
        group: Group,
        target: str,
        title: str,
        message: str,
        names: list[str],
        tag: str,
        values: dict[str, str],
        buttons: dict[str, str],
        unanswered: int,
        lines: list[_Line],
    ) -> None:
        cause = group.cause
        try:
            listed = ", ".join(names[:CAUSE_NAMES])
            if len(names) > CAUSE_NAMES:
                more = str(len(names) - CAUSE_NAMES)
                listed = await message_text(self.hass, "cause_more", names=listed, count=more)
            # "Everything" and the internet have no name of their own.
            name = cause.name or await message_text(self.hass, _NAMELESS.get(cause.kind, _NAMELESS[EVERYTHING]))
            about = {"name": name, "names": listed, "watched": str(len(names)), **values}
            await async_notify(
                self.hass,
                target,
                await message_text(self.hass, title, **about),
                await message_text(self.hass, message, **about)
                + await self._more(lines)
                + await self._unanswered(unanswered),
                f"off_duty_cause_{cause.key}{f'_{tag}' if tag else ''}",
                await self._actions(buttons, target),
            )
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_cause(cause, "notify_failed", f"{target}: {err}")

    # ------------------------------------------------------------------ battery, last heard and a value

    @callback
    def _create_attention(self, state: DeviceState, kind: str) -> None:
        below = float(state.rule.get(CONF_BATTERY_BELOW, 0))
        about = {
            "name": state.name,
            "below": f"{below:g}",
            "clear": f"{min(below + BATTERY_CLEAR_MARGIN, 100):g}",
            "hours": f"{float(state.rule.get(CONF_QUIET_HOURS, 0)):g}",
        }
        used = {BATTERY_LOW: ("name", "below", "clear"), QUIET: ("name", "hours")}.get(kind)
        if kind == VALUE_WRONG:
            about |= value_texts(self.hass, state.rule, state.value)
            about["minutes"] = f"{state.rule.get(CONF_VALUE_MINUTES, DEFAULT_VALUE_MINUTES):g}"
            used = ("name", "entity", "limit", "minutes")
        elif kind == STUCK:
            about["entity"] = stuck_text(self.hass, state.rule, value=False)
            about["hours"] = f"{state.rule.get(CONF_STUCK_HOURS, DEFAULT_STUCK_HOURS):g}"
            used = ("name", "entity", "hours")
        elif kind == SIGNAL_WEAK:
            about |= self._signal(state)
            used = ("name", "now", "usual")
        ir.async_create_issue(
            self.hass,
            DOMAIN,
            f"{kind}_{state.device_id}",
            is_fixable=False,
            is_persistent=False,
            severity=ir.IssueSeverity.WARNING,
            translation_key=kind,
            translation_placeholders={key: about[key] for key in used},
        )

    @callback
    def start_attention(self, state: DeviceState, kind: str, now: datetime) -> None:
        self._create_attention(state, kind)
        if not self._first_waits(state, kind):
            self._tell_attention(state, kind, now)

    @callback
    def end_attention(self, state: DeviceState, kind: str, back: bool) -> None:
        """Stop warning. With `back`, say that it is over to whoever was told."""
        self.delete_issue(state.device_id, kind)
        self.buttons.close(state.device_id, kind)
        state.seen.pop(kind, None)
        to = self.everybody(state, kind)
        told = self._was_told(state, kind)
        if state.held.get(kind) != OVER:
            # What waited is over with it. That Off Duty turned it on again still waits: see `turned_on`.
            state.held.pop(kind, None)
        if told and back and not self._over_waits(state, kind):
            if kind == BATTERY_LOW:
                self._send(state, "battery_ok_title", "battery_ok", tag=kind)
            elif kind == VALUE_WRONG:
                self._send(state, "value_ok_title", "value_ok", tag=kind, to=to, **self._value(state))
            elif kind == STUCK:
                entity = stuck_text(self.hass, state.rule)
                self._send(state, "stuck_ok_title", "stuck_ok", tag=kind, to=to, entity=entity)
            elif kind == SIGNAL_WEAK:
                self._send(state, "signal_ok_title", "signal_ok", tag=kind, **self._signal(state))
            else:
                self._send(state, "heard_again_title", "heard_again", tag=kind)
        self._note_told(state, kind, None)
        self._end_step(state, kind)

    @callback
    def repeat_attention(self, state: DeviceState, kind: str, now: datetime) -> bool:
        """Tell again when the alerts are repeated at all, but once a day at most: a low battery is no emergency.

        A value that is wrong or stuck is one: that is told again as often as the other alerts.
        """
        if not self.repeat_hours or not self.notify or kind in state.held:
            return False
        told = self.told_at(state, kind)
        hours = self.repeat_hours if kind in URGENT else max(self.repeat_hours, ATTENTION_REPEAT_HOURS)
        if told and now - told < timedelta(hours=hours):
            return False
        if self.reacted(state, kind):
            return False
        if not self._repeat_waits(state, kind):
            self._tell_attention(state, kind, now)
        return True

    @callback
    def _tell_attention(self, state: DeviceState, kind: str, now: datetime, unanswered: int = 0) -> None:
        if not self.notify:
            return
        if not unanswered:
            self._note_told(state, kind, now)
        second = self.manager.escalation.got(state.steps.get(kind))
        ids = self._buttons(state.device_id, kind, self._seen_button(kind in URGENT), now, second)
        on: dict[str, Any] = {"to": second, "unanswered": unanswered} if unanswered else {}
        if kind == QUIET:
            minutes = round((now - state.last_heard).total_seconds() / 60) if state.last_heard else 0
            self._send(state, "quiet_title", "quiet", minutes, tag=kind, buttons=ids)
        elif kind == VALUE_WRONG:
            minutes = round((now - state.value_since).total_seconds() / 60) if state.value_since else 0
            about = self._value(state)
            self._send(state, "value_wrong_title", "value_wrong", minutes, tag=kind, buttons=ids, **on, **about)
        elif kind == STUCK:
            minutes = round((now - state.stuck_since).total_seconds() / 60) if state.stuck_since else 0
            entity = stuck_text(self.hass, state.rule)
            self._send(state, "stuck_title", "stuck", minutes, tag=kind, buttons=ids, **on, entity=entity)
        elif kind == SIGNAL_WEAK:
            about = self._signal(state)
            text = "signal_weak_near" if about["limit"] else "signal_weak"
            self._send(state, "signal_weak_title", text, tag=kind, buttons=ids, **about)
        elif state.battery is None:
            self._send(state, "battery_low_title", "battery_low_no_level", tag=kind, buttons=ids)
        else:
            level = f"{state.battery:g}"
            self._send(state, "battery_low_title", "battery_low", tag=kind, buttons=ids, level=level)

    def _value(self, state: DeviceState) -> dict[str, str]:
        return value_texts(self.hass, state.rule, state.value)

    def _signal(self, state: DeviceState) -> dict[str, str]:
        return state.signal.texts(unit_of(self.hass, state.rule.get(CONF_SIGNAL_ENTITY)))

    @callback
    def signal_moved(self, state: DeviceState) -> None:
        """The signal is still weak and says another number: the Repairs issue has it. Nobody is told again."""
        self._create_attention(state, SIGNAL_WEAK)

    @callback
    def repeat(self, state: DeviceState, kind: str, now: datetime) -> bool:
        """Send the alert again when it is time, unless its Repairs issue was ignored or somebody is on it."""
        if not self.repeat_hours or not self.notify or kind in state.held:
            return False
        if state.notified_at and now - state.notified_at < timedelta(hours=self.repeat_hours):
            return False
        if self.reacted(state, kind):
            return False
        if not self._repeat_waits(state, kind):
            self._tell(state, kind, now)
        return True

    @callback
    def _ignored(self, issue_id: str) -> bool:
        """Whether somebody chose Ignore on this Repairs issue."""
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, issue_id)
        return issue is not None and issue.dismissed_version is not None

    # ------------------------------------------------------------------ nobody reacts

    def reacted(self, state: DeviceState, kind: str) -> bool:
        """Whether somebody is on this alert, or chose Ignore on its Repairs issue."""
        return kind in state.seen or self._ignored(f"{kind}_{state.device_id}")

    def reacted_cause(self, group: Group) -> bool:
        return group.seen_at is not None or self._ignored(f"cause_{group.cause.key}")

    @callback
    def send_on(self, state: DeviceState, kind: str, now: datetime, minutes: int) -> None:
        """Send an alert to the second places, with the same buttons. See escalation.py."""
        tell = self._tell_attention if kind in ATTENTION else self._tell
        tell(state, kind, now, max(minutes, 1))

    @callback
    def send_on_report(self, device_ids: list[str], minutes: int) -> None:
        """Send the message after a power cut to the second places, with the devices that are still gone."""
        names = sorted(self._names(device_ids), key=str.casefold)
        lines: list[_Line] = [("power", {}), ("power_not_back", {"names": ", ".join(names[:LINES])})]
        if len(names) > LINES:
            lines.append(("summary_more", {"count": str(len(names) - LINES)}))
        lines += self._spares_told(device_ids)
        for target in self.manager.escalation.places:
            self.hass.async_create_task(
                self._send_lines(target, "power_title", lines, POWER_TAG, max(minutes, 1)), "off_duty notify"
            )

    async def _more(self, lines: list[_Line]) -> str:
        """More lines under a message."""
        return "".join([f"\n{await message_text(self.hass, key, **about)}" for key, about in lines])

    async def _unanswered(self, minutes: int) -> str:
        """The line under an alert that was sent on, or nothing."""
        if not minutes:
            return ""
        return "\n" + await message_text(self.hass, "sent_on", lasted=await lasted_text(self.hass, minutes))

    def everybody(self, state: DeviceState, kind: str) -> list[str]:
        """Where what comes of an alert goes to: every place that got the alert."""
        return [*self.notify, *self.manager.escalation.got(state.steps.get(kind))]

    def _last_told(self, state: DeviceState, kind: str) -> datetime | None:
        """When somebody last got this alert, also when it was sent on."""
        step = state.steps.get(kind)
        return max((at for at in (self.told_at(state, kind), step and step.at) if at), default=None)

    def _cause_last_told(self, group: Group) -> datetime | None:
        return max((at for at in (group.notified_at, group.step and group.step.at) if at), default=None)

    def _end_step(self, state: DeviceState, kind: str) -> None:
        """The alert is over. Where it was sent on to is kept while they still have to be told so."""
        if state.held.get(kind) != OVER:
            state.steps.pop(kind, None)

    # ------------------------------------------------------------------ somebody is on it

    @callback
    def seen(self, state: DeviceState, kind: str, place: str | None) -> None:
        """Tell the others that somebody is on it, in the place of the alert. Not who.

        `place`: where that was said, when it is known. That one knows already.
        """
        if state.held.get(kind) == AGAIN:
            # It is not told again while somebody is on it.
            del state.held[kind]
        to = [target for target in self.everybody(state, kind) if target != place]
        if to and self.answer_waits(self._last_told(state, kind), state.device_id):
            if state.held.get(kind) not in _FIRST:
                self._hold(state, kind, ON_IT)
            return
        tag = kind if kind in ATTENTION else ""
        self._send(state, "seen_title", "seen", tag=tag, to=to, hours=str(SEEN_HOURS))

    @callback
    def seen_cause(self, group: Group, place: str | None) -> None:
        if group.held == AGAIN:
            group.held = ""
        everybody = [*self.notify, *self.manager.escalation.got(group.step)]
        to = [target for target in everybody if target != place]
        if to and self.answer_waits(self._cause_last_told(group)):
            if group.held not in _FIRST:
                self._hold_cause(group, ON_IT)
            return
        self._send_cause(group, "seen_title", "seen", [], to=to, hours=str(SEEN_HOURS))

    @callback
    def again(self, state: DeviceState, kind: str, now: datetime) -> None:
        """Somebody was on it, and it is not solved: send the alert once more, also when alerts are not repeated."""
        if self._ignored(f"{kind}_{state.device_id}"):
            return
        if self.notify and self.waits(state, kind):
            if state.held.get(kind) not in _FIRST:
                self._hold(state, kind, AGAIN)
        elif kind in ATTENTION:
            self._tell_attention(state, kind, now)
        else:
            self._tell(state, kind, now)

    @callback
    def again_cause(self, group: Group, now: datetime) -> None:
        """The same for a shared alert, and for one that another device joined."""
        if self._ignored(f"cause_{group.cause.key}"):
            return
        if self.notify and self.cause_waits(group):
            if group.held not in _FIRST:
                self._hold_cause(group, AGAIN)
        else:
            self._tell_cause(group, now)

    @callback
    def _tell(self, state: DeviceState, kind: str, now: datetime, unanswered: int = 0) -> None:
        """Tell of it. With `unanswered` minutes: only the second places, that nobody reacted for so long."""
        if not self.notify:
            return
        if not unanswered:
            self._note_told(state, kind, now)
        since = {MISSING: state.unavailable_since, NOT_BACK: state.expected_since}.get(kind, state.off_since)
        minutes = round((now - since).total_seconds() / 60) if since else 0
        second = self.manager.escalation.got(state.steps.get(kind))
        ids = self._buttons(state.device_id, kind, self._offered(state, kind), now, second)
        on: dict[str, Any] = {"to": second, "unanswered": unanswered} if unanswered else {}
        if state.spare and not state.spare.over:
            # What came of it may only be known in a moment: the message waits for that.
            on["spare"] = True
            state.spare.told = state.spare.told or not unanswered
        if kind == MISSING:
            self._send(state, "missing_title", "missing", minutes, buttons=ids, **on)
        elif kind == SWITCHED_OFF:
            key = "switched_off_tried" if state.tried_turning_on else "switched_off"
            if state.reload_tried:
                key = "switched_off_reloaded"
            self._send(state, "switched_off_title", key, minutes, buttons=ids, **on)
        else:
            self._send(state, "not_back_title", "not_back", minutes, buttons=ids, **on)

    # ------------------------------------------------------------------ a spare

    def _spare_still(self, state: DeviceState) -> _Line | None:
        """The line that its spare is still on, for the message that the device is back: nothing is left to tell then."""
        if line := self.manager.spares.still(state):
            state.spare = None
        return line

    def _spares_told(self, device_ids: list[str]) -> list[_Line]:
        """The lines about the spares of these devices that were told of already, for an alert that is told again."""
        states = [state for d in device_ids if (state := self.manager.devices.get(d)) and state.spare]
        lines = [self.manager.spares.line(state) for state in states if state.spare.told]
        return [line for line in lines if line][:CAUSE_NAMES]

    def alert_waits(self, state: DeviceState) -> bool:
        """Whether the alert that this device is gone waits for the end of Do not disturb."""
        if group := self.manager.causes.get(state.cause or ""):
            return bool(group.held) or self.cause_waits(group)
        kind = MISSING if state.missing else SWITCHED_OFF
        return kind in state.held or self.waits(state, kind)

    def back_waits(self, state: DeviceState, told_at: datetime | None) -> bool:
        """Whether it has to wait that the device is back, and its spare still on."""
        if any(state.held.get(kind) == OVER for kind in KINDS):
            return True
        if state.spare and not state.spare.told:
            # Nobody was told that the device was gone, because that could wait.
            return self.waits(state, MISSING)
        return self.answer_waits(told_at, state.device_id)

    @callback
    def spares(self, gone: list[DeviceState], back: list[DeviceState]) -> None:
        """Tell of the spares no alert has told of: one message for all of them.

        `gone`: of these devices what came of turning their spare on, `back`: of these that it is still on.
        """
        lines: dict[str, list[_Line]] = {}
        for state, line in (
            *((state, self.manager.spares.line(state)) for state in gone),
            *((state, self.manager.spares.still(state)) for state in back),
        ):
            for place in self._heard_of(state) if line else []:
                lines.setdefault(place, []).append(line)
        tag = f"off_duty_spare_{(*gone, *back)[0].device_id}"
        for target, said in lines.items():
            self.hass.async_create_task(self._send_lines(target, "spare_title", said[:LINES], tag), "off_duty notify")

    def _heard_of(self, state: DeviceState) -> list[str]:
        """Every place that got an alert this device is, or was, in."""
        steps = [state.steps.get(MISSING), state.steps.get(SWITCHED_OFF)]
        steps += [group.step for group in self.manager.causes.values() if state.device_id in group.members]
        second = [place for step in steps for place in self.manager.escalation.got(step)]
        return list(dict.fromkeys([*self.notify, *second]))

    # ------------------------------------------------------------------ a battery to charge, a device to run

    @callback
    def remind(self, due: list[tuple[DeviceState, str]], now: datetime) -> None:
        """Remind of everything that is due, each a device and one of REMINDERS: one message for all of it, in the
        place of the last one.

        Never in the hours of Do not disturb: the manager waits for the end of them. With one reminder it has a
        button "Done". With more it has none, because nobody could tell which of them was meant.
        """
        if not self.notify:
            return
        for state, kind in due:
            self.buttons.close(state.device_id, kind)
        ids = self._buttons(due[0][0].device_id, due[0][1], [CHARGED], now) if len(due) == 1 else {}
        said = [(state.name, kind, getattr(state, kind).days) for state, kind in due]
        for target in self.notify:
            self.hass.async_create_task(self._send_reminders(target, said, ids), "off_duty notify")

    async def _send_reminders(self, target: str, due: list[tuple[str, str, int]], buttons: dict[str, str]) -> None:
        """What to do when it is time to run a device is private (CONF_EXERCISE_TEXT), so it is not in here."""
        try:
            kinds = {kind for _, kind, _ in due}
            # Two kinds in one message: each line says which of them it is.
            lines = [
                await message_text(
                    self.hass, "charge" if len(kinds) == 1 else f"{kind}_line", name=name, days=str(days)
                )
                for name, kind, days in due[:LINES]
            ]
            if len(due) > LINES:
                lines.append(await message_text(self.hass, "summary_more", count=str(len(due) - LINES)))
            key = (
                "reminders_title"
                if len(kinds) > 1
                else f"{due[0][1]}_title"
                if len(due) == 1
                else f"{due[0][1]}s_title"
            )
            title = await message_text(self.hass, key, name=due[0][0], count=str(len(due)))
            await async_notify(
                self.hass, target, title, "\n".join(lines), CHARGE_TAG, await self._actions(buttons, target)
            )
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    @callback
    def reminded(self, state: DeviceState, kind: str, left: bool) -> None:
        """This reminder of this device is over. When no other one is `left`, take the message off the phones."""
        self.buttons.close(state.device_id, kind)
        if not left:
            for target in self.notify:
                self.hass.async_create_task(self._take_away(target, CHARGE_TAG), "off_duty notify")

    @callback
    def batteries(self, due: list[tuple[str, Forecast]]) -> None:
        """Tell of the batteries that probably run out within two weeks: one message for all of them."""
        for target in self.notify:
            self.hass.async_create_task(self._send_batteries(target, due), "off_duty notify")

    async def _send_batteries(self, target: str, due: list[tuple[str, Forecast]]) -> None:
        try:
            lines = [
                await message_text(
                    self.hass,
                    "forecast_below" if found.below else "forecast_empty",
                    name=name,
                    level=f"{found.line.levels[-1]:.0f}",
                    below=f"{found.below:g}",
                )
                for name, found in due[:LINES]
            ]
            if len(due) > LINES:
                lines.append(await message_text(self.hass, "summary_more", count=str(len(due) - LINES)))
            key = "forecast_title" if len(due) == 1 else "forecasts_title"
            title = await message_text(self.hass, key, name=due[0][0], count=str(len(due)))
            await async_notify(self.hass, target, title, "\n".join(lines), FORECAST_TAG)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    @callback
    def lent(self, names: list[str]) -> None:
        """Remind of the devices that should be back from a loan today: one message, in the place of the last one.

        With the names of the devices only. To whom they are lent stays in the panel (loans.py), and a phone shows
        this on its lock screen.
        """
        for target in self.notify:
            self.hass.async_create_task(self._send_lent(target, names), "off_duty notify")

    async def _send_lent(self, target: str, names: list[str]) -> None:
        try:
            lines = names[:LINES]
            if len(names) > LINES:
                lines.append(await message_text(self.hass, "summary_more", count=str(len(names) - LINES)))
            title = await message_text(self.hass, "lent_title")
            message = await message_text(self.hass, "lent", names="\n".join(lines))
            await async_notify(self.hass, target, title, message, LENT_TAG)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    @callback
    def lent_over(self) -> None:
        """Every device is back, or lent for longer: take the message away."""
        for target in self.notify:
            self.hass.async_create_task(self._take_away(target, LENT_TAG), "off_duty notify")

    @callback
    def season_starts(self, due: list[tuple[str, date, list[dict[str, Any]]]]) -> None:
        """Tell what needs a look before these devices are back from a season: one message for all of them. Each is its
        name, the day it is back, and what season_start.look found."""
        for target in self.notify:
            self.hass.async_create_task(self._send_season_starts(target, due), "off_duty notify")

    async def _send_season_starts(self, target: str, due: list[tuple[str, date, list[dict[str, Any]]]]) -> None:
        try:
            lines = []
            for name, back, look in due[:LINES]:
                said = [
                    await message_text(
                        self.hass,
                        f"season_{one['key']}",
                        entity=self._entity_name(one.get("entity", "")),
                        level=str(one.get("level", "")),
                    )
                    for one in look[:LINES]
                ]
                if len(look) > LINES:
                    said.append(await message_text(self.hass, "summary_more", count=str(len(look) - LINES)))
                # The title says the device and the day when there is only one.
                lines += said if len(due) == 1 else [" · ".join([name, back.isoformat(), *said])]
            if len(due) > LINES:
                lines.append(await message_text(self.hass, "summary_more", count=str(len(due) - LINES)))
            key = "season_title" if len(due) == 1 else "seasons_title"
            title = await message_text(self.hass, key, name=due[0][0], date=due[0][1].isoformat(), count=str(len(due)))
            await async_notify(self.hass, target, title, "\n".join(lines), SEASON_TAG)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    def _entity_name(self, entity: str) -> str:
        """By its name when it still has one."""
        state = self.hass.states.get(entity) if entity else None
        return state.name if state else entity

    @callback
    def season_starts_over(self) -> None:
        """Nothing of it needs a look any more: take the message away."""
        for target in self.notify:
            self.hass.async_create_task(self._take_away(target, SEASON_TAG), "off_duty notify")

    @callback
    def leaving(self, items: list[dict[str, Any]]) -> None:
        """Tell what is worth a look while nobody is home, in the order it is in: one message (leaving.py)."""
        lines: list[_Line] = []
        for item in items:
            about = {"name": self.manager.devices[item["id"]].name}
            if entity := item.get("entity"):
                about["entity"] = self._entity_name(entity)
            lines.append((_LEAVING.get(item["key"], f"{item['key']}_title"), about))
        if len(lines) > LINES:
            lines[LINES:] = [("summary_more", {"count": str(len(lines) - LINES)})]
        for target in self.notify:
            self.hass.async_create_task(
                self._send_lines(target, "leaving_title", lines, LEAVING_TAG), "off_duty notify"
            )

    @callback
    def leaving_over(self) -> None:
        """The holiday is over: take the message away."""
        for target in self.notify:
            self.hass.async_create_task(self._take_away(target, LEAVING_TAG), "off_duty notify")

    # ------------------------------------------------------------------ a login that has expired

    def sign_in(self, names: list[str]) -> None:
        """Tell that the integrations of these devices ask to sign in again: one message for all of them (visits.py)."""
        for target in self.notify:
            self.hass.async_create_task(self._send_sign_in(target, names), "off_duty notify")

    async def _send_sign_in(self, target: str, names: list[str]) -> None:
        try:
            # The title says which device when there is only one.
            lines = names[:LINES] if len(names) > 1 else []
            if len(names) > LINES:
                lines.append(await message_text(self.hass, "summary_more", count=str(len(names) - LINES)))
            key = "sign_in_title" if len(names) == 1 else "sign_ins_title"
            title = await message_text(self.hass, key, name=names[0], count=str(len(names)))
            lines.append(await message_text(self.hass, "sign_in"))
            await async_notify(self.hass, target, title, "\n".join(lines), SIGN_IN_TAG)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    @callback
    def sign_in_over(self) -> None:
        """Somebody signed in, or the devices are back: take the message away."""
        for target in self.notify:
            self.hass.async_create_task(self._take_away(target, SIGN_IN_TAG), "off_duty notify")

    # ------------------------------------------------------------------ a request to wake a device

    async def async_send_ask(self, place: str, state: DeviceState, name: str, ids: dict[str, str]) -> None:
        """Ask one administrator, on the phone that is theirs. Who that is was looked up in asking.py."""
        try:
            who = name or await message_text(self.hass, "ask_somebody")
            title = await message_text(self.hass, "ask_title", who=who, name=state.name)
            actions = await self._actions(ids, place)
            await async_notify(
                self.hass, place, title, await message_text(self.hass, "ask"), ASK_TAG + state.device_id, actions
            )
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", place, err)
            self.manager.log_summary("notify_failed", f"{place}: {err}")

    async def async_send_asked(self, places: list[str], state: DeviceState, answer: str, admin: str) -> None:
        """What an administrator said, in the place of the request. A phone that is no administrator's by now only
        loses the request."""
        still = await owners(self.hass, places)
        for place in places:
            if place not in still:
                await self._take_away(place, ASK_TAG + state.device_id)
                continue
            try:
                title = await message_text(self.hass, "ask_answered_title", name=state.name)
                said = await message_text(self.hass, f"answered_{answer}", who=admin)
                await async_notify(self.hass, place, title, said, ASK_TAG + state.device_id)
            except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
                _LOGGER.warning("Could not send a notification to %s: %s", place, err)

    @callback
    def ask_over(self, places: list[str], device_id: str) -> None:
        """Nobody has to answer any more: take the request away."""
        for place in places:
            self.hass.async_create_task(self._take_away(place, ASK_TAG + device_id), "off_duty notify")

    # ------------------------------------------------------------------ a power cut

    def knows_missing(self, state: DeviceState) -> bool:
        """Whether somebody was told already that this device is gone: by itself, or with others."""
        group = self.manager.causes.get(state.cause or "")
        return bool(state.notified_at or (group and group.notified_at))

    @callback
    def power_cut(
        self,
        between: tuple[str, str] | None,
        total: int,
        fresh: list[DeviceState],
        known: list[DeviceState],
        now: datetime,
    ) -> None:
        """Tell that there was a power cut, and which devices are not back. See power.py.

        `known`: those of them somebody was told of before. For the others that are missing already, and only
        waited to be told, this is the alert.
        """
        for state in fresh:
            if state.missing and not state.cause:
                self._note_told(state, MISSING, now)
                state.steps[MISSING] = Step(report=True)
        named = {state.device_id for state in (*fresh, *known)}
        for group in self.manager.causes.values():
            if not group.notified_at and named.issuperset(self.manager.cause_members(group)):
                group.notified_at, group.held, group.step = now, "", Step(report=True)
        there = {"there": str(total - len(named)), "total": str(total)}
        lines: list[_Line] = [("power", {}), ("power_there", there)]
        if between:
            lines.insert(1, ("power_when", {"start": between[0], "end": between[1]}))
        if self.manager.internet_up is False:
            # Its own alert may be about no other devices than this one, and then it is not sent.
            lines.append(("cause_internet_title", {}))
        names = [state.name for state in fresh[:LINES]]
        told = [state.name for state in known[: LINES - len(names)]]
        if names:
            lines.append(("power_not_back", {"names": ", ".join(names)}))
        if told:
            lines.append(("power_told", {"names": ", ".join(told)}))
        if more := len(named) - len(names) - len(told):
            lines.append(("summary_more", {"count": str(more)}))
        for target in self.notify:
            self.hass.async_create_task(self._send_lines(target, "power_title", lines, POWER_TAG), "off_duty notify")

    @callback
    def power_back(self, names: list[str], named: list[str], second: list[str]) -> None:
        """Devices that were named in the message about a power cut are back, before they had an alert of their own.

        `named`: those of them the `second` places were told of.
        """
        for places, back in ((self.notify, names), (second, named)):
            lines: list[_Line] = [("cause_some_back_title", {"names": ", ".join(back[:LINES])})]
            if len(back) > LINES:
                lines.append(("summary_more", {"count": str(len(back) - LINES)}))
            for target in places if back else []:
                self.hass.async_create_task(
                    self._send_lines(target, "cause_everything_back_title", lines, POWER_BACK_TAG), "off_duty notify"
                )

    async def _send_lines(self, target: str, title: str, lines: list[_Line], tag: str, unanswered: int = 0) -> None:
        try:
            texts = [await message_text(self.hass, key, **about) for key, about in lines]
            message = "\n".join(texts) + await self._unanswered(unanswered)
            await async_notify(self.hass, target, await message_text(self.hass, title), message, tag)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    async def _take_away(self, target: str, tag: str) -> None:
        """Remove a notification, where that can be done: on a phone, and in Home Assistant itself."""
        service = target.removeprefix(f"{NOTIFY}.")
        try:
            if service.startswith(_PHONE) and self.hass.services.has_service(NOTIFY, service):
                about = {"message": "clear_notification", "data": {"tag": tag}}
                await self.hass.services.async_call(NOTIFY, service, about, blocking=True)
            elif service == _SIDEBAR:
                await self.hass.services.async_call(_SIDEBAR, "dismiss", {"notification_id": tag}, blocking=True)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.debug("Could not take a notification away from %s: %s", target, err)

    # ------------------------------------------------------------------ do not disturb

    def told_at(self, state: DeviceState, kind: str) -> datetime | None:
        """When this alert was last sent, or None when nobody was told."""
        return getattr(state, f"{kind}_told_at" if kind in ATTENTION else "notified_at")

    def _note_told(self, state: DeviceState, kind: str, now: datetime | None) -> None:
        setattr(state, f"{kind}_told_at" if kind in ATTENTION else "notified_at", now)
        if now:
            # Nothing of it is left to tell.
            state.held.pop(kind, None)

    @callback
    def replaced(self, state: DeviceState, kind: str) -> None:
        """This alert ends because another one about the same device says more, and that one may have to wait.

        Kept, so that whoever was told of the first still hears when the device is back.
        """
        if self.quiet_window and self._was_told(state, kind):
            state.held[kind] = OVER
        if step := state.steps.get(kind):
            # The same outage: who got it, and since when nobody reacts.
            state.steps[MISSING] = replace(step, to=list(step.to))

    def _was_told(self, state: DeviceState, kind: str) -> bool:
        """Whether somebody got a message that this is wrong, and none that it is solved."""
        return bool(self.told_at(state, kind)) or state.held.get(kind) in (ANEW, AGAIN, ON_IT)

    def waits(self, state: DeviceState, kind: str) -> bool:
        """Whether an alert has to wait now, the first time as well as a repeat.

        A device that must stay on and is gone, or reports a value that is wrong or stuck, never waits, unless its
        own rule says that it can. Nor do its repeats: nobody may have heard the first one.
        """
        if self.quiet_window is None:
            return False
        return kind not in CRITICAL or bool(state.rule.get(CONF_CAN_WAIT))

    def cause_waits(self, group: Group) -> bool:
        """The same for a shared alert: it waits when every device it names can."""
        if self.quiet_window is None:
            return False
        devices = self.manager.devices
        return all(devices[d].rule.get(CONF_CAN_WAIT) for d in self.manager.cause_members(group))

    def answer_waits(self, told_at: datetime | None, device_id: str = "") -> bool:
        """Whether what came of an alert has to wait: that it is solved, or that somebody is on it.

        Not when the alert itself was sent in these hours, or somebody pressed "Turn on again" in them: whoever
        was woken by it, or is on the way, is to know.
        """
        going_on = self.quiet_window
        if going_on is None:
            return False
        asked = self._asked.get(device_id)
        return not any(at and at >= going_on.began for at in (told_at, asked))

    def _first_waits(self, state: DeviceState, kind: str) -> bool:
        """Hold a new alert back when it has to wait. Returns whether it does."""
        unsaid = [k for k in (KINDS if kind in KINDS else (kind,)) if state.held.get(k) == OVER]
        for old in unsaid:
            # That it was solved is no longer so. Who got it is still to hear when it is.
            del state.held[old]
            if before := state.steps.pop(old, None):
                step = state.steps.setdefault(kind, Step())
                step.to += [place for place in before.to if place not in step.to]
        if not self.notify or not self.waits(state, kind):
            return False
        self._hold(state, kind, ANEW if unsaid else NEW)
        return True

    def _repeat_waits(self, state: DeviceState, kind: str) -> bool:
        if not self.waits(state, kind):
            return False
        # Nobody was told when there was no place to send it to.
        self._hold(state, kind, AGAIN if self.told_at(state, kind) else NEW)
        return True

    def _over_waits(self, state: DeviceState, kind: str) -> bool:
        """Hold back that an alert is solved, when that has to wait. Returns whether it does."""
        if not self.notify or not self.answer_waits(self._last_told(state, kind), state.device_id):
            return False
        self._hold(state, kind, OVER)
        return True

    def log_held(self, log: Callable[[str], None]) -> None:
        if going_on := self.quiet_window:
            log(f"Do not disturb until {dt_util.as_local(going_on.ends).strftime('%H:%M')}")

    def _hold(self, state: DeviceState, kind: str, what: str) -> None:
        """Keep it for the end. In the log once, not for each thing that happens to it until then."""
        if kind not in state.held:
            self.log_held(partial(self.manager.log_action, state, "held_back"))
        state.held[kind] = what

    def _hold_cause(self, group: Group, what: str) -> None:
        if not group.held:
            self.log_held(partial(self.manager.log_cause, group.cause, "held_back"))
        group.held = what

    @callback
    def holiday_waits(self, title: str) -> bool:
        """Hold back a message that holiday mode started or ended by itself. Returns whether it has to wait.

        One that ends before anybody heard that it started is nothing to tell, and the other way round.
        """
        if self.quiet_window is None:
            self.holiday_held = ""
            return False
        if self.holiday_held:
            self.holiday_held = ""
        else:
            self.holiday_held = title
            self.log_held(partial(self.manager.log_holiday, "held_back"))
        return True

    @callback
    def mode_waits(self, mode_id: str, started: bool) -> bool:
        """Hold back a message that a mode started or ended by itself, as `holiday_waits` does."""
        if self.quiet_window is None:
            self.modes_held.pop(mode_id, None)
            return False
        if self.modes_held.pop(mode_id, None) is None:
            self.modes_held[mode_id] = started
            self.log_held(partial(self.manager.log_holiday, "held_back"))
        return True

    @callback
    def holiday_told(self) -> None:
        """The report says that the holiday is over: that does not have to be told at the end of Do not disturb."""
        if self.holiday_held == _HOLIDAY[1]:
            self.holiday_held = ""

    def saved(self) -> dict[str, Any]:
        """What waits and is not kept with a device or a cause. For the store."""
        modes = {"modes": self.modes_held} if self.modes_held else {}
        return {"causes": self.causes_over, "holiday": self.holiday_held, **modes}

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before Do not disturb has nothing."""
        saved = saved if isinstance(saved, dict) else {}
        causes = saved.get("causes")
        for key, over in (causes if isinstance(causes, dict) else {}).items():
            if isinstance(over, dict) and over.get("title") in _CAUSE_OVER and isinstance(over.get("back"), list):
                self.causes_over[key] = {**over, "name": str(over.get("name") or "")}
                to = over.get("to")
                self.causes_over[key]["to"] = [p for p in to if isinstance(p, str)] if isinstance(to, list) else []
        holiday = saved.get("holiday")
        self.holiday_held = holiday if holiday in _HOLIDAY else ""
        modes = saved.get("modes")
        self.modes_held = {str(k): bool(v) for k, v in (modes if isinstance(modes, dict) else {}).items()}

    def _unsure(self, state: DeviceState, kind: str) -> bool:
        """It was solved, but it looks wrong again: soon there is an alert, or it is really solved."""
        if kind in KINDS:
            return bool(state.unavailable_since or state.off_since or any(getattr(state, k) for k in KINDS))
        return kind == VALUE_WRONG and state.value_since is not None

    @callback
    def release(self, now: datetime) -> bool:
        """Send what waited and does not have to any longer, in one message. Returns whether there was any.

        That is all of it when the hours are over, or Do not disturb was turned off. In the middle of them it is
        an alert whose rule no longer lets it wait. What is still wrong comes first, then what was solved. What
        was wrong and solved itself before anybody was told is not in it: `end` took it out.

        One alert alone goes as it always does, with its text and its buttons.
        """
        devices, groups = self.manager.devices.values(), self.manager.causes.values()
        held = self.causes_over or self.holiday_held or self.modes_held
        if not (held or any(s.held for s in devices) or any(g.held for g in groups)):
            return False
        quiet = self.quiet_window is not None
        # The lines about what is wrong, and for each what sends it by itself and what notes that it was told.
        wrong: list[_Line] = []
        alone: list[tuple[Callable[[], None], Callable[[], None]]] = []
        solved: list[_Line] = []
        # And of the devices that are gone what was done with their spare.
        spares: list[tuple[DeviceState, _Line]] = []
        # What the second places that got an alert are told of it.
        second: dict[str, list[_Line]] = {}

        def tell_second(step: Step | None, line: _Line) -> None:
            for place in self.manager.escalation.got(step):
                second.setdefault(place, []).append(line)

        changed = False
        for state in devices:
            about = {"name": state.name}
            for kind, what in list(state.held.items()):
                if what == OVER:
                    if not quiet and not self._unsure(state, kind):
                        del state.held[kind]
                        solved.append((_OVER_TITLES[kind], about))
                        step = state.steps.pop(kind, None)
                        tell_second(step, solved[-1])
                        if state.spare and state.spare.over and (still := self._spare_still(state)):
                            solved.append(still)
                            tell_second(step, still)
                        changed = True
                    continue
                still = state.maintenance if kind == WORKED_ON else state.alert_open(kind)
                # That somebody is on it is an answer, and waits also for an alert that does not.
                if still and ((quiet and what == ON_IT) or self.waits(state, kind)):
                    continue
                del state.held[kind]
                changed = True
                if not still or self._ignored(f"{kind}_{state.device_id}"):
                    continue
                if what != ON_IT:
                    wrong.append((f"{kind}_title", about))
                    if kind == WORKED_ON:
                        alone.append((partial(self._tell_worked_on, state, now), lambda: None))
                    else:
                        tell = self._tell_attention if kind in ATTENTION else self._tell
                        note = partial(self._note_told, state, kind, now)
                        alone.append((partial(tell, state, kind, now), note))
                        if kind in KINDS and (line := self.manager.spares.line(state)):
                            spares.append((state, line))
                if kind in state.seen:
                    wrong.append(("seen_title", about))
                    tell_second(state.steps.get(kind), wrong[-1])
        for group in groups:
            if not group.held or (quiet and group.held == ON_IT) or self.cause_waits(group):
                continue
            what, group.held = group.held, ""
            changed = True
            if self._ignored(f"cause_{group.cause.key}"):
                continue
            if what != ON_IT:
                wrong.append((f"cause_{group.cause.kind}_title", {"name": group.cause.name, "kind": group.cause.kind}))
                alone.append((partial(self._tell_cause, group, now), partial(setattr, group, "notified_at", now)))
            if group.seen_at:
                wrong.append(("seen_title", {"name": group.cause.name, "kind": group.cause.kind}))
                tell_second(group.step, wrong[-1])
        if not quiet:
            for over in self.causes_over.values():
                names = self._names(over["back"])
                if over["title"] != _CAUSE_OVER[0] or names:
                    solved.append((over["title"], {"name": over["name"], "names": ", ".join(names[:CAUSE_NAMES])}))
                    tell_second(Step(to=over.get("to") or []), solved[-1])
            changed |= bool(held)
            self.causes_over = {}
            # Somebody may have ended it, or started another one, by hand.
            if self.holiday_held and (self.holiday_held == _HOLIDAY[0]) == bool(self.manager.on_holiday):
                solved.append((self.holiday_held, {}))
            self.holiday_held = ""
            for mode_id, started in self.modes_held.items():
                # Or turned it on or off by hand, or deleted it.
                if (mode := self.manager.modes.get(mode_id)) and (mode_id in self.manager.modes.on) == started:
                    solved.append(("mode_started_title" if started else "mode_ended_title", {"name": mode.name}))
            self.modes_held = {}
        for target, lines in second.items():
            self.hass.async_create_task(self._send_waited(target, lines), "off_duty notify")
        if not self.notify or not (wrong or solved):
            return changed
        if len(alone) == len(wrong) == 1 and not solved:
            alone[0][0]()
            return changed
        for _, note in alone:
            note()
        for state, _ in spares:
            state.spare.told = True
        lines = [*wrong, *(line for _, line in spares), *solved]
        for target in self.notify:
            self.hass.async_create_task(self._send_waited(target, lines), "off_duty notify")
        return changed

    async def _send_waited(self, target: str, lines: list[_Line]) -> None:
        try:
            texts: list[str] = []
            for key, about in lines[:LINES]:
                if not about.get("name", "-"):
                    # "Everything" and the internet have no name of their own.
                    nameless = _NAMELESS.get(about.get("kind", ""), _NAMELESS[EVERYTHING])
                    about = {**about, "name": await message_text(self.hass, nameless)}
                texts.append(await message_text(self.hass, key, **about))
            if len(lines) > LINES:
                texts.append(await message_text(self.hass, "summary_more", count=str(len(lines) - LINES)))
            title = await message_text(self.hass, "waited_title")
            await async_notify(self.hass, target, title, "\n".join(texts), WAITED_TAG)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_summary("notify_failed", f"{target}: {err}")

    # ------------------------------------------------------------------ buttons on a phone

    def _buttons(
        self, about: str, kind: str, actions: list[str], now: datetime, second: list[str] | None = None
    ) -> dict[str, str]:
        """New buttons for an alert, by what they do: none when no phone is told, since nothing else shows them.

        `second`: where it was sent on to. The buttons that are out there already go on working then, on every phone.
        """
        places = (*self.notify, *(second or ()))
        to_phone = self.with_buttons and any(target.startswith(f"{NOTIFY}.{_PHONE}") for target in places)
        give = self.buttons.share if second else self.buttons.offer
        return give(about, kind, actions if to_phone else [], now, places)

    def _seen_button(self, urgent: bool = False) -> list[str]:
        """ "I am on it" stops the repeats, tells the others and keeps an `urgent` alert from being sent on.

        Only where there is one of these.
        """
        others = len(self.notify) > 1 or (urgent and self.manager.escalation.places)
        return [SEEN] if self.repeat_hours or others else []

    def _offered(self, state: DeviceState, kind: str) -> list[str]:
        """The buttons an alert about a device that is gone gets. See buttons.py."""
        if not state.must_stay_on:
            # Did not come back: Off Duty has no switch of it to turn on, and nobody works on it.
            return [*self._seen_button(), ON_PURPOSE]
        # Turning it on only where Off Duty can: the rule names its switch, and that switch says "off".
        switch = self.hass.states.get(state.rule.get(CONF_ENTITY) or "")
        can_turn_on = switch is not None and switch.state == "off"
        without = {TURN_ON: not can_turn_on, SEEN: not self._seen_button(urgent=True)}
        return [action for action in ACTIONS if not without.get(action)][:MOST]

    async def _actions(self, ids: dict[str, str], target: str) -> list[dict[str, Any]]:
        """The buttons as the apps want them. `ids`: the text each one sends back, by what it does."""
        return [
            {
                "action": self.buttons.at(text, target) if action in _BY_PLACE else text,
                "title": await message_text(self.hass, f"button_{action}"),
                # Not from a locked phone that lies on the table.
                **({"authenticationRequired": True} if action in UNLOCKED else {}),
                # Red on an iPhone: this one ends the watching for now.
                **({"destructive": True} if action == ON_PURPOSE else {}),
            }
            for action, text in ids.items()
        ]

    async def async_pressed(
        self, device_id: str, kind: str, action: str, fresh: bool, user_id: str | None, place: str | None = None
    ) -> None:
        """A button of the alert `kind` of this device was pressed. Do it, and say on the phones what came of it.

        `fresh`: the button was not used before and its time is not over. Otherwise nothing is done. `place`: on
        which phone, for a button that differs from phone to phone.
        """
        if kind == CAUSE:
            # Its one button is "I am on it".
            group = self.manager.causes.get(device_id)
            if group is None:
                return
            _LOGGER.info("Button %s on the alert about %s, pressed by user %s", action, group.cause.name, user_id)
            told = [*self.notify, *self.manager.escalation.got(group.step)]
            here = [place] if place in told else told
            if not fresh or not self.manager.async_seen_cause(device_id, place):
                self._send_cause(group, "asked_handled_title", "asked_handled", [], tag="button", to=here)
            return
        state = self.manager.devices.get(device_id)
        if state is None:
            return
        # Who got the alert, before the press ends it.
        told = self.everybody(state, kind)
        if fresh and action == TURN_ON:
            self._asked[device_id] = dt_util.utcnow()
        done = await self.manager.async_asked(device_id, kind, action, place) if fresh else ASKED_HANDLED
        _LOGGER.info("Button %s on the alert %s of %s, pressed by user %s: %s", action, kind, state.name, user_id, done)
        if done == ASKED_ON:
            # The message that Off Duty turned it on is on its way, in the place of the alert.
            return
        if done in (ASKED_SEEN, ASKED_CHARGED):
            # The others were told. Whoever pressed knows.
            return
        if done == ASKED_HANDLED:
            # Beside whatever is shown about the device now: it may be a newer alert, which must stay.
            # An answer that nothing was done is for whoever pressed. Not known which phone that was: for all.
            here = [place] if place in told else told
            self._send(state, "asked_handled_title", "asked_handled", tag="button", to=here)
            return
        # In the place of the alert, on every phone that got it. After a try to turn it on, with the buttons
        # that are left: when the switch stays off, "working on it" is still the next thing to say.
        ids = self.buttons.left(device_id, kind, dt_util.utcnow()) if done in (ASKED_STILL_OFF, ASKED_REFUSED) else {}
        if done in (ASKED_STILL_OFF, ASKED_REFUSED) and (step := state.steps.get(kind)) and step.since:
            # Whoever pressed is told now. When nothing more happens, the alert is sent on as many minutes later.
            step.since = dt_util.utcnow()
        self._send(state, f"asked_{done}_title", f"asked_{done}", buttons=ids, to=told, count=str(TURN_ON_PER_HOUR))

    # ------------------------------------------------------------------ a test

    async def async_send_test(self, place: str) -> None:
        """Send one place a sample of an alert, as a real one goes out, with "TEST" before it.

        Its buttons are the ones a real one has, behind one that says it arrived. They have tickets of their own
        kind, so no press can do anything to a device. Raises what the notifier raises.
        """
        now = dt_util.utcnow()
        sample = samples(self.hass)[place]
        actions: list[str] = []
        if self.with_buttons and place.startswith(f"{NOTIFY}.{_PHONE}"):
            real = [action for action in ACTIONS if action != SEEN or self._seen_button(urgent=True)]
            actions = [ARRIVED, *real][:MOST]
        sample.buttons = bool(actions)
        ids = self.buttons.offer(place, TEST, actions, now, (place,))
        title = await message_text(self.hass, "switched_off_title", name=await message_text(self.hass, "test_name"))
        lasted = await lasted_text(self.hass, round(self.manager.missing_minutes))
        message = await message_text(self.hass, "switched_off", lasted=lasted)
        try:
            await async_notify(
                self.hass,
                place,
                await message_text(self.hass, "test_title", title=title),
                f"{message}\n{await message_text(self.hass, 'test')}",
                TEST_TAG,
                await self._actions(ids, place),
            )
        except Exception:
            self.buttons.close(place, TEST)
            raise
        sample.sent = True
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def async_test_pressed(self, place: str) -> None:
        """A button under a test was pressed: so it arrived. Say so in the panel, and in its place on the phone."""
        if sample := samples(self.hass).get(place):
            sample.seen_after = max(0.0, round((dt_util.utcnow() - sample.at).total_seconds(), 1))
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)
        try:
            title, message = [await message_text(self.hass, key) for key in ("test_seen_title", "test_seen")]
            await async_notify(self.hass, place, title, message, TEST_TAG)
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not answer a test on %s: %s", place, err)

    @callback
    def _send(
        self,
        state: DeviceState,
        title: str,
        message: str,
        minutes: int = 0,
        tag: str = "",
        buttons: dict[str, str] | None = None,
        to: list[str] | None = None,
        unanswered: int = 0,
        line: _Line | None = None,
        spare: bool = False,
        **values: str,
    ) -> None:
        """Send the texts with these keys, to every place alerts go to or `to` these.

        `minutes` is how long it has lasted, and `unanswered` for how many of them nobody reacted. `line`: one more
        line. `spare`: say what came of turning on its spare, once that is known.

        A notification replaces the one before it with the same tag: the warnings have their own, so that
        one about a battery does not take the place of one that says the device is missing.
        """
        for target in self.notify if to is None else to:
            self.hass.async_create_task(
                self._send_one(
                    state, target, title, message, minutes, tag, values, buttons or {}, unanswered, line, spare
                ),
                "off_duty notify",
            )

    async def _send_one(
        self,
        state: DeviceState,
        target: str,
        title: str,
        message: str,
        minutes: int,
        tag: str,
        values: dict[str, str],
        buttons: dict[str, str],
        unanswered: int,
        line: _Line | None,
        spare: bool,
    ) -> None:
        name = state.name
        try:
            if spare:
                line = await self.manager.spares.line_soon(state)
            lasted = await lasted_text(self.hass, minutes)
            await async_notify(
                self.hass,
                target,
                await message_text(self.hass, title, name=name),
                await message_text(self.hass, message, lasted=lasted, **values)
                + await self._more([line] if line else [])
                + await self._unanswered(unanswered),
                f"off_duty_{state.device_id}{f'_{tag}' if tag else ''}",
                await self._actions(buttons, target),
            )
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_action(state, "notify_failed", f"{target}: {err}")
