"""Voice: "is the printer off duty", "wake the printer", "what is off duty", as intents and as sentences."""

from __future__ import annotations

import json
import shutil
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import yaml
from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity, async_should_expose
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent, llm
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.intent import (
    INTENT_LIST,
    INTENT_STATUS,
    INTENT_WAKE,
    MAX_NAMES,
    entities_of,
    find,
    reachable,
)
from custom_components.off_duty.renames import WAIT as RENAME_WAIT

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

ROOT = Path(__file__).parents[1] / "custom_components/off_duty"
SENTENCES = ROOT / "custom_sentences"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 0}
MANUAL = {"rule": "manual", "boot_delay": 0}
STAY_ON = {"rule": "must_stay_on"}
ASSIST = "conversation"
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


@pytest.fixture(autouse=True)
async def assist(hass: HomeAssistant) -> None:
    """Home Assistant's own part, which knows what is exposed, and the part that finds `intent.py`."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "intent", {})


async def _house(hass: HomeAssistant, rules: dict[str, dict], plug: str = "off") -> tuple[Any, dict[str, str]]:
    """One integration for each device, so that each can be unloaded by itself."""
    hass.states.async_set("switch.plug", plug)
    ids = {}
    for number, key in enumerate(rules):
        install_fake(hass, f"fake{number}")
        await add_fake_entry(hass, [key], f"fake{number}")
        ids[key] = device_id(hass, key, f"fake{number}")
    od = await add_off_duty(hass, {ids[key]: rule for key, rule in rules.items()})
    await evaluate(hass, od)
    return od, ids


def _hide(hass: HomeAssistant, ids: dict[str, str]) -> None:
    """Expose nothing of these devices to Assist."""
    for device in ids.values():
        for entity in entities_of(hass, device):
            async_expose_entity(hass, ASSIST, entity.entity_id, False)


def _expose(hass: HomeAssistant, device: str, kind: str = "off_duty") -> None:
    """Expose the Off Duty sensor of a device to Assist: what turns voice on for it."""
    sensor = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{device}_{kind}")
    async_expose_entity(hass, ASSIST, sensor, True)


def _entry(hass: HomeAssistant, number: int = 0) -> ConfigEntryState:
    return hass.config_entries.async_entries(f"fake{number}")[0].state


async def _ask(
    hass: HomeAssistant,
    kind: str,
    name: str | None = None,
    assistant: str | None = None,
    language: str = "en",
    **more: str,
) -> intent.IntentResponse:
    slots = {key: {"value": value} for key, value in {"name": name, **more}.items() if value is not None}
    response = await intent.async_handle(hass, "test", kind, slots, language=language, assistant=assistant)
    await hass.async_block_till_done()
    return response


def _said(response: intent.IntentResponse) -> str:
    return response.speech["plain"]["speech"]


async def _settle(hass: HomeAssistant) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()


# --- is it off duty ----------------------------------------------------------------------------------


async def test_off_duty_says_since_when_and_why(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF})
    state = od.runtime_data.devices[ids["workshop_printer"]]
    at = dt_util.as_local(state.since).strftime("%H:%M")

    response = await _ask(hass, INTENT_STATUS, "Workshop Printer")

    assert _said(response) == f"Yes. Workshop Printer is off duty since {at}, because its plug is off."
    assert response.response_type is intent.IntentResponseType.QUERY_ANSWER
    assert response.speech_slots["off_duty"] is True
    assert response.speech_slots["reason"] == "its plug is off"


async def test_on_duty(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_printer": PLUG_OFF}, plug="on")

    response = await _ask(hass, INTENT_STATUS, "Workshop Printer")

    assert _said(response) == "No. Workshop Printer is on duty."
    assert response.speech_slots["off_duty"] is False


async def test_a_reason_that_is_no_sentence_goes_between_brackets(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": MANUAL})
    await od.runtime_data.async_set([ids["workshop_printer"]], None, False)
    await hass.async_block_till_done()

    said = _said(await _ask(hass, INTENT_STATUS, "Workshop Printer"))

    assert said.startswith("Yes. Workshop Printer is off duty since ")
    assert said.endswith(" (set by hand).")


async def test_since_yesterday_and_longer(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF})
    state = od.runtime_data.devices[ids["workshop_printer"]]
    noon = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)

    state.since = dt_util.as_utc(noon - timedelta(days=1))
    assert "is off duty since yesterday 12:00, because" in _said(await _ask(hass, INTENT_STATUS, "Workshop Printer"))
    state.since = dt_util.as_utc(noon - timedelta(days=9))
    assert "is off duty for 9 days, because" in _said(await _ask(hass, INTENT_STATUS, "Workshop Printer"))


async def test_the_answer_is_in_the_language_of_the_question(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_printer": PLUG_OFF})

    german = _said(await _ask(hass, INTENT_STATUS, "Workshop Printer", language="de"))
    english = _said(await _ask(hass, INTENT_STATUS, "Workshop Printer", language="en"))

    assert german.startswith("Ja. Workshop Printer ist außer Dienst seit ")
    assert "die Steckdose ist aus" in german
    assert english.startswith("Yes. ")


async def test_every_language_has_every_answer(hass: HomeAssistant) -> None:
    english = json.loads((ROOT / "strings.json").read_text())["common"]
    keys = {key for key in english if key.startswith("voice_")}
    assert len(keys) > 20
    for path in (ROOT / "translations").glob("*.json"):
        texts = json.loads(path.read_text())["common"]
        for key in keys:
            assert key in texts, f"{path.name} lacks {key}"
            # The same blanks as the English text, or an answer loses its name or its time.
            assert _blanks(texts[key]) == _blanks(english[key]), f"{path.name}: {key}"
            if path.name != "en.json":
                assert texts[key] != english[key], f"{path.name}: {key} is not translated"


def _blanks(text: str) -> set[str]:
    import re

    return set(re.findall(r"\{(\w+)\}", text))


# --- which device ------------------------------------------------------------------------------------


async def test_a_part_of_the_name_is_enough_when_only_one_device_has_it(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_3d_printer": PLUG_OFF, "lounge_tv": PLUG_OFF})

    assert "Workshop 3D Printer is off duty" in _said(await _ask(hass, INTENT_STATUS, "the printer"))
    assert "Workshop 3D Printer is off duty" in _said(await _ask(hass, INTENT_STATUS, "printer"))
    assert "Lounge Tv is off duty" in _said(await _ask(hass, INTENT_STATUS, "my TV!"))


async def test_two_devices_with_the_word_are_named_and_none_is_guessed(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": MANUAL, "office_printer": MANUAL})
    await od.runtime_data.async_set(list(ids.values()), None, False)
    await hass.async_block_till_done()
    assert _entry(hass, 0) is NOT_LOADED

    for kind in (INTENT_STATUS, INTENT_WAKE):
        response = await _ask(hass, kind, "the printer")
        assert _said(response) == (
            "That can be more than one device: Office Printer, Workshop Printer. Say the whole name."
        )
        assert response.response_type is intent.IntentResponseType.ERROR
        assert response.error_code is intent.IntentResponseErrorCode.NO_VALID_TARGETS
        assert response.speech_slots["devices"] == ["Office Printer", "Workshop Printer"]
    await _settle(hass)
    assert _entry(hass, 0) is NOT_LOADED and _entry(hass, 1) is NOT_LOADED

    assert "Office Printer is off duty" in _said(await _ask(hass, INTENT_STATUS, "the office printer"))


async def test_a_whole_name_wins_over_a_part(hass: HomeAssistant) -> None:
    await _house(hass, {"printer": PLUG_OFF, "office_printer": PLUG_OFF})

    assert _said(await _ask(hass, INTENT_STATUS, "the printer")).startswith("Yes. Printer is off duty")


async def test_an_unknown_name(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_printer": PLUG_OFF})

    for kind in (INTENT_STATUS, INTENT_WAKE):
        response = await _ask(hass, kind, "the dishwasher")
        assert _said(response) == "Off Duty watches no device called the dishwasher that I may use."
        assert response.error_code is intent.IntentResponseErrorCode.NO_VALID_TARGETS
    # A word of the room alone names no device.
    assert "no device called" in _said(await _ask(hass, INTENT_STATUS, "workshop lamp"))


async def test_a_device_nobody_watches_is_unknown(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_printer": PLUG_OFF})
    install_fake(hass, "other")
    await add_fake_entry(hass, ["garden_fountain"], "other")

    assert "no device called" in _said(await _ask(hass, INTENT_STATUS, "Garden Fountain"))


async def test_the_room_and_the_name(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"printer": PLUG_OFF, "lounge_tv": PLUG_OFF})
    office = ar.async_get(hass).async_create("Office", aliases={"Study"})
    dr.async_get(hass).async_update_device(ids["printer"], area_id=office.id)
    await hass.async_block_till_done()
    manager = od.runtime_data

    assert find(hass, manager, None, "the office printer").one.device_id == ids["printer"]
    assert find(hass, manager, None, "study printer").one.device_id == ids["printer"]
    assert find(hass, manager, None, "printer", area="Office").one.device_id == ids["printer"]
    assert find(hass, manager, None, "printer", area="study").one.device_id == ids["printer"]
    assert find(hass, manager, None, "printer", area="Kitchen").states == []
    assert find(hass, manager, None, "tv", area="Office").states == []
    assert find(hass, manager, None, "office").states == []


async def test_an_alias_of_one_of_its_entities_or_of_its_off_duty_sensor(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF, "lounge_tv": PLUG_OFF})
    entities = er.async_get(hass)
    entities.async_update_entity("sensor.workshop_printer", aliases=["Benchy maker"])
    sensor = entities.async_get_entity_id("binary_sensor", DOMAIN, f"{ids['lounge_tv']}_off_duty")
    entities.async_update_entity(sensor, aliases=["the big screen"])
    manager = od.runtime_data

    assert find(hass, manager, None, "benchy maker").one.device_id == ids["workshop_printer"]
    assert find(hass, manager, None, "the big screen").one.device_id == ids["lounge_tv"]
    # An alias is a whole name: a part of it names nothing.
    assert find(hass, manager, None, "benchy").states == []


async def test_the_name_somebody_gave_the_device(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF})
    dr.async_get(hass).async_update_device(ids["workshop_printer"], name_by_user="Prusa")
    await hass.async_block_till_done()

    assert find(hass, od.runtime_data, None, "the prusa").one is not None
    assert find(hass, od.runtime_data, None, "workshop printer").states == []

    # And after Off Duty started again for the names of its own entities.
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=RENAME_WAIT + 0.1))
    await hass.async_block_till_done()
    assert find(hass, od.runtime_data, None, "the prusa").one is not None


# --- exposed -----------------------------------------------------------------------------------------


async def test_assist_only_reaches_what_is_exposed_to_it(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": MANUAL, "lounge_tv": MANUAL})
    await od.runtime_data.async_set(list(ids.values()), None, False)
    await hass.async_block_till_done()
    printer, tv = ids["workshop_printer"], ids["lounge_tv"]
    # As Home Assistant comes, with nothing chosen: voice reaches nothing.
    assert not reachable(hass, ASSIST, printer) and not reachable(hass, ASSIST, tv)
    assert reachable(hass, None, printer)

    for kind in (INTENT_STATUS, INTENT_WAKE):
        response = await _ask(hass, kind, "Workshop Printer", assistant=ASSIST)
        assert _said(response) == "Off Duty watches no device called Workshop Printer that I may use."
    assert _said(await _ask(hass, INTENT_LIST, assistant=ASSIST)) == "Nothing is off duty."
    await _settle(hass)
    assert _entry(hass, 0) is NOT_LOADED

    # Its Off Duty sensor is exposed: that device, and no other.
    sensor = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{printer}_off_duty")
    async_expose_entity(hass, ASSIST, sensor, True)
    assert reachable(hass, ASSIST, printer) and not reachable(hass, ASSIST, tv)
    assert not reachable(hass, "cloud.alexa", printer)
    assert _said(await _ask(hass, INTENT_LIST, assistant=ASSIST)) == "Workshop Printer is off duty."
    assert "no device called" in _said(await _ask(hass, INTENT_STATUS, "Lounge Tv", assistant=ASSIST))

    # Another entity of it does not count: Home Assistant may have exposed that one by itself.
    for entity in entities_of(hass, tv):
        if entity.unique_id != f"{tv}_off_duty":
            async_expose_entity(hass, ASSIST, entity.entity_id, True)
    assert not reachable(hass, ASSIST, tv)
    _expose(hass, tv)
    assert reachable(hass, ASSIST, tv)
    assert "Lounge Tv is off duty" in _said(await _ask(hass, INTENT_STATUS, "Lounge Tv", assistant=ASSIST))

    assert _said(await _ask(hass, INTENT_WAKE, "Workshop Printer", assistant=ASSIST)) == "Waking Workshop Printer."
    await _settle(hass)
    assert _entry(hass, 0) is LOADED and _entry(hass, 1) is NOT_LOADED


async def test_no_switch_is_exposed_that_nobody_chose(hass: HomeAssistant) -> None:
    """Home Assistant exposes new switches by itself: not the one of a device, and not the holiday switch."""
    od, ids = await _house(hass, {"workshop_printer": MANUAL})
    registry = er.async_get(hass)
    for unique_id in (f"{ids['workshop_printer']}_manual", f"{od.entry_id}_holiday"):
        switch = registry.async_get_entity_id("switch", DOMAIN, unique_id)
        assert switch and not async_should_expose(hass, ASSIST, switch), unique_id


async def test_two_devices_of_which_one_is_exposed_is_one_device(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF, "office_printer": PLUG_OFF})
    _expose(hass, ids["office_printer"])

    assert "Office Printer is off duty" in _said(await _ask(hass, INTENT_STATUS, "the printer", assistant=ASSIST))


# --- wake --------------------------------------------------------------------------------------------


async def test_wake_sets_it_up_again(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": MANUAL})
    await od.runtime_data.async_set([ids["workshop_printer"]], None, False)
    await hass.async_block_till_done()
    assert _entry(hass) is NOT_LOADED

    response = await _ask(hass, INTENT_WAKE, "the printer")
    await _settle(hass)

    assert _said(response) == "Waking Workshop Printer."
    assert response.response_type is intent.IntentResponseType.ACTION_DONE
    assert response.speech_slots["woken"] is True
    assert _entry(hass) is LOADED
    assert not od.runtime_data.devices[ids["workshop_printer"]].off_duty
    assert _said(await _ask(hass, INTENT_STATUS, "the printer")) == "No. Workshop Printer is on duty."


async def test_wake_while_its_plug_is_off_does_nothing_and_says_why(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF})
    assert _entry(hass) is NOT_LOADED

    response = await _ask(hass, INTENT_WAKE, "the printer")
    await _settle(hass)

    assert _said(response) == "Its plug is still off, so it cannot start. Turn the plug on first."
    assert response.response_type is intent.IntentResponseType.ERROR
    # For an assistant that can turn it on itself, if the plug is exposed to it.
    assert response.speech_slots["plug"] == "switch.plug"
    assert _entry(hass) is NOT_LOADED
    state = od.runtime_data.devices[ids["workshop_printer"]]
    assert state.off_duty and not state.woken


async def test_wake_turns_on_the_plug_an_administrator_chose_for_it(hass: HomeAssistant) -> None:
    """Also one that is not exposed itself. Any other plug that is off is still a reason to refuse."""
    asked: list[str] = []
    answers = True

    async def turn_on(call: Any) -> None:
        asked.append(call.data["entity_id"])
        if not answers:
            raise HomeAssistantError("no route")
        hass.states.async_set(call.data["entity_id"], "on")

    rule = {**PLUG_OFF, "wake_switch": "switch.plug"}
    second = {"rule": "plug_off", "entity": "switch.other", "join": "and", "second": {"rule": "manual"}}
    hass.states.async_set("switch.other", "off")
    od, ids = await _house(
        hass, {"workshop_printer": rule, "radio": {**second, "second": PLUG_OFF, "wake_switch": "switch.plug"}}
    )
    hass.services.async_register("switch", "turn_on", turn_on)
    _hide(hass, ids)
    for device in ids.values():
        _expose(hass, device)

    response = await _ask(hass, INTENT_WAKE, "radio", assistant=ASSIST)
    assert response.speech_slots["plug"] == "switch.other" and asked == []

    answers = False
    response = await _ask(hass, INTENT_WAKE, "the printer", assistant=ASSIST)
    assert _said(response) == "Its plug is still off, so it cannot start. Turn the plug on first."
    assert "plug" not in response.speech_slots

    answers = True
    await od.runtime_data.async_set([ids["workshop_printer"]], None, False)
    response = await _ask(hass, INTENT_WAKE, "the printer", assistant=ASSIST)
    await _settle(hass)
    assert _said(response) == "Waking Workshop Printer." and asked == ["switch.plug"] * 2
    assert _entry(hass) is LOADED


async def test_wake_while_on_duty(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": PLUG_OFF}, plug="on")

    response = await _ask(hass, INTENT_WAKE, "the printer")

    assert _said(response) == "Workshop Printer is on duty already."
    assert response.response_type is intent.IntentResponseType.ACTION_DONE
    assert not od.runtime_data.devices[ids["workshop_printer"]].woken
    assert _entry(hass) is LOADED


# --- must stay on ------------------------------------------------------------------------------------


async def test_a_device_with_a_wrong_value_is_not_called_fine(hass: HomeAssistant) -> None:
    rule = {**STAY_ON, "value_entity": "sensor.freezer_temperature", "value_above": -15.0}
    od, ids = await _house(hass, {"freezer": rule})
    hass.states.async_set("sensor.freezer_temperature", "-9", {"unit_of_measurement": "°C"})
    state = od.runtime_data.devices[ids["freezer"]]
    state.value_since = dt_util.utcnow() - timedelta(minutes=40)
    await evaluate(hass, od)
    assert state.value_wrong

    response = await _ask(hass, INTENT_STATUS, "the freezer")

    assert _said(response) == (
        "Freezer: a value is wrong. freezer temperature: -9 °C. "
        "The limit is -15 °C, and it has been past it for 40 min."
    )
    assert response.speech_slots["value_wrong"] is True and response.speech_slots["value"] == -9.0


async def test_a_device_with_a_stuck_value_is_not_called_fine(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"freezer": {**STAY_ON, "stuck_entity": "sensor.freezer_mode"}})
    hass.states.async_set("sensor.freezer_mode", "door code 1234")
    await evaluate(hass, od)
    state = od.runtime_data.devices[ids["freezer"]]
    state.stuck_since = dt_util.utcnow() - timedelta(hours=49)
    await evaluate(hass, od)
    assert state.stuck

    response = await _ask(hass, INTENT_STATUS, "the freezer")

    # Never what it says: that can be any text, and it is said out loud.
    assert _said(response) == "Freezer: a value is stuck. freezer mode has said exactly the same for 49 hours."
    assert response.speech_slots["stuck"] is True and "1234" not in str(response.speech_slots)


async def test_a_device_that_must_stay_on(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"freezer": STAY_ON})
    state = od.runtime_data.devices[ids["freezer"]]

    response = await _ask(hass, INTENT_STATUS, "the freezer")
    assert _said(response) == "Freezer must stay on, and it is there."
    assert response.speech_slots["must_stay_on"] is True

    response = await _ask(hass, INTENT_WAKE, "the freezer")
    assert _said(response) == "Freezer must stay on, so there is nothing to wake."
    assert response.response_type is intent.IntentResponseType.ERROR

    state.missing, state.unavailable_since = True, dt_util.utcnow() - timedelta(days=3)
    assert _said(await _ask(hass, INTENT_STATUS, "freezer")) == "Freezer must stay on, but it is missing for 3 days."
    state.unavailable_since = None
    assert _said(await _ask(hass, INTENT_STATUS, "freezer")) == "Freezer must stay on, but it is missing."

    state.maintenance_since = dt_util.utcnow()
    assert _said(await _ask(hass, INTENT_STATUS, "freezer")) == "Freezer must stay on. Somebody is working on it."
    # It is never in the list of what is off duty.
    assert _said(await _ask(hass, INTENT_LIST)) == "Nothing is off duty."


async def test_the_sensor_that_says_it_is_missing_exposes_it_too(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"freezer": STAY_ON})
    # It has no switch: nothing of it is exposed until somebody does that.
    assert not reachable(hass, ASSIST, ids["freezer"])
    sensor = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{ids['freezer']}_missing")
    async_expose_entity(hass, ASSIST, sensor, True)

    assert (
        _said(await _ask(hass, INTENT_STATUS, "freezer", assistant=ASSIST)) == "Freezer must stay on, and it is there."
    )


# --- what is off duty --------------------------------------------------------------------------------


async def test_what_is_off_duty(hass: HomeAssistant) -> None:
    names = ["a_lamp", "b_lamp", "c_lamp", "d_lamp", "e_lamp", "f_lamp", "g_lamp"]
    od, ids = await _house(hass, dict.fromkeys(names, MANUAL))
    manager = od.runtime_data
    assert _said(await _ask(hass, INTENT_LIST)) == "Nothing is off duty."

    await manager.async_set([ids["b_lamp"]], None, False)
    assert _said(await _ask(hass, INTENT_LIST)) == "B Lamp is off duty."

    await manager.async_set([ids["a_lamp"], ids["c_lamp"]], None, False)
    response = await _ask(hass, INTENT_LIST)
    assert _said(response) == "3 devices are off duty: A Lamp, B Lamp, C Lamp."
    assert response.speech_slots["devices"] == ["A Lamp", "B Lamp", "C Lamp"]

    await manager.async_set(list(ids.values()), None, False)
    assert len(names) == MAX_NAMES + 2
    assert _said(await _ask(hass, INTENT_LIST)) == (
        "7 devices are off duty: A Lamp, B Lamp, C Lamp, D Lamp, E Lamp, and 2 more."
    )


async def test_while_off_duty_is_not_running(hass: HomeAssistant) -> None:
    od, _ = await _house(hass, {"workshop_printer": PLUG_OFF})
    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()

    for kind, name in ((INTENT_STATUS, "printer"), (INTENT_WAKE, "printer"), (INTENT_LIST, None)):
        response = await _ask(hass, kind, name)
        assert _said(response) == "Off Duty is not running."
        assert response.response_type is intent.IntentResponseType.ERROR


async def test_a_question_without_a_name_is_refused(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_printer": PLUG_OFF})

    with pytest.raises(intent.InvalidSlotInfo):
        await _ask(hass, INTENT_STATUS)
    with pytest.raises(intent.InvalidSlotInfo):
        await _ask(hass, INTENT_WAKE, " ")


# --- the sentences, through Home Assistant's own assistant -------------------------------------------


def test_the_sentences_name_the_intents_that_exist() -> None:
    files = sorted(SENTENCES.glob("*/off_duty.yaml"))
    assert [path.parent.name for path in files] == ["en"]
    for path in files:
        data = yaml.safe_load(path.read_text())
        assert data["language"] == path.parent.name
        assert set(data["intents"]) == {INTENT_STATUS, INTENT_WAKE, INTENT_LIST}
        assert data["lists"] == {"off_duty_name": {"wildcard": True}}
        # The integration answers itself, in every language it has: no answers in the file.
        assert "responses" not in data


@pytest.fixture
async def spoken(hass: HomeAssistant, tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    """Assist with the sentences where a user copies them to: custom_sentences/ in the configuration folder."""
    shutil.copytree(SENTENCES, tmp_path / "custom_sentences")
    known = hass.config.path

    def path(*parts: str) -> str:
        return str(tmp_path.joinpath(*parts)) if parts and parts[0] == "custom_sentences" else known(*parts)

    monkeypatch.setattr(hass.config, "path", path)
    assert await async_setup_component(hass, "conversation", {})
    await hass.async_block_till_done()


async def _converse(hass: HomeAssistant, text: str) -> conversation.ConversationResult:
    result = await conversation.async_converse(hass, text, None, Context(), language="en")
    await hass.async_block_till_done()
    return result


def _heard(result: conversation.ConversationResult) -> str:
    return result.response.speech["plain"]["speech"]


@pytest.mark.usefixtures("spoken")
async def test_the_sentences(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_3d_printer": MANUAL, "lounge_tv": PLUG_OFF})
    printer = ids["workshop_3d_printer"]
    await od.runtime_data.async_set([printer], None, False)
    await hass.async_block_till_done()
    for device in ids.values():
        _expose(hass, device)

    for question in (
        "Is the printer off duty?",
        "is workshop 3d printer off duty",
        "Why is the printer off duty?",
        "What's the off duty status of the workshop printer?",
        "is the printer on duty",
    ):
        assert _heard(await _converse(hass, question)).startswith("Yes. Workshop 3D Printer is off duty since "), (
            question
        )
    assert "Lounge Tv is off duty since" in _heard(await _converse(hass, "is the TV off duty"))
    assert "because its plug is off." in _heard(await _converse(hass, "is the lounge tv off duty?"))

    for question in ("What is off duty?", "what's off duty", "which devices are off duty", "is anything off duty"):
        assert _heard(await _converse(hass, question)) == ("2 devices are off duty: Lounge Tv, Workshop 3D Printer."), (
            question
        )

    assert _heard(await _converse(hass, "is the dishwasher off duty")) == (
        "Off Duty watches no device called dishwasher that I may use."
    )
    assert _heard(await _converse(hass, "Wake the TV")) == (
        "Its plug is still off, so it cannot start. Turn the plug on first."
    )
    assert _entry(hass, 1) is NOT_LOADED

    assert _entry(hass, 0) is NOT_LOADED
    assert _heard(await _converse(hass, "Wake the printer")) == "Waking Workshop 3D Printer."
    await _settle(hass)
    assert _entry(hass, 0) is LOADED
    for order in ("wake up the printer", "wake the printer up", "put the printer back on duty"):
        assert _heard(await _converse(hass, order)) == "Workshop 3D Printer is on duty already.", order


@pytest.mark.usefixtures("spoken")
async def test_the_sentences_only_reach_what_is_exposed(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": MANUAL})
    await od.runtime_data.async_set([ids["workshop_printer"]], None, False)
    await hass.async_block_till_done()
    _hide(hass, ids)

    assert _heard(await _converse(hass, "is the printer off duty")) == (
        "Off Duty watches no device called printer that I may use."
    )
    assert (
        _heard(await _converse(hass, "wake the printer")) == "Off Duty watches no device called printer that I may use."
    )
    assert _heard(await _converse(hass, "what is off duty")) == "Nothing is off duty."
    await _settle(hass)
    assert _entry(hass) is NOT_LOADED


@pytest.mark.usefixtures("spoken")
async def test_the_sentences_leave_home_assistants_own_alone(hass: HomeAssistant) -> None:
    await _house(hass, {"workshop_printer": PLUG_OFF})
    hass.states.async_set("light.kitchen", "off", {"friendly_name": "Kitchen light"})
    async_expose_entity(hass, ASSIST, "light.kitchen", True)

    result = await _converse(hass, "is the kitchen light on")

    assert result.response.response_type is intent.IntentResponseType.QUERY_ANSWER
    assert "Off Duty" not in _heard(result)


# --- an assistant with a language model --------------------------------------------------------------


async def _tools(hass: HomeAssistant) -> dict[str, llm.Tool]:
    context = llm.LLMContext(platform="test", context=Context(), language="en", assistant=ASSIST, device_id=None)
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, context)
    return {tool.name: tool for tool in api.tools if tool.name.startswith("off_duty__")}


@pytest.mark.usefixtures("spoken")
async def test_a_language_model_gets_the_intents_as_tools(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"workshop_printer": MANUAL})
    await od.runtime_data.async_set([ids["workshop_printer"]], None, False)
    await hass.async_block_till_done()
    # Nothing it may reach: no tools that could only say "no such device".
    _hide(hass, ids)
    assert await _tools(hass) == {}

    _expose(hass, ids["workshop_printer"])
    tools = await _tools(hass)

    assert set(tools) == {"off_duty__OffDutyStatus", "off_duty__OffDutyWake", "off_duty__OffDutyList"}
    for tool in tools.values():
        assert tool.integration == DOMAIN
        assert tool.title
        assert "Off Duty" in tool.description
    assert tools["off_duty__OffDutyStatus"].annotations.read_only
    assert tools["off_duty__OffDutyList"].annotations.read_only
    assert not tools["off_duty__OffDutyWake"].annotations.read_only
    assert not tools["off_duty__OffDutyWake"].annotations.destructive

    context = llm.LLMContext(platform="test", context=Context(), language="en", assistant=ASSIST, device_id=None)
    api = await llm.async_get_api(hass, llm.LLM_API_ASSIST, context)
    answer = await api.async_call_tool(
        llm.ToolInput(tool_name="off_duty__OffDutyStatus", tool_args={"name": "printer"})
    )
    assert answer.data["speech_slots"]["off_duty"] is True
    assert answer.data["speech"]["plain"]["speech"].startswith("Yes. Workshop Printer is off duty")

    await api.async_call_tool(llm.ToolInput(tool_name="off_duty__OffDutyWake", tool_args={"name": "printer"}))
    await _settle(hass)
    assert _entry(hass) is LOADED


# --- the documentation -------------------------------------------------------------------------------


def test_the_page_tells_where_the_file_is_and_what_it_holds() -> None:
    repo = ROOT.parents[1]
    page = (repo / "docs/voice.md").read_text()
    assert '"Voice" = "voice.md"' in (repo / "zensical.toml").read_text()
    path = "custom_components/off_duty/custom_sentences/en/off_duty.yaml"
    assert path in page and (repo / path).is_file()
    for name in (INTENT_STATUS, INTENT_WAKE, INTENT_LIST):
        assert f"`{name}`" in page
    assert "{off_duty_name:name}" in page and "{off_duty_name:name}" in (repo / path).read_text()
    # What the page says Assist answers is what it answers.
    english = json.loads((ROOT / "strings.json").read_text())["common"]
    assert english["voice_wake_plug"] in page
    assert english["voice_unknown"].format(name="dishwasher") in page
