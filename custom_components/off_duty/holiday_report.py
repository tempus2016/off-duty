"""One message when a holiday of a day or more is over: what happened while nobody was there.

It says when the holiday was and how many devices were off duty, the outages of what must stay on, about how much energy
was not used, and what is not back. A line that has nothing to say is left out.

A HOLIDAY is the time some device is on holiday, however that began and ended: by hand, by itself, on its last day, or
because its last device was woken. A day is one by the clock at home, so also a day of 23 hours. Changing it goes on
with the same one. So does a holiday that begins again before the report went out: it ended by mistake, or somebody who
was on the way home did not arrive (holidays.py). While they can still arrive, there is no report.

WHEN IT GOES OUT. Once every device that should be back is back, or had its time: its boot delay and the minutes
after which Off Duty says that it did not come back. `LONGEST` after the end at last. Not in the minutes after a start
of Home Assistant, and not during Do not disturb. It is worked out when it goes, and before it is sent it is saved as
done: a restart in between costs the message, and never sends it twice.

WHERE THE FIGURES COME FROM. Nothing is counted for it:

- outages: the diary of each device that must stay on now (diary.py), as far as they lie in the holiday. The time of one
  that began before it or goes on after it is cut there. One of which nobody saw the end is left out;
- energy: the days energy.py keeps, for the devices that were off duty in this holiday. The first and the last day count
  for the part that lies in it. There is none when those days do not go back to the beginning;
- time nobody watched: the days of daily.py. A crash costs those an hour, so under `UNKNOWN` it is not worth a line.

The message has names of devices, as every alert. The log has numbers only.

With a store from before this, or from a version without it, nobody knows when the holiday that goes on began: that one
gets no report.
"""

from __future__ import annotations

import logging
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from .alerts import async_notify, lasted_text, message_text
from .causes import is_gone
from .const import CONF_HOLIDAY_REPORT, DEFAULT_NOT_BACK_MINUTES
from .daily import daily
from .diary import MAX_OUTAGES, Diary
from .holidays import TAG

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

# After this it goes out, whatever is still on its way.
LONGEST = timedelta(hours=3)
# How long the recorder may take for the energy of the last day.
READING = timedelta(minutes=2)
UNKNOWN = timedelta(hours=2)
# How many devices are named, as in the weekly summary.
NAMES = 3
# Less than this is no figure.
LEAST_KWH = 0.05


def _moment(value: Any) -> datetime | None:
    found = dt_util.parse_datetime(value) if isinstance(value, str) else None
    return found if found and found.tzinfo else None


def _ids(value: Any) -> set[str]:
    return {one for one in value if isinstance(one, str)} if isinstance(value, list) else set()


def _seconds(value: Any) -> float:
    return max(0.0, float(value)) if isinstance(value, (int, float)) and not isinstance(value, bool) else 0.0


def a_day(start: datetime, end: datetime) -> bool:
    """Whether the clock at home went round between the two."""
    first, last = (dt_util.as_local(moment).replace(tzinfo=None) for moment in (start, end))
    return last - first >= timedelta(days=1)


@dataclass
class Trip:
    """The holiday that goes on, or the one whose report is still to be sent."""

    # None: it began before this was kept.
    began: datetime | None
    ended: datetime | None = None
    # Every device that was off duty in it, and those that were on holiday at last.
    devices: set[str] = field(default_factory=set)
    last: set[str] = field(default_factory=set)
    # The seconds nobody watched of its first day before it began, and of the holiday itself. None: not known.
    before: float | None = None
    unwatched: float | None = None
    # It waits for the end of Do not disturb, and the log says so.
    held: bool = False

    def saved(self) -> dict[str, Any]:
        return {
            "began": self.began.isoformat() if self.began else None,
            "ended": self.ended.isoformat() if self.ended else None,
            "devices": sorted(self.devices),
            "last": sorted(self.last),
            "before": self.before,
            "unwatched": self.unwatched,
            "held": self.held,
        }

    @classmethod
    def restored(cls, saved: Any) -> Trip | None:
        if not isinstance(saved, dict):
            return None
        return cls(
            _moment(saved.get("began")),
            _moment(saved.get("ended")),
            _ids(saved.get("devices")),
            _ids(saved.get("last")),
            _seconds(saved["before"]) if saved.get("before") is not None else None,
            _seconds(saved["unwatched"]) if saved.get("unwatched") is not None else None,
            saved.get("held") is True,
        )


@dataclass(frozen=True)
class Outages:
    """Of one device: how many, their seconds in the holiday, whether there were more than are kept, and whether the
    last one still goes on."""

    name: str
    count: int
    seconds: float
    more: bool
    goes_on: bool


def outages_in(name: str, diary: Diary, start: datetime, end: datetime) -> Outages | None:
    """The outages of a device between two moments, or None when there were none."""
    found = [one for one in diary.outages if not one.lost and one.start < end and (one.end is None or one.end > start)]
    if not found:
        return None
    seconds = sum((min(one.end or end, end) - max(one.start, start)).total_seconds() for one in found)
    # The oldest one without a note goes first: while one from before is kept, none of these is gone.
    older = any(one.start < start and not one.note for one in diary.outages)
    return Outages(name, len(found), seconds, len(diary.outages) >= MAX_OUTAGES and not older, found[-1].goes_on)


@dataclass(frozen=True)
class Report:
    """What there is to tell."""

    first: date
    last: date
    devices: int
    # Nothing must stay on: then no outage is no news.
    watched: bool
    outages: list[Outages]
    kwh: float | None
    unknown_hours: int
    not_back: list[str]

    @property
    def said_kwh(self) -> str:
        """As it is written, or nothing when it is no figure."""
        if self.kwh is None or self.kwh < LEAST_KWH:
            return ""
        return f"{self.kwh:.1f}" if self.kwh < 10 else f"{self.kwh:.0f}"

    @property
    def reason(self) -> str:
        """For the log."""
        numbers = f"devices off duty: {self.devices}, outages: {sum(one.count for one in self.outages)}"
        energy = f", about {self.said_kwh} kWh not used" if self.said_kwh else ""
        return f"From {self.first} until {self.last}, {numbers}, not back: {len(self.not_back)}{energy}"


class HolidayReport:
    """Follows the holiday, and tells about it once it is over."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        self.trip: Trip | None = None
        # Since when it waits for the energy of the last day, and whether that is being read for it, or was.
        self._asked: datetime | None = None
        self._reads = False

    @property
    def enabled(self) -> bool:
        return bool(self.manager.entry.options.get(CONF_HOLIDAY_REPORT, True))

    # ------------------------------------------------------------------ storage

    def restore(self, stored: dict[str, Any]) -> None:
        """Take what the store has. `stored` is all of it: without the key a holiday that goes on has no beginning."""
        if "holiday_report" in stored:
            self.trip = Trip.restored(stored["holiday_report"])
        elif self.manager.on_holiday:
            self.trip = Trip(None)

    def saved(self) -> dict[str, Any] | None:
        return self.trip.saved() if self.trip else None

    # ------------------------------------------------------------------ the pass

    def look(self, now: datetime, settled: bool) -> Report | None:
        """Follow the holiday. Returns the report when it is time for it: it is over for this then, and the manager
        saves that before it calls `tell`. `settled`: not in the minutes after a start of Home Assistant."""
        manager = self.manager
        if holiday := manager.on_holiday:
            self._goes_on(holiday, now)
            return None
        trip = self.trip
        if trip is None:
            return None
        if trip.ended is None:
            trip.ended = now
            trip.unwatched = self._unwatched(trip, now)
            self._asked, self._reads = None, False
            manager._save()
        if manager.holiday.expected:
            # Somebody was on the way home and is not there yet: the holiday may come back.
            return None
        if not settled or self._on_the_way(trip, now):
            return None
        if trip.began is None or not a_day(trip.began, trip.ended) or not self.enabled:
            self._over()
            return None
        if not self._energy_read(trip.ended, now):
            return None
        alerts = manager.alerts
        if alerts.notify and alerts.quiet_window:
            if not trip.held:
                trip.held = True
                if not alerts.holiday_held:
                    # Else the log says so of the message that the holiday ended.
                    alerts.log_held(lambda reason: manager.log_holiday("held_back", reason))
                manager._save()
            return None
        report = self._gather(trip, now)
        self._over()
        manager.log_holiday("holiday_report", report.reason)
        return report

    def _over(self) -> None:
        self.trip = self._asked = None
        self._reads = False
        self.manager._save()

    def _goes_on(self, holiday: list[str], now: datetime) -> None:
        manager = self.manager
        changed = False
        if self.trip is None:
            self.trip = Trip(now, before=daily(self.hass).unwatched(dt_util.as_local(now).date(), now))
            changed = True
        trip = self.trip
        if trip.ended is not None:
            # It goes on after all.
            trip.ended, trip.unwatched, trip.held = None, None, False
            changed = True
        devices = trip.devices | {d for d in holiday if d in manager.devices and manager.devices[d].off_duty}
        if devices != trip.devices or set(holiday) != trip.last:
            trip.devices, trip.last = devices, set(holiday)
            changed = True
        if changed:
            manager._save()

    def _unwatched(self, trip: Trip, now: datetime) -> float | None:
        if trip.began is None or trip.before is None:
            return None
        found = daily(self.hass).unwatched(dt_util.as_local(trip.began).date(), now)
        return None if found is None else max(0.0, found - trip.before)

    # ------------------------------------------------------------------ when

    def _gone(self, device_id: str) -> DeviceState | None:
        """This device, when it should be there after the holiday and is not."""
        state = self.manager.devices.get(device_id)
        if state is None or state.must_stay_on or state.mark_only or state.woken:
            return None
        if state.off_duty or state.paused_off or state.waiting_until or state.trial.start:
            # Its rule says that it is off, so nobody misses it.
            return None
        return state if is_gone(self.hass, device_id) else None

    def _on_the_way(self, trip: Trip, now: datetime) -> bool:
        """Whether a device can still come back in its time."""
        manager = self.manager
        since = max(filter(None, (trip.ended, manager.settled_at)))
        if now - since >= LONGEST:
            return False
        minutes = manager.not_back_minutes or DEFAULT_NOT_BACK_MINUTES
        for device_id in trip.last:
            if (state := self._gone(device_id)) is None or state.not_back:
                continue
            # Also while its integration waits for its turn. With that alert turned off only the time counts.
            wait = timedelta(seconds=manager.delay_of(device_id, state.rule), minutes=minutes)
            if state.expected_since or now - since < wait:
                return True
        return False

    def _energy_read(self, ended: datetime, now: datetime) -> bool:
        """The figures of the last day are read once a day only: ask for them now. False while that goes on."""
        energy = self.manager.energy
        if energy.at and energy.at >= ended:
            return True
        self._asked = self._asked or now
        if now - self._asked >= READING or (self._reads and not energy.looking):
            # Without a recorder, or when it cannot be read: there is no figure of that day.
            return True
        self._reads = self._reads or energy.async_look_now()
        return False

    # ------------------------------------------------------------------ what

    def _gather(self, trip: Trip, now: datetime) -> Report:
        manager, energy = self.manager, self.manager.energy
        must = [state for state in manager.devices.values() if state.must_stay_on]
        found = [outages_in(state.name, state.diary, trip.began, trip.ended) for state in must]
        unwatched = timedelta(seconds=trip.unwatched or 0)
        return Report(
            dt_util.as_local(trip.began).date(),
            dt_util.as_local(trip.ended).date(),
            len(trip.devices),
            bool(must),
            sorted(filter(None, found), key=lambda one: (not one.goes_on, -one.seconds, one.name.casefold())),
            energy.between(trip.devices, trip.began, trip.ended, now)
            if energy.at and energy.at >= trip.ended
            else None,
            round(unwatched.total_seconds() / 3600) if unwatched >= UNKNOWN else 0,
            sorted((state.name for d in trip.last if (state := self._gone(d))), key=str.casefold),
        )

    async def _lines(self, report: Report) -> list[str]:
        hass = self.hass
        days = {"start": report.first.isoformat(), "end": report.last.isoformat()}
        lines = [await message_text(hass, "report_holiday", **days, count=str(report.devices))]
        for one in report.outages[:NAMES]:
            # Of more than fifty some are not kept any more: at least so many, and so long.
            more = "+" if one.more else ""
            lasted = await lasted_text(hass, max(1, round(one.seconds / 60))) + more
            key = "report_outage_now" if one.goes_on else "report_outages"
            lines.append(await message_text(hass, key, name=one.name, count=f"{one.count}{more}", lasted=lasted))
        if (rest := len(report.outages) - NAMES) > 0:
            lines.append(await message_text(hass, "summary_more", count=str(rest)))
        if report.watched and not report.outages and not report.unknown_hours:
            lines.append(await message_text(hass, "report_no_outages"))
        if report.unknown_hours:
            lines.append(await message_text(hass, "report_unknown", hours=str(report.unknown_hours)))
        if report.said_kwh:
            lines.append(await message_text(hass, "report_energy", kwh=report.said_kwh))
        if names := report.not_back:
            said = ", ".join(names[:NAMES])
            if len(names) > NAMES:
                said = await message_text(hass, "cause_more", names=said, count=str(len(names) - NAMES))
            lines.append(await message_text(hass, "power_not_back", names=said))
        return lines

    async def tell(self, report: Report) -> None:
        """Send it, in the place of the message that the holiday began or ended."""
        targets = self.manager.alerts.notify
        if not targets:
            return
        try:
            title = await message_text(self.hass, "report_title")
            message = "\n".join(await self._lines(report))
        except Exception as err:  # noqa: BLE001 - a text that cannot be made must not stop Off Duty
            _LOGGER.warning("Could not write the holiday report: %s", err)
            return
        for target in targets:
            try:
                await async_notify(self.hass, target, title, message, TAG)
            except Exception as err:  # noqa: BLE001 - whatever a notifier raises must not stop Off Duty
                _LOGGER.warning("Could not send the holiday report to %s: %s", target, err)
                self.manager.log_holiday("notify_failed", f"{target}: {err}")
