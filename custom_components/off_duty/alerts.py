"""Alerts about a device that should be there and is not: a Repairs issue and a notification."""

from __future__ import annotations

import logging
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.translation import async_get_translations
from homeassistant.util import dt as dt_util

from .buttons import ACTIONS, CAUSE, MOST, ON_PURPOSE, SEEN, TURN_ON, UNLOCKED, Buttons, buttons
from .causes import EVERYTHING, Group
from .const import (
    ATTENTION_REPEAT_HOURS,
    BATTERY_CLEAR_MARGIN,
    CONF_ALERT_BUTTONS,
    CONF_BATTERY_BELOW,
    CONF_ENTITY,
    CONF_NOTIFY,
    CONF_NOTIFY_REPEAT,
    CONF_QUIET_HOURS,
    CONF_STUCK_HOURS,
    CONF_VALUE_MINUTES,
    DEFAULT_STUCK_HOURS,
    DEFAULT_VALUE_MINUTES,
    DOMAIN,
    PANEL_URL_PATH,
    SEEN_HOURS,
    TURN_ON_PER_HOUR,
)
from .health import stuck_text, value_texts
from .rule_health import ENTITY_DISABLED, ENTITY_GONE, ENTITY_UNAVAILABLE, Problem

if TYPE_CHECKING:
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
ATTENTION = (BATTERY_LOW, QUIET, VALUE_WRONG, STUCK)
# As urgent as a device that is gone. The other two are warnings, and are told once a day at most.
URGENT = (VALUE_WRONG, STUCK)
# The alerts "I am on it" can be said about, each for itself. The one that devices share has it too.
SEEN_KINDS = (*KINDS, *ATTENTION)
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
# How many devices a notification about a cause names. Its Repairs issue names them all.
CAUSE_NAMES = 3
# Not an alert about the device: somebody said they work on it, without an end, and that was long ago.
WORKED_ON = "worked_on"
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

    @property
    def notify(self) -> list[str]:
        return list(self.manager.entry.options.get(CONF_NOTIFY, []))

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
        self._tell(state, kind, now)

    @callback
    def end(self, state: DeviceState, kind: str, back: bool) -> None:
        """Stop alerting. With `back`, say so to whoever got the alert."""
        self.delete_issue(state.device_id, kind)
        self.buttons.close(state.device_id, kind)
        # The next time is a new alert, that nobody has seen.
        state.seen.pop(kind, None)
        if state.notified_at and back:
            if kind == SWITCHED_OFF:
                self._send(state, "on_again_title", "on_again")
            else:
                self._send(state, "back_title", "back")
        state.notified_at = None

    @callback
    def turned_on(self, state: DeviceState) -> None:
        """Tell that Off Duty switched the device on again."""
        self._send(state, "on_again_title", "turned_on_after_outage" if state.was_on else "turned_on")

    @callback
    def still_worked_on(self, state: DeviceState, now: datetime) -> None:
        """Remind that nobody said the work on this device is done: it is not watched all that time."""
        self._create_worked_on(state)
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
        self._tell_cause(group, now)

    @callback
    def repeat_cause(self, group: Group, now: datetime) -> bool:
        """Send the alert about the cause again when it is time: one for all its devices."""
        if not self.repeat_hours or not self.notify:
            return False
        if group.notified_at and now - group.notified_at < timedelta(hours=self.repeat_hours):
            return False
        if group.seen_at or self._ignored(f"cause_{group.cause.key}"):
            return False
        self._tell_cause(group, now)
        return True

    @callback
    def _tell_cause(self, group: Group, now: datetime) -> None:
        if not self.notify:
            return
        group.notified_at = now
        kind = group.cause.kind
        names = self._names(self.manager.cause_members(group))
        ids = self._buttons(group.cause.key, CAUSE, self._seen_button(), now)
        self._send_cause(group, f"cause_{kind}_title", f"cause_{kind}", names, buttons=ids, count=str(group.behind))

    @callback
    def end_cause(self, group: Group, back: list[str], still: list[str], cause_back: bool) -> None:
        """The alert about a cause is over. Say so once, with who is back and who is not.

        `still`: the devices that are missing all the same. Each gets an alert of its own after this.
        """
        ir.async_delete_issue(self.hass, DOMAIN, f"cause_{group.cause.key}")
        self.buttons.close(group.cause.key, CAUSE)
        if not group.notified_at or not (back or cause_back):
            return
        if not cause_back:
            # The devices are back, although the hub is not.
            self._send_cause(group, "cause_some_back_title", "cause_hub_still", self._names(back))
        else:
            title = "cause_everything_back_title" if group.cause.kind == EVERYTHING else "back_title"
            message = "cause_back_some" if still else "cause_back"
            self._send_cause(group, title, message, self._names(still), count=str(len(back)))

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
        **values: str,
    ) -> None:
        """Send the texts with these keys about a cause, to everybody or `to` some of them.

        At most a few `names` are written out.
        """
        for target in self.notify if to is None else to:
            self.hass.async_create_task(
                self._send_cause_one(group, target, title, message, names, tag, values, buttons or {}),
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
    ) -> None:
        cause = group.cause
        try:
            listed = ", ".join(names[:CAUSE_NAMES])
            if len(names) > CAUSE_NAMES:
                more = str(len(names) - CAUSE_NAMES)
                listed = await message_text(self.hass, "cause_more", names=listed, count=more)
            # "Everything" has no name of its own.
            name = cause.name or await message_text(self.hass, "cause_everything_title")
            about = {"name": name, "names": listed, "watched": str(len(names)), **values}
            await async_notify(
                self.hass,
                target,
                await message_text(self.hass, title, **about),
                await message_text(self.hass, message, **about),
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
        self._tell_attention(state, kind, now)

    @callback
    def end_attention(self, state: DeviceState, kind: str, back: bool) -> None:
        """Stop warning. With `back`, say that it is over to whoever was told."""
        self.delete_issue(state.device_id, kind)
        self.buttons.close(state.device_id, kind)
        state.seen.pop(kind, None)
        if getattr(state, f"{kind}_told_at") and back:
            if kind == BATTERY_LOW:
                self._send(state, "battery_ok_title", "battery_ok", tag=kind)
            elif kind == VALUE_WRONG:
                self._send(state, "value_ok_title", "value_ok", tag=kind, **self._value(state))
            elif kind == STUCK:
                self._send(state, "stuck_ok_title", "stuck_ok", tag=kind, entity=stuck_text(self.hass, state.rule))
            else:
                self._send(state, "heard_again_title", "heard_again", tag=kind)
        setattr(state, f"{kind}_told_at", None)

    @callback
    def repeat_attention(self, state: DeviceState, kind: str, now: datetime) -> bool:
        """Tell again when the alerts are repeated at all, but once a day at most: a low battery is no emergency.

        A value that is wrong or stuck is one: that is told again as often as the other alerts.
        """
        if not self.repeat_hours or not self.notify:
            return False
        told = getattr(state, f"{kind}_told_at")
        hours = self.repeat_hours if kind in URGENT else max(self.repeat_hours, ATTENTION_REPEAT_HOURS)
        if told and now - told < timedelta(hours=hours):
            return False
        if kind in state.seen or self._ignored(f"{kind}_{state.device_id}"):
            return False
        self._tell_attention(state, kind, now)
        return True

    @callback
    def _tell_attention(self, state: DeviceState, kind: str, now: datetime) -> None:
        if not self.notify:
            return
        setattr(state, f"{kind}_told_at", now)
        ids = self._buttons(state.device_id, kind, self._seen_button(), now)
        if kind == QUIET:
            minutes = round((now - state.last_heard).total_seconds() / 60) if state.last_heard else 0
            self._send(state, "quiet_title", "quiet", minutes, tag=kind, buttons=ids)
        elif kind == VALUE_WRONG:
            minutes = round((now - state.value_since).total_seconds() / 60) if state.value_since else 0
            about = self._value(state)
            self._send(state, "value_wrong_title", "value_wrong", minutes, tag=kind, buttons=ids, **about)
        elif kind == STUCK:
            minutes = round((now - state.stuck_since).total_seconds() / 60) if state.stuck_since else 0
            entity = stuck_text(self.hass, state.rule)
            self._send(state, "stuck_title", "stuck", minutes, tag=kind, buttons=ids, entity=entity)
        elif state.battery is None:
            self._send(state, "battery_low_title", "battery_low_no_level", tag=kind, buttons=ids)
        else:
            level = f"{state.battery:g}"
            self._send(state, "battery_low_title", "battery_low", tag=kind, buttons=ids, level=level)

    def _value(self, state: DeviceState) -> dict[str, str]:
        return value_texts(self.hass, state.rule, state.value)

    @callback
    def repeat(self, state: DeviceState, kind: str, now: datetime) -> bool:
        """Send the alert again when it is time, unless its Repairs issue was ignored or somebody is on it."""
        if not self.repeat_hours or not self.notify:
            return False
        if state.notified_at and now - state.notified_at < timedelta(hours=self.repeat_hours):
            return False
        if kind in state.seen or self._ignored(f"{kind}_{state.device_id}"):
            return False
        self._tell(state, kind, now)
        return True

    @callback
    def _ignored(self, issue_id: str) -> bool:
        """Whether somebody chose Ignore on this Repairs issue."""
        issue = ir.async_get(self.hass).async_get_issue(DOMAIN, issue_id)
        return issue is not None and issue.dismissed_version is not None

    # ------------------------------------------------------------------ somebody is on it

    @callback
    def seen(self, state: DeviceState, kind: str, place: str | None) -> None:
        """Tell the others that somebody is on it, in the place of the alert. Not who.

        `place`: where that was said, when it is known. That one knows already.
        """
        tag = kind if kind in ATTENTION else ""
        self._send(state, "seen_title", "seen", tag=tag, to=self._others(place), hours=str(SEEN_HOURS))

    @callback
    def seen_cause(self, group: Group, place: str | None) -> None:
        self._send_cause(group, "seen_title", "seen", [], to=self._others(place), hours=str(SEEN_HOURS))

    def _others(self, place: str | None) -> list[str]:
        return [target for target in self.notify if target != place]

    @callback
    def again(self, state: DeviceState, kind: str, now: datetime) -> None:
        """Somebody was on it, and it is not solved: send the alert once more, also when alerts are not repeated."""
        if self._ignored(f"{kind}_{state.device_id}"):
            return
        if kind in ATTENTION:
            self._tell_attention(state, kind, now)
        else:
            self._tell(state, kind, now)

    @callback
    def again_cause(self, group: Group, now: datetime) -> None:
        if not self._ignored(f"cause_{group.cause.key}"):
            self._tell_cause(group, now)

    @callback
    def _tell(self, state: DeviceState, kind: str, now: datetime) -> None:
        if not self.notify:
            return
        state.notified_at = now
        since = {MISSING: state.unavailable_since, NOT_BACK: state.expected_since}.get(kind, state.off_since)
        minutes = round((now - since).total_seconds() / 60) if since else 0
        ids = self._buttons(state.device_id, kind, self._offered(state, kind), now)
        if kind == MISSING:
            self._send(state, "missing_title", "missing", minutes, buttons=ids)
        elif kind == SWITCHED_OFF:
            key = "switched_off_tried" if state.tried_turning_on else "switched_off"
            if state.reload_tried:
                key = "switched_off_reloaded"
            self._send(state, "switched_off_title", key, minutes, buttons=ids)
        else:
            self._send(state, "not_back_title", "not_back", minutes, buttons=ids)

    # ------------------------------------------------------------------ buttons on a phone

    def _buttons(self, about: str, kind: str, actions: list[str], now: datetime) -> dict[str, str]:
        """New buttons for an alert, by what they do: none when no phone is told, since nothing else shows them."""
        to_phone = self.with_buttons and any(target.startswith(f"{NOTIFY}.{_PHONE}") for target in self.notify)
        return self.buttons.offer(about, kind, actions if to_phone else [], now, tuple(self.notify))

    def _seen_button(self) -> list[str]:
        """ "I am on it" stops the repeats and tells the others: only where there is one or the other."""
        return [SEEN] if self.repeat_hours or len(self.notify) > 1 else []

    def _offered(self, state: DeviceState, kind: str) -> list[str]:
        """The buttons an alert about a device that is gone gets. See buttons.py."""
        if not state.must_stay_on:
            # Did not come back: Off Duty has no switch of it to turn on, and nobody works on it.
            return [*self._seen_button(), ON_PURPOSE]
        # Turning it on only where Off Duty can: the rule names its switch, and that switch says "off".
        switch = self.hass.states.get(state.rule.get(CONF_ENTITY) or "")
        can_turn_on = switch is not None and switch.state == "off"
        without = {TURN_ON: not can_turn_on, SEEN: not self._seen_button()}
        return [action for action in ACTIONS if not without.get(action)][:MOST]

    async def _actions(self, ids: dict[str, str], target: str) -> list[dict[str, Any]]:
        """The buttons as the apps want them. `ids`: the text each one sends back, by what it does."""
        return [
            {
                "action": self.buttons.at(text, target) if action == SEEN else text,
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
        # An answer that nothing was done is for whoever pressed. Not known which phone that was: for all.
        here = [place] if place in self.notify else None
        if kind == CAUSE:
            # Its one button is "I am on it".
            group = self.manager.causes.get(device_id)
            if group is None:
                return
            _LOGGER.info("Button %s on the alert about %s, pressed by user %s", action, group.cause.name, user_id)
            if not fresh or not self.manager.async_seen_cause(device_id, place):
                self._send_cause(group, "asked_handled_title", "asked_handled", [], tag="button", to=here)
            return
        state = self.manager.devices.get(device_id)
        if state is None:
            return
        done = await self.manager.async_asked(device_id, kind, action, place) if fresh else ASKED_HANDLED
        _LOGGER.info("Button %s on the alert %s of %s, pressed by user %s: %s", action, kind, state.name, user_id, done)
        if done == ASKED_ON:
            # The message that Off Duty turned it on is on its way, in the place of the alert.
            return
        if done == ASKED_SEEN:
            # The others were told. Whoever pressed knows.
            return
        if done == ASKED_HANDLED:
            # Beside whatever is shown about the device now: it may be a newer alert, which must stay.
            self._send(state, "asked_handled_title", "asked_handled", tag="button", to=here)
            return
        # In the place of the alert, on every phone that got it. After a try to turn it on, with the buttons
        # that are left: when the switch stays off, "working on it" is still the next thing to say.
        ids = self.buttons.left(device_id, kind, dt_util.utcnow()) if done in (ASKED_STILL_OFF, ASKED_REFUSED) else {}
        self._send(state, f"asked_{done}_title", f"asked_{done}", buttons=ids, count=str(TURN_ON_PER_HOUR))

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
        **values: str,
    ) -> None:
        """Send the texts with these keys, to everybody or `to` some of them. `minutes` is how long it has lasted.

        A notification replaces the one before it with the same tag: the warnings have their own, so that
        one about a battery does not take the place of one that says the device is missing.
        """
        for target in self.notify if to is None else to:
            self.hass.async_create_task(
                self._send_one(state, target, title, message, minutes, tag, values, buttons or {}), "off_duty notify"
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
    ) -> None:
        name = state.name
        try:
            lasted = await lasted_text(self.hass, minutes)
            await async_notify(
                self.hass,
                target,
                await message_text(self.hass, title, name=name),
                await message_text(self.hass, message, lasted=lasted, **values),
                f"off_duty_{state.device_id}{f'_{tag}' if tag else ''}",
                await self._actions(buttons, target),
            )
        except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
            _LOGGER.warning("Could not send a notification to %s: %s", target, err)
            self.manager.log_action(state, "notify_failed", f"{target}: {err}")
