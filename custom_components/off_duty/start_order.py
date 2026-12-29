"""Which integration is set up first when several devices come back, and how far apart.

Two choices, both off until somebody makes them:

- A rule can name devices that have to be back first (`start_after`): the network switch before the NAS, the NAS
  before the cameras. Its integration waits after its own boot delay until those are back.
- The setting `stagger` puts some seconds between two starts, so that not everything connects at the same moment.

First the order, then the gap. Both are about integrations: several devices on one of them are one start. And both
are only about starts Off Duty makes by itself. What somebody wakes by hand is set up at once and before the others,
and a pause sets everything up at once. After a restart Home Assistant starts everything itself.

A device counts as back when it is on duty, its integration runs, and it answers or had a minute for that: as for the
script that runs when a device is back (`_came_back` in manager.py). Nobody waits longer than `START_AFTER_MINUTES`,
and nobody waits for a device that will not come: one that is off duty for longer, one that is gone, disabled or not
watched any more, one Off Duty has already alerted about, or one somebody works on. Such a device would hold up all
the others for nothing.

Devices that wait for each other would only cost everybody those minutes. A rule that makes such a circle is refused,
and one that is there all the same (edited storage, a device that moved) does not wait.
"""

from __future__ import annotations

from collections.abc import Collection
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .const import (
    CONF_STAGGER,
    CONF_START_AFTER,
    DEFAULT_STAGGER,
    DOMAIN,
    NEVER_UNLOAD,
    ORDER_GONE,
    ORDER_LOOP,
    ORDER_TOGETHER,
    START_AFTER_MINUTES,
)
from .entries import busy_entries
from .scripts import ANSWER_SECONDS

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

LIMIT = timedelta(minutes=START_AFTER_MINUTES)
# How often is looked whether a device is back that another one waits for.
LOOK_EVERY = timedelta(seconds=5)
# In these states an integration that Off Duty does not try again will not start by itself.
_STUCK = (ConfigEntryState.SETUP_ERROR, ConfigEntryState.NOT_LOADED)


# ---------------------------------------------------------------------- the rules


def first_of(rule: dict[str, Any]) -> list[str]:
    """The devices that have to be back before this one starts, by device id."""
    return list(rule.get(CONF_START_AFTER) or [])


def _node(hass: HomeAssistant, device_id: str) -> str:
    """What starts as one: the integration of a device. A device whose integration always runs stands for itself."""
    device = dr.async_get(hass).async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device else None
    return f"device {device_id}" if entry is None or entry.domain in NEVER_UNLOAD else entry.entry_id


def _waits(hass: HomeAssistant, rules: dict[str, dict[str, Any]]) -> dict[str, set[str]]:
    """For each integration the ones it waits for."""
    found: dict[str, set[str]] = {}
    for device_id, rule in rules.items():
        if first := first_of(rule):
            found.setdefault(_node(hass, device_id), set()).update(_node(hass, other) for other in first)
    return found


def _leads_to(waits: dict[str, set[str]], start: str, end: str) -> bool:
    """Whether `start` waits for `end`, or for something that does, however long the chain."""
    seen, todo = {start}, [start]
    while todo:
        for node in waits.get(todo.pop(), ()):
            if node == end:
                return True
            if node not in seen:
                seen.add(node)
                todo.append(node)
    return False


def refused_order(
    hass: HomeAssistant, rules: dict[str, dict[str, Any]], device_id: str, old: Collection[str] = ()
) -> str | None:
    """Why this device cannot wait for the devices its rule names, as an error key, or None.

    `rules` has the rule of every watched device, with the new ones in place. A device in `old` was in the rule
    before: when that is gone meanwhile, the rest of the rule can still be changed.
    """
    waits, mine = _waits(hass, rules), _node(hass, device_id)
    for other in first_of(rules.get(device_id, {})):
        if other not in rules or dr.async_get(hass).async_get(other) is None:
            if other not in old:
                return ORDER_GONE
            continue
        theirs = _node(hass, other)
        if theirs == mine:
            return ORDER_TOGETHER
        if _leads_to(waits, theirs, mine):
            return ORDER_LOOP
    return None


def can_be_first(hass: HomeAssistant, rules: dict[str, dict[str, Any]], device_id: str) -> list[str]:
    """The watched devices this one can wait for."""
    own = rules.get(device_id, {})
    rest = {**rules, device_id: {k: v for k, v in own.items() if k != CONF_START_AFTER}}
    waits, mine = _waits(hass, rest), _node(hass, device_id)
    registry = dr.async_get(hass)
    return [
        other
        for other in rules
        if registry.async_get(other) is not None
        and (theirs := _node(hass, other)) != mine
        and not _leads_to(waits, theirs, mine)
    ]


# ---------------------------------------------------------------------- the starts


@dataclass
class Turn:
    """An integration that could start by its own boot delay, and is held up. Kept with the unloaded entry."""

    since: datetime
    # The devices it waited for: none when it was only the gap. And whether that took too long.
    waited: set[str] = field(default_factory=set)
    gave_up: bool = False


@dataclass
class Shown:
    """When an unloaded integration will be set up, as far as anybody can tell, and which devices it waits for.

    `due` is the end of its boot delay this was worked out for. With devices to wait for, `at` is the latest moment.
    """

    due: datetime
    at: datetime
    waits_for: list[str]


class StartOrder:
    """Says which integration may start now. The manager starts them."""

    def __init__(self, manager: OffDutyManager) -> None:
        self.manager = manager
        self.hass = manager.hass
        # Integrations somebody asked to be tried now.
        self.asked: set[str] = set()
        # Since when each device that is waited for says nothing although its integration runs.
        self._silent: dict[str, datetime] = {}
        # The first moment that was not given to a start in this pass, and when has to be looked again.
        self._slot: datetime | None = None
        self.look_at: datetime | None = None
        # What waits for what, of the rules as they are.
        self._waits: dict[str, set[str]] = {}

    @property
    def gap(self) -> timedelta:
        return timedelta(seconds=int(self.manager.entry.options.get(CONF_STAGGER, DEFAULT_STAGGER)))

    def begin(self, now: datetime) -> None:
        """A new pass."""
        self._slot = self.look_at = None
        self._waits = _waits(self.hass, self.manager.rules)
        for device_id in {other for rule in self.manager.rules.values() for other in first_of(rule)}:
            if (state := self.manager.devices.get(device_id)) is None:
                continue
            if state.off_duty and not state.early_until:
                # What it said while it was off says nothing about how it starts.
                self._silent.pop(device_id, None)
            else:
                self._is_back(state, now)

    def started(self, now: datetime) -> None:
        """An integration is set up at this moment, for whatever reason: the gap counts from here."""
        self.hass.data.setdefault(DOMAIN, {})["last_start"] = now
        self._slot = None

    def _free(self, now: datetime) -> datetime:
        """The first moment at which there is enough time since the last start. `now` when that is over."""
        last = self.hass.data.get(DOMAIN, {}).get("last_start")
        # One in the future: the clock was set back.
        after = last + self.gap if last and last <= now else now
        return max(now, after, self._slot or now)

    def _take(self, now: datetime) -> datetime:
        """The moment of the next start. The one after it gets a later one."""
        at = self._free(now)
        self._slot = at + self.gap
        return at

    def _look(self, at: datetime) -> None:
        self.look_at = min(self.look_at or at, at)

    def _by_hand(self, entry_id: str, states: list[DeviceState]) -> bool:
        """Somebody wants it now: a wake, *Now* at a try, or a pause. It waits for nobody."""
        info = self._info(entry_id) or {}
        return (
            self.manager.paused
            or bool(info.get("by_hand"))
            or entry_id in self.asked
            or any(state.woken for state in states)
        )

    def _info(self, entry_id: str | None) -> dict[str, Any] | None:
        return self.hass.data.get(DOMAIN, {}).get("unloaded", {}).get(entry_id or "")

    def in_order(self, by_entry: dict[str, list[DeviceState]]) -> list[tuple[str, list[DeviceState]]]:
        """The integrations as they are looked at: what somebody asked for first, then the one that waits longest."""

        def place(item: tuple[str, list[DeviceState]]) -> tuple[int, float]:
            entry_id, states = item
            due = (self._info(entry_id) or {}).get("setup_at") or next((s.try_at for s in states if s.try_at), None)
            if due is None:
                return 1, 0
            return 0 if self._by_hand(entry_id, states) else 2, due.timestamp()

        return sorted(by_entry.items(), key=place)

    def may_start(self, entry_id: str, states: list[DeviceState]) -> bool:
        """Whether an unloaded integration whose own moment has come is set up now. Otherwise it is asked again soon."""
        if (info := self._info(entry_id)) is None or self._by_hand(entry_id, states):
            return True
        now = dt_util.utcnow()
        turn: Turn | None = info.get("turn")
        if turn is None or turn.since > now:
            turn = Turn(now)
        if not turn.gave_up and (waits := self._waits_for(entry_id, states, turn.since + LIMIT, now, turn)):
            turn.waited.update(waits)
            if now < turn.since + LIMIT:
                info["turn"] = turn
                self._look(min(now + LOOK_EVERY, turn.since + LIMIT))
                return False
            turn.gave_up = True
            for device_id in waits:
                name = self.manager.devices[device_id].name
                for state in self._waiting(states, device_id):
                    reason = f"{name} was not back after {START_AFTER_MINUTES} min"
                    self.manager.log_action(state, "not_waited", reason)
        if (free := self._free(now)) > now:
            info["turn"] = turn
            if info.get("setup_at") is None:
                # An early start: `plan` does not give it a moment.
                self._look(self._take(now))
            else:
                self._look(free)
            return False
        return True

    def later_try(self, entry_id: str, states: list[DeviceState]) -> datetime | None:
        """When a next try to start an integration has to be instead of now, or None. Only for the gap."""
        now = dt_util.utcnow()
        if self._by_hand(entry_id, states) or self._free(now) <= now:
            self.asked.discard(entry_id)
            return None
        return self._take(now)

    def plan(self, by_entry: dict[str, list[DeviceState]]) -> None:
        """Work out when each integration whose boot delay runs, or is over, will be set up."""
        now = dt_util.utcnow()
        for entry_id, states in self.in_order(by_entry):
            info = self._info(entry_id)
            if info is None or (due := info.get("setup_at")) is None or entry_id in busy_entries(self.hass):
                continue
            if self._by_hand(entry_id, states):
                info["shown"] = Shown(due, due, [])
                continue
            turn: Turn | None = info.get("turn")
            until = (turn.since if turn else due) + LIMIT
            waits = [] if turn and turn.gave_up else self._waits_for(entry_id, states, until, now, turn)
            if waits:
                info["shown"] = Shown(due, until, waits)
                continue
            at = max(due, self._free(now))
            self._slot = at + self.gap
            info["shown"] = Shown(due, at, [])
            if at > due or turn:
                self._look(at)

    def shown(self, entry_id: str | None) -> tuple[datetime | None, list[str]]:
        """When an integration is set up, and the devices it waits for: then that moment is the latest."""
        info = self._info(entry_id) or {}
        due, shown = info.get("setup_at"), info.get("shown")
        if due is None or shown is None or shown.due != due:
            # Changed since the last pass.
            return due, []
        return shown.at, shown.waits_for

    @staticmethod
    def forget(info: dict[str, Any], by_hand: bool = True) -> None:
        """An unloaded integration does not wait for its turn (any more). With `by_hand` nobody asked for it either."""
        for key in ("turn", "shown", *(("by_hand",) if by_hand else ())):
            info.pop(key, None)

    @staticmethod
    def kept(info: dict[str, Any]) -> dict[str, Any]:
        """What stays true for an integration that was set up too soon, and rests until its boot delay is over."""
        return {key: info[key] for key in ("turn", "by_hand") if key in info}

    def held(self, state: DeviceState) -> bool:
        """The boot delay of this device is over, and its integration still waits for its turn."""
        return bool((self._info(state.entry_id) or {}).get("turn"))

    @staticmethod
    def _waiting(states: list[DeviceState], device_id: str) -> list[DeviceState]:
        """The devices of an integration that wait for this one. Not those that are off duty themselves."""
        return [
            s
            for s in states
            if device_id in first_of(s.rule) and not s.mark_only and (not s.off_duty or s.early_until is not None)
        ]

    def _waits_for(
        self, entry_id: str, states: list[DeviceState], until: datetime, now: datetime, turn: Turn | None
    ) -> list[str]:
        """The devices that have to be back before this integration starts, and that may be back before `until`.

        One Off Duty alerted about before is not waited for. When the alert comes while this integration waits, that
        changes nothing: ten minutes were promised, and the log says when they are over.
        """
        named = dict.fromkeys(other for state in states for other in first_of(state.rule))
        found = []
        for device_id in named:
            state = self.manager.devices.get(device_id)
            if state is None or not self._waiting(states, device_id):
                continue
            theirs = _node(self.hass, device_id)
            if theirs == entry_id or _leads_to(self._waits, theirs, entry_id):
                continue
            told = state.missing or state.not_back
            if told and not (turn and device_id in turn.waited):
                continue
            if self._may_come(state, until, now) and not (self._on_duty(state) and self._is_back(state, now)):
                found.append(device_id)
        return found

    @staticmethod
    def _on_duty(state: DeviceState) -> bool:
        return not state.off_duty or state.early_until is not None

    def _may_come(self, state: DeviceState, until: datetime, now: datetime) -> bool:
        """Whether waiting for this device makes sense: nothing says already that it will not be back by then."""
        if dr.async_get(self.hass).async_get(state.device_id) is None:
            return False
        if state.switched_off or state.maintenance:
            return False
        entry = self.manager.integration(state.device_id)[1]
        if entry is None or entry.disabled_by is not None:
            return False
        if not self._on_duty(state):
            if state.device_id in self.manager.overrides or self.manager.modes.of(state.device_id):
                return False
            return until > now and self.manager._rule_end(state, now, until)[1] is not None
        # An integration that failed and is not tried again.
        return not (entry.state in _STUCK and not state.tries and self._info(entry.entry_id) is None)

    def _is_back(self, state: DeviceState, now: datetime) -> bool:
        """A device that is on duty can be used: its integration runs, and it answers or had a minute for that."""
        if not self.manager._runs(state):
            self._silent.pop(state.device_id, None)
            return False
        if self.manager._answered(state) is not None:
            self._silent.pop(state.device_id, None)
            return True
        since = self._silent.setdefault(state.device_id, now)
        return now - since >= timedelta(seconds=ANSWER_SECONDS)
