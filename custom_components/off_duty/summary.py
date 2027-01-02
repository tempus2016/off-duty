"""Once a week, one notification about the week: what Off Duty did, and what somebody should look at.

Off unless somebody turns it on. It goes to the places the alerts go to, on a weekday and at a time of day
in local time. What it tells is read from what Off Duty knows anyway: the suggestions, the rules that cannot
work, the rules that were not used, the trials that are over. Two things are counted for it, because the log
keeps 200 lines and a busy house fills that in less than a week: how often something was unloaded and set up
again (a number for each hour, for 7 days), and the devices that did not come back or went missing (the last
50, for 7 days).

What is counted is a device that changes: it goes off duty and is unloaded, and it is set up again after
that. Not every unloading: after a restart of Home Assistant every integration is running again, and Off
Duty unloads the ones of the devices that were off duty already. Nothing changed for them, so that is not
something a week did. `stage` follows each device for this.

One summary for one week: `mark` is the last moment the week was dealt with, and a summary is due when the
set weekday and time has passed since. It is in the store, so a reload of Off Duty or a restart sends none
twice. When Home Assistant was off at the set time, the summary is sent once, a little after the start. A
week with nothing in it sends nothing. And the next one is never sooner than 3 days after the last (`GAP`):
somebody who moves the summary to later on the day it came does not get it again.
"""

from __future__ import annotations

import logging
from collections.abc import Callable, Iterable
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from . import disturb, trial
from .alerts import async_notify, message_text
from .const import (
    CONF_SUMMARY,
    CONF_SUMMARY_DAY,
    CONF_SUMMARY_TIME,
    DEFAULT_SUMMARY_DAY,
    DEFAULT_SUMMARY_TIME,
    WEEKDAYS,
)

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

WEEK = timedelta(days=7)
# A summary that was missed waits this long after a start: the rules are looked at first, and the phones are there.
SETTLE = timedelta(minutes=2)
# After a summary the next one is the first set time that is at least this much later. Less than the days
# between two set times that are furthest apart, so moving it by a few days still gives one in that week.
GAP = timedelta(days=3)
# So a summary that was moved comes at most this long after the last one, and what is counted is kept that long.
KEPT = WEEK + GAP
# Where a device is for the count. See `Summary.stage`.
OFF, UNLOADED = "off", "unloaded"
# The lines of the log that are told one by one, and the text for each.
TOLD = {
    "not_back": "summary_not_back",
    "missing": "summary_missing",
    "cause": "summary_missing",
    "switched_off": "summary_switched_off",
}
EVENTS_KEPT = 50
# How many devices a summary names in each of its lists. A phone shows a few lines.
NAMES = 3
TAG = "off_duty_summary"


# After one of these an unloading is a new one, and not the same one over again.
_MOVED = frozenset({"off_duty", "on_duty", "set_up", "set_up_failed", "not_started"})


def unloaded_again(log: Iterable[dict[str, Any]]) -> list[bool]:
    """For each line of the log, oldest first: whether it only unloads again what was unloaded already.

    After a restart of Home Assistant every integration is loaded again, and Off Duty unloads those of the devices
    that are still off duty. Nothing changed for these devices, so a count of what was done leaves those lines out.
    Worked out from the lines and not kept with them: so it is right for the ones that are stored already too.
    """
    down: set[str] = set()
    found = []
    for line in log:
        device_id, action = line.get("device_id"), line.get("action")
        found.append(action == "unloaded" and device_id in down)
        if device_id and action == "unloaded":
            down.add(device_id)
        elif action in _MOVED:
            down.discard(device_id)
    return found


def last_slot(now: datetime, day: str, at: str) -> datetime:
    """The last time it was this weekday and time of day (local time), at or before `now`. In UTC.

    Worked out on the calendar, not by counting hours: the week the clocks change has 167 or 169 of them. A
    time of day that does not exist that night is the hour after it, one that comes twice is the first.
    """
    zone = dt_util.get_default_time_zone()
    local = now.astimezone(zone)
    hour, minute = (int(part) for part in at.split(":")[:2])
    on = local.date() - timedelta(days=(local.weekday() - WEEKDAYS.index(day)) % 7)
    moment = dt_util.as_utc(datetime.combine(on, time(hour, minute), tzinfo=zone))
    if moment > now:
        moment = dt_util.as_utc(datetime.combine(on - WEEK, time(hour, minute), tzinfo=zone))
    return moment


def next_slot(now: datetime, day: str, at: str) -> datetime:
    """The next time it is this weekday and time of day (local time), after `now`. In UTC."""
    zone = dt_util.get_default_time_zone()
    hour, minute = (int(part) for part in at.split(":")[:2])
    on = last_slot(now, day, at).astimezone(zone).date() + WEEK
    return dt_util.as_utc(datetime.combine(on, time(hour, minute), tzinfo=zone))


class Summary:
    """Keeps what a week's summary needs, and sends it when it is time."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, save: Callable[[], None]) -> None:
        self.hass = hass
        self.manager = manager
        self._save = save
        # The last moment the week was dealt with: a summary was sent, there was nothing to send, or the
        # summary was turned on or moved to another time. None while it is off.
        self.mark: datetime | None = None
        # The weekday and time the mark belongs to.
        self.plan = ""
        # When the last summary was sent, or was left out because it had nothing to tell. Kept when the summary
        # is moved or turned off: the next one keeps its distance from it.
        self.sent: datetime | None = None
        # For each hour (hours since 1970) with something in it: how many devices went off duty and were
        # unloaded, how many of those were set up again.
        self.counts: dict[int, list[int]] = {}
        # They are kept after a summary, because the figures on the overview show the last 7 days of them
        # (`week`). So a summary remembers what it told of the hour it was sent in: the hour, and its numbers then.
        self.told: tuple[int, list[int]] | None = None
        # Since when the hours are counted. None until a store was read.
        self.began: datetime | None = None
        # The devices that did not come back or went missing: {"at", "id", "name", "action"}.
        self.events: list[dict[str, Any]] = []
        # The devices whose suggestion the last summary counted.
        self.seen: list[str] = []
        # Where a device is between going off duty and being set up again: OFF from the moment it goes off
        # duty, UNLOADED once that unloading was counted, and not in here when it is back.
        self.stage: dict[str, str] = {}
        self.due_at: datetime | None = None
        self._cancel: CALLBACK_TYPE | None = None

    @property
    def enabled(self) -> bool:
        return bool(self.manager.entry.options.get(CONF_SUMMARY, False))

    @property
    def day(self) -> str:
        day = self.manager.entry.options.get(CONF_SUMMARY_DAY, DEFAULT_SUMMARY_DAY)
        return day if day in WEEKDAYS else DEFAULT_SUMMARY_DAY

    @property
    def time(self) -> str:
        return str(self.manager.entry.options.get(CONF_SUMMARY_TIME, DEFAULT_SUMMARY_TIME))[:5]

    # ------------------------------------------------------------------ storage

    def restore(self, saved: Any) -> None:
        """Take what a store has. One from before the summary has nothing."""
        # A store from before the hours were counted: they are counted from now.
        self.began = dt_util.utcnow()
        if not isinstance(saved, dict):
            return
        mark = saved.get("mark")
        self.mark = dt_util.parse_datetime(mark) if isinstance(mark, str) else None
        self.plan = str(saved.get("plan") or "")
        # A store from before this was kept has none.
        sent = saved.get("sent")
        self.sent = dt_util.parse_datetime(sent) if isinstance(sent, str) else None
        counts = saved.get("counts")
        for hour, pair in (counts if isinstance(counts, dict) else {}).items():
            try:
                self.counts[int(hour)] = [int(pair[0]), int(pair[1])]
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        # A store that counted but did not keep since when: since the oldest hour it has, or from now.
        began = saved.get("began")
        if isinstance(began, str) and (at := dt_util.parse_datetime(began)):
            self.began = at
        elif self.counts:
            self.began = dt_util.utc_from_timestamp(min(self.counts) * 3600)
        # A store from before the hours were kept after a summary has none, and nothing from before its summary.
        try:
            hour, pair = saved["told"]
            self.told = (int(hour), [int(pair[0]), int(pair[1])])
        except (TypeError, ValueError, IndexError, KeyError):
            self.told = None
        events = saved.get("events")
        self.events = [
            dict(event)
            for event in (events if isinstance(events, list) else [])
            if isinstance(event, dict) and event.get("action") in TOLD and isinstance(event.get("at"), str)
        ][-EVENTS_KEPT:]
        # A store from before this was kept has none: what is unloaded now is not counted when it is set up.
        stage = saved.get("stage")
        self.stage = {
            device_id: at
            for device_id, at in (stage if isinstance(stage, dict) else {}).items()
            if at in (OFF, UNLOADED)
        }
        seen = saved.get("seen")
        self.seen = [device_id for device_id in (seen if isinstance(seen, list) else []) if isinstance(device_id, str)]

    def saved(self) -> dict[str, Any]:
        return {
            "mark": self.mark.isoformat() if self.mark else None,
            "plan": self.plan,
            "sent": self.sent.isoformat() if self.sent else None,
            "counts": {str(hour): pair for hour, pair in self.counts.items()},
            "told": list(self.told) if self.told else None,
            "began": self.began.isoformat() if self.began else None,
            "events": self.events,
            "seen": self.seen,
            "stage": self.stage,
        }

    # ------------------------------------------------------------------ counting

    def changed(self, device_id: str, off: bool) -> None:
        """The manager says that a device went off duty, or came back on duty. Not said after a restart or a
        reload for a device that was off duty before it."""
        if off:
            self.stage[device_id] = OFF
        elif self.stage.get(device_id) == OFF:
            # Back before anything was unloaded: its integration has another device that is on duty.
            del self.stage[device_id]

    def _count(self, set_up: bool, now: datetime) -> None:
        hour = int(now.timestamp() // 3600)
        self.counts.setdefault(hour, [0, 0])[int(set_up)] += 1
        oldest = int((now - KEPT).timestamp() // 3600)
        self.counts = {at: pair for at, pair in self.counts.items() if at >= oldest}

    def week(self, now: datetime) -> dict[str, Any]:
        """How often in the last 7 days a device went off duty and was unloaded, and was set up again after it.

        For the figures on the overview. To the hour: the oldest hour counts in full. `since` is the moment
        the count began when that is less than 7 days ago, and None when the 7 days are whole.
        """
        oldest = int((now - WEEK).timestamp() // 3600)
        pairs = [pair for hour, pair in self.counts.items() if hour >= oldest]
        return {
            "unloaded": sum(pair[0] for pair in pairs),
            "set_up": sum(pair[1] for pair in pairs),
            "since": self.began.isoformat() if self.began and self.began > now - WEEK else None,
        }

    def note(self, device_id: str | None, name: str, action: str, now: datetime) -> None:
        """A line was written in the log. Keep what a summary tells.

        An unloading counts once for each time the device went off duty, and a setting up once after an
        unloading that counted. So what Off Duty unloads again after a restart is not counted.
        """
        if action == "unloaded" and self.stage.get(device_id or "") == OFF:
            self.stage[device_id or ""] = UNLOADED
            self._count(False, now)
        elif action == "set_up" and self.stage.get(device_id or "") == UNLOADED:
            del self.stage[device_id or ""]
            self._count(True, now)
        if action in TOLD:
            start = (now - KEPT).isoformat()
            self.events = [event for event in self.events if event["at"] >= start]
            self.events.append({"at": now.isoformat(), "id": device_id, "name": name, "action": action})
            del self.events[:-EVENTS_KEPT]

    # ------------------------------------------------------------------ schedule

    @callback
    def async_start(self) -> None:
        """Plan the next summary. Every reload of Off Duty comes past here."""
        self.async_stop()
        if not self.enabled:
            # Turned on again later, it begins with that week.
            if self.mark is not None:
                self.mark = None
                self._save()
            return
        now = dt_util.utcnow()
        plan = f"{self.day} {self.time}"
        if self.mark is None or self.plan != plan:
            # Turned on just now, or moved to another weekday or time: the first one is at the next such time.
            self.mark, self.plan = now, plan
            self._save()
        # A set time that is too soon after the last summary is not one: that week has been told.
        soonest = self.sent + GAP if self.sent else self.mark
        last = last_slot(now, self.day, self.time)
        if self.mark < last and last >= soonest:
            # Home Assistant was off, or Off Duty was, at the set time.
            self.due_at = now + SETTLE
        else:
            self.due_at = next_slot(now, self.day, self.time)
            while self.due_at < soonest:
                self.due_at = next_slot(self.due_at, self.day, self.time)
        if quiet := disturb.window(self.manager.entry.options, self.due_at):
            # It can wait, as everything that is no emergency.
            self.due_at = quiet.ends
        self._cancel = async_track_point_in_utc_time(self.hass, self._due, self.due_at)

    @callback
    def async_stop(self) -> None:
        if self._cancel:
            self._cancel()
            self._cancel = None
        self.due_at = None

    @callback
    def _due(self, now: datetime) -> None:
        """It is time. What the summary tells is read now; sending it takes a moment longer."""
        self._cancel = None
        found = self.gather(now)
        self.mark = self.sent = now
        hour = int(now.timestamp() // 3600)
        self.told = (hour, list(self.counts.get(hour, [0, 0])))
        self.events.clear()
        self.seen = found["suggested"]
        self._save()
        if _empty(found):
            _LOGGER.debug("No weekly summary: nothing happened")
        else:
            self.hass.async_create_task(self._send(found), "off_duty summary")
        self.async_start()

    # ------------------------------------------------------------------ what it tells

    def gather(self, now: datetime) -> dict[str, Any]:
        """What the last 7 days were like, and what is waiting for somebody.

        After a summary that was moved a few days it is the time since the last one, which may be up to 10 days.
        """
        manager = self.manager
        since = self.sent if self.sent and now - KEPT <= self.sent else now - WEEK
        oldest = int(since.timestamp() // 3600)
        pairs = [pair for hour, pair in self.counts.items() if hour >= oldest]
        if since is self.sent and self.told and self.told[0] == oldest:
            # The hour the last summary was sent in: what that one told of it is not told again.
            pairs.append([-count for count in self.told[1]])
        start = since.isoformat()
        # A device that did the same thing more often is told once, with the last time.
        events: dict[tuple[str, str], dict[str, Any]] = {}
        for event in self.events:
            if event["at"] >= start:
                key = (event.get("id") or event["name"], TOLD[event["action"]])
                events.pop(key, None)
                state = manager.devices.get(event.get("id") or "")
                events[key] = {"name": state.name if state else event["name"], "at": event["at"], "text": key[1]}
        suggested = [item["id"] for item in manager.scanner.snapshot()["items"]]
        unused = [found for state in manager.devices.values() if (found := manager._unused(state, now))]
        return {
            "unloaded": sum(pair[0] for pair in pairs),
            "set_up": sum(pair[1] for pair in pairs),
            "events": list(events.values()),
            # Every device with a suggestion now, and how many of them the last summary did not count.
            "suggested": suggested,
            "new": len([device_id for device_id in suggested if device_id not in self.seen]),
            "broken": [state.name for state in manager.devices.values() if state.health or state.problem],
            "unused": len(unused),
            "unused_days": min((found["need"] for found in unused), default=0),
            "trials": sum(1 for s in manager.devices.values() if s.on_trial and trial.is_over(s.rule, now)),
        }

    async def _text(self, found: dict[str, Any]) -> tuple[str, str]:
        """The title and the lines, in Home Assistant's language."""
        hass = self.hass
        lines: list[str] = []
        if found["unloaded"] or found["set_up"]:
            done = {"unloaded": str(found["unloaded"]), "set_up": str(found["set_up"])}
            lines.append(await message_text(hass, "summary_done", **done))
        for event in found["events"][:NAMES]:
            at = dt_util.as_local(dt_util.parse_datetime(event["at"]) or dt_util.utcnow())
            day = await message_text(hass, f"summary_on_{WEEKDAYS[at.weekday()]}")
            lines.append(await message_text(hass, event["text"], name=event["name"], day=day))
        if (more := len(found["events"]) - NAMES) > 0:
            lines.append(await message_text(hass, "summary_more", count=str(more)))
        if broken := found["broken"]:
            names = ", ".join(broken[:NAMES])
            if len(broken) > NAMES:
                names = await message_text(hass, "cause_more", names=names, count=str(len(broken) - NAMES))
            lines.append(await message_text(hass, "summary_broken", names=names))
        last: list[str] = []
        for key, count, values in (
            ("summary_suggestions", found["new"], {}),
            ("summary_unused", found["unused"], {"days": str(found["unused_days"])}),
            ("summary_trials", found["trials"], {}),
        ):
            if count:
                last.append(await message_text(hass, f"{key}_one" if count == 1 else key, count=str(count), **values))
        if last:
            lines.append(" ".join(last))
        if not lines:
            lines.append(await message_text(hass, "summary_nothing"))
        return await message_text(hass, "summary_title"), "\n".join(lines)

    async def _send(self, found: dict[str, Any]) -> list[str]:
        """Send it to everybody who gets the alerts. Returns what went wrong, for each place it did not reach."""
        failed: list[str] = []
        try:
            title, message = await self._text(found)
        except Exception as err:  # noqa: BLE001 - a text that cannot be made must not stop Off Duty
            _LOGGER.warning("Could not write the weekly summary: %s", err)
            return [str(err)]
        for target in self.manager.alerts.notify:
            try:
                await async_notify(self.hass, target, title, message, TAG)
            except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
                _LOGGER.warning("Could not send the weekly summary to %s: %s", target, err)
                self.manager.log_summary("notify_failed", f"{target}: {err}")
                failed.append(f"{target}: {err}")
        return failed

    async def async_send_now(self) -> list[str]:
        """Send the summary as it would be now, also when it says that nothing happened. The week goes on."""
        return await self._send(self.gather(dt_util.utcnow()))


def _empty(found: dict[str, Any]) -> bool:
    """True when a summary would have nothing to tell."""
    return not (
        found["unloaded"]
        or found["set_up"]
        or found["events"]
        or found["new"]
        or found["broken"]
        or found["unused"]
        or found["trials"]
    )
