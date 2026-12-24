"""Once a week, one notification about the week: what Off Duty did, and what somebody should look at.

Off unless somebody turns it on. It goes to the places the alerts go to, on a weekday and at a time of day
in local time. What it tells is read from what Off Duty knows anyway: the suggestions, the rules that cannot
work, the rules that were not used, the trials that are over. Two things are counted for it, because the log
keeps 200 lines and a busy house fills that in less than a week: how often something was unloaded and set up
again (a number for each hour, for 7 days), and the devices that did not come back or went missing (the last
50, for 7 days).

One summary for one week: `mark` is the last moment the week was dealt with, and a summary is due when the
set weekday and time has passed since. It is in the store, so a reload of Off Duty or a restart sends none
twice. When Home Assistant was off at the set time, the summary is sent once, a little after the start. A
week with nothing in it sends nothing.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.helpers.event import async_track_point_in_utc_time
from homeassistant.util import dt as dt_util

from . import trial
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
# The lines of the log that are counted, by the hour.
COUNTED = ("unloaded", "set_up")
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
        # For each hour (hours since 1970) with something in it: how often unloaded, how often set up again.
        self.counts: dict[int, list[int]] = {}
        # The devices that did not come back or went missing: {"at", "id", "name", "action"}.
        self.events: list[dict[str, Any]] = []
        # The devices whose suggestion the last summary counted.
        self.seen: list[str] = []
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
        if not isinstance(saved, dict):
            return
        mark = saved.get("mark")
        self.mark = dt_util.parse_datetime(mark) if isinstance(mark, str) else None
        self.plan = str(saved.get("plan") or "")
        counts = saved.get("counts")
        for hour, pair in (counts if isinstance(counts, dict) else {}).items():
            try:
                self.counts[int(hour)] = [int(pair[0]), int(pair[1])]
            except (TypeError, ValueError, IndexError, KeyError):
                continue
        events = saved.get("events")
        self.events = [
            dict(event)
            for event in (events if isinstance(events, list) else [])
            if isinstance(event, dict) and event.get("action") in TOLD and isinstance(event.get("at"), str)
        ][-EVENTS_KEPT:]
        seen = saved.get("seen")
        self.seen = [device_id for device_id in (seen if isinstance(seen, list) else []) if isinstance(device_id, str)]

    def saved(self) -> dict[str, Any]:
        return {
            "mark": self.mark.isoformat() if self.mark else None,
            "plan": self.plan,
            "counts": {str(hour): pair for hour, pair in self.counts.items()},
            "events": self.events,
            "seen": self.seen,
        }

    # ------------------------------------------------------------------ counting

    def note(self, device_id: str | None, name: str, action: str, now: datetime) -> None:
        """A line was written in the log. Keep what a summary tells, for 7 days."""
        if action in COUNTED:
            hour = int(now.timestamp() // 3600)
            self.counts.setdefault(hour, [0, 0])[COUNTED.index(action)] += 1
            oldest = int((now - WEEK).timestamp() // 3600)
            self.counts = {at: pair for at, pair in self.counts.items() if at >= oldest}
        elif action in TOLD:
            start = (now - WEEK).isoformat()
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
        if self.mark < last_slot(now, self.day, self.time):
            # Home Assistant was off, or Off Duty was, at the set time.
            self.due_at = now + SETTLE
        else:
            self.due_at = next_slot(now, self.day, self.time)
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
        self.mark = now
        self.counts.clear()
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
        """What the last 7 days were like, and what is waiting for somebody."""
        manager = self.manager
        oldest = int((now - WEEK).timestamp() // 3600)
        pairs = [pair for hour, pair in self.counts.items() if hour >= oldest]
        start = (now - WEEK).isoformat()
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
