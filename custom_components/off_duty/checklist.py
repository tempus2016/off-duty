"""The season checklist of a rule: what to do when its device goes off duty for long, and when it is back from that.

A rule may name a to-do list (`checklist`, a `todo.*` entity) and have two short lists of its own, `checklist_off` and
`checklist_back`. Off Duty puts the lines of one on that to-do list, each as an item with the name of the device in
front. It never reads what else is on it, but for the open items: a line that is still open from last time is not put
on it again.

ONLY A TIME THAT LASTS. "Drain the pump" is for the winter, and not for every night. A time counts from `LASTS` on, and
that is known in one of two ways:

- Ahead: by the clock, the dates and the calendars of the rule, or because somebody set the device off duty until a date,
  it is certain that the device stays off duty that long (`async_will_last`). Then the first list comes `SETTLE` after it
  went off duty.
- Afterwards: nobody knows when a plug goes on again. Then it comes once the device has been off duty that long.

The second list comes `SETTLE` after the device is on duty again, when the time before it lasted, or when the first list
was put on the to-do list. It does not wait until the device answers: that may take somebody who does what the list says.
A wake is no return at first, and neither is an exception of the rule: somebody looks at the mower in January, and puts it
back. Then the time goes on, without a second list. Only after `USED` on duty is that a return as well.

ONCE. Going and coming back are the turns of scripts.py, so a pause, a reload and a restart are neither. What was done
is in the store, and it is written before the first item goes on the to-do list: a crash can cost a list, never double
one. A device that was off duty already when its rule got a list has missed the first one, and gets the second.

A to-do list that is unavailable is tried for `TRY_FOR`. After that, or when it is gone, the log says so, and it is over.

The lines are somebody's own words, and private as a note is (RULE_TEXTS). Whoever may see the to-do list reads them
there, and so does the service that keeps it: the panel says so.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable
from dataclasses import dataclass, replace
from datetime import datetime, time, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from . import loans
from .charge import USED
from .coming import Device, async_events, device_of, walk
from .const import CONF_CHECKLIST_BACK, CONF_CHECKLIST_OFF, TODO_DOMAIN
from .planned import calendars_of, sunny
from .rule_health import GONE_WAIT
from .rules import Hours, both_ways
from .sun import sun_every_day

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

# How long a time off duty has to be: ten days. Longer than a weekend, than every other week with the weekends beside it,
# and than Christmas to New Year. This is what a season is, here and in season_start.py. An hour less, because the clocks may go forward in those days.
LASTS = timedelta(days=10, hours=-1)
# How long a device has to be off duty, or on duty again, before a list comes. A plug that is moved is neither.
SETTLE = timedelta(minutes=5)
# How long a to-do list that is unavailable is tried.
TRY_FOR = timedelta(days=1)
# How often it is asked whether it lasts, while that is not certain.
ASK_EVERY = timedelta(hours=1)
# How long each call to the to-do list may take, in seconds.
CALL_SECONDS = 30

# The two lists, and the key of a rule that has the lines of each.
GOING, BACK = "going", "back"
LISTS = {GOING: CONF_CHECKLIST_OFF, BACK: CONF_CHECKLIST_BACK}
# What became of the first list in this time off duty: put on the to-do list, or not and it is too late for that.
PUT, MISSED = "put", "missed"

# How a to-do list is.
READY, SILENT, GONE = "ready", "silent", "gone"


@dataclass
class Season:
    """One time off duty of a device. Followed for every device: season_start.py goes by it as well."""

    # Since when it is off duty. None: it is on duty, and nothing is counted.
    since: datetime | None = None
    # PUT, MISSED, or "" while the first list may still come.
    going: str = ""
    # Since when it is on duty again, while that may still be a wake that ends.
    back_at: datetime | None = None
    # The list that is to be put on the to-do list now, and since when.
    due: str = ""
    due_at: datetime | None = None

    def ask(self, now: datetime) -> bool:
        """Whether it matters now if this time will last: the first list may come, and it is too soon to count."""
        if self.since is None or self.back_at or self.going or self.due:
            return False
        return SETTLE <= now - self.since < LASTS

    def look(self, now: datetime, away: bool, lasts: bool, back_for_good: bool) -> bool:
        """Follow the device. True when something changed.

        `lasts`: it is certain that it stays off duty for long enough. `back_for_good`: it is on duty by its rule, and
        not for a wake or an exception.
        """
        before = replace(self)
        if away:
            if self.since is None:
                self.since, self.going, self.due, self.due_at = now, "", "", None
            self.back_at = None
            if not self.going and not self.due and (lasts or now - self.since >= LASTS):
                self.due, self.due_at = GOING, now
        elif self.since is not None:
            self.back_at = self.back_at or now
            if now - self.back_at >= (SETTLE if back_for_good else USED):
                lasted = self.going == PUT or self.back_at - self.since >= LASTS
                self.due, self.due_at = (BACK, now) if lasted else ("", None)
                self.since, self.going, self.back_at = None, "", None
        return self != before

    @property
    def now_due(self) -> str:
        """The list that can be put on the to-do list now. Not the first one while the device is awake."""
        return "" if self.due == GOING and self.back_at else self.due

    def done(self, put: bool) -> None:
        """What was due is over: it is `put` on the to-do list, or it could not be, or it has no lines."""
        if self.due == GOING:
            self.going = PUT if put else MISSED
        self.due, self.due_at = "", None

    def saved(self) -> dict[str, Any]:
        """For the store. Nothing for a device that is on duty."""
        if self == Season():
            return {}
        return {
            "since": self.since.isoformat() if self.since else None,
            "going": self.going,
            "back_at": self.back_at.isoformat() if self.back_at else None,
            "due": self.due,
            "due_at": self.due_at.isoformat() if self.due_at else None,
        }

    @classmethod
    def restored(cls, saved: Any, off_since: datetime | None) -> Season:
        """From what `saved` returned. `off_since`: the device is off duty since then, for one that has nothing saved:
        its rule had no lists when it went."""
        try:
            since, back_at, due_at = (
                dt_util.parse_datetime(saved[key], raise_on_error=True) if saved[key] else None
                for key in ("since", "back_at", "due_at")
            )
            if any(at is not None and at.tzinfo is None for at in (since, back_at, due_at)):
                raise ValueError("no time zone")
            going = saved["going"] if saved["going"] in (PUT, MISSED) else ""
            due = saved["due"] if saved["due"] in LISTS and due_at else ""
            return cls(since, going, back_at if since else None, due, due_at if due else None)
        except (KeyError, TypeError, ValueError):
            return cls(off_since, MISSED) if off_since else cls()


def state_of(hass: HomeAssistant, entity_id: str) -> str:
    """Whether items can be put on this to-do list now: READY, SILENT (not now), or GONE."""
    if (state := hass.states.get(entity_id)) is not None:
        return SILENT if state.state == STATE_UNAVAILABLE else READY
    entity = er.async_get(hass).async_get(entity_id)
    return GONE if entity is None or entity.disabled_by is not None else SILENT


def give_up(hass: HomeAssistant, entity_id: str, season: Season, now: datetime) -> bool | None:
    """Whether the list that is due cannot be put on this to-do list any more. None: not now, but perhaps later."""
    state = state_of(hass, entity_id)
    if state == READY:
        return False
    assert season.due_at is not None
    # Gone, but perhaps only for a moment: its YAML is being reloaded.
    return True if now - season.due_at >= (GONE_WAIT if state == GONE else TRY_FOR) else None


async def async_will_last(
    hass: HomeAssistant, manager: OffDutyManager, state: DeviceState, now: datetime, until: datetime
) -> bool:
    """Whether it is certain now that this device stays off duty until then."""
    zone = dt_util.get_default_time_zone()
    device: Device | None = device_of(manager, state, zone)
    if device.by_hand and device.hand_until is None:
        # Set by hand without an end: nobody knows for how long, but for a loan. Its rule may say it all the same.
        back = loans.back_of(loan) if (loan := loans.loan(manager.overrides.get(state.device_id))) else None
        at = datetime.combine(back, time(0), tzinfo=zone) if back else None
        device = replace(device, by_hand=at is not None, hand_until=dt_util.as_utc(at) if at else None)
    if device.mode:
        # Nobody knows how long a mode is on either.
        device = replace(device, mode=None)
    device = await async_ahead(hass, manager, device, now, until)
    # As it would be without a pause: the device is as off as it was.
    return device is not None and all(step.would is True for step in walk(device, now, until, zone))


async def async_ahead(
    hass: HomeAssistant, manager: OffDutyManager, device: Device, now: datetime, until: datetime
) -> Device | None:
    """The device with the hours of its rule until then. None when they cannot be read. Also for season_start.py."""
    if device.hours is not None:
        return device
    rule, zone = device.rule, dt_util.get_default_time_zone()
    planned = {entity: await async_events(hass, entity, now, until) for entity in calendars_of(rule)}
    known = {entity: events for entity, events in planned.items() if events is not None}
    sun = sun_every_day(hass, now, (until - now).days + 2, 1) if sunny(rule) else ([], [])
    if sunny(rule) and not sun[0]:
        return None
    try:
        hours = Hours(*both_ways(rule, now, until, zone, sun, known, manager.public_holidays.days))
    except (KeyError, TypeError, ValueError):
        return None
    return replace(device, hours=hours)


@callback
def async_put(
    hass: HomeAssistant,
    entity_id: str,
    name: str,
    lines: list[str],
    done: Callable[[int, int, bool], None],
) -> None:
    """Put these lines on a to-do list, and do not wait for it.

    `done` gets how many were put on it, how many were still open there, and whether that was all of them.
    """

    async def run() -> None:
        # Without a user: an administrator chose this list in the rule, whoever set it off now.
        context = Context()

        async def call(action: str, answers: bool = False, **data: Any) -> Any:
            async with asyncio.timeout(CALL_SECONDS):
                return await hass.services.async_call(
                    TODO_DOMAIN,
                    action,
                    {"entity_id": entity_id, **data},
                    blocking=True,
                    context=context,
                    return_response=answers,
                )

        put = still = 0
        try:
            found = await call("get_items", answers=True, status=["needs_action"])
            there = {_plain(item.get("summary")) for item in found[entity_id]["items"]}
            for line in lines:
                item = f"{name}: {line}"
                if _plain(item) in there:
                    still += 1
                    continue
                await call("add_item", item=item)
                put += 1
        except Exception as err:  # noqa: BLE001 - whatever is wrong with a to-do list must not stop Off Duty
            # Only what kind of error: its text may have the item in it.
            _LOGGER.warning("Could not put everything on %s, for %s: %s", entity_id, name, type(err).__name__)
        done(put, still, put + still == len(lines))

    hass.async_create_background_task(run(), f"off_duty checklist {name}")


def _plain(text: Any) -> str:
    """An item as it is compared: somebody may have changed a capital."""
    return " ".join(str(text or "").split()).casefold()
