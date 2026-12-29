"""What somebody wrote about a device: a note with its rule, and where it is kept. For administrators, and only shown."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import access
from custom_components.off_duty.const import DOMAIN, MAX_NOTE_LENGTH, MAX_STORED_AT_LENGTH
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.intent import INTENT_LIST, INTENT_STATUS
from custom_components.off_duty.renames import WAIT as RENAME_WAIT
from custom_components.off_duty.rules import closed, conditions, parts, stored, without_texts
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version

WWW = Path(access.__file__).parent / "www"
PLUG = "switch.plug"
PLUG_OFF = {"rule": "plug_off", "entity": PLUG}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}
MUST = {"rule": "must_stay_on", "entity": "switch.freezer_plug"}
EXCEPT = {"rule": "unless", "condition": PLUG_OFF, "unless": [WINTER]}
NOTE, PLACE = "MARKERNOTE the fence timer", "MARKERPLACE blue box"
TEXTS = {"note": NOTE, "stored_at": PLACE}
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    """Four devices, each with an integration of its own. The last one has a label."""
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set("switch.freezer_plug", "on")
    keys = ("lounge_tv", "radio", "freezer", "fountain")
    for key in keys:
        await add_fake_entry(hass, [key])
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(device_id(hass, "fountain"), labels={label})
    return {key: device_id(hass, key) for key in keys} | {"label": label}


# ---------------------------------------------------------------------- what a rule may say


@pytest.mark.parametrize(
    "rule",
    [
        PLUG_OFF,
        {"rule": "manual"},
        {"rule": "switch"},
        {"rule": "not", "condition": WINTER},
        {**PLUG_OFF, "join": "and", "second": WINTER},
        {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, WINTER, {"rule": "sun_down"}]},
        EXCEPT,
    ],
)
def test_the_texts_are_of_the_rule_and_of_no_condition(rule: dict) -> None:
    bare = RULE_SCHEMA(rule)
    written = RULE_SCHEMA({**rule, "note": f"  {NOTE}\n", "stored_at": f"\t{PLACE} "})
    assert written == {**bare, **TEXTS}
    assert parts(written) == parts(bare) and conditions(written) == conditions(bare)
    # An empty one, or only space, is no text at all.
    assert RULE_SCHEMA({**rule, "note": "", "stored_at": " \n "}) == bare


def test_a_text_stays_with_the_rule_whatever_shape_it_is_kept_in() -> None:
    one = {"rule": "combined", "join": "and", "conditions": [PLUG_OFF], **TEXTS}
    assert stored(one) == {**PLUG_OFF, **TEXTS}
    assert closed({**WINTER, "negate": True, **TEXTS}) == {"rule": "not", "condition": WINTER, **TEXTS}


def test_with_exceptions_they_are_of_the_whole_rule() -> None:
    """Outside, beside the rule and its exceptions: never of the rule in it, nor of an exception."""
    assert stored({**EXCEPT, **TEXTS}) == {**EXCEPT, **TEXTS}
    assert GROUP_RULE_SCHEMA({**EXCEPT, "note": NOTE}) == {**EXCEPT, "note": NOTE}
    assert _copied_rule({**EXCEPT, **TEXTS}, {}) == {**EXCEPT, "note": NOTE}
    assert without_texts({**EXCEPT, **TEXTS}) == EXCEPT
    for text in TEXTS:
        for wrong in (
            {**EXCEPT, "condition": {**PLUG_OFF, text: "x"}},
            {**EXCEPT, "unless": [{**WINTER, text: "x"}]},
        ):
            with pytest.raises(vol.Invalid):
                RULE_SCHEMA(wrong)
    with pytest.raises(vol.Invalid):
        GROUP_RULE_SCHEMA({**EXCEPT, **TEXTS})


async def test_a_noted_rule_with_an_exception_works_as_one_without(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    rule = {**EXCEPT, "unless": [{"rule": "entity", "entity": "switch.freezer_plug", "state": "off"}]}
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=tv, rule={**rule, **TEXTS}))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == {**rule, **TEXTS}
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].off_duty
    hass.states.async_set("switch.freezer_plug", "off")
    await evaluate(hass, od)
    assert not od.runtime_data.devices[tv].off_duty
    # The file, diagnostics and somebody who only looks, as for any other rule.
    file = (await _call(client, "export"))["result"]
    assert file["rules"][0]["rule"] == {**rule, "note": NOTE}
    looked = (await _call(client, "import/check", text=json.dumps(file)))["result"]
    assert [item["status"] for item in looked["items"]] == ["same"]
    snapshot = od.runtime_data.snapshot()
    assert NOTE in json.dumps(snapshot, default=str) and PLACE in json.dumps(snapshot, default=str)
    found = json.dumps(await async_get_config_entry_diagnostics(hass, od), default=str)
    found += json.dumps(access.for_reader(snapshot), default=str)
    assert "MARKER" not in found


def test_how_long_they_can_be() -> None:
    longest = {"note": "ż" * MAX_NOTE_LENGTH, "stored_at": "ż" * MAX_STORED_AT_LENGTH}
    assert RULE_SCHEMA({**PLUG_OFF, **longest}) == {**PLUG_OFF, **longest}
    for wrong in (
        {"note": "x" * (MAX_NOTE_LENGTH + 1)},
        {"stored_at": "x" * (MAX_STORED_AT_LENGTH + 1)},
        {"note": 5},
        {"note": None},
        {"stored_at": ["loft"]},
    ):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA({**PLUG_OFF, **wrong})
    # As in the panel, which stops the typing there.
    panel = (WWW / "off-duty-panel.js").read_text()
    assert f"const MAX_NOTE = {MAX_NOTE_LENGTH};" in panel
    assert f"const MAX_STORED_AT = {MAX_STORED_AT_LENGTH};" in panel


def test_a_place_is_of_one_device_that_can_be_off_duty() -> None:
    assert RULE_SCHEMA({**MUST, "note": NOTE})["note"] == NOTE
    assert GROUP_RULE_SCHEMA({**WINTER, "note": f" {NOTE}"}) == {**WINTER, "note": NOTE}
    for schema, rule in ((RULE_SCHEMA, MUST), (GROUP_RULE_SCHEMA, WINTER)):
        with pytest.raises(vol.Invalid):
            schema({**rule, "stored_at": PLACE})


# ---------------------------------------------------------------------- every way a rule is written


def test_what_other_devices_get_with_the_rule() -> None:
    """The note says why the rule is there, so it goes along. Not over another note, and never the place."""
    rule = {**PLUG_OFF, **TEXTS}
    assert _copied_rule(rule, {}) == {**PLUG_OFF, "note": NOTE}
    theirs = {"note": "Ask Sim Alex", "stored_at": "Shed"}
    assert _copied_rule(rule, {**WINTER, **theirs}) == {**PLUG_OFF, **theirs}
    assert _copied_rule(PLUG_OFF, {**WINTER, **theirs}) == {**PLUG_OFF, **theirs}


async def test_saving_in_the_panel(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv, radio = home["lounge_tv"], home["radio"]
    od = await add_off_duty(hass, {radio: {**WINTER, "stored_at": "Shed"}})
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=tv, rule={**PLUG_OFF, **TEXTS}, also=[radio]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {
        tv: {**PLUG_OFF, **TEXTS},
        radio: {**PLUG_OFF, "note": NOTE, "stored_at": "Shed"},
    }
    # Another boot delay for several devices changes that and nothing else.
    assert (await _call(client, "rules/boot_delay", device_id=[tv, radio], boot_delay=30))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == {**PLUG_OFF, **TEXTS, "boot_delay": 30}
    assert od.options["devices"][radio]["stored_at"] == "Shed"
    # A label can have a note, and not a place.
    group = {"label": home["label"], "rule": {**WINTER, "note": NOTE}}
    assert (await _call(client, "group/set", **group))["success"]
    await hass.async_block_till_done()
    assert od.options["groups"] == [{"label": home["label"], **WINTER, "note": NOTE}]
    refused = await _call(client, "group/set", label=home["label"], rule={**WINTER, "stored_at": PLACE})
    assert refused["error"]["code"] == "invalid_format"


async def test_undo_a_rename_and_the_end_of_a_trial_keep_them(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    tv = home["lounge_tv"]
    plug = er.async_get(hass).async_get_or_create("switch", "test", "plug", suggested_object_id="tv_plug")
    hass.states.async_set(plug.entity_id, "on")
    until = (dt_util.utcnow() + timedelta(days=3)).isoformat()
    rule = {"rule": "plug_off", "entity": plug.entity_id, **TEXTS}
    group = {"label": home["label"], "rule": "plug_off", "entity": plug.entity_id, "note": NOTE}
    od = await add_off_duty(hass, {tv: {**rule, "trial_until": until}}, groups=[group])
    client = await hass_ws_client(hass)

    assert (await _call(client, "trial/end", device_id=tv))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == rule

    er.async_get(hass).async_update_entity(plug.entity_id, new_entity_id="switch.other_name")
    await hass.async_block_till_done()
    freezer.tick(RENAME_WAIT + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    rule, group = {**rule, "entity": "switch.other_name"}, {**group, "entity": "switch.other_name"}
    assert od.options["devices"][tv] == rule and od.options["groups"] == [group]

    for command, target in (("rule", {"device_id": tv}), ("group", {"label": home["label"]})):
        undo = (await _call(client, f"{command}/remove", **target))["result"]["undo"]
        await hass.async_block_till_done()
        assert (await _call(client, "undo", undo=undo))["success"]
        await hass.async_block_till_done()
    assert od.options["devices"][tv] == rule and od.options["groups"] == [group]


async def _form(hass: HomeAssistant, od: Any, dev: str, kind: str) -> tuple[str, dict[str, Any]]:
    """The form for the rule of a device under Configure, and the texts that stand in it already."""
    options = hass.config_entries.options
    flow = (await options.async_init(od.entry_id))["flow_id"]
    await options.async_configure(flow, {"next_step_id": "add_device"})
    result = await options.async_configure(flow, {"device": dev, "rule": kind})
    assert result["step_id"] == "rule"
    shown = {str(key): (key.description or {}).get("suggested_value") for key in result["data_schema"].schema}
    return flow, {key: value for key, value in shown.items() if key in TEXTS}


async def test_the_options_flow_shows_what_is_there_and_saves_it_again(
    hass: HomeAssistant, home: dict[str, str]
) -> None:
    tv, radio, freezer = home["lounge_tv"], home["radio"], home["freezer"]
    od = await add_off_duty(hass, {tv: {**PLUG_OFF, **TEXTS}, freezer: {**MUST, "note": NOTE}})
    configure = hass.config_entries.options.async_configure

    # A new device: nothing there, and nothing kept.
    flow, shown = await _form(hass, od, radio, "manual")
    assert shown == {"note": None, "stored_at": None}
    await configure(flow, {"note": "  "})
    assert od.options["devices"][radio] == {"rule": "manual"}
    # Another kind of rule for a device with both. The form has them, so they are sent back as they are.
    flow, shown = await _form(hass, od, tv, "dates")
    assert shown == TEXTS
    result = await configure(flow, {"start": "11-01", "end": "31-03", **shown, "note": "Something else"})
    # With a mistake in the form, what was typed stays.
    again = {str(key): (key.description or {}).get("suggested_value") for key in result["data_schema"].schema}
    assert result["errors"] == {"end": "month_day"} and again["note"] == "Something else"
    await configure(flow, {"start": "11-01", "end": "03-31", **shown})
    assert od.options["devices"][tv] == {**WINTER, **TEXTS}
    # Emptied on purpose: gone.
    flow, _ = await _form(hass, od, tv, "dates")
    await configure(flow, {"start": "11-01", "end": "03-31", "note": NOTE})
    assert od.options["devices"][tv] == {**WINTER, "note": NOTE}
    # A device that must stay on has a note and no place.
    flow, shown = await _form(hass, od, freezer, "must_stay_on")
    assert shown == {"note": NOTE}
    await configure(flow, {"turn_on": "never", "on_fail": "alert", "can_wait": False, **shown})
    assert od.options["devices"][freezer] == {"rule": "must_stay_on", "note": NOTE}


async def test_the_options_flow_never_cuts_a_text(hass: HomeAssistant, home: dict[str, str]) -> None:
    od = await add_off_duty(hass, {})
    flow, _ = await _form(hass, od, home["radio"], "manual")
    configure = hass.config_entries.options.async_configure
    result = await configure(flow, {"note": "x" * 501, "stored_at": "x" * 101})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"note": "text_long", "stored_at": "text_long"}
    await configure(flow, {"note": "x" * 500, "stored_at": "x" * 100})
    assert od.options["devices"][home["radio"]] == {"rule": "manual", "note": "x" * 500, "stored_at": "x" * 100}


async def test_writing_a_note_does_not_end_a_wake(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    await evaluate(hass, od)
    entry = hass.config_entries.async_entries("fake_tv")[0]
    assert entry.state is NOT_LOADED
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [tv]}, blocking=True)
    await hass.async_block_till_done()
    assert entry.state is LOADED
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=tv, rule={**PLUG_OFF, **TEXTS}))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].woken and entry.state is LOADED
    # Another rule does.
    assert (await _call(client, "rule/set", device_id=tv, rule={**PLUG_OFF, **TEXTS, "tries": 2}))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert entry.state is NOT_LOADED


# ---------------------------------------------------------------------- a file of rules


async def test_a_file_has_the_note_and_not_the_place(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, radio = home["lounge_tv"], home["radio"]
    rules = {tv: {**PLUG_OFF, **TEXTS}, radio: {**WINTER, "stored_at": PLACE}, home["freezer"]: {**MUST, "note": NOTE}}
    group = {"label": home["label"], **WINTER, "note": NOTE}
    od = await add_off_duty(hass, rules, groups=[group])
    client = await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    text = json.dumps(file)
    assert "MARKERPLACE" not in text and "stored_at" not in text
    assert [item["rule"].get("note") for item in (*file["rules"], *file["groups"])] == [NOTE, None, NOTE, NOTE]

    # In the same house nothing is different, though the file does not say where things are.
    looked = (await _call(client, "import/check", text=text))["result"]
    assert {item["status"] for item in looked["items"]} == {"same"}
    # A rule that is replaced keeps the place of its device, and gets the note of the file. A place that somebody
    # wrote into the file by hand is one of another house.
    file["rules"][0]["rule"] = {**WINTER, "note": "From the file", "stored_at": "Elsewhere"}
    file["rules"][1]["rule"] = MUST
    text = json.dumps(file)
    assert (await _call(client, "import/apply", text=text, rules=[0, 1]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == {**WINTER, "note": "From the file", "stored_at": PLACE}
    # One that must stay on from now is not packed away.
    assert od.options["devices"][radio] == MUST

    # And into an empty Off Duty: everything but the places.
    hass.config_entries.async_update_entry(od, options={"devices": {}, "boot_delay": 60, "missing_minutes": 5})
    await hass.async_block_till_done()
    assert (await _call(client, "import/apply", text=text, rules=[0, 2], groups=[0]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == {**WINTER, "note": "From the file"}
    assert od.options["groups"] == [group]


async def test_undo_of_an_import_brings_the_texts_back(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    rules = {home["lounge_tv"]: {**PLUG_OFF, **TEXTS}}
    od = await add_off_duty(hass, rules)
    client = await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    file["rules"][0]["rule"] = MUST
    undo = (await _call(client, "import/apply", text=json.dumps(file), rules=[0]))["result"]["undo"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {home["lounge_tv"]: MUST}
    assert (await _call(client, "undo", undo=undo))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == rules


# ---------------------------------------------------------------------- where they never are


async def test_the_texts_are_for_administrators_who_look_and_nowhere_else(
    hass: HomeAssistant,
    hass_ws_client: Any,
    home: dict[str, str],
    freezer: FrozenDateTimeFactory,
    hass_owner_user: Any,
    caplog: pytest.LogCaptureFixture,
) -> None:
    """Everything Off Duty says while a day goes by, looked through for what somebody wrote."""
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "intent", {})
    caplog.set_level("DEBUG", "custom_components.off_duty")
    heard: list[str] = []
    hass.bus.async_listen(MATCH_ALL, lambda event: heard.append(f"{event.event_type} {event.data}"))
    messages: list[str] = []
    hass.services.async_register("notify", "sim_phone", lambda call: messages.append(str(call.data)))
    reader = await hass.auth.async_create_user("Sim Sam", group_ids=[GROUP_ID_USER])
    tv, frost = home["lounge_tv"], home["freezer"]
    od = await add_off_duty(
        hass,
        {
            tv: {
                **PLUG_OFF,
                "join": "or",
                "second": WINTER,
                **TEXTS,
                "exercise_reminder": 7,
                "exercise_text": "MARKERTODO",
            },
            home["radio"]: {"rule": "times", "start": "22:00", "end": "06:00", **TEXTS},
            frost: {**MUST, "note": NOTE},
        },
        groups=[{"label": home["label"], **WINTER, "note": NOTE}],
        readers=[reader.id],
        notify=["notify.sim_phone"],
        show_reason=True,
    )
    await evaluate(hass, od)
    entry = hass.config_entries.async_entries("fake_tv")[0]
    assert entry.state is NOT_LOADED and "off" in entry.title
    said: dict[str, Any] = {"title": entry.title}
    # An alert, a rule that is changed, a wake and a return.
    hass.states.async_set("sensor.freezer", "unavailable")
    hass.states.async_set("switch.freezer_plug", "off")
    for _ in range(3):
        freezer.tick(timedelta(minutes=4))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        await evaluate(hass, od)
    said["issues"] = [str(issue) for issue in ir.async_get(hass).issues.values()]
    assert messages and said["issues"]
    said["messages"] = messages

    admin = await hass_ws_client(hass)
    for number in (1, 2):
        rule = {**PLUG_OFF, "note": f"{NOTE} {number}", "stored_at": f"{PLACE} {number}"}
        assert (await _call(admin, "rule/set", device_id=tv, rule=rule))["success"]
        await hass.async_block_till_done()
        await evaluate(hass, od)
    # Back to the first of the three: its texts are in the earlier versions of the rule, and those are private too.
    versions = (await _call(admin, "rule/versions", device_id=tv))["result"]
    assert f"{NOTE} 1" in str(versions) and f"{PLACE} 1" in str(versions)
    assert (await _call(admin, "rule/back", device_id=tv, version=versions[2]["id"], today=versions[0]["id"]))[
        "success"
    ]
    await hass.async_block_till_done()
    assert (await _call(admin, "rule/set", device_id=tv, rule=rule))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)

    for entity in er.async_entries_for_config_entry(er.async_get(hass), od.entry_id):
        async_expose_entity(hass, "conversation", entity.entity_id, True)
    answers = [await intent.async_handle(hass, "test", INTENT_LIST, {}, assistant="conversation")]
    for name in ("Lounge Tv", "Freezer"):
        slots = {"name": {"value": name}}
        answers.append(await intent.async_handle(hass, "test", INTENT_STATUS, slots, assistant="conversation"))
    said["voice"] = [str(answer.as_dict()) for answer in answers]
    assert "Lounge Tv" in str(said["voice"])

    now = dt_util.utcnow()
    said["calendar"] = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": "calendar.off_duty", "start_date_time": now, "end_date_time": now + timedelta(days=3)},
        blocking=True,
        return_response=True,
    )
    assert said["calendar"]["calendar.off_duty"]["events"]
    said["states"] = [str(state.as_dict()) for state in hass.states.async_all()]
    said["log"] = od.runtime_data.log
    said["diagnostics"] = await async_get_config_entry_diagnostics(hass, od)
    said["why"] = (await _why(admin, tv))["event"]
    said["timeline"] = await _call(admin, "timeline")

    token = hass.auth.async_create_access_token(
        await hass.auth.async_create_refresh_token(reader, "http://example.com")
    )
    client = await hass_ws_client(hass, token)
    assert (await _call(client, "subscribe"))["success"]
    said["reader"] = [
        (await client.receive_json())["event"],
        await _call(client, "log"),
        await _call(client, "timeline"),
    ]
    assert said["reader"][0]["role"] == "reader" and len(said["reader"][0]["devices"]) == 4
    said["events"] = [text for text in heard if DOMAIN in text or "logbook" in text]
    assert said["events"]
    said["home assistant log"] = [
        r.getMessage() for r in caplog.records if r.name.startswith("custom_components.off_duty")
    ]
    assert said["home assistant log"]

    for where, what in said.items():
        assert "marker" not in str(what).casefold(), where

    # The same looking glass finds them where they belong.
    assert (await _call(admin, "subscribe"))["success"]
    snapshot = (await admin.receive_json())["event"]
    texts = json.dumps(snapshot)
    assert f"{NOTE} 2" in texts and f"{PLACE} 2" in texts


async def _why(client: Any, device: str) -> dict[str, Any]:
    assert (await _call(client, "why", device_id=device))["success"]
    return await client.receive_json()


def test_the_dashboard_card_knows_nothing_of_them() -> None:
    """It works with states, which have neither. Nor does it ask for them."""
    card = (WWW / "off-duty-card.js").read_text()
    assert "stored_at" not in card and ".note" not in card


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("plug", ["on", "off"])
def test_an_older_version_reads_the_rule_as_if_they_were_not_there(tmp_path: Path, plug: str) -> None:
    """After a downgrade 1.0.1 says the same about a rule with the texts as about one without."""
    old = _version("v1.0.1", tmp_path)
    now = dt_util.parse_datetime("2026-07-01T12:00:00+00:00")

    def answer(rule: dict) -> tuple[bool, str]:
        said = [
            old.rule_says_off(
                condition,
                entity_state=plug,
                sun_state=None,
                switch_on=False,
                local=now,
                now=now,
                track=old.PowerTrack(),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)

    for rule in (
        PLUG_OFF,
        {**PLUG_OFF, "join": "or", "second": WINTER},
        {**PLUG_OFF, "join": "and", "second": WINTER},
        {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, WINTER, WINTER]},
    ):
        assert answer({**rule, **TEXTS}) == answer(rule)
