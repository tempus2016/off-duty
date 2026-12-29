"""The rules as a file: exported, and imported again. A file may come from anybody, so it is not trusted."""

from __future__ import annotations

import json
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr

from custom_components.off_duty import transfer
from custom_components.off_duty.const import UNDO_CHANGED, UNDO_GONE
from custom_components.off_duty.transfer import (
    CHANGED,
    FILE_REFUSED,
    INVALID,
    MAX_TEXT,
    NEWER,
    NOT_JSON,
    NOT_OURS,
    NOTHING,
    TOO_BIG,
)
from custom_components.off_duty.undo import KEEP
from custom_components.off_duty.websocket import _REFUSED

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_several import Count

PANEL = (Path(__file__).parents[1] / "custom_components/off_duty/www/off-duty-panel.js").read_text()
FIXTURES = Path(__file__).parent / "fixtures"

# One integration entry for each line. The printer's entry has two more devices.
HOME = [["lounge_tv"], ["printer", "ams", "spool"], ["heater"], ["fountain"], ["freezer"], ["speakers"]]

PLUG_OFF = {"rule": "plug_off", "entity": "switch.tv_plug", "boot_delay": 90}
POWER = {
    "rule": "plug_power",
    "entity": "sensor.printer_plug_power",
    "watts": 3.0,
    "minutes": 2.0,
    "whole_integration": True,
}
DATES = {"rule": "dates", "start": "04-01", "end": "09-30"}
COMBINED = {
    "rule": "combined",
    "join": "and",
    "conditions": [
        {"rule": "times", "start": "23:00", "end": "07:00"},
        {"rule": "sun_down"},
        {"join": "or", "conditions": [{"rule": "plug_off", "entity": "switch.tv_plug"}, {"rule": "dates", **DATES}]},
    ],
    "wait": 5.0,
}
MUST = {"rule": "must_stay_on", "entity": "switch.freezer_plug", "turn_on": "always"}
TIMES = {"rule": "times", "start": "22:00", "end": "06:00", "days": ["sat", "sun"]}
TEMPLATE = {"rule": "template", "template": "{{ is_state('switch.tv_plug', 'off') }}"}
SETTINGS = {
    "boot_delay": 45,
    "missing_minutes": 7.0,
    "not_back_minutes": 12.0,
    "notify_repeat": 4.0,
    "suggestions": False,
    "show_reason": True,
    "group_alerts": False,
    "alert_buttons": False,
    "do_not_disturb": True,
    "do_not_disturb_from": "23:00",
    "do_not_disturb_to": "06:30",
    "summary": True,
    "summary_day": "fri",
    "summary_time": "07:30",
}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    """A few devices, each with an integration of its own, and the plugs their rules read."""
    install_fake(hass)
    hass.states.async_set("switch.tv_plug", "on")
    hass.states.async_set("switch.freezer_plug", "on")
    hass.states.async_set("sensor.printer_plug_power", "40")
    for keys in HOME:
        await add_fake_entry(hass, keys)
    label = lr.async_get(hass).async_create("Seasonal")
    dr.async_get(hass).async_update_device(device_id(hass, "speakers"), labels={label.label_id})
    return {key: device_id(hass, key) for keys in HOME for key in keys} | {"label": label.label_id}


def _file(pairs: list[tuple[dict, dict]] = (), groups: Any = (), **more: Any) -> dict[str, Any]:
    """A file as Off Duty writes it, with these rules: each a device as the file describes it, and its rule."""
    return {
        "format": "off_duty_rules",
        "format_version": 1,
        "off_duty": "0.3.0",
        "options_version": [1, 1],
        "exported": "2026-12-23T12:00:00+00:00",
        "rules": [{"device": device, "rule": rule} for device, rule in pairs],
        "groups": list(groups),
        "settings": {},
        **more,
    }


def _named(name: str, **more: str) -> dict[str, str]:
    """A device of another house: an id that is not here, a name and an integration."""
    return {"id": f"there_{name}", "name": name, "integration": "fake_tv", **more}


async def _check(client: Any, file: Any) -> dict[str, Any]:
    return await _call(client, "import/check", text=file if isinstance(file, str) else json.dumps(file))


async def _apply(hass: HomeAssistant, client: Any, file: Any, **chosen: Any) -> dict[str, Any]:
    answer = await _call(client, "import/apply", text=file if isinstance(file, str) else json.dumps(file), **chosen)
    await hass.async_block_till_done()
    return answer


def _statuses(answer: dict[str, Any]) -> list[str]:
    assert answer["success"], answer
    return [item["status"] for item in answer["result"]["items"]]


# ---------------------------------------------------------------------- export


async def test_export_has_the_rules_and_only_what_finds_a_device_again(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    group = {"label": home["label"], **TIMES}
    await add_off_duty(
        hass,
        {home["lounge_tv"]: PLUG_OFF, home["freezer"]: MUST, "gone_device": DATES},
        groups=[group],
        notify=["notify.phone_of_somebody"],
        **{k: v for k, v in SETTINGS.items() if k not in ("boot_delay", "missing_minutes")},
    )
    client = await hass_ws_client(hass)
    freezer.move_to("2031-12-24T10:00:00.123456+00:00")

    answer = await _call(client, "export")
    assert answer["success"]
    file = answer["result"]
    manifest = json.loads((Path(transfer.__file__).parent / "manifest.json").read_text())
    assert file == {
        "format": "off_duty_rules",
        "format_version": 1,
        "off_duty": manifest["version"],
        "options_version": [1, 1],
        "exported": "2031-12-24T10:00:00+00:00",
        "rules": [
            {"device": {"id": home["lounge_tv"], "name": "Lounge Tv", "integration": "fake_tv"}, "rule": PLUG_OFF},
            {"device": {"id": home["freezer"], "name": "Freezer", "integration": "fake_tv"}, "rule": MUST},
            # A device that is not in Home Assistant any more: still in a backup, and found by its id only.
            {"device": {"id": "gone_device"}, "rule": DATES},
        ],
        "groups": [{"label": {"id": home["label"], "name": "Seasonal"}, "rule": TIMES}],
        # Everything but where alerts are sent.
        "settings": {**SETTINGS, "boot_delay": 60, "missing_minutes": 5},
    }
    assert "phone_of_somebody" not in json.dumps(file)


async def test_export_names_the_make_and_model_and_nothing_else_of_the_device(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    dev_reg = dr.async_get(hass)
    dev_reg.async_update_device(
        home["lounge_tv"],
        name_by_user="The big one",
        manufacturer="Telly Co",
        model="T-1000",
        serial_number="SERIAL-SECRET",
        sw_version="9.9.9-secret",
        hw_version="rev-secret",
        configuration_url="http://10.1.2.3/secret",
    )
    await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    client = await hass_ws_client(hass)

    file = (await _call(client, "export"))["result"]
    assert file["rules"][0]["device"] == {
        "id": home["lounge_tv"],
        "name": "The big one",
        "integration": "fake_tv",
        "manufacturer": "Telly Co",
        "model": "T-1000",
    }
    text = json.dumps(file)
    assert "secret" not in text.casefold()
    # Nothing of the config entry either.
    assert hass.config_entries.async_entries("fake_tv")[0].entry_id not in text


# ---------------------------------------------------------------------- the round trip


async def test_export_then_import_into_an_empty_off_duty_gives_the_same_options(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    devices = {
        home["lounge_tv"]: PLUG_OFF,
        home["printer"]: POWER,
        home["heater"]: DATES,
        home["fountain"]: COMBINED,
        home["freezer"]: MUST,
        home["spool"]: {"rule": "follows", "device": home["lounge_tv"], "mark_only": True},
    }
    od = await add_off_duty(hass, devices, groups=[{"label": home["label"], **TIMES}], **SETTINGS)
    before = deepcopy(dict(od.options))
    client = await hass_ws_client(hass)
    text = json.dumps((await _call(client, "export"))["result"])

    hass.config_entries.async_update_entry(od, options={"devices": {}, "boot_delay": 60, "missing_minutes": 5})
    await hass.async_block_till_done()
    assert od.runtime_data.devices == {}

    looked = await _check(client, text)
    assert _statuses(looked) == ["new"] * 7
    assert [change["key"] for change in looked["result"]["settings"]] == sorted(SETTINGS)
    count = Count(hass, od)
    answer = await _apply(hass, client, text, rules=list(range(6)), groups=[0], settings=True)
    assert answer["success"], answer
    assert answer["result"]["imported"] == 7 and answer["result"]["settings"] is True
    assert count.stop() == (1, 1)
    assert dict(od.options) == before
    assert set(od.runtime_data.devices) == {*devices, home["speakers"]}


async def test_the_fixture_of_the_first_export_still_imports(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """`fixtures/export_v1.json` is what the first Off Duty with an export wrote. Never edit it."""
    text = (FIXTURES / "export_v1.json").read_text()
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)

    looked = await _check(client, text)
    # The ids in it are another house's: every device is found by its name and integration.
    assert _statuses(looked) == ["new"] * 7
    assert [item["name"] for item in looked["result"]["items"]] == [
        "Lounge Tv",
        "Printer",
        "Heater",
        "Fountain",
        "Freezer",
        "Spool",
        "Seasonal",
    ]
    answer = await _apply(hass, client, text, rules=list(range(6)), groups=[0], settings=True)
    assert answer["success"], answer
    assert od.options["devices"] == {
        home["lounge_tv"]: PLUG_OFF,
        home["printer"]: POWER,
        home["heater"]: DATES,
        home["fountain"]: COMBINED,
        home["freezer"]: MUST,
        # The device it follows is the lounge TV of this house.
        home["spool"]: {"rule": "follows", "device": home["lounge_tv"], "mark_only": True},
    }
    assert od.options["groups"] == [{"label": home["label"], **TIMES}]
    # The buttons on phone alerts and Do not disturb came later: a file without a setting leaves it as it is.
    later = {"alert_buttons", "do_not_disturb", "do_not_disturb_from", "do_not_disturb_to"}
    in_file = {key: value for key, value in SETTINGS.items() if key not in later}
    assert not later & set(od.options)
    assert {key: od.options[key] for key in in_file} == in_file
    assert od.state is ConfigEntryState.LOADED


# ---------------------------------------------------------------------- a file that is not trusted


@pytest.mark.parametrize(
    ("text", "why"),
    [
        ("this is not JSON", NOT_JSON),
        ("", NOT_JSON),
        ('{"format": "off_duty_rules", ', NOT_JSON),
        ("[]", NOT_OURS),
        ("12", NOT_OURS),
        ('"off_duty_rules"', NOT_OURS),
        ("null", NOT_OURS),
        ('{"format": "something_else", "rules": []}', NOT_OURS),
        ("x" * (MAX_TEXT + 1), TOO_BIG),
        (json.dumps(_file(padding="x" * MAX_TEXT)), TOO_BIG),
        (json.dumps(_file(format_version=2)), NEWER),
        (json.dumps(_file(options_version=[1, 2])), NEWER),
        (json.dumps(_file(options_version=[2, 1])), NEWER),
        # A newer file may have keys this one does not know: it is still "newer", not "broken".
        (json.dumps(_file(options_version=[3, 1], later={"a": 1})), NEWER),
        (json.dumps(_file(format_version="1")), INVALID),
        (json.dumps(_file(format_version=None)), INVALID),
        (json.dumps(_file(options_version="1.1")), INVALID),
        (json.dumps(_file(options_version=[1])), INVALID),
        (json.dumps(_file(options_version=[0, 1])), INVALID),
        (json.dumps({k: v for k, v in _file().items() if k != "options_version"}), INVALID),
        # A key Off Duty does not write refuses the file.
        (json.dumps(_file(surprise=True)), INVALID),
        (json.dumps(_file(rules="all of them")), INVALID),
        (json.dumps(_file(rules={"a": 1})), INVALID),
        (json.dumps(_file(rules=[["device", "rule"]])), INVALID),
        (json.dumps(_file(rules=[{"device": {"name": "TV"}}])), INVALID),
        (json.dumps(_file(rules=[{"device": "TV", "rule": {"rule": "sun_down"}}])), INVALID),
        (json.dumps(_file(rules=[{"device": {"name": "TV"}, "rule": "sun_down"}])), INVALID),
        (json.dumps(_file(rules=[{"device": {"name": "TV", "serial": "1"}, "rule": {"rule": "sun_down"}}])), INVALID),
        (json.dumps(_file(rules=[{"device": {"name": "x" * 300}, "rule": {"rule": "sun_down"}}])), INVALID),
        (json.dumps(_file(rules=[{"device": {"name": 5}, "rule": {"rule": "sun_down"}}])), INVALID),
        (json.dumps(_file(rules=[{"device": {}, "rule": {"rule": "sun_down"}, "more": 1}])), INVALID),
        (json.dumps(_file(groups=[{"rule": {"rule": "sun_down"}}])), INVALID),
        (
            json.dumps(_file(groups=[{"label": {"name": "A"}, "area": {"name": "B"}, "rule": {"rule": "sun_down"}}])),
            INVALID,
        ),
        # What a rule is for is said next to it, never by the rule.
        (
            json.dumps(_file(groups=[{"label": {"name": "A"}, "rule": {"rule": "sun_down", "area": "kitchen"}}])),
            INVALID,
        ),
        (json.dumps(_file(settings=[1, 2])), INVALID),
        (json.dumps(_file(settings={"boot_delay": "soon"})), INVALID),
        (json.dumps(_file(settings={"boot_delay": 100000})), INVALID),
        (json.dumps(_file(settings={"unknown_setting": 1})), INVALID),
        # Where alerts go is never in a file, so a file that has it is not one of ours.
        (json.dumps(_file(settings={"notify": ["notify.somebody_else"]})), INVALID),
        (json.dumps(_file(settings={"devices": {"x": {"rule": "sun_down"}}})), INVALID),
        # Deeper than any rule can be, but shallow enough to read.
        (json.dumps(_file(rules=[{"device": {}, "rule": json.loads('{"a":' * 30 + "1" + "}" * 30)}])), INVALID),
    ],
)
async def test_a_file_that_is_not_one_of_ours_is_refused_whole(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], text: str, why: str
) -> None:
    od = await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    before = deepcopy(dict(od.options))
    client = await hass_ws_client(hass)

    for answer in (await _check(client, text), await _apply(hass, client, text, rules=[0], settings=True)):
        assert not answer["success"]
        assert answer["error"]["code"] == why
        assert answer["error"]["message"] == FILE_REFUSED[why]
    assert dict(od.options) == before


@pytest.mark.parametrize(
    "text",
    [
        "[" * 100_000 + "]" * 100_000,
        '{"a":' * 100_000 + "1" + "}" * 100_000,
        '{"format": "off_duty_rules", "rules":' + "[" * 100_000 + "]" * 100_000 + "}",
        json.dumps(_file())[:-1] + ', "more":' + '{"a":' * 100_000 + "1" + "}" * 100_000 + "}",
    ],
)
async def test_a_file_that_is_nested_very_deeply_is_refused_and_breaks_nothing(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], text: str
) -> None:
    """Whether Python can read such a text depends on its version. Read or not, the file is refused."""
    od = await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    client = await hass_ws_client(hass)
    for answer in (await _check(client, text), await _apply(hass, client, text, rules=[0])):
        assert answer["error"]["code"] in (NOT_JSON, NOT_OURS, INVALID)
    assert od.options["devices"] == {home["lounge_tv"]: PLUG_OFF}
    assert (await _call(client, "export"))["success"]


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "explode"},
        {"rule": "plug_off"},
        {"rule": "plug_off", "entity": "not an entity"},
        {"rule": "plug_off", "entity": "switch.tv_plug", "surprise": 1},
        {"rule": "plug_off", "entity": "switch.tv_plug", "boot_delay": 100000},
        {"rule": "plug_off", "entity": ["switch.tv_plug"]},
        {"rule": "times", "start": "25:00", "end": "07:00"},
        {"rule": "template", "template": "x" * 6000},
        {"rule": "combined", "join": "and", "conditions": [{"rule": "sun_down"}] * 7},
        {"rule": "must_stay_on", "whole_integration": True},
        {"rule": ["plug_off"]},
        {},
    ],
)
async def test_a_rule_that_is_not_one_is_left_out_and_the_rest_can_be_imported(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], rule: dict
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = _file([(_named("Lounge Tv"), rule), (_named("Heater"), DATES)])

    looked = await _check(client, file)
    assert _statuses(looked) == ["refused", "new"]
    bad = looked["result"]["items"][0]
    assert bad["problem"] == "invalid" and bad["about"]["error"] and len(bad["about"]["error"]) <= 200

    # Asked for all the same, as a panel that was tampered with would: nothing is saved.
    answer = await _apply(hass, client, file, rules=[0, 1])
    assert answer["error"]["code"] == CHANGED
    assert od.options["devices"] == {}
    assert (await _apply(hass, client, file, rules=[1]))["success"]
    assert od.options["devices"] == {home["heater"]: DATES}


async def test_a_rule_for_a_label_must_be_one_a_label_can_have(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    seasonal = {"label": {"name": "seasonal"}}
    file = _file(
        groups=[
            {**seasonal, "rule": {**PLUG_OFF, "whole_integration": True}},
            {"label": {"name": "Other"}, "rule": MUST},
            {"area": {"name": "Nowhere"}, "rule": TIMES},
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["refused", "refused", "not_found"]
    assert (await _apply(hass, client, file, groups=[0]))["error"]["code"] == CHANGED
    assert "groups" not in od.options


async def test_places_that_are_not_in_the_file_are_refused(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = _file([(_named("Heater"), DATES)])
    assert (await _apply(hass, client, file, rules=[5]))["error"]["code"] == CHANGED
    assert (await _apply(hass, client, file, groups=[0]))["error"]["code"] == CHANGED
    assert (await _apply(hass, client, file))["error"]["code"] == NOTHING
    for wrong in ({"rules": [-1]}, {"rules": [0, 0]}, {"rules": "all"}, {"rules": [0.5]}, {"settings": "yes"}):
        assert (await _apply(hass, client, file, **wrong))["error"]["code"] == "invalid_format"
    assert od.options["devices"] == {}


async def test_a_hub_gets_a_rule_as_the_editor_would_give_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """A device of an integration Off Duty never unloads can have a rule: it is only marked."""
    install_fake(hass, "zha")
    hub = await add_fake_entry(hass, ["coordinator"], "zha")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = _file([({"name": "Coordinator", "integration": "zha"}, {**TIMES, "whole_integration": True})])

    assert _statuses(await _check(client, file)) == ["new"]
    assert (await _apply(hass, client, file, rules=[0]))["success"]
    here = device_id(hass, "coordinator", "zha")
    assert od.options["devices"] == {here: {**TIMES, "whole_integration": True}}
    with patch.object(hass.config_entries, "async_unload") as unload:
        hass.states.async_set("switch.tv_plug", "off")
        await evaluate(hass, od)
    assert not unload.called
    assert hub.state is ConfigEntryState.LOADED


async def test_a_rule_that_reads_an_entity_of_its_own_integration_is_refused(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    own = {"rule": "entity", "entity": "sensor.lounge_tv", "state": "0"}
    file = _file([(_named("Lounge Tv"), own), (_named("Heater"), DATES)])
    # The same check as the editor's.
    assert (await _call(client, "rule/set", device_id=home["lounge_tv"], rule=own))["error"]["code"] == "own_entity"

    looked = await _check(client, file)
    assert _statuses(looked) == ["refused", "new"]
    assert looked["result"]["items"][0]["problem"] == "own_entity"
    assert looked["result"]["items"][0]["message"] == _REFUSED["own_entity"]
    answer = await _apply(hass, client, file, rules=[0, 1])
    assert answer["error"]["code"] == "own_entity"
    assert answer["error"]["translation_placeholders"] == {"name": "Lounge Tv"}
    assert od.options["devices"] == {}
    # Fine for a device that must stay on, which is never unloaded: also as in the editor.
    file = _file([(_named("Lounge Tv"), DATES), (_named("Heater"), {"rule": "must_stay_on"})])
    assert _statuses(await _check(client, file)) == ["new", "new"]


async def test_an_entity_of_off_duty_itself_and_a_calendar_that_is_not_here_are_refused(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {home["heater"]: DATES})
    client = await hass_ws_client(hass)
    file = _file(
        [
            (_named("Lounge Tv"), {"rule": "plug_off", "entity": "binary_sensor.off_duty_heater"}),
            (_named("Fountain"), {"rule": "calendar", "entity": "calendar.of_another_house"}),
            (_named("Printer"), {"rule": "away", "person": "person.of_another_house"}),
            (_named("Freezer"), {"rule": "no_answer", "host": "8.8.8.8"}),
            (_named("Speakers"), {**DATES, "automations": ["automation.of_another_house"]}),
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["refused"] * 5
    assert [item["problem"] for item in looked["result"]["items"]] == [
        "off_duty_entity",
        "calendar_gone",
        "away_gone",
        "host_outside",
        "automation_gone",
    ]
    assert looked["result"]["items"][4]["about"] == {"entity": "automation.of_another_house"}
    assert od.options["devices"] == {home["heater"]: DATES}


async def test_whole_integration_passes_the_same_checks_as_in_the_editor(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """It is taken for a rule of one device, and a sibling that must stay on keeps the integration loaded."""
    od = await add_off_duty(hass, {home["ams"]: {"rule": "must_stay_on"}})
    client = await hass_ws_client(hass)
    hass.states.async_set("switch.tv_plug", "off")
    file = _file([(_named("Printer"), {"rule": "plug_off", "entity": "switch.tv_plug", "whole_integration": True})])

    assert _statuses(await _check(client, file)) == ["new"]
    assert (await _apply(hass, client, file, rules=[0]))["success"]
    await evaluate(hass, od)
    printer = next(e for e in hass.config_entries.async_entries("fake_tv") if e.title == "printer")
    assert od.runtime_data.devices[home["printer"]].off_duty
    assert printer.state is ConfigEntryState.LOADED


async def test_admins_only(hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    text = json.dumps(_file())
    for command, data in (("export", {}), ("import/check", {"text": text}), ("import/apply", {"text": text})):
        assert (await _call(client, command, **data))["error"]["code"] == "unauthorized", command


# ---------------------------------------------------------------------- versions


async def test_a_file_of_an_older_version_goes_through_the_steps_of_an_update(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """As if this Off Duty were at 1.2, with a step that renamed a key of a rule and one of the settings."""

    def step(options: dict[str, Any]) -> dict[str, Any]:
        rules = [*options["devices"].values(), *options.get("groups", [])]
        for rule in rules:
            if "socket" in rule:
                rule["entity"] = rule.pop("socket")
        if "delay" in options:
            options["boot_delay"] = options.pop("delay")
        return options

    monkeypatch.setattr(transfer, "ENTRY_STEPS", [((1, 2), step)])
    monkeypatch.setattr(transfer, "_version", lambda: (1, 2))
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    old = {"rule": "plug_off", "socket": "switch.tv_plug"}
    file = _file(
        [(_named("Lounge Tv"), old), (_named("Heater"), DATES)],
        groups=[{"label": {"name": "Seasonal"}, "rule": old}],
        settings={"delay": 30},
    )

    looked = await _check(client, file)
    assert _statuses(looked) == ["new", "new", "new"]
    assert looked["result"]["settings"] == [{"key": "boot_delay", "old": 60, "new": 30}]
    assert (await _apply(hass, client, file, rules=[0, 1], groups=[0], settings=True))["success"]
    new = {"rule": "plug_off", "entity": "switch.tv_plug"}
    assert od.options["devices"] == {home["lounge_tv"]: new, home["heater"]: DATES}
    assert od.options["groups"] == [{"label": home["label"], **new}]
    assert od.options["boot_delay"] == 30
    # A file of this version is left as it is, and one of the version after it is refused.
    assert _statuses(await _check(client, _file([(_named("Fountain"), old)], options_version=[1, 2]))) == ["refused"]
    assert (await _check(client, _file(options_version=[1, 3])))["error"]["code"] == NEWER


async def test_a_step_that_breaks_on_the_file_refuses_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    def step(options: dict[str, Any]) -> dict[str, Any]:
        return {"devices": {key: rule["entity"].upper() for key, rule in options["devices"].items()}}

    monkeypatch.setattr(transfer, "ENTRY_STEPS", [((1, 2), step)])
    monkeypatch.setattr(transfer, "_version", lambda: (1, 2))
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _check(client, _file([(_named("Heater"), DATES)])))["error"]["code"] == INVALID


# ---------------------------------------------------------------------- finding the devices


async def test_devices_are_found_by_id_then_by_name_and_integration_and_never_guessed(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    install_fake(hass, "other")
    await add_fake_entry(hass, ["heater"], "other")
    dev_reg = dr.async_get(hass)
    # Two with one name in one integration: only the make and model tell them apart.
    dev_reg.async_update_device(home["ams"], name_by_user="Twin", manufacturer="Maker", model="A")
    dev_reg.async_update_device(home["spool"], name_by_user="Twin", manufacturer="Maker", model="B")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = _file(
        [
            # The id is here: it wins, whatever the name says.
            ({"id": home["lounge_tv"], "name": "Called something else", "integration": "nothing"}, DATES),
            # The same device again, by its name: not twice.
            (_named("Lounge Tv"), TIMES),
            # In another case, and the integration decides between the two heaters.
            (_named("HEATER"), DATES),
            (_named("Heater", integration="other"), TIMES),
            (_named("Twin", manufacturer="Maker", model="B"), DATES),
            (_named("Twin"), DATES),
            (_named("Twin", manufacturer="Maker", model="C"), DATES),
            (_named("Patio lights"), DATES),
            ({"name": "Fountain"}, DATES),
            ({"id": "there_x"}, DATES),
            ({}, DATES),
            (_named("Fountain", integration="other"), DATES),
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == [
        "new",
        "several",
        "new",
        "new",
        "new",
        "several",
        "several",
        "not_found",
        "not_found",
        "not_found",
        "not_found",
        "not_found",
    ]
    assert (await _apply(hass, client, file, rules=[0, 2, 3, 4]))["success"]
    assert od.options["devices"] == {
        home["lounge_tv"]: DATES,
        home["heater"]: DATES,
        device_id(hass, "heater", "other"): TIMES,
        home["spool"]: DATES,
    }
    for place in (1, 5, 6, 7, 8, 9, 10, 11):
        assert (await _apply(hass, client, file, rules=[place]))["error"]["code"] == CHANGED


async def test_a_followed_device_is_the_one_of_this_house(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    follows = {
        "rule": "combined",
        "join": "or",
        "conditions": [
            {"rule": "sun_down"},
            {"rule": "dates", "start": "04-01", "end": "09-30"},
            {"join": "and", "conditions": [{"rule": "follows", "device": "there_Lounge Tv"}, {"rule": "sun_down"}]},
        ],
    }
    file = _file(
        [
            (_named("Lounge Tv"), DATES),
            (_named("Heater"), follows),
            (_named("Fountain"), {"rule": "follows", "device": "there_Shed"}),
            (_named("Freezer"), {"rule": "follows", "device": "there_Freezer"}),
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["new", "new", "refused", "refused"]
    assert [item["problem"] for item in looked["result"]["items"][2:]] == ["follow_gone", "follow_self"]
    assert looked["result"]["items"][1]["rule"]["conditions"][2]["conditions"][0]["device"] == home["lounge_tv"]

    # Without the rule of the device it follows, the rule cannot work: all or nothing, and the device is named.
    answer = await _apply(hass, client, file, rules=[1])
    assert answer["error"]["code"] == "follow_gone"
    assert answer["error"]["translation_placeholders"] == {"name": "Heater"}
    assert od.options["devices"] == {}
    assert (await _apply(hass, client, file, rules=[0, 1]))["success"]
    assert od.options["devices"][home["heater"]]["conditions"][2]["conditions"][0]["device"] == home["lounge_tv"]


async def test_an_access_point_is_the_one_of_this_house(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """One with a rule in the file is found by its name. One without is known only in the house the file is from."""
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    gone = {"rule": "gone", "minutes": 10.0}
    file = _file(
        [
            (_named("Lounge Tv"), DATES),
            (_named("Heater"), {**gone, "device": "there_Lounge Tv"}),
            (_named("Fountain"), {**gone, "device": home["spool"]}),
            (_named("Freezer"), {**gone, "device": "there_Shed"}),
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["new", "new", "new", "refused"]
    assert looked["result"]["items"][3]["problem"] == "gone_device"
    # It needs no rule itself, so this one works alone.
    assert (await _apply(hass, client, file, rules=[1, 2]))["success"]
    assert od.options["devices"][home["heater"]] == {**gone, "device": home["lounge_tv"]}
    assert od.options["devices"][home["fountain"]]["device"] == home["spool"]


# ---------------------------------------------------------------------- what is here already


async def test_rules_that_are_not_in_the_file_stay_and_the_others_are_replaced(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    mine = {home["lounge_tv"]: PLUG_OFF, home["heater"]: DATES, home["fountain"]: TIMES, home["freezer"]: MUST}
    od = await add_off_duty(hass, mine, groups=[{"label": home["label"], **TIMES}], notify=["notify.mine"])
    client = await hass_ws_client(hass)
    file = _file(
        [
            ({"id": home["lounge_tv"]}, TIMES),
            ({"id": home["heater"]}, DATES),
            ({"id": home["printer"]}, POWER),
            ({"id": home["freezer"]}, DATES),
        ],
        groups=[{"label": {"id": home["label"]}, "rule": DATES}],
        settings={"boot_delay": 60, "missing_minutes": 9},
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["replace", "same", "new", "replace", "replace"]
    # A device that must stay on would be taken off duty by the file: said, so that nobody ticks it by accident.
    assert [item.get("stay_on") for item in looked["result"]["items"]] == [False, None, False, True, False]
    assert looked["result"]["settings"] == [{"key": "missing_minutes", "old": 5, "new": 9.0}]

    count = Count(hass, od)
    answer = await _apply(hass, client, file, rules=[0, 2], groups=[0])
    assert answer["success"] and answer["result"]["imported"] == 3 and answer["result"]["settings"] is False
    assert count.stop() == (1, 1)
    assert od.options["devices"] == {**mine, home["lounge_tv"]: TIMES, home["printer"]: POWER}
    assert od.options["groups"] == [{"label": home["label"], **DATES}]
    # The settings only when asked, and where alerts go never.
    assert od.options["missing_minutes"] == 5 and od.options["notify"] == ["notify.mine"]
    # A rule that is the same already is not something to import.
    assert (await _apply(hass, client, file, rules=[1]))["error"]["code"] == CHANGED
    answer = await _apply(hass, client, file, settings=True)
    assert answer["result"]["imported"] == 0 and answer["result"]["settings"] is True
    assert od.options["missing_minutes"] == 9 and od.options["notify"] == ["notify.mine"]


async def test_a_new_label_rule_goes_behind_the_ones_that_are_there(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    other = lr.async_get(hass).async_create("Other")
    od = await add_off_duty(hass, {}, groups=[{"label": other.label_id, **DATES}])
    client = await hass_ws_client(hass)
    file = _file(groups=[{"label": {"id": "there", "name": "seasonal"}, "rule": TIMES}])
    assert _statuses(await _check(client, file)) == ["new"]
    assert (await _apply(hass, client, file, groups=[0]))["success"]
    assert od.options["groups"] == [{"label": other.label_id, **DATES}, {"label": home["label"], **TIMES}]
    assert od.runtime_data.devices[home["speakers"]].rule == TIMES


async def test_an_entity_that_is_not_here_is_pointed_out_and_can_still_be_imported(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    second = {"rule": "plug_power", "entity": "sensor.also_there", "watts": 3.0, "minutes": 2.0}
    there = {"rule": "plug_off", "entity": "switch.of_another_house", "join": "or", "second": second}
    file = _file(
        [
            (_named("Lounge Tv"), there),
            (_named("Heater"), {"rule": "plug_off", "entity": "switch.tv_plug"}),
            (_named("Freezer"), {"rule": "must_stay_on", "entity": "switch.not_here", "turn_on": "always"}),
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["new", "new", "new"]
    assert [item["missing"] for item in looked["result"]["items"]] == [
        ["sensor.also_there", "switch.of_another_house"],
        [],
        ["switch.not_here"],
    ]
    assert (await _apply(hass, client, file, rules=[0]))["success"]
    assert od.options["devices"] == {home["lounge_tv"]: there}


async def test_a_template_is_not_run_before_somebody_chose_to_import_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    nested = {"rule": "combined", "join": "or", "conditions": [{"rule": "sun_down"}, DATES, TEMPLATE]}
    broken = {"rule": "template", "template": "{{ states('switch.tv_plug') | nothing_like_this }}"}
    file = _file(
        [(_named("Lounge Tv"), TEMPLATE), (_named("Heater"), nested), (_named("Fountain"), DATES)],
        groups=[{"label": {"name": "Seasonal"}, "rule": broken}],
    )
    with (
        patch("custom_components.off_duty.websocket.async_check") as check,
        patch("homeassistant.helpers.template.Template.async_render") as render,
        patch("homeassistant.helpers.template.Template.async_render_to_info") as info,
    ):
        looked = await _check(client, file)
        # Importing other rules of the file does not run it either.
        assert (await _apply(hass, client, file, rules=[2]))["success"]
    assert not check.called and not render.called and not info.called
    assert _statuses(looked) == ["new", "new", "new", "new"]
    assert [item["template"] for item in looked["result"]["items"]] == [True, True, False, True]

    # Chosen: now it is worked out, and one that does not work stops the whole import.
    answer = await _apply(hass, client, file, rules=[0, 1], groups=[0])
    assert answer["error"]["code"] == "template_error"
    assert answer["error"]["translation_placeholders"]["name"] == "Seasonal"
    assert set(od.options["devices"]) == {home["fountain"]}
    assert (await _apply(hass, client, file, rules=[0, 1]))["success"]
    assert od.options["devices"][home["lounge_tv"]] == TEMPLATE
    assert od.runtime_data.devices[home["heater"]].rule == nested


async def test_a_template_that_reads_its_own_integration_stops_the_import(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    own = {"rule": "template", "template": "{{ states('sensor.lounge_tv') == '0' }}"}
    file = _file([(_named("Lounge Tv"), own), (_named("Heater"), DATES)])
    answer = await _apply(hass, client, file, rules=[0, 1])
    assert answer["error"]["code"] == "template_own_entity"
    assert answer["error"]["translation_placeholders"] == {"name": "Lounge Tv", "entity": "sensor.lounge_tv"}
    assert od.options["devices"] == {}


# ---------------------------------------------------------------------- undo


async def test_an_import_is_undone_exactly(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    hass.states.async_set("switch.tv_plug", "off")
    mine = {home["lounge_tv"]: PLUG_OFF, home["heater"]: {"rule": "manual"}}
    od = await add_off_duty(hass, mine, groups=[{"label": home["label"], **TIMES}], **SETTINGS)
    await od.runtime_data.async_set([home["heater"]], None, False)
    await evaluate(hass, od)
    before = deepcopy(dict(od.options))
    since = od.runtime_data.devices[home["lounge_tv"]].since
    assert since and od.runtime_data.devices[home["heater"]].off_duty
    client = await hass_ws_client(hass)
    file = _file(
        [(_named("Lounge Tv"), DATES), (_named("Heater"), DATES), (_named("Fountain"), TIMES)],
        groups=[{"label": {"name": "Seasonal"}, "rule": DATES}, {"area": {"name": "Nowhere"}, "rule": DATES}],
        settings={"boot_delay": 5, "summary": False},
    )
    answer = await _apply(hass, client, file, rules=[0, 1, 2], groups=[0], settings=True)
    assert answer["success"]
    assert dict(od.options) != before and home["fountain"] in od.runtime_data.devices
    # A rule of another kind: what was set by hand for the old one is over, as in the editor.
    assert home["heater"] not in od.runtime_data.overrides

    count = Count(hass, od)
    undone = await _call(client, "undo", undo=answer["result"]["undo"])
    await hass.async_block_till_done()
    assert undone["success"], undone
    assert count.stop() == (1, 1)
    assert dict(od.options) == before
    manager = od.runtime_data
    assert set(manager.devices) == {home["lounge_tv"], home["heater"], home["speakers"]}
    # With what Off Duty knew about them: since when, and what was set by hand.
    assert manager.devices[home["lounge_tv"]].since == since
    assert home["heater"] in manager.overrides and manager.devices[home["heater"]].off_duty
    # Once.
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["error"]["code"] == UNDO_GONE


async def test_an_import_is_not_undone_over_a_later_change(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    client = await hass_ws_client(hass)
    file = _file([(_named("Lounge Tv"), DATES), (_named("Heater"), DATES)])
    first = (await _apply(hass, client, file, rules=[0, 1]))["result"]["undo"]
    assert (await _call(client, "rule/set", device_id=home["fountain"], rule=TIMES))["success"]
    await hass.async_block_till_done()

    answer = await _call(client, "undo", undo=first)
    assert answer["error"]["code"] == UNDO_CHANGED
    assert answer["error"]["message"] == _REFUSED[UNDO_CHANGED]
    assert set(od.options["devices"]) == {home["lounge_tv"], home["heater"], home["fountain"]}

    second = (await _apply(hass, client, _file([(_named("Freezer"), MUST)]), rules=[0]))["result"]["undo"]
    freezer.tick(KEEP + timedelta(seconds=1))
    assert (await _call(client, "undo", undo=second))["error"]["code"] == UNDO_GONE
    assert home["freezer"] in od.options["devices"]


async def test_nothing_is_imported_over_a_rule_that_was_saved_meanwhile(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """Working a template out waits. A rule that somebody saved in that time is not written over."""
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    real = transfer._checked

    async def slow(hass: HomeAssistant, rule: dict) -> dict:
        hass.config_entries.async_update_entry(od, options={**od.options, "devices": {home["heater"]: DATES}})
        return await real(hass, rule)

    with patch.object(transfer, "_checked", slow):
        answer = await _apply(hass, client, _file([(_named("Lounge Tv"), TEMPLATE)]), rules=[0])
    assert answer["error"]["code"] == CHANGED
    assert od.options["devices"] == {home["heater"]: DATES}


# ---------------------------------------------------------------------- the panel


def test_the_panel_knows_why_a_file_is_refused() -> None:
    for key, text in FILE_REFUSED.items():
        assert f'N("{text}")' in PANEL, key
    assert f'N("{_REFUSED[UNDO_CHANGED]}")' in PANEL


def test_the_panel_refuses_a_file_of_the_same_size_as_the_server() -> None:
    assert f"const MAX_IMPORT = {MAX_TEXT};" in PANEL


def test_a_file_of_the_largest_size_fits_in_one_websocket_message() -> None:
    """Home Assistant drops a message of more than 4 MiB (aiohttp's default; its websocket sets no other)."""
    worst = json.dumps({"type": "off_duty/import/apply", "text": '"' * MAX_TEXT, "id": 1}).encode()
    assert len(worst) < 4 * 1024 * 1024 * 0.75
    assert len(("\u20ac" * MAX_TEXT).encode()) < 4 * 1024 * 1024
