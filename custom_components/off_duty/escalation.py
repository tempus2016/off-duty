"""An alert nobody reacts to goes to a second list of places as well, once for each outage.

Off until somebody chooses such places. Only the alerts that cannot wait (`CRITICAL` in alerts.py): a device that
must stay on is missing or switched off, or a value of it is wrong or stuck, and the one alert that several devices
share. A warning about a battery is never sent on.

The minutes count from when the alert was sent for the first time, by the clock: they go on through a reload and a
restart of Home Assistant. Nothing is sent on in the first minutes after a start, while the devices are still on
their way.

A reaction stops it: "I am on it", "It is off on purpose", "Working on it", or Ignore on the Repairs issue. The last
three end the alert or its repeats for good. When "I am on it" is over after a day, or a device joins the shared
alert that whoever is on it does not know about, the minutes begin again. "Turn on again" is no more than a try:
when the switch stays off, the minutes begin again as well, because whoever pressed it may think it is solved.

The message after a power cut stands for the alerts of all the devices it names. So it is sent on once too, as one
message, and not one for each device.

Whoever got the alert this way also hears how it ends. `Step.to` is kept for that, for as long as the alert is open
or its end waits for the end of Do not disturb.
"""

from __future__ import annotations

from collections.abc import Iterator
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import callback
from homeassistant.util import dt as dt_util

from .const import CONF_ESCALATE_MINUTES, CONF_ESCALATE_TO, DEFAULT_ESCALATE_MINUTES

if TYPE_CHECKING:
    from .causes import Group
    from .manager import DeviceState, OffDutyManager


@dataclass
class Step:
    """How far one alert is on its way to the second places."""

    # The minutes count from here. None while they do not count: nobody was told yet, or somebody is on it.
    since: datetime | None = None
    # When it was sent on, and where to. `to` can also be of an alert before this one, when nobody there was told
    # that it was over.
    at: datetime | None = None
    to: list[str] = field(default_factory=list)
    # The message after a power cut stood for this alert, and is sent on for all its devices together.
    report: bool = False

    def saved(self) -> dict[str, Any]:
        return {
            "since": self.since.isoformat() if self.since else None,
            "at": self.at.isoformat() if self.at else None,
            "to": self.to,
            **({"report": True} if self.report else {}),
        }

    @classmethod
    def restored(cls, saved: Any) -> Step | None:
        if not isinstance(saved, dict):
            return None
        to = saved.get("to")
        return cls(
            _parse(saved.get("since")),
            _parse(saved.get("at")),
            [place for place in to if isinstance(place, str)] if isinstance(to, list) else [],
            saved.get("report") is True,
        )

    def sent(self, places: list[str], now: datetime) -> None:
        self.at, self.report = now, False
        self.to = [*self.to, *(place for place in places if place not in self.to)]


def _parse(value: Any) -> datetime | None:
    return dt_util.parse_datetime(value) if isinstance(value, str) else None


class Escalation:
    """Follows the open alerts and sends on what nobody reacted to."""

    def __init__(self, manager: OffDutyManager) -> None:
        self.manager = manager

    @property
    def chosen(self) -> list[str]:
        """The second places as they were saved."""
        return list(self.manager.entry.options.get(CONF_ESCALATE_TO, []))

    @property
    def places(self) -> list[str]:
        """Those that do not get every alert at once. None when nobody does: then there is nothing to react to."""
        first = self.manager.alerts.notify
        return [place for place in self.chosen if place not in first] if first else []

    @property
    def minutes(self) -> float:
        return float(self.manager.entry.options.get(CONF_ESCALATE_MINUTES, DEFAULT_ESCALATE_MINUTES))

    def got(self, step: Step | None) -> list[str]:
        """The second places that were told of an alert, and are still places to send to."""
        return [place for place in self.places if place in step.to] if step else []

    # ------------------------------------------------------------------ each pass

    @callback
    def look(self, now: datetime, settled: bool) -> bool:
        """Follow every open alert, and send on what is due. Returns True when something changed.

        `settled`: every device had the time to say how it is since Home Assistant started.
        """
        before = self._saved()
        self._tidy()
        for step in self._steps():
            # A clock that was ahead must not keep an alert waiting.
            step.since = min(step.since, now) if step.since and self.places else None
        if self.places:
            self._look_report(now, settled)
            for state, kind, step in self._own():
                if self._due(step, *self._answered(state, kind), now, settled):
                    minutes = self._waited(step, now)
                    step.sent(self.places, now)
                    self.manager.log_action(state, "sent_on", f"Nobody reacted for {minutes} min")
                    self.manager.alerts.send_on(state, kind, now, minutes)
            for group in self.manager.causes.values():
                group.step = group.step or Step()
                if self._due(group.step, *self._answered_cause(group), now, settled):
                    minutes = self._waited(group.step, now)
                    group.step.sent(self.places, now)
                    self.manager.log_cause(group.cause, "sent_on", f"Nobody reacted for {minutes} min")
                    self.manager.alerts.send_on_cause(group, now, minutes)
        return self._saved() != before

    def _own(self) -> Iterator[tuple[DeviceState, str, Step]]:
        """The open alerts devices have of their own, each with its step."""
        from .alerts import CRITICAL  # noqa: PLC0415 - alerts.py needs this one

        for state in self.manager.devices.values():
            for kind in CRITICAL if state.must_stay_on else ():
                if state.alert_open(kind):
                    yield state, kind, state.steps.setdefault(kind, Step())

    def _steps(self) -> list[Step]:
        told = self.manager.power.told
        return [
            *(step for state in self.manager.devices.values() for step in state.steps.values()),
            *(group.step for group in self.manager.causes.values() if group.step),
            *([told.step] if told else []),
        ]

    def _saved(self) -> list[dict[str, Any]]:
        return [step.saved() for step in self._steps() if step != Step()]

    def _tidy(self) -> None:
        """Forget the steps of alerts that are over, once whoever got them was told so."""
        for state in self.manager.devices.values():
            group = self.manager.causes.get(state.cause or "")
            for kind, step in list(state.steps.items()):
                if state.alert_open(kind) or state.over_held(kind):
                    continue
                del state.steps[kind]
                if group and step.to:
                    # From here on the alert of its cause stands for it, also when it is over.
                    group.step = group.step or Step()
                    group.step.to += [place for place in step.to if place not in group.step.to]

    @staticmethod
    def _waited(step: Step, now: datetime) -> int:
        return round((now - (step.since or now)).total_seconds() / 60)

    def _answered(self, state: DeviceState, kind: str) -> tuple[bool, bool]:
        """Whether somebody reacted to this alert, and whether it is not its time: nobody was told, or it can wait."""
        alerts = self.manager.alerts
        return alerts.reacted(state, kind), alerts.told_at(state, kind) is None or alerts.waits(state, kind)

    def _answered_cause(self, group: Group) -> tuple[bool, bool]:
        alerts = self.manager.alerts
        # When the cause is back, its devices get a while to follow.
        idle = group.notified_at is None or group.over_at is not None or alerts.cause_waits(group)
        return alerts.reacted_cause(group), idle

    def _due(self, step: Step, reacted: bool, idle: bool, now: datetime, settled: bool) -> bool:
        """Count the minutes of one alert. Returns whether it is to be sent on now."""
        if step.at or step.report:
            return False
        if reacted:
            step.since = None
            return False
        if idle:
            return False
        step.since = step.since or now
        return settled and now - step.since >= timedelta(minutes=self.minutes)

    # ------------------------------------------------------------------ the message after a power cut

    def _look_report(self, now: datetime, settled: bool) -> None:
        """Send the message after a power cut on, for all the devices that are still gone, when it is due."""
        told = self.manager.power.told
        under: list[tuple[list[str], Step, bool, bool]] = [
            ([state.device_id], step, *self._answered(state, kind)) for state, kind, step in self._own() if step.report
        ]
        for group in self.manager.causes.values():
            if group.step and group.step.report:
                under.append((self.manager.cause_members(group), group.step, *self._answered_cause(group)))
        open_ones = []
        for ids, step, reacted, idle in under:
            if told is None or not told.devices.issuperset(ids) or (told.step.at and not told.named.issuperset(ids)):
                # The message does not stand for it any more: from here on it is an alert as any other.
                step.report = False
            elif told.step.at:
                step.sent(told.step.to, told.step.at)
            elif not reacted and not idle:
                open_ones.append(ids)
        if told is None or told.step.at:
            return
        # Those that are on their way to an alert are named with it, or the message would be sent on again for them.
        # Not one that somebody reacted to.
        answered = {d for ids, step, reacted, idle in under if step.report and (reacted or idle) for d in ids}
        if self._due(told.step, not open_ones, False, now, settled):
            minutes = self._waited(told.step, now)
            told.step.sent(self.places, now)
            told.named = self.manager.power.still_gone(self.manager) - answered
            self.manager.log_summary("sent_on", f"Nobody reacted for {minutes} min")
            self.manager.alerts.send_on_report(sorted(told.named), minutes)
            for _ids, step, reacted, idle in under:
                if step.report and not reacted and not idle:
                    step.sent(self.places, now)
