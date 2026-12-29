"""Ask an administrator to wake a device: "Sam asks: wake Games console", with three buttons on their phone.

Only while the option `ask_to_wake` is on, which goes with `admins_control`. Then a user who is no administrator cannot
wake a device (see `async_check_wake` in access.py), and asks for it instead: on the dashboard card, or in the panel.
This is the one place where a press on a phone starts something for somebody else. So the server decides all of it.

WHO MAY ASK

A user who is logged in, active, no administrator, and not made by Home Assistant itself (`may_ask`). Asking is a
command and not an action: a command always has a user, an action of an automation has none. And only for a device this
user sees already: a user who may look at the panel sees all of them, any other user the ones whose sensor
(`binary_sensor.…_off_duty`) they may read. For any other device, watched or not, the answer is the same: unknown.

HOW MANY

One open request for each device, `EACH_HOUR` an hour for each user and `ALL_HOUR` for all users together: that many
messages a phone gets at most. Somebody who asked for too many is not told which of the two it was. A request ends after
`LASTS`, and as soon as the device is not off duty any more, whatever the reason.

WHO GETS IT

Administrators. In the panel always. On a phone with buttons only when all of this is known: the place is one of those
alerts go to, it is a phone of the Home Assistant app (`mobile_app`), and the user who registered that phone is an
active administrator (`owners`). A mail, a group or a phone of anybody else gets nothing. Neither does anybody while the
buttons are off (`alert_buttons`), or during Do not disturb: a request can wait, and a message about it in the morning
comes too late. So it is not sent afterwards either, and the panel has it.

THE PRESS

The text of a button is a ticket of buttons.py: random, for one request, worth nothing after it. It counts only when,
at that moment, the request is still open, the press came from the user who owns the phone the button went to, that user
is still an active administrator with that phone, whoever asked may still ask, and the device is still off duty and
watched. A press that does not count changes nothing, and the button goes on working for whoever may press it. The
first one that counts ends the request, and the others see what was said. The wake is the one of the panel.

Everything is in memory, in `hass.data`: a reload of Off Duty (somebody saved a setting) keeps the open requests, and a
restart of Home Assistant ends them, as it does the buttons. The name of who asked is for administrators only: it is in
the message, in the panel and in the reason of a line in the log that readers get without its reason.
"""

from __future__ import annotations

import logging
from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.auth.models import User
from homeassistant.auth.permissions.const import POLICY_READ
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .access import asks_to_wake, role
from .buttons import ASK, ASK_NO, ASK_RULE, ASK_WHILE, KEEP_ASK, Ticket, buttons
from .const import DOMAIN, SIGNAL_UPDATE

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

# How long a request is open, and how long whoever asked sees what became of it.
LASTS = KEEP_ASK
EACH_HOUR = 5
ALL_HOUR = 15
# What the button "30 minutes" gives.
WHILE = timedelta(minutes=30)
# A user can have any name, and it goes on a phone.
MAX_NAME = 40
_PHONE = "notify.mobile_app_"
_MOBILE_APP = "mobile_app"
_DATA = f"{DOMAIN}_asking"

# Why somebody cannot ask, as the code of the error.
NOT_NEEDED = "not_needed"  # the option is off, or it is an administrator: they wake it themselves
UNKNOWN = "not_watched"
NOT_OFF = "not_off_duty"
OPEN = "already_asked"
TOO_MANY = "too_many"

# What became of a request, for whoever asked.
WAITING = "waiting"
NO = "no"
LATE = "late"


class CannotAsk(Exception):
    """This request is not made. `key`: why."""

    def __init__(self, key: str) -> None:
        super().__init__(key)
        self.key = key


@dataclass
class Request:
    """One device somebody asked for."""

    device_id: str
    user_id: str
    name: str
    at: datetime
    # The phones it went to, each with the administrator it belonged to then.
    phones: dict[str, str] = field(default_factory=dict)

    @property
    def until(self) -> datetime:
        return self.at + LASTS


def plain_name(user: User | None) -> str:
    """The name of a user as it can go in a message: one line, not too long, and nothing a phone reads as HTML."""
    text = "".join(char if char.isprintable() and char not in "<>&" else " " for char in (user and user.name) or "")
    text = " ".join(text.split())
    return text if len(text) <= MAX_NAME else f"{text[: MAX_NAME - 1].rstrip()}…"


@callback
def _owner(hass: HomeAssistant, place: str) -> str | None:
    """The id of the user whose phone gets what is sent to this place. None when that is not known for sure.

    Read the way Home Assistant sends it: from the name of the action to the one phone behind it. So not by the name of
    the phone, which any user can give to theirs as well.
    """
    if not place.startswith(_PHONE):
        return None
    try:
        data = hass.data[_MOBILE_APP]
        webhook = data["notify"].registered_targets[place.removeprefix("notify.")]
        owner = data["config_entries"][webhook].data["user_id"]
    except (AttributeError, KeyError, TypeError):
        # No phones at all, or another version of `mobile_app` that keeps them in another way: then nobody is known.
        return None
    return owner if isinstance(owner, str) else None


async def _admin(hass: HomeAssistant, user_id: str | None) -> User | None:
    """This user, when it is an active administrator."""
    user = await hass.auth.async_get_user(user_id) if user_id else None
    return user if user and user.is_active and user.is_admin else None


async def owners(hass: HomeAssistant, places: Iterable[str]) -> dict[str, str]:
    """The places that are the phone of an administrator, each with the id of that user."""
    return {place: owner for place in places if (owner := _owner(hass, place)) and await _admin(hass, owner)}


@callback
def may_ask(hass: HomeAssistant, user: User | None) -> bool:
    """Whether this user has to ask, and may. For anybody else there is the button Wake, or nothing."""
    return bool(asks_to_wake(hass) and user and user.is_active and not user.is_admin and not user.system_generated)


@callback
def _sees(hass: HomeAssistant, user: User, device_id: str) -> bool:
    if role(hass, user) is not None:
        return True
    entity = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{device_id}_off_duty")
    return bool(entity and hass.states.get(entity) and user.permissions.check_entity(entity, POLICY_READ))


def _can_be_woken(state: DeviceState | None) -> bool:
    return state is not None and state.off_duty and not state.must_stay_on


class Asking:
    """The requests that are open, and what became of the last ones."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.open: dict[str, Request] = {}
        # Who asked, and when: for the limits.
        self._asked: list[tuple[datetime, str]] = []
        # What was said, by device and user, until `LASTS` after that.
        self._said: dict[tuple[str, str], tuple[str, datetime]] = {}

    # ------------------------------------------------------------------ whoever asks

    @callback
    def ask(self, manager: OffDutyManager, user: User, device_id: str) -> Request:
        """Make a request. Raises `CannotAsk`, before it tells anything this user could not see."""
        if not may_ask(self.hass, user):
            raise CannotAsk(NOT_NEEDED)
        state = manager.devices.get(device_id)
        if state is None or not _sees(self.hass, user, device_id):
            raise CannotAsk(UNKNOWN)
        if not _can_be_woken(state):
            raise CannotAsk(NOT_OFF)
        now = dt_util.utcnow()
        self.look(manager, now)
        if device_id in self.open:
            raise CannotAsk(OPEN)
        # A time that is ahead is from before the clock was set back.
        self._asked = [(at, who) for at, who in self._asked if timedelta(0) <= now - at < timedelta(hours=1)]
        if len(self._asked) >= ALL_HOUR or sum(who == user.id for _, who in self._asked) >= EACH_HOUR:
            raise CannotAsk(TOO_MANY)
        self._asked.append((now, user.id))
        self._said.pop((device_id, user.id), None)
        request = self.open[device_id] = Request(device_id, user.id, plain_name(user), now)
        manager.log_action(state, "wake_asked", f"Asked by {request.name or '?'}")
        manager._save()
        self.hass.async_create_task(self._send(manager, state, request), "off_duty notify")
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)
        return request

    @callback
    def shown_to(self, user: User) -> dict[str, Any]:
        """What the card and the panel show a user: whether they ask instead of wake, and their own requests only."""
        if not may_ask(self.hass, user):
            return {"ask": False, "devices": {}}
        now = dt_util.utcnow()
        mine = {
            device_id: {"state": said, "at": at.isoformat()}
            for (device_id, who), (said, at) in self._said.items()
            if who == user.id and timedelta(0) <= now - at < LASTS
        }
        mine |= {
            request.device_id: {"state": WAITING, "at": request.at.isoformat()}
            for request in self.open.values()
            if request.user_id == user.id
        }
        return {"ask": True, "devices": mine}

    # ------------------------------------------------------------------ administrators

    @callback
    def shown(self, device_id: str) -> dict[str, str] | None:
        """The open request for a device, for an administrator. PRIVATE: it has a name."""
        if (request := self.open.get(device_id)) is None:
            return None
        return {"name": request.name, "at": request.at.isoformat(), "until": request.until.isoformat()}

    async def _send(self, manager: OffDutyManager, state: DeviceState, request: Request) -> None:
        """Tell the administrators on their phones. Not at all when there is none, or it is not the time for it."""
        alerts = manager.alerts
        if not alerts.with_buttons or alerts.quiet_window is not None:
            return
        phones = await owners(self.hass, alerts.notify)
        if not phones or self.open.get(request.device_id) is not request:
            return
        request.phones = phones
        places = tuple(phones)
        ids = buttons(self.hass).offer(request.device_id, ASK, [ASK_WHILE, ASK_RULE, ASK_NO], dt_util.utcnow(), places)
        for place in places:
            if self.open.get(request.device_id) is not request:
                return
            await alerts.async_send_ask(place, state, request.name, ids)

    async def async_pressed(self, ticket: Ticket, place: str | None, user_id: str | None) -> None:
        """A button under a request was pressed, by the user the event came from. Everything is looked at again."""
        # What has to be waited for first. After this nothing can come in between.
        admin = await _admin(self.hass, user_id)
        asker = await self.hass.auth.async_get_user(request.user_id) if (request := self._of(ticket)) else None
        from .trigger import running  # noqa: PLC0415 - as in buttons.py

        manager = running(self.hass)
        if request is None or self._of(ticket) is not request or not self._works(manager):
            return
        if ticket.until <= dt_util.utcnow():
            return
        if admin is None or place is None or request.phones.get(place) != admin.id:
            _LOGGER.warning("A button under a request to wake a device was pressed by somebody it was not sent to")
            return
        if _owner(self.hass, place) != admin.id:
            # The phone is somebody else's by now.
            return
        self.look(manager, dt_util.utcnow())
        state = manager.devices.get(request.device_id)
        if self.open.get(request.device_id) is not request or state is None or not may_ask(self.hass, asker):
            return
        _LOGGER.info("Button %s under the request to wake %s, pressed by user %s", ticket.action, state.name, user_id)
        await self.async_answer(manager, state, ticket.action, admin)

    @staticmethod
    def _works(manager: OffDutyManager | None) -> bool:
        """Not while Off Duty is turned off or reloading: the request stays open, and the panel has it."""
        return manager is not None and not manager._closed and not manager._stopping and manager.alerts.with_buttons

    def _of(self, ticket: Ticket) -> Request | None:
        """The open request a ticket is for."""
        return None if ticket.spent else self.open.get(ticket.device_id)

    async def async_answer(self, manager: OffDutyManager, state: DeviceState, action: str, admin: User) -> bool:
        """An administrator decided: on a phone, or in the panel. False when there is no request any more."""
        if (request := self.open.get(state.device_id)) is None or not _can_be_woken(state):
            return False
        self._close(request)
        now = dt_util.utcnow()
        name = plain_name(admin) or "?"
        self.hass.async_create_task(
            manager.alerts.async_send_asked(list(request.phones), state, action, name), "off_duty notify"
        )
        if action == ASK_NO:
            self._said[(request.device_id, request.user_id)] = (NO, now)
            manager.log_action(state, "wake_refused", f"Answered by {name}")
            manager._save()
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)
            return True
        manager.log_action(state, "wake_allowed", f"Answered by {name}")
        await manager.async_wake([request.device_id], now + WHILE if action == ASK_WHILE else None, person=True)
        return True

    # ------------------------------------------------------------------ the end

    @callback
    def _close(self, request: Request) -> None:
        self.open.pop(request.device_id, None)
        buttons(self.hass).close(request.device_id, ASK)

    @callback
    def look(self, manager: OffDutyManager, now: datetime) -> bool:
        """End the requests that are over. On every pass of the manager, and before every decision."""
        self._said = {key: said for key, said in self._said.items() if timedelta(0) <= now - said[1] < LASTS}
        ended = False
        for request in list(self.open.values()):
            state = manager.devices.get(request.device_id)
            # A clock that was set back must not keep a request open.
            late = not request.at <= now < request.until
            if not late and _can_be_woken(state) and asks_to_wake(self.hass):
                continue
            self._close(request)
            ended = True
            if late and state is not None:
                self._said[(request.device_id, request.user_id)] = (LATE, now)
                manager.log_action(state, "wake_unanswered", "Nobody answered")
            manager.alerts.ask_over(list(request.phones), request.device_id)
        return ended

    @property
    def next_end(self) -> datetime | None:
        return min((request.until for request in self.open.values()), default=None)


@callback
def asking(hass: HomeAssistant) -> Asking:
    """The one set of requests of this Home Assistant."""
    if _DATA not in hass.data:
        hass.data[_DATA] = Asking(hass)
    return hass.data[_DATA]


@callback
def forget(hass: HomeAssistant) -> None:
    """Off Duty is removed."""
    hass.data.pop(_DATA, None)
