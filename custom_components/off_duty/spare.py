"""A spare for a device that must stay on: a switch that is turned on when the device is gone.

The rule names one switch, light or helper (`spare`). It is turned on when the alert of the device begins: the
device is missing, or its own switch is off and stayed off (when the rule turns that one on again, that is tried
first, in the minutes before the alert). Only that alert counts, not a warning such as a low battery. A spare is
about the device and not about who is told: Do not disturb, a shared alert and the message after a power cut change
nothing about it.

Once for each outage. Off Duty tries it once, and never turns the spare off again: only somebody at home knows
whether it can go. When it is tried is in the store before it is done, so a crash can cost a try and never
repeat one. An outage is over when its alert ends because the device is back. When somebody works on the device in
between, it is still the same one.

Not in the first minutes after a start of Home Assistant: then every device is still on its way.

What came of it is told with the alert, which waits for that (at most WAKE_SWITCH_SECONDS). When the alert was told
without it, there is a message of its own: after a power cut, after a start, and for a shared alert.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Awaitable, Callable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Any

from homeassistant.const import STATE_ON, STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import CONF_ENTITY, CONF_MARK_ONLY, CONF_RULE, CONF_SPARE, DOMAIN, NEVER_UNLOAD, RULE_MUST_STAY_ON
from .const import WAKE_SWITCH_SECONDS as SECONDS
from .devices import is_own_entity

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

# What came of it. PENDING: it is being turned on.
PENDING = ""
TURNED_ON = "turned_on"
WAS_ON = "was_on"
FAILED = "failed"
# What `power_on` says when a switch did not say that it is on.
NO_ANSWER = "Its plug does not answer"
_RESULTS = (PENDING, TURNED_ON, WAS_ON, FAILED)

# Why a switch cannot be the spare of a device, as error keys.
SPARE_OWN = "spare_own"
SPARE_PLUG = "spare_plug"
SPARE_SAME = "spare_same"
SPARE_UNLOADS = "spare_unloads"

# A line of a message: the key of its text, and what is filled in.
Line = tuple[str, dict[str, str]]


@dataclass
class Spare:
    """What was done with the spare in this outage."""

    # Which one: by its id in the entity registry, so that another name changes nothing.
    key: str
    # When it was tried. None: that is still to be done in this pass.
    at: datetime | None = None
    result: str = PENDING
    # Somebody was told, or there is nobody to tell.
    told: bool = False
    # The device is back, and it is still to be told that the spare is on.
    over: bool = False

    def saved(self) -> dict[str, Any]:
        return {
            "key": self.key,
            "at": self.at.isoformat() if self.at else None,
            "result": self.result,
            "told": self.told,
            "over": self.over,
        }

    @classmethod
    def restored(cls, saved: Any, key: str | None) -> Spare | None:
        """The one from the store, when it is about the spare the rule has now and was tried."""
        if not isinstance(saved, dict) or not key or saved.get("key") != key:
            return None
        at = dt_util.parse_datetime(saved["at"]) if isinstance(saved.get("at"), str) else None
        result = saved.get("result")
        if at is None or result not in _RESULTS:
            return None
        return cls(key, at, result, saved.get("told") is True, saved.get("over") is True)


def key_of(hass: HomeAssistant, rule: dict[str, Any]) -> str | None:
    """What the spare of this rule is remembered by, or None when it has none."""
    if not (entity_id := rule.get(CONF_SPARE)):
        return None
    entity = er.async_get(hass).async_get(entity_id)
    return entity.id if entity else entity_id


def refused_spare(
    hass: HomeAssistant, device_id: str, rule: dict[str, Any], rules: dict[str, dict[str, Any]]
) -> str | None:
    """Why this device cannot have this spare, as an error key, or None. `rules`: those of all watched devices."""
    if not (entity_id := rule.get(CONF_SPARE)):
        return None
    if entity_id == rule.get(CONF_ENTITY):
        return SPARE_PLUG
    if (entity := er.async_get(hass).async_get(entity_id)) is None:
        return None
    if entity.platform == DOMAIN:
        return SPARE_OWN
    if entity.device_id == device_id or is_own_entity(hass, device_id, entity_id):
        # What takes the device down takes its spare with it.
        return SPARE_SAME
    devices = dr.async_get(hass)
    for other, theirs in rules.items():
        if other == device_id or theirs.get(CONF_RULE) == RULE_MUST_STAY_ON or theirs.get(CONF_MARK_ONLY):
            continue
        device = devices.async_get(other)
        if device is None or device.config_entry_id != entity.config_entry_id:
            continue
        entry = hass.config_entries.async_get_entry(device.config_entry_id)
        if entry is not None and entry.domain not in NEVER_UNLOAD:
            return SPARE_UNLOADS
    return None


def _running(hass: HomeAssistant) -> dict[str, asyncio.Future[str]]:
    """The devices whose spare is being turned on, by device id: each gives what came of it.

    Kept in hass.data: a reload of Off Duty does not cut that short.
    """
    return hass.data.setdefault(DOMAIN, {}).setdefault("spares", {})


class Spares:
    """Turns the spares on, and sees to it that it is told."""

    def __init__(self, manager: OffDutyManager, save: Callable[[], Awaitable[None]]) -> None:
        self.manager = manager
        self.hass = manager.hass
        self._save = save
        # Whose spare is turned on in this pass.
        self._due: list[DeviceState] = []

    # ------------------------------------------------------------------ an outage begins

    @callback
    def begin(self, state: DeviceState, now: datetime) -> None:
        """The alert of this device is open: turn its spare on, unless that was done in this outage."""
        key = key_of(self.hass, state.rule)
        if key is None or not self.manager.settled(now):
            return
        entity_id = state.rule[CONF_SPARE]
        value = self._value(entity_id)
        if (spare := state.spare) is not None:
            if not spare.over:
                return
            if spare.result == TURNED_ON and value == STATE_ON:
                # The device went again before anybody heard that the spare is still on: it is still our doing.
                spare.over = spare.told = False
                return
        state.spare = spare = Spare(key)
        if value == STATE_ON:
            spare.at, spare.result = now, WAS_ON
            self.manager.log_action(state, "spare_was_on", entity_id)
        elif value in (None, STATE_UNAVAILABLE):
            # Nobody can turn it on now. It is not tried again later: by then somebody may be busy with it.
            spare.at = now
            self._failed(state, spare, NO_ANSWER)
        else:
            _running(self.hass)[state.device_id] = self.hass.loop.create_future()
            self._due.append(state)

    @callback
    def drop(self) -> None:
        """Off Duty stops: what was not turned on yet is left to the next start, and nothing may wait for it."""
        due, self._due = self._due, []
        for state in due:
            if (waiting := _running(self.hass).pop(state.device_id, None)) and not waiting.done():
                waiting.set_result(NO_ANSWER)

    async def act(self, now: datetime) -> bool:
        """Turn on what `begin` found. Not waited for: a plug that does not answer must not hold up the others."""
        due, self._due = self._due, []
        if not due:
            return False
        for state in due:
            if state.spare:
                state.spare.at = now
        # Before anything is done: a crash must not make it happen twice.
        await self._save()
        by_switch: dict[str, list[DeviceState]] = {}
        for state in due:
            by_switch.setdefault(state.rule[CONF_SPARE], []).append(state)
        for entity_id, states in by_switch.items():
            self.hass.async_create_background_task(self._turn_on(entity_id, states), f"off_duty spare {entity_id}")
        return True

    async def _turn_on(self, entity_id: str, states: list[DeviceState]) -> None:
        problem = NO_ANSWER
        try:
            problem, _ = await self.manager.power_on(entity_id)
        finally:
            running = _running(self.hass)
            for state in states:
                # Here too: a message that this manager is sending says what came of it.
                if state.spare:
                    state.spare.result = FAILED if problem else TURNED_ON
                if (waiting := running.pop(state.device_id, None)) and not waiting.done():
                    waiting.set_result(problem)
            # The manager of now: Off Duty may have started again meanwhile.
            for entry in self.hass.config_entries.async_loaded_entries(DOMAIN):
                entry.runtime_data.spares.done([state.device_id for state in states], problem)

    @callback
    def done(self, device_ids: list[str], problem: str) -> None:
        """What came of turning on the spare of these devices."""
        for device_id in device_ids:
            state = self.manager.devices.get(device_id)
            if state and state.spare and state.spare.at:
                self._note(state, state.spare, problem)
        self.manager.look_soon()

    def _note(self, state: DeviceState, spare: Spare, problem: str) -> None:
        if problem:
            self._failed(state, spare, problem)
            return
        spare.result = TURNED_ON
        self.manager.log_action(state, "spare_on", state.rule[CONF_SPARE])

    def _failed(self, state: DeviceState, spare: Spare, problem: str) -> None:
        spare.result = FAILED
        entity_id = state.rule[CONF_SPARE]
        _LOGGER.warning("Could not turn on %s, the spare of %s: %s", entity_id, state.name, problem)
        said = f"The spare {entity_id} does not answer" if problem == NO_ANSWER else f"{entity_id}: {problem}"
        self.manager.log_action(state, "spare_failed", said)

    # ------------------------------------------------------------------ each pass

    async def look(self, now: datetime) -> bool:
        """Turn on what is due, and tell what no alert has told. Returns True when something changed."""
        states = [s for s in self.manager.devices.values() if s.must_stay_on]
        before = [s.spare.saved() if s.spare else None for s in states]
        for state in states:
            if state.missing or state.switched_off:
                self.begin(state, now)
        await self.act(now)
        # While one is being turned on nothing is told, so that several at once make one message.
        quiet = bool(_running(self.hass))
        news: list[DeviceState] = []
        still: list[DeviceState] = []
        for state in states:
            if (spare := state.spare) is None:
                continue
            if spare.result == PENDING and state.device_id not in _running(self.hass):
                # Home Assistant or Off Duty stopped in the middle of it: how it is now says how it went.
                on = self._value(state.rule[CONF_SPARE]) == STATE_ON
                self._note(state, spare, "" if on else NO_ANSWER)
            if spare.over:
                if spare.result != PENDING and (not self.manager.alerts.notify or self.still(state) is None):
                    state.spare = None
                elif not quiet and not self.manager.alerts.back_waits(state, spare.at):
                    still.append(state)
            elif state.missing or state.switched_off:
                if not spare.told and not self.manager.alerts.notify:
                    spare.told = True
                elif not spare.told and not quiet and not self.manager.alerts.alert_waits(state):
                    news.append(state)
            elif not self.manager.is_down(state):
                # It is back while somebody works on it: they see for themselves.
                state.spare = None
        if news or still:
            self.manager.alerts.spares(news, still)
        for state in news:
            state.spare.told = True
        for state in still:
            state.spare = None
        return [s.spare.saved() if s.spare else None for s in states] != before

    # ------------------------------------------------------------------ what to say

    def _value(self, entity_id: str) -> str | None:
        state = self.hass.states.get(entity_id)
        return state.state if state else None

    def _names(self, state: DeviceState) -> dict[str, str]:
        found = self.hass.states.get(state.rule[CONF_SPARE])
        return {"spare": found.name if found else state.rule[CONF_SPARE], "name": state.name}

    def line(self, state: DeviceState) -> Line | None:
        """What to say about the spare while the device is gone, or None when there is nothing."""
        spare = state.spare
        if spare is None or spare.over or spare.result == PENDING or CONF_SPARE not in state.rule:
            return None
        on = self._value(state.rule[CONF_SPARE]) == STATE_ON
        if spare.result == TURNED_ON:
            key = "spare_on" if on else "spare_off_again"
        elif spare.result == WAS_ON or on:
            # One that did not answer at first may be on by now.
            key = "spare_was_on" if on else "spare_off_again"
        else:
            key = "spare_failed"
        return key, self._names(state)

    async def line_soon(self, state: DeviceState) -> Line | None:
        """The same, once it is known. For the first alert, that is sent while the spare is being turned on."""
        if waiting := _running(self.hass).get(state.device_id):
            await asyncio.wait({waiting}, timeout=SECONDS + 2)
        return self.line(state)

    def still(self, state: DeviceState) -> Line | None:
        """The device is back: that its spare is still on. Only for one Off Duty turned on, told before or not."""
        spare = state.spare
        if spare is None or spare.result != TURNED_ON or CONF_SPARE not in state.rule:
            return None
        if self._value(state.rule[CONF_SPARE]) != STATE_ON:
            return None
        return "spare_still_on", self._names(state)
