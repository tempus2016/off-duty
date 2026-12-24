"""Automations a rule switches off while its device is off duty, and on again when it is back.

A rule may name automations (`automations`, a list of `automation.*` entity ids). This is the one place where
Off Duty changes something that was set up outside it, so it is careful:

- An automation is switched off once, when the off-duty period of its device begins (or when it is added to
  the rule during one), and only if it is on at that moment. `stop_actions` is false: a run that is going on
  is not cut short.
- Off Duty remembers which ones it switched off, per device, in its store. Only those are ever switched on
  again, and only if they are still off. One that somebody had off already is never touched.
- One that somebody switches on by hand during the period is theirs again: it is forgotten at once, and not
  switched off again in the same period.
- An automation that several devices name stays off until every device that holds it is back.
- Switching on again is tried on every pass until it worked. An automation that is not in Home Assistant any
  more (deleted, or its entity id changed) is forgotten after a few minutes.

The manager says on every pass which devices are in an off-duty period (`wanted`); everything else follows
from the difference with what is remembered here.
"""

from __future__ import annotations

import logging
from copy import deepcopy
from datetime import datetime, timedelta
from typing import Any

from homeassistant.components import automation
from homeassistant.const import ATTR_ENTITY_ID, SERVICE_TURN_OFF, SERVICE_TURN_ON, STATE_OFF, STATE_ON
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import AUTOMATION_DISABLED, AUTOMATION_DOMAIN, AUTOMATION_GONE, CONF_AUTOMATIONS
from .devices import device_entities

_LOGGER = logging.getLogger(__name__)

# The field of automation.turn_off that says whether a run that is going on is stopped. Home Assistant has no
# name for it that an integration can import in every version.
STOP_ACTIONS = "stop_actions"

# How long an automation may be without a state before it counts as deleted. A reload of the automations
# takes each changed one away for a moment.
GONE_AFTER = timedelta(minutes=2)

# What a pass did, for the log: the device it is about, what happened, and the automations.
SWITCHED_OFF = "automations_off"
SWITCHED_ON = "automations_on"
NOT_OFF = "not_off"
NOT_ON = "not_on"
type Line = tuple[str, str, list[str]]


def wanted_of(rule: dict) -> list[str]:
    """The automations a rule names."""
    return list(rule.get(CONF_AUTOMATIONS) or [])


def refused_automation(hass: HomeAssistant, entity_id: str) -> str | None:
    """Why a rule cannot name this automation, as a key, or None."""
    entry = er.async_get(hass).async_get(entity_id)
    if entry is not None and entry.disabled_by is not None:
        return AUTOMATION_DISABLED
    if hass.states.get(entity_id) is None:
        return AUTOMATION_GONE
    return None


def choices(hass: HomeAssistant, device_id: str) -> list[dict[str, Any]]:
    """Every automation of Home Assistant, for the rule editor. `related`: it uses this device or an entity of it."""
    related = set(automation.automations_with_device(hass, device_id)) if device_id else set()
    for entity in device_entities(er.async_get(hass), device_id) if device_id else []:
        related.update(automation.automations_with_entity(hass, entity.entity_id))
    found = [
        {"id": state.entity_id, "name": state.name, "related": state.entity_id in related}
        for state in hass.states.async_all(AUTOMATION_DOMAIN)
    ]
    return sorted(found, key=lambda item: (item["name"].casefold(), item["id"]))


class Automations:
    """What Off Duty switched off, and for which devices."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # For each device in an off-duty period: the automations of its rule that were looked at when the
        # period began ("seen"), and the ones of those that it holds off ("held").
        self.periods: dict[str, dict[str, list[str]]] = {}
        # Automations no device holds off any more, still to be switched on: entity id -> the last device.
        self.pending: dict[str, str] = {}
        # Never stored: since when one has no state, and the ones a failure was logged for already.
        self._gone: dict[str, datetime] = {}
        self._failed: set[str] = set()

    # ------------------------------------------------------------------ storage

    def saved(self) -> dict[str, Any] | None:
        if not self.periods and not self.pending:
            return None
        return {"periods": self.periods, "pending": self.pending}

    def restore(self, saved: Any) -> None:
        """Carry on from what `saved` returned. A store from before this has nothing, or None."""
        if not isinstance(saved, dict):
            return
        for device_id, period in (saved.get("periods") or {}).items():
            if isinstance(period, dict):
                seen = [e for e in period.get("seen") or [] if isinstance(e, str)]
                held = [e for e in period.get("held") or [] if isinstance(e, str)]
                self.periods[str(device_id)] = {"seen": seen, "held": held}
        pending = saved.get("pending") or {}
        self.pending = {str(e): str(d) for e, d in pending.items()} if isinstance(pending, dict) else {}

    # ------------------------------------------------------------------ read side

    def held_by(self, device_id: str) -> list[str]:
        """The automations that are off for this device."""
        return list(self.periods.get(device_id, {}).get("held", []))

    @property
    def remembered(self) -> set[str]:
        """Every automation Off Duty switched off and has not seen on since."""
        return {e for period in self.periods.values() for e in period["held"]} | set(self.pending)

    def _holders(self, entity_id: str) -> list[str]:
        return [device_id for device_id, period in self.periods.items() if entity_id in period["held"]]

    # ------------------------------------------------------------------ changes

    @callback
    def forget(self, entity_id: str) -> bool:
        """It is on again, or gone: it is nobody's any more. True when it was remembered.

        It stays "seen" by the devices whose period goes on, so they do not switch it off a second time.
        """
        known = entity_id in self.remembered
        for period in self.periods.values():
            if entity_id in period["held"]:
                period["held"].remove(entity_id)
        self.pending.pop(entity_id, None)
        self._gone.pop(entity_id, None)
        self._failed.discard(entity_id)
        return known

    @callback
    def rename(self, old: str, new: str) -> bool:
        """An automation got another id: what is remembered about it moves along. True when something was."""
        known = old in self.remembered or any(old in period["seen"] for period in self.periods.values())
        for period in self.periods.values():
            for key in ("seen", "held"):
                period[key] = [new if entity == old else entity for entity in period[key]]
        if old in self.pending:
            self.pending[new] = self.pending.pop(old)
        return known

    async def async_sync(self, wanted: dict[str, list[str]], now: datetime) -> tuple[list[Line], bool]:
        """Make the automations match the devices that are in an off-duty period now.

        `wanted` has every such device with the automations of its rule. A device that is not in it is back
        on duty, or not watched any more. Returns what to log, and whether what is remembered changed.
        """
        before = deepcopy(self.saved())
        lines: list[Line] = []

        # Switched on by somebody, or not there any more.
        for entity_id in sorted(self.remembered):
            state = self.hass.states.get(entity_id)
            if state is None:
                if now - self._gone.setdefault(entity_id, now) >= GONE_AFTER:
                    self.forget(entity_id)
                continue
            self._gone.pop(entity_id, None)
            if state.state == STATE_ON:
                self.forget(entity_id)

        # Periods that ended, and automations that were taken out of a rule.
        for device_id, period in list(self.periods.items()):
            keep = wanted.get(device_id)
            if keep is None:
                self.periods.pop(device_id)
            released = [e for e in period["held"] if keep is None or e not in keep]
            if keep is not None:
                period["held"] = [e for e in period["held"] if e in keep]
                period["seen"] = [e for e in period["seen"] if e in keep]
            for entity_id in released:
                if not self._holders(entity_id):
                    self.pending[entity_id] = device_id

        # Periods that began, and automations that were added to a rule.
        for device_id, want in wanted.items():
            period = self.periods.setdefault(device_id, {"seen": [], "held": []})
            done: list[str] = []
            for entity_id in [e for e in want if e not in period["seen"]]:
                state = self.hass.states.get(entity_id)
                is_on = state is not None and state.state == STATE_ON
                switched = is_on and await self._call(SERVICE_TURN_OFF, entity_id)
                # Looked at, whatever came of it: only now, so that an error on the way leaves it for the next pass.
                period["seen"].append(entity_id)
                if switched:
                    period["held"].append(entity_id)
                    done.append(entity_id)
                elif is_on:
                    lines.append((device_id, NOT_OFF, [entity_id]))
                elif (
                    state is not None
                    and state.state == STATE_OFF
                    and (self._holders(entity_id) or entity_id in self.pending)
                ):
                    # Off because of another device: now it waits for this one as well.
                    self.pending.pop(entity_id, None)
                    period["held"].append(entity_id)
            if done:
                lines.append((device_id, SWITCHED_OFF, done))

        # Nobody holds these off any more.
        back: dict[str, list[str]] = {}
        for entity_id, device_id in list(self.pending.items()):
            state = self.hass.states.get(entity_id)
            if state is None or state.state != STATE_OFF:
                # Unavailable: its configuration is broken. It comes back off, so it is tried again then.
                continue
            if await self._call(SERVICE_TURN_ON, entity_id):
                # The change of its state may have been seen already, and it was forgotten there.
                self.pending.pop(entity_id, None)
                self._failed.discard(entity_id)
                back.setdefault(device_id, []).append(entity_id)
            elif entity_id not in self._failed:
                # Once in the log; tried again on every pass.
                self._failed.add(entity_id)
                lines.append((device_id, NOT_ON, [entity_id]))
        lines.extend((device_id, SWITCHED_ON, entities) for device_id, entities in back.items())
        return lines, self.saved() != before

    async def async_release_all(self) -> None:
        """Off Duty is going away: switch on again what it switched off and is still off."""
        for entity_id in sorted(self.remembered):
            state = self.hass.states.get(entity_id)
            if state is not None and state.state == STATE_OFF and not await self._call(SERVICE_TURN_ON, entity_id):
                # Kept: an Off Duty that is only disabled tries again when it is enabled.
                self.pending.setdefault(entity_id, "")
                continue
            self.forget(entity_id)
        self.periods.clear()

    async def _call(self, service: str, entity_id: str) -> bool:
        """Switch an automation on or off. True when it is so afterwards."""
        data: dict[str, Any] = {ATTR_ENTITY_ID: entity_id}
        if service == SERVICE_TURN_OFF:
            # What is running may finish.
            data[STOP_ACTIONS] = False
        try:
            await self.hass.services.async_call(AUTOMATION_DOMAIN, service, data, blocking=True)
        except Exception as err:  # noqa: BLE001 - whatever goes wrong must not stop Off Duty
            _LOGGER.warning("Could not call automation.%s for %s: %s", service, entity_id, err)
            return False
        state = self.hass.states.get(entity_id)
        return state is not None and state.state == (STATE_OFF if service == SERVICE_TURN_OFF else STATE_ON)
