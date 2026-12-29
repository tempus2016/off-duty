"""Voice: ask Assist whether a device is off duty, what is off duty, or to wake a device.

Home Assistant finds this file by its name and calls `async_setup_intents` once. An intent is what a
sentence means; the sentences themselves come from `sentences.py`. An assistant with a language model gets
the same three intents as tools, from `llm.py`.

Voice is opt-in: a device can be asked about or woken only when the user exposed its Off Duty sensor to the
assistant that asks. Home Assistant never exposes that sensor by itself, as it does with new switches, lights
and media players, so those do not count.
Nothing here changes a rule, a setting or holiday mode: only the same wake as the button in the panel.
"""

from __future__ import annotations

import re
from dataclasses import dataclass
from datetime import datetime
from typing import Any

import probatio
from homeassistant.components.homeassistant.exposed_entities import async_should_expose
from homeassistant.const import STATE_OFF
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent
from homeassistant.util import dt as dt_util

from .access import async_check_wake
from .alerts import lasted_text, message_text
from .better_rule import async_by_person
from .const import (
    CONF_END_OFFSET,
    CONF_ENTITY,
    CONF_NEGATE,
    CONF_RULE,
    CONF_START_OFFSET,
    CONF_WAKE_SWITCH,
    DOMAIN,
    RULE_AWAY,
    RULE_GONE,
    RULE_NO_ANSWER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
)
from .devices import device_entities, device_name
from .health import stuck_text, value_texts
from .manager import DeviceState, OffDutyManager
from .names import why
from .rules import holding
from .trigger import running

INTENT_STATUS = "OffDutyStatus"
INTENT_WAKE = "OffDutyWake"
INTENT_LIST = "OffDutyList"

# How many names an answer reads out, before it says how many more there are.
MAX_NAMES = 5

# The reasons that read well behind "because": the others are put between brackets.
_BECAUSE = {
    RULE_GONE,
    RULE_ROOM,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_AWAY,
    RULE_NO_ANSWER,
    RULE_TEMPLATE,
}


async def async_setup_intents(hass: HomeAssistant) -> None:
    """Register the intents once: they look up Off Duty when somebody asks."""
    intent.async_register(hass, StatusHandler())
    intent.async_register(hass, WakeHandler())
    intent.async_register(hass, ListHandler())


def _words(text: str) -> list[str]:
    return re.sub(r"[^\w\s]", " ", text.casefold()).split()


@callback
def entities_of(hass: HomeAssistant, device_id: str) -> list[er.RegistryEntry]:
    """The entities that stand for a watched device: its own, and the ones Off Duty made for it.

    Off Duty's entities sit on its own device: the watched device is in their unique id (sensor, Missing
    sensor, uptime, Wake button, by-hand switch).
    """
    registry = er.async_get(hass)
    mine = [
        entity
        for entry in hass.config_entries.async_entries(DOMAIN)
        for entity in er.async_entries_for_config_entry(registry, entry.entry_id)
        if entity.unique_id.startswith(f"{device_id}_")
    ]
    return [e for e in (*device_entities(registry, device_id), *mine) if e.disabled_by is None]


@callback
def reachable(hass: HomeAssistant, assistant: str | None, device_id: str) -> bool:
    """Whether this assistant may ask about the device and wake it: its Off Duty sensor is exposed to it.

    Only that sensor (for a device that must stay on: its Missing sensor). Other entities may be exposed
    without anybody having chosen it. Without an assistant nobody asked by voice (an intent script, the
    intent API): all devices.
    """
    if not assistant:
        return True
    registry = er.async_get(hass)
    for kind in ("off_duty", "missing"):
        sensor = registry.async_get_entity_id("binary_sensor", DOMAIN, f"{device_id}_{kind}")
        if sensor is None or registry.entities[sensor].disabled_by is not None:
            continue
        if async_should_expose(hass, assistant, sensor):
            return True
    return False


@dataclass
class Found:
    """The watched devices a name means: one, none, or several (and then nobody guesses)."""

    states: list[DeviceState]

    @property
    def one(self) -> DeviceState | None:
        return self.states[0] if len(self.states) == 1 else None


@dataclass
class Known:
    """A watched device and what it can be called, in words."""

    state: DeviceState
    name: str
    rooms: list[str]
    aliases: list[str]

    def __post_init__(self) -> None:
        self.mine = _words(self.name)
        self.in_rooms = [_words(room) for room in self.rooms]
        self.as_aliases = [_words(alias) for alias in self.aliases]


@callback
def known_devices(
    hass: HomeAssistant, manager: OffDutyManager, assistant: str | None, area: str | None = None
) -> list[Known]:
    """The watched devices the assistant may reach, with their names, rooms and aliases."""
    devices, areas = dr.async_get(hass), ar.async_get(hass)
    wanted_areas = {a.id for a in intent.find_areas(area, areas)} if area else None
    known = []
    for device_id, state in manager.devices.items():
        device = devices.async_get(device_id)
        if device is None or not reachable(hass, assistant, device_id):
            continue
        if wanted_areas is not None and device.area_id not in wanted_areas:
            continue
        room = areas.async_get_area(device.area_id) if device.area_id else None
        rooms = [room.name, *room.aliases] if room else []
        entries = entities_of(hass, device_id)
        aliases = [alias for entry in entries for alias in er.async_get_entity_aliases(hass, entry)]
        known.append(Known(state, device_name(device), rooms, aliases))
    return known


def match(known: list[Known], name: str) -> Found:
    """The devices of `known` that `name` means.

    First a whole name: the device's name, an alias of one of its entities or of one Off Duty made for it, or
    its room and its name ("office printer"). Then a part of it: every word that was said is in the
    device's name or its room, and at least one in the name ("the printer" for "Workshop 3D printer").
    A leading word that no name has ("the", "my") is left out. More than one device: all of them.
    """
    asked = _words(name)

    def whole(said: list[str]) -> list[DeviceState]:
        return [
            one.state
            for one in known
            if said == one.mine or said in one.as_aliases or any(said == room + one.mine for room in one.in_rooms)
        ]

    def part(said: list[str]) -> list[DeviceState]:
        words = set(said)
        return [one.state for one in known if words & set(one.mine) and words <= set(one.mine).union(*one.in_rooms)]

    every_word = {word for one in known for words in (one.mine, *one.in_rooms, *one.as_aliases) for word in words}
    tries = [asked]
    if len(asked) > 1 and asked[0] not in every_word:
        tries.append(asked[1:])
    for said in tries:
        if said and (found := whole(said) or part(said)):
            return Found(found)
    return Found([])


@callback
def find(
    hass: HomeAssistant, manager: OffDutyManager, assistant: str | None, name: str, area: str | None = None
) -> Found:
    """The watched devices that `name` means, of those the assistant may reach."""
    return match(known_devices(hass, manager, assistant, area), name)


class _Texts:
    """The answers, in the language somebody asked in. English where Off Duty has no translation."""

    def __init__(self, hass: HomeAssistant, language: str | None) -> None:
        self.hass, self.language = hass, language

    async def __call__(self, key: str, **values: str) -> str:
        text = await message_text(self.hass, f"voice_{key}", self.language, **values)
        # A part that was left empty ("since") leaves a space too many, or one before the full stop.
        return re.sub(r"\s+([.,。，])", r"\1", re.sub(r"\s{2,}", " ", text))

    async def since(self, moment: datetime | None) -> str:
        if moment is None:
            return ""
        local, today = dt_util.as_local(moment), dt_util.now().date()
        days = (today - local.date()).days
        if days <= 0:
            return await self("since_today", time=local.strftime("%H:%M"))
        if days == 1:
            return await self("since_yesterday", time=local.strftime("%H:%M"))
        return await self("since_days", count=str(days))

    async def names(self, states: list[DeviceState]) -> str:
        return ", ".join(sorted(state.name for state in states)[:MAX_NAMES])


class _Handler(intent.IntentHandler):
    """What the three intents share: Off Duty's manager, the device somebody named, and the answers."""

    platforms = None
    named = True

    @property
    def slot_schema(self) -> dict | None:
        if not self.named:
            return None
        return {
            probatio.Required("name", description="Name of the device, as Off Duty lists it"): intent.non_empty_string,
            probatio.Optional("area", description="Name of the room the device is in"): intent.non_empty_string,
        }

    async def async_handle(self, intent_obj: intent.Intent) -> intent.IntentResponse:
        hass = intent_obj.hass
        slots = self.async_validate_slots(intent_obj.slots)
        response = intent_obj.create_response()
        say = _Texts(hass, intent_obj.language)
        manager = running(hass)
        if manager is None:
            response.async_set_error(intent.IntentResponseErrorCode.FAILED_TO_HANDLE, await say("not_running"))
            return response
        if not self.named:
            return await self.answer(intent_obj, response, say, manager, None)
        name = slots["name"]["value"]
        found = find(hass, manager, intent_obj.assistant, name, slots.get("area", {}).get("value"))
        if not found.states:
            # The same answer for a device that is not watched and one that is not exposed: Assist does
            # not say what else is in the house.
            response.async_set_error(intent.IntentResponseErrorCode.NO_VALID_TARGETS, await say("unknown", name=name))
            return response
        if found.one is None:
            response.async_set_speech_slots({"devices": sorted(s.name for s in found.states)})
            response.async_set_error(
                intent.IntentResponseErrorCode.NO_VALID_TARGETS,
                await say("ambiguous", names=await say.names(found.states)),
            )
            return response
        return await self.answer(intent_obj, response, say, manager, found.one)

    async def answer(
        self,
        intent_obj: intent.Intent,
        response: intent.IntentResponse,
        say: _Texts,
        manager: OffDutyManager,
        state: DeviceState | None,
    ) -> intent.IntentResponse:
        raise NotImplementedError


def _holding(manager: OffDutyManager, state: DeviceState) -> list[dict[str, Any]]:
    return holding(state.rule, [check.off for check in state.checks])


def _facts(state: DeviceState) -> dict[str, Any]:
    """What an assistant with a language model reads, next to the sentence."""
    facts: dict[str, Any] = {"device": state.name, "device_id": state.device_id}
    if state.must_stay_on:
        facts |= {"must_stay_on": True, "missing": state.missing, "worked_on": state.maintenance}
        facts |= {"value_wrong": True, "value": state.value} if state.value_wrong else {}
        return facts | ({"stuck": True} if state.stuck else {})
    facts |= {"off_duty": state.off_duty}
    if state.off_duty and state.since:
        facts["since"] = state.since.isoformat()
    return facts


class StatusHandler(_Handler):
    """ "Is the printer off duty?"."""

    intent_type = INTENT_STATUS
    description = (
        "Tells whether a device that Off Duty watches is off duty (switched off on purpose, its integration "
        "is not loaded), since when and why. For a device that must stay on: whether it is there or missing."
    )

    async def answer(self, intent_obj, response, say, manager, state):  # type: ignore[no-untyped-def]
        response.response_type = intent.IntentResponseType.QUERY_ANSWER
        facts = _facts(state)
        if state.must_stay_on:
            if state.maintenance:
                text = await say("stay_worked_on", name=state.name)
            elif state.missing:
                text = await say("stay_missing", name=state.name, since=await say.since(state.unavailable_since))
            elif state.value_wrong:
                # Not "it is there", as if all were well: the words of the alert.
                hass, language = intent_obj.hass, intent_obj.language
                since = state.value_since or dt_util.utcnow()
                about = value_texts(hass, state.rule, state.value)
                about["lasted"] = await lasted_text(
                    hass, round((dt_util.utcnow() - since).total_seconds() / 60), language
                )
                title = await message_text(hass, "value_wrong_title", language, name=state.name)
                text = f"{title}. {await message_text(hass, 'value_wrong', language, **about)}"
            elif state.stuck:
                # Without what the entity says: that can be any text, and this is said out loud.
                hass, language = intent_obj.hass, intent_obj.language
                since = state.stuck_since or dt_util.utcnow()
                lasted = await lasted_text(hass, round((dt_util.utcnow() - since).total_seconds() / 60), language)
                about = {"entity": stuck_text(hass, state.rule, value=False), "lasted": lasted}
                title = await message_text(hass, "stuck_title", language, name=state.name)
                text = f"{title}. {await message_text(hass, 'stuck', language, **about)}"
            else:
                text = await say("stay_fine", name=state.name)
        elif state.off_duty:
            conditions = _holding(manager, state)
            override = manager.asked(state)
            reason = await why(intent_obj.hass, conditions, override, intent_obj.language, manager.public_holidays.days)
            since = await say.since(state.since)
            sentence = not override and len(conditions) == 1 and conditions[0][CONF_RULE] in _BECAUSE
            # "because not: nobody is home" is no sentence either.
            sentence = sentence and not conditions[0].get(CONF_NEGATE)
            if sentence and conditions[0][CONF_RULE] == RULE_SUN_DOWN:
                # "between sunset and sunrise" is no sentence.
                sentence = not (conditions[0].get(CONF_START_OFFSET) or conditions[0].get(CONF_END_OFFSET))
            if not reason:
                text = await say("off", name=state.name, since=since)
            else:
                key = "off_because" if sentence else "off_reason"
                text = await say(key, name=state.name, since=since, reason=reason)
                facts["reason"] = reason
        elif state.not_back:
            text = await say("on_not_back", name=state.name)
            facts["not_back"] = True
        elif state.paused_off:
            text = await say("on_paused", name=state.name)
            facts["paused"] = True
        else:
            text = await say("on", name=state.name)
        response.async_set_speech_slots(facts)
        response.async_set_speech(text)
        return response


class WakeHandler(_Handler):
    """ "Wake the printer"."""

    intent_type = INTENT_WAKE
    description = (
        "Wakes a device that Off Duty has off duty: its integration is set up again now, until its rule next "
        "changes. Refused for a device that must stay on, and while the plug in its rule is still off: turn "
        "that plug on first. When its rule says so, waking turns that plug on by itself."
    )

    async def answer(self, intent_obj, response, say, manager, state):  # type: ignore[no-untyped-def]
        hass = intent_obj.hass
        facts = _facts(state)
        refused = intent.IntentResponseErrorCode.FAILED_TO_HANDLE
        if state.must_stay_on:
            response.async_set_speech_slots(facts)
            response.async_set_error(refused, await say("wake_stay", name=state.name))
            return response
        if not state.off_duty:
            response.async_set_speech_slots(facts)
            response.async_set_speech(await say("wake_on", name=state.name))
            return response
        try:
            await async_check_wake(hass, intent_obj.context)
        except ServiceValidationError:
            response.async_set_speech_slots(facts)
            response.async_set_error(refused, await say("wake_ask", name=state.name))
            return response
        plugs = [
            condition[CONF_ENTITY]
            for condition in _holding(manager, state)
            if condition[CONF_RULE] == RULE_PLUG_OFF
            and (plug := hass.states.get(condition[CONF_ENTITY])) is not None
            and plug.state == STATE_OFF
        ]
        # The one a wake turns on is no reason to refuse, but it has to come on.
        own = state.rule.get(CONF_WAKE_SWITCH)
        needs_own = own in plugs
        plugs = [plug for plug in plugs if plug != own]
        if plugs:
            # Setting it up now would only fail and, after the tries, raise "did not come back". The
            # plug is the user's own entity: Assist turns it on if it is exposed. Off Duty only does that
            # for the one an administrator chose for it in the rule.
            response.async_set_speech_slots(facts | {"plug": plugs[0]})
            response.async_set_error(refused, await say("wake_plug", name=state.name))
            return response
        # Said to a satellite, or by a user. An automation can start a conversation as well, and has neither.
        said = intent_obj.device_id or intent_obj.satellite_id
        person = bool(said) or await async_by_person(hass, intent_obj.context)
        await manager.async_wake([state.device_id], person=person)
        if needs_own and (plug := hass.states.get(own)) is not None and plug.state == STATE_OFF:
            # It was woken, but the plug did not come on.
            response.async_set_speech_slots(facts | {"off_duty": False, "woken": True})
            response.async_set_error(refused, await say("wake_plug", name=state.name))
            return response
        response.async_set_speech_slots(facts | {"off_duty": False, "woken": True})
        response.async_set_speech(await say("wake", name=state.name))
        return response


class ListHandler(_Handler):
    """ "What is off duty?"."""

    intent_type = INTENT_LIST
    description = "Lists the devices that Off Duty has off duty right now (switched off on purpose)."
    named = False

    async def answer(self, intent_obj, response, say, manager, state):  # type: ignore[no-untyped-def]
        response.response_type = intent.IntentResponseType.QUERY_ANSWER
        off = [
            s
            for device_id, s in manager.devices.items()
            if s.off_duty and not s.must_stay_on and reachable(intent_obj.hass, intent_obj.assistant, device_id)
        ]
        names = await say.names(off)
        if not off:
            text = await say("none")
        elif len(off) == 1:
            text = await say("one", names=names)
        elif len(off) <= MAX_NAMES:
            text = await say("many", count=str(len(off)), names=names)
        else:
            text = await say("many_more", count=str(len(off)), names=names, more=str(len(off) - MAX_NAMES))
        response.async_set_speech_slots({"devices": sorted(s.name for s in off)})
        response.async_set_speech(text)
        return response
