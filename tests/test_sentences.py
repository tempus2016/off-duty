"""The sentences for Assist in every language, given to Home Assistant's own assistant without a file to copy."""

from __future__ import annotations

import json
import random
import sys
from datetime import timedelta
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import patch

import pytest
import yaml
from hassil.expression import Alternative, ListReference, Permutation, RuleReference, Sequence, TextChunk
from hassil.intents import Intents, RangeSlotList, TextSlotList
from hassil.recognize import recognize_all
from home_assistant_intents import get_intents, get_languages
from homeassistant.components import conversation
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.alerts import message_text
from custom_components.off_duty.const import DOMAIN, LANGUAGES
from custom_components.off_duty.intent import INTENT_LIST, INTENT_STATUS, INTENT_WAKE, Known, match
from custom_components.off_duty.sentences import FOLDER, SPOKEN, Language, load, phrases, triggers, words_of

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .spoken import SAID

MANUAL = {"rule": "manual", "boot_delay": 0}
ASSIST = "conversation"
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


@pytest.fixture(autouse=True)
async def assist(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "intent", {})


async def _house(hass: HomeAssistant, names: list[str]) -> tuple[Any, list[str]]:
    """A device for each name, all off duty by hand, and Assist."""
    ids = []
    for number, name in enumerate(names):
        install_fake(hass, f"fake{number}")
        await add_fake_entry(hass, [f"device_{number}"], f"fake{number}")
        ids.append(device_id(hass, f"device_{number}", f"fake{number}"))
        dr.async_get(hass).async_update_device(ids[-1], name_by_user=name)
    od = await add_off_duty(hass, dict.fromkeys(ids, MANUAL))
    assert await async_setup_component(hass, "conversation", {})
    await od.runtime_data.async_set(ids, None, False)
    await evaluate(hass, od)
    return od, ids


async def _later(hass: HomeAssistant, seconds: float = 1.5) -> None:
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=seconds))
    await hass.async_block_till_done()


async def _expose(hass: HomeAssistant, device: str, yes: bool = True) -> None:
    sensor = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{device}_off_duty")
    async_expose_entity(hass, ASSIST, sensor, yes)
    await _later(hass)


async def _say(hass: HomeAssistant, text: str, language: str = "en", context: Context | None = None) -> str:
    result = await conversation.async_converse(hass, text, None, context or Context(), language=language)
    await hass.async_block_till_done()
    return result.response.speech["plain"]["speech"]


def _sentences(hass: HomeAssistant) -> list[str]:
    return conversation.get_agent_manager(hass).trigger_sentences


def _state(name: str) -> Any:
    return type("State", (), {"device_id": name, "name": name})()


def _known(*names: str, room: str | None = None) -> list[Known]:
    return [Known(_state(name), name, [room] if room else [], []) for name in names]


def _heard(found: list[tuple[str, str | None, list[str]]], text: str) -> list[tuple[str, str | None]]:
    """Which of the sentences Home Assistant hears in a text, as it does for sentence triggers."""
    data = {str(n): {"data": [{"sentences": said}]} for n, (_, _, said) in enumerate(found)}
    intents = Intents.from_dict({"language": "en", "intents": data})
    return list(dict.fromkeys(found[int(result.intent.name)][:2] for result in recognize_all(text, intents)))


# --- the files ---------------------------------------------------------------------------------------


def test_every_language_has_the_same_intents() -> None:
    assert {path.parent.name for path in FOLDER.glob("*/off_duty.yaml")} == set(SPOKEN) == set(SAID)
    assert set(SPOKEN) <= set(get_languages())
    for name in SPOKEN:
        data = yaml.safe_load((FOLDER / name / "off_duty.yaml").read_text())
        assert data["language"] == name
        assert set(data["intents"]) == {INTENT_STATUS, INTENT_WAKE, INTENT_LIST}
        assert data["lists"] == {"off_duty_name": {"wildcard": True}}
        # The integration answers itself: no answers in the file.
        assert "responses" not in data
        for kind, some in data["intents"].items():
            for sentence in some["data"][0]["sentences"]:
                assert sentence.count("{off_duty_name:name}") == (0 if kind == INTENT_LIST else 1), (name, sentence)
        assert not any("<" in s for some in load(name).sentences.values() for s in some)
        # Whoever copies a file as people did before: Home Assistant can read it.
        Intents.from_dict(data)


def test_the_languages_of_the_answers_are_the_translations() -> None:
    folder = FOLDER.parent / "translations"
    assert {path.stem for path in folder.glob("*.json")} == set(LANGUAGES)


# --- each language, through Home Assistant's own assistant -------------------------------------------


@pytest.mark.parametrize("language", SPOKEN)
async def test_a_language(hass: HomeAssistant, language: str) -> None:
    hass.config.language = "zh-Hans" if language == "zh-CN" else language
    said = SAID[language]
    od, (printer, lamp) = await _house(hass, [said["printer"], said["lamp"]])
    await _expose(hass, printer)
    await _expose(hass, lamp)
    texts = json.loads((FOLDER.parent / "translations" / f"{hass.config.language}.json").read_text())["common"]
    manager = od.runtime_data
    asleep = hass.config_entries.async_entries("fake0")[0]

    # The start of the answer, up to "since": the time in it is not of interest here.
    yes = " ".join(texts["voice_off_reason"].format(name=said["printer"], since="\0", reason="").split("\0")[0].split())
    for question in said["status"]:
        assert (await _say(hass, question, language)).startswith(yes), question
    for question in said["list"]:
        answer = await _say(hass, question, language)
        assert said["printer"] in answer and said["lamp"] in answer, question
    for text in said["others"]:
        answer = await _say(hass, text, language)
        assert not any(name in answer for name in (said["printer"], "Off Duty")), text
        assert asleep.state is NOT_LOADED, text

    for order in said["wake"]:
        await manager.async_set([printer], None, False)
        await hass.async_block_till_done()
        assert asleep.state is NOT_LOADED
        assert await _say(hass, order, language) == texts["voice_wake"].format(name=said["printer"]), order
        await _later(hass)
        assert asleep.state is LOADED, order
        assert manager.devices[lamp].off_duty, order

    assert await _say(hass, said["wake"][0], language) == texts["voice_wake_on"].format(name=said["printer"])
    assert await _say(hass, said["status"][0], language) == texts["voice_on"].format(name=said["printer"])
    await manager.async_wake([lamp])
    await _later(hass)
    assert await _say(hass, said["list"][0], language) == texts["voice_none"]


@pytest.mark.parametrize("language", SPOKEN)
def test_no_sentence_of_home_assistant_is_caught(language: str) -> None:
    """Samples of all its own sentences, about devices with the names of ours."""
    said = SAID[language]
    names = [said["printer"], said["lamp"], *(word for word in words_of(said["printer"]))]
    found = triggers(_known(said["printer"], said["lamp"]), [load(language)])
    ours = Intents.from_dict(
        {"language": language, "intents": {str(n): {"data": [{"sentences": s}]} for n, (_, _, s) in enumerate(found)}}
    )
    # The sentences of ours are heard in this way, or the test would prove nothing.
    for text in said["status"] + said["wake"] + said["list"]:
        assert list(recognize_all(text, ours)), text

    data = get_intents(language)
    data.setdefault("lists", {}).update({key: {"values": names} for key in ("name", "area", "floor")})
    theirs = Intents.from_dict(data)
    pick = random.Random(90)
    count = 0
    for kind in theirs.intents.values():
        for block in kind.data:
            slots = {**theirs.slot_lists, **block.slot_lists}
            rules = {**theirs.expansion_rules, **block.expansion_rules}
            for sentence in block.sentences:
                for _ in range(8):
                    text = _one(sentence.expression, slots, rules, names, pick)
                    count += 1
                    caught = next(iter(recognize_all(text, ours)), None)
                    assert caught is None, f"{kind.name}: {text!r} by {caught.intent_sentence.text}"
    assert count > 300


def _one(part: Any, slots: dict, rules: dict, names: list[str], pick: random.Random) -> str:
    """One text a sentence stands for, with every choice in it made at random."""

    def one(other: Any) -> str:
        return _one(other, slots, rules, names, pick)

    if isinstance(part, TextChunk):
        return part.original_text
    if isinstance(part, Alternative):
        return one(pick.choice(part.items))
    if isinstance(part, Permutation):
        return " ".join(one(item) for item in pick.sample(part.items, len(part.items)))
    if isinstance(part, Sequence):
        return "".join(one(item) for item in part.items)
    if isinstance(part, RuleReference):
        return one(rules[part.rule_name].expression)
    assert isinstance(part, ListReference), part
    values = slots.get(part.list_name)
    if isinstance(values, TextSlotList):
        return one(pick.choice(values.values).text_in)
    if isinstance(values, RangeSlotList):
        return str(pick.randint(values.start, values.stop))
    # Free text, or a list Home Assistant fills in by itself.
    return pick.choice(names)


# --- which names -------------------------------------------------------------------------------------


def test_what_a_device_can_be_called() -> None:
    (one,) = _known("Workshop 3D-Printer (old)", room="Garage")
    said = {" ".join(phrase) for phrase in phrases(one)}
    assert {
        "Workshop 3D Printer old",
        "Printer",
        "3D Printer",
        "Garage Printer",
        "Garage Workshop 3D Printer old",
    } <= said
    assert "Garage" not in said
    # Each of them is found, whatever is in a name.
    for name in ("Dr. No's lamp", "A+B / C", "TV [2] {x}|<y>", "v1.5 @home: test;", "客厅 电视", "Straße"):
        (one,) = _known(name)
        assert phrases(one)
        for phrase in phrases(one):
            assert match([one], " ".join(phrase)).one is one.state, (name, phrase)
        found = triggers([one], [load("en")])
        assert _heard(found, f"is the {' '.join(words_of(name))} off duty") == [
            (INTENT_STATUS, " ".join(words_of(name)))
        ]


async def test_home_assistant_takes_every_name(hass: HomeAssistant) -> None:
    """One name it refuses would take the sentences of all devices away."""
    names = [
        "Dr. No's lamp?",
        "A+B / C",
        "TV [2] {x}|<y>",
        "v1.5 @home: test;",
        "客厅 电视。",
        "“Straße” – l'été!",
        "???",
    ]
    _, ids = await _house(hass, names)
    for device in ids:
        await _expose(hass, device)
    for text, name in (("wake dr. no's lamp", names[0]), ("wake a+b c", names[1]), ("wake the tv 2", names[2])):
        assert await _say(hass, text) == f"Waking {name}."
    assert "TV [2]" not in await _say(hass, "is anything off duty")


def test_a_name_with_nothing_to_say_gives_no_sentence() -> None:
    assert [name for _, name, _ in triggers(_known("???"), [load("en")])] == [None]
    assert triggers([], [load("en")]) == []


def test_words_of_the_sentences_themselves_are_no_name() -> None:
    found = triggers(_known("Wake-up light"), [load("en")])
    assert _heard(found, "wake up") == []
    assert _heard(found, "wake the light") == [(INTENT_WAKE, "Wake up light")]
    # Unless that is its whole name.
    assert _heard(triggers(_known("Up"), [load("en")]), "wake the up") == [(INTENT_WAKE, "Up")]


def test_the_end_of_a_word() -> None:
    language = Language(
        {
            "intents": {"x": {"data": [{"sentences": ["y {off_duty_name:name}"]}]}},
            "endings": {"a": ["ę", "ą"], "ka": "kę"},
        }
    )
    assert language.named("x", [("Drukarka", "stara", "ba")], set()) == [
        "y ((Drukarka|Drukarkę) (stara|starę|starą) ba)"
    ]


# --- in step with the house --------------------------------------------------------------------------


async def test_nothing_is_there_until_somebody_exposes_a_device(hass: HomeAssistant) -> None:
    od, (printer, lamp) = await _house(hass, ["Office printer", "Garden lamp"])
    await _later(hass)
    assert _sentences(hass) == []
    assert "Office" not in await _say(hass, "is the printer off duty")

    await _expose(hass, printer)
    assert "Office printer is off duty" in await _say(hass, "is the printer off duty")
    # The other one is not ours to talk about, and Off Duty does not say that it is there.
    assert "Off Duty" not in await _say(hass, "is the garden lamp off duty")
    assert "Garden" not in await _say(hass, "what is off duty")
    await _say(hass, "wake the garden lamp")
    assert od.runtime_data.devices[lamp].off_duty

    await _expose(hass, printer, False)
    assert _sentences(hass) == []


async def test_names_rooms_and_aliases_are_followed(hass: HomeAssistant) -> None:
    _, (printer,) = await _house(hass, ["Printer"])
    await _expose(hass, printer)
    before = _sentences(hass)
    assert not any("Study" in one for one in before)

    study = ar.async_get(hass).async_create("Study")
    dr.async_get(hass).async_update_device(printer, area_id=study.id)
    await _later(hass)
    assert "Printer is off duty" in await _say(hass, "is the study printer off duty")

    sensor = er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{printer}_off_duty")
    er.async_get(hass).async_update_entity(sensor, aliases=["Benchy maker"])
    await _later(hass)
    assert "Printer is off duty" in await _say(hass, "is the benchy maker off duty")

    dr.async_get(hass).async_update_device(printer, name_by_user="Prusa")
    await _later(hass)
    await _later(hass, 5)
    await _later(hass)
    assert "Prusa is off duty" in await _say(hass, "is the prusa off duty")


async def test_they_go_with_off_duty_and_come_back(hass: HomeAssistant) -> None:
    od, (printer,) = await _house(hass, ["Printer"])
    await _expose(hass, printer)
    there = _sentences(hass)
    assert there

    assert await hass.config_entries.async_unload(od.entry_id)
    await _later(hass)
    assert _sentences(hass) == []
    assert await hass.config_entries.async_setup(od.entry_id)
    await _later(hass)
    assert _sentences(hass) == there


async def test_nothing_is_registered_again_for_a_change_that_is_none(hass: HomeAssistant) -> None:
    _, (printer,) = await _house(hass, ["Printer"])
    await _expose(hass, printer)
    with patch("custom_components.off_duty.sentences.async_initialize_triggers") as again:
        await _expose(hass, printer)
        ar.async_get(hass).async_create("Attic")
        await _later(hass)
    again.assert_not_called()


async def test_the_languages_of_the_assistants(hass: HomeAssistant) -> None:
    """Home Assistant in English, with an assistant that speaks German and one with a language model."""
    _, (printer,) = await _house(hass, ["Printer"])
    await _expose(hass, printer)
    assert not any("Dienst" in one for one in _sentences(hass))

    pipeline = type("Pipeline", (), {"language": "de-AT", "conversation_language": "*", "stt_language": None})()
    hass.config.components.add("assist_pipeline")
    # The real one needs packages for sound that the tests do not have.
    module = ModuleType("assist_pipeline")
    module.async_get_pipelines = lambda _hass: [pipeline]
    with patch.dict(sys.modules, {"homeassistant.components.assist_pipeline": module}):
        await _later(hass, 301)
        await _later(hass, 303)
        assert (await _say(hass, "Ist der Printer außer Dienst?", "de-AT")).startswith("Ja. Printer ist außer Dienst")
        assert "Yes. Printer is off duty" in await _say(hass, "is the printer off duty", "en-GB")


async def test_an_answer_for_a_region_is_in_its_language(hass: HomeAssistant) -> None:
    await _house(hass, ["Printer"])
    assert await message_text(hass, "voice_none", "zh-CN") == await message_text(hass, "voice_none", "zh-Hans")
    assert await message_text(hass, "voice_none", "de-CH") == "Nichts ist außer Dienst."
    assert await message_text(hass, "voice_none", "xx") == "Nothing is off duty."


async def test_two_devices_are_never_woken_for_one(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, ["The TV", "TV"])
    for device in ids:
        await _expose(hass, device)

    assert await _say(hass, "wake the TV") == "Waking The TV."
    await _later(hass)
    assert not od.runtime_data.devices[ids[0]].off_duty and od.runtime_data.devices[ids[1]].off_duty


async def test_several_devices_with_the_word_are_named(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, ["Office printer", "Workshop printer"])
    for device in ids:
        await _expose(hass, device)

    assert await _say(hass, "wake the printer") == (
        "That can be more than one device: Office printer, Workshop printer. Say the whole name."
    )
    assert all(od.runtime_data.devices[device].off_duty for device in ids)


@pytest.mark.parametrize("language", SPOKEN)
async def test_who_has_to_ask_cannot_wake_in_any_language(hass: HomeAssistant, language: str) -> None:
    """Whoever speaks goes along from the sentence to the check."""
    said = SAID[language]
    od, (printer,) = await _house(hass, [said["printer"]])
    hass.config.language = language
    hass.config_entries.async_update_entry(od, options={**od.options, "admins_control": True, "ask_to_wake": True})
    await hass.async_block_till_done()
    await _expose(hass, printer)
    # The first user is the owner, so an administrator.
    admin = await hass.auth.async_create_user("Sam", group_ids=["system-admin"])
    user = await hass.auth.async_create_user("Alex", group_ids=["system-users"])

    refused = await message_text(hass, "voice_wake_ask", language, name=said["printer"])
    assert await _say(hass, said["wake"][0], language, Context(user_id=user.id)) == refused
    await _later(hass)
    assert od.runtime_data.devices[printer].off_duty

    woken = await message_text(hass, "voice_wake", language, name=said["printer"])
    assert await _say(hass, said["wake"][0], language, Context(user_id=admin.id)) == woken


def test_the_page_names_every_language() -> None:
    page = (Path(__file__).parents[1] / "docs/voice.md").read_text()
    for name in SPOKEN:
        assert f"custom_sentences/{name}/off_duty.yaml" in page, name
        # The examples on it are sentences that are heard.
        row = next(line for line in page.splitlines() if f"custom_sentences/{name}/off_duty.yaml" in line)
        found = triggers(_known(SAID[name]["printer"], SAID[name]["lamp"]), [load(name)])
        examples = [cell.strip(" *") for cell in row.split("|")[2:5]]
        assert [heard[0][0] for text in examples if (heard := _heard(found, text))] == [
            INTENT_STATUS,
            INTENT_WAKE,
            INTENT_LIST,
        ], examples
