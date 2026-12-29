"""Buttons on the alerts that go to a phone: turn it on again, I am on it, it is off on purpose, working on it.

The Home Assistant apps show buttons under a notification that has `actions`, and answer a press with the
event `mobile_app_notification_action`. That event is the same for every notification in the house, and all
it brings back is the `action` text of the button. Anybody who may fire an event (an automation, a script,
another integration, an administrator) can fire this one with any text.

So the text of a button is a ticket: `OFF_DUTY_` and 32 random hex digits, made for one button of one alert
of one device, or of one cause that several devices share. It carries no name and no id. What it stands for is
kept here, in memory:

- A ticket works once. A second press is answered with "already handled", and nothing is done. A third
  one is not even answered.
- It ends with its alert: when the device is back, when somebody says they work on it, when the alert is sent
  again (the new notification has new tickets). The manager also looks whether the alert is still open before
  it does anything, so a ticket that was missed here is worth nothing either.
- It ends after `KEEP` at the latest (`KEEP_REMINDER` for a reminder to charge a battery or to run a device, `KEEP_ASK`
  for a request to wake one).
- A text that is not a ticket of Off Duty, or one nobody knows, does nothing at all: no answer, no log line
  in the panel. A guess would have to hit one of a handful of numbers out of 2^128.

The tickets live in `hass.data`: not in the manager, which is gone during every reload of Off Duty (an alert
goes on through a reload, and so must its buttons), and not in the store. A restart of Home Assistant
forgets them all: the buttons of a notification from before it do nothing, until the alert is sent again.

"I am on it" is told to everybody else who got the alert, so it matters on which phone it was pressed. Its text
ends with `_` and a number, another one on each phone: the place in the list of those the alert went to.

What a button does is in `OffDutyManager.async_asked`. It only ever does what the panel can do too, through
the same code and with the same limits. The buttons under a request to wake a device are the exception: they do
something for somebody else, so who pressed counts there, and asking.py looks at all of it.
"""

from __future__ import annotations

import logging
import secrets
from dataclasses import dataclass
from datetime import datetime, timedelta

from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .charge import REMINDERS
from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

EVENT = "mobile_app_notification_action"
PREFIX = "OFF_DUTY_"
# How long a button works at most. An alert that lasts longer is sent again with new ones when alerts are
# repeated; without repeats the panel and the Repairs issue are the way.
KEEP = timedelta(hours=24)

TURN_ON = "turn_on"
ON_PURPOSE = "on_purpose"
WORKING = "working"
SEEN = "seen"
# Under a test alert only: a press says that it arrived. So does every other button there, and none does more.
ARRIVED = "arrived"
# Under a reminder to charge a battery or to run a device only: that was done. See charge.py.
CHARGED = "charged"
# Under a request to wake a device only, which goes to administrators: see asking.py, which decides about a press.
ASK_WHILE = "ask_while"
ASK_RULE = "ask_rule"
ASK_NO = "ask_no"
# The order of the buttons, the most useful first. Android shows three at most, so a fourth is left out: that is
# "working on it", which the panel and the Repairs issue have as well.
ACTIONS = (TURN_ON, SEEN, ON_PURPOSE, WORKING)
MOST = 3
# These stop the alerts about a device, or their repeats: only with the phone unlocked.
UNLOCKED = frozenset({SEEN, ON_PURPOSE, WORKING, CHARGED, ASK_WHILE, ASK_RULE, ASK_NO})
# The kind of an alert that several devices share. Its tickets have the key of the cause for a device.
CAUSE = "cause"
# The kind of a test alert. Its tickets have the place it went to for a device.
TEST = "test"
# The button of a reminder (its kind is one of REMINDERS) works longer: charging is for the weekend, and all a press
# does is to start a count again.
KEEP_REMINDER = timedelta(days=14)
# The kind of a request to wake a device, and how long it is open: its buttons work no longer.
ASK = "ask"
KEEP_ASK = timedelta(hours=1)

_DATA = f"{DOMAIN}_buttons"


@dataclass
class Ticket:
    """One button of one alert."""

    device_id: str  # or the key of a cause
    kind: str  # of the alert: missing, switched_off, not_back, ...
    action: str
    until: datetime
    # Where the alert went.
    places: tuple[str, ...] = ()
    # Pressed, or its alert is over. Kept until `until`, so that a late press can be answered.
    spent: bool = False


class Buttons:
    """The tickets that are out, and the one listener for the presses."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self._tickets: dict[str, Ticket] = {}

    @callback
    def async_start(self) -> None:
        """Listen for presses. Once, for as long as Home Assistant runs."""
        self.hass.bus.async_listen(EVENT, self._pressed)

    @callback
    def offer(
        self, device_id: str, kind: str, actions: list[str], now: datetime, places: tuple[str, ...] = ()
    ) -> dict[str, str]:
        """New tickets for these buttons of an alert: the text of each. The ones it had before are gone."""
        self._tickets = {
            text: ticket
            for text, ticket in self._tickets.items()
            if ticket.until > now and (ticket.spent or (ticket.device_id, ticket.kind) != (device_id, kind))
        }
        made: dict[str, str] = {}
        for action in actions:
            text = secrets.token_hex(16)
            keep = KEEP_ASK if kind == ASK else KEEP_REMINDER if kind in REMINDERS else KEEP
            self._tickets[text] = Ticket(device_id, kind, action, now + keep, places)
            made[action] = f"{PREFIX}{text}"
        return made

    @callback
    def share(
        self, device_id: str, kind: str, actions: list[str], now: datetime, places: tuple[str, ...]
    ) -> dict[str, str]:
        """The tickets for these buttons of an alert that is out already, now for these places too.

        What still works goes on working where the alert went before, and works longer. Only a button that is
        missing, pressed or too old gets a new ticket.
        """
        out = {
            ticket.action: (text, ticket)
            for text, ticket in self._tickets.items()
            if (ticket.device_id, ticket.kind) == (device_id, kind) and not ticket.spent and ticket.until > now
        }
        made: dict[str, str] = {}
        for action in actions:
            text, ticket = out.get(action) or (secrets.token_hex(16), Ticket(device_id, kind, action, now))
            ticket.until = now + KEEP
            # At the end: the number under a message that went out before stays the one of its place.
            ticket.places += tuple(place for place in places if place not in ticket.places)
            self._tickets[text] = ticket
            made[action] = f"{PREFIX}{text}"
        return made

    @callback
    def left(self, device_id: str, kind: str, now: datetime) -> dict[str, str]:
        """The buttons of an alert that still work: the text of each, in the order of the buttons."""
        found = {
            ticket.action: f"{PREFIX}{text}"
            for text, ticket in self._tickets.items()
            if (ticket.device_id, ticket.kind) == (device_id, kind) and not ticket.spent and ticket.until > now
        }
        return {action: found[action] for action in ACTIONS if action in found}

    @callback
    def at(self, text: str, place: str) -> str:
        """The text of a button as it goes to one of the places: a press then tells where it was."""
        ticket = self._tickets.get(text.removeprefix(PREFIX))
        return f"{text}_{ticket.places.index(place)}" if ticket and place in ticket.places else text

    @callback
    def close(self, device_id: str, kind: str) -> None:
        """The alert is over: its buttons do nothing from here on."""
        for ticket in self._tickets.values():
            if (ticket.device_id, ticket.kind) == (device_id, kind):
                ticket.spent = True

    @callback
    def _pressed(self, event: Event) -> None:
        text = event.data.get("action")
        if not isinstance(text, str) or not text.startswith(PREFIX):
            # A button of somebody else's notification.
            return
        text, _, number = text.removeprefix(PREFIX).partition("_")
        ticket = self._tickets.get(text)
        if ticket is None:
            # Made up, or from before a restart. Not answered: there is nobody it is known to be for.
            _LOGGER.debug("A button was pressed that Off Duty does not know")
            return
        if ticket.kind == ASK:
            # Not spent here: a press of somebody it was not sent to must not end it for the others.
            from .asking import asking  # noqa: PLC0415 - that one imports this module

            place = dict(enumerate(ticket.places)).get(int(number)) if number.isdecimal() and len(number) < 4 else None
            self.hass.async_create_task(
                asking(self.hass).async_pressed(ticket, place, event.context.user_id), "off_duty button"
            )
            return
        # Not imported at the top: the manager imports the alerts, and those import this.
        from .trigger import running  # noqa: PLC0415

        manager = running(self.hass)
        known = manager and {CAUSE: manager.causes, TEST: ticket.places}.get(ticket.kind, manager.devices)
        if manager is None or ticket.device_id not in known:
            # Off Duty is turned off, the device is no longer watched or the cause is over: nothing to do, and
            # nobody to tell.
            return
        if not manager.alerts.with_buttons:
            # Turned off since the notification went out: the buttons still under it do nothing.
            return
        now = dt_util.utcnow()
        fresh = not ticket.spent and ticket.until > now
        ticket.spent = True
        if not fresh:
            # Answered once with "already handled", and then no more: nobody gets a stream of those.
            del self._tickets[text]
        if ticket.kind == TEST:
            # Whatever the button is called: it only tells that the test arrived. Once.
            if fresh:
                self.close(ticket.device_id, TEST)
                self.hass.async_create_task(manager.alerts.async_test_pressed(ticket.device_id), "off_duty button")
            return
        self.hass.async_create_task(
            manager.alerts.async_pressed(
                ticket.device_id,
                ticket.kind,
                ticket.action,
                fresh,
                event.context.user_id,
                # Any other number is nowhere: then everybody is told.
                {str(index): place for index, place in enumerate(ticket.places)}.get(number),
            ),
            "off_duty button",
        )


@callback
def buttons(hass: HomeAssistant) -> Buttons:
    """The one set of tickets of this Home Assistant."""
    if _DATA not in hass.data:
        hass.data[_DATA] = Buttons(hass)
    return hass.data[_DATA]
