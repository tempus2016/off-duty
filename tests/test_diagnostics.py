"""The system information page and the diagnostics download: what they say, and what they never say."""

from __future__ import annotations

import json
from collections.abc import Iterator
from copy import deepcopy
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, get_system_health_info

from custom_components.off_duty import system_health
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import (
    LOG_LINES,
    Aliases,
    async_get_config_entry_diagnostics,
    redacted_rule,
)
from custom_components.off_duty.scanner import SuggestionScanner
from custom_components.off_duty.system_health import ERRORS, last_error, system_health_info
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_migrate import _setup, _v1_1
from .test_no_answer import Net

# What must never be in the download, in any letter case.
MARKERS = ["secretname", "10.9.8.7", "secretperson", "secrettemplate", "secret-host"]
PLUG = "switch.secretname_plug"
TEMPLATE = "{{ is_state('switch.secretname_plug', 'off') and 'SECRETTEMPLATE' != '' }}"


@pytest.fixture(autouse=True)
def net() -> Iterator[Net]:
    """No test here sends a real ping."""
    network = Net()
    with (
        patch("custom_components.off_duty.pings.async_ping", network.ping),
        patch("custom_components.off_duty.pings._resolve", network.resolve),
    ):
        yield network


async def _home(hass: HomeAssistant, keys: list[str]) -> dict[str, str]:
    install_fake(hass)
    for key in keys:
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in keys}


def _dump(data: dict[str, Any]) -> str:
    """As a file. Plain `json`: everything in it must be a text, a number, a list or a dictionary."""
    return json.dumps(data, indent=2)


def _line(od: MockConfigEntry, action: str, days_ago: float = 0, device: str | None = None) -> None:
    at = dt_util.utcnow() - timedelta(days=days_ago)
    od.runtime_data.log.append(
        {"at": at.isoformat(), "device_id": device, "name": "SECRETNAME", "action": action, "reason": "SECRETNAME"}
    )


# ---------------------------------------------------------------------- system information


async def test_the_page_has_the_figures_of_the_mockup(hass: HomeAssistant) -> None:
    ids = await _home(hass, ["tv", "printer", "freezer", "router"])
    hass.states.async_set("switch.tv_plug", "off")
    hass.states.async_set("switch.printer_plug", "on")
    od = await add_off_duty(
        hass,
        {
            ids["tv"]: {"rule": "plug_off", "entity": "switch.tv_plug"},
            ids["printer"]: {"rule": "plug_off", "entity": "switch.printer_plug"},
            ids["freezer"]: {"rule": "must_stay_on"},
            ids["router"]: {"rule": "must_stay_on"},
        },
    )
    await evaluate(hass, od)
    manager = od.runtime_data
    manager.scanner.at = dt_util.utcnow() - timedelta(minutes=5)
    manager.scanner.took = 0.84
    manager.scanner.items = [{"kind": "plug"}, {"kind": "times"}]
    _line(od, "turned_on", 1)
    _line(od, "turned_on", 8)
    _line(od, "not_back", 0)
    _line(od, "set_up", 0)

    assert await async_setup_component(hass, "system_health", {})
    info = await get_system_health_info(hass, DOMAIN)

    assert info["watched"] == 4
    assert info["off_duty"] == "1 (1 unloaded)"
    assert info["must_stay_on"] == "2, all fine"
    assert info["last_scan"].endswith(" · 0.8 s · 2 found")
    assert info["last_error"].endswith(" · A device did not come back")
    assert info["turned_on"] == 1
    assert "status" not in info
    # It is copied into issue reports: no device is named.
    assert "secretname" not in json.dumps(info).lower()

    manager.devices[ids["router"]].missing = True
    info = await system_health_info(hass)
    assert info["must_stay_on"] == "2, 1 need attention"


async def test_the_page_without_errors_or_a_scan(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    info = await system_health_info(hass)
    assert info == {
        "watched": 0,
        "off_duty": "0 (0 unloaded)",
        "must_stay_on": "0",
        "last_scan": "Not yet",
        "last_error": "None",
        "turned_on": 0,
    }

    od = hass.config_entries.async_entries(DOMAIN)[0]
    hass.config_entries.async_update_entry(od, options={**od.options, "suggestions": False})
    await hass.async_block_till_done()
    assert od.state is ConfigEntryState.LOADED
    assert (await system_health_info(hass))["last_scan"] == "Switched off"


async def test_the_page_opens_when_off_duty_is_not_set_up(hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, DOMAIN, {})
    assert await system_health_info(hass) == {"status": "Not set up"}


async def test_the_page_opens_when_off_duty_is_not_running(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    await hass.config_entries.async_unload(od.entry_id)
    assert await system_health_info(hass) == {"status": "Not running (not_loaded)"}


@pytest.mark.parametrize("state", [ConfigEntryState.SETUP_IN_PROGRESS, ConfigEntryState.UNLOAD_IN_PROGRESS])
async def test_the_page_opens_while_off_duty_reloads(hass: HomeAssistant, state: ConfigEntryState) -> None:
    """In the middle of a reload the old manager may still be there: it is not asked."""
    od = await add_off_duty(hass, {})
    od.mock_state(hass, state)
    try:
        assert await system_health_info(hass) == {"status": f"Not running ({state.value})"}
    finally:
        od.mock_state(hass, ConfigEntryState.LOADED)


async def test_the_page_opens_when_the_figures_cannot_be_made(
    hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_off_duty(hass, {})

    def broken(*_args: Any) -> dict[str, int]:
        raise KeyError("SECRETNAME")

    monkeypatch.setattr(system_health, "counts", broken)
    assert await system_health_info(hass) == {"status": "Could not be read (KeyError)"}


async def test_every_line_of_the_page_has_a_label_in_every_language(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    shown = set(await system_health_info(hass)) | {"status"}
    assert od.state is ConfigEntryState.LOADED
    folder = Path(system_health.__file__).parent
    for file in [folder / "strings.json", *sorted((folder / "translations").glob("*.json"))]:
        labels = json.loads(file.read_text(encoding="utf-8"))["system_health"]["info"]
        assert set(labels) == shown, file.name
        assert all(labels.values()), file.name


def test_the_last_error_is_the_last_line_that_went_wrong() -> None:
    log = [
        {"at": "2026-12-22T14:10:00.000001+00:00", "action": "not_back", "name": "x", "reason": "y"},
        {"at": "2026-12-23T09:00:00.000001+00:00", "action": "unloaded"},
        "not a line",
    ]
    assert last_error(log) == {"at": "2026-12-22T14:10:00.000001+00:00", "action": "not_back"}
    assert last_error([]) is None
    assert last_error([{"action": "set_up"}]) is None


def test_every_error_is_a_line_the_manager_writes() -> None:
    folder = Path(system_health.__file__).parent
    code = "".join(file.read_text(encoding="utf-8") for file in folder.glob("*.py") if file.name != "system_health.py")
    for action in ERRORS:
        assert f'"{action}"' in code, action


# ---------------------------------------------------------------------- the scanner's time


def test_how_long_a_look_took_is_stored_and_an_old_store_has_none(hass: HomeAssistant) -> None:
    scanner = SuggestionScanner(hass, None, lambda: None)  # type: ignore[arg-type]
    old = {"at": "2026-12-23T03:10:00.000001+00:00", "items": [], "ignored": []}
    scanner.restore(old)
    assert scanner.took is None
    assert scanner.saved() == old
    scanner.restore({**old, "took": 0.8})
    assert scanner.took == 0.8
    assert scanner.saved() == {**old, "took": 0.8}
    for wrong in ("0.8", True, None, [1]):
        scanner.restore({**old, "took": wrong})
        assert scanner.took is None


# ---------------------------------------------------------------------- the download


async def _worst_case(hass: HomeAssistant) -> tuple[MockConfigEntry, dict[str, str]]:
    """A home with a marker in everything somebody can name or type."""
    ids = await _home(hass, ["secretname_tv", "secretname_printer", "secretname_freezer", "secretname_lamp"])
    label = lr.async_get(hass).async_create("SECRETNAME label").label_id
    area = ar.async_get(hass).async_create("SECRETNAME room").id
    assert "secretname" in label and "secretname" in area
    registry = dr.async_get(hass)
    registry.async_update_device(ids["secretname_lamp"], labels={label}, area_id=area)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set("switch.secretname_freezer_plug", "on")
    hass.states.async_set("person.secretperson", "home")
    hass.states.async_set("calendar.secretname_rota", "off")
    hass.states.async_set("automation.secretname_done", "on")
    hass.states.async_set("sensor.secretname_mode", "SECRETNAME mode")
    tv = {
        "rule": "combined",
        "join": "or",
        "conditions": [
            {"rule": "plug_off", "entity": PLUG},
            {"rule": "entity", "entity": "sensor.secretname_mode", "states": ["SECRETNAME mode", "SECRETNAME x"]},
            {"rule": "away", "person": "person.secretperson", "minutes": 10},
            {
                "join": "and",
                "conditions": [
                    {"rule": "calendar", "entity": "calendar.secretname_rota", "word": "SECRETNAME"},
                    {"rule": "no_answer", "host": "10.9.8.7", "minutes": 3},
                    {"rule": "template", "template": TEMPLATE},
                ],
            },
        ],
        "automations": ["automation.secretname_done"],
        "wake_switch": "switch.secretname_wake_plug",
        "event_switch": True,
        "wake_lan": True,
        "run_before": "script.secretname_before",
        "charge_reminder": 90,
        "exercise_reminder": 45,
        "exercise_text": "SECRETNAME print a page",
        "keep_login": 14,
        "run_after": "script.secretname_after",
        "stop_app": "secretname_app",
        "checklist": "todo.secretname_list",
        "checklist_off": ["SECRETNAME drain it"],
        "checklist_back": ["SECRETNAME fill it"],
        "wait": 5,
        "boot_delay": 90,
        "start_early": 3,
        "note": "SECRETNAME bought it",
        "stored_at": "SECRETNAME attic",
        "boot_answer": True,
        "start_after": [ids["secretname_printer"], "SECRETNAME device"],
    }
    printer = {
        "rule": "plug_off",
        "entity": PLUG,
        "join": "and",
        "second": {"rule": "no_answer", "host": "secret-host.local"},
        # A key of a later version, or one written by hand: this code does not know what is in it.
        "future_key": "SECRETNAME",
    }
    freezer = {
        "rule": "must_stay_on",
        "entity": "switch.secretname_freezer_plug",
        "turn_on": "always",
        "battery_below": 20,
        "quiet_hours": 12,
        "value_entity": "sensor.secretname_freezer_temperature",
        "value_above": -15,
        "value_below": -30,
        "value_minutes": 30,
        "stuck_entity": "sensor.secretname_freezer_mode",
        "stuck_hours": 48,
        "signal_entity": "sensor.secretname_freezer_signal",
        "spare": "switch.secretname_spare",
        "can_wait": True,
        "note": "SECRETNAME bought it",
    }
    for rule in (tv, freezer):
        RULE_SCHEMA(deepcopy(rule))
    od = await add_off_duty(
        hass,
        {
            ids["secretname_tv"]: tv,
            ids["secretname_printer"]: printer,
            ids["secretname_freezer"]: freezer,
            "SECRETNAME not an id": {"rule": "follows", "device": "SECRETNAME device"},
        },
        groups=[
            {"label": label, "rule": "plug_off", "entity": PLUG, "note": "SECRETNAME bought it"},
            {"area": area, "rule": "manual"},
        ],
        notify=["notify.mobile_app_secretname_phone", "notify.secretname_group"],
        future_option="SECRETNAME",
        stagger=8,
        summary=True,
        summary_day="sun",
        summary_time="18:00",
        holiday_away=True,
        holiday_hours=36,
        holiday_persons=["person.secretperson"],
        holiday_calendar="calendar.secretname_rota",
        holiday_word="SECRETNAME trip",
        holiday_end_home=False,
        holiday_near=7.5,
    )
    await evaluate(hass, od)
    manager = od.runtime_data
    await manager.async_lend([ids["secretname_printer"]], "SECRETNAME", dt_util.utcnow().date() + timedelta(days=9))
    await hass.async_block_till_done()
    manager = od.runtime_data
    for action in ("not_back", "turned_on", "missing", "SECRETNAME action"):
        _line(od, action, 0, ids["secretname_tv"])
    manager.unseen_since["sensor.secretname_mode"] = dt_util.utcnow()
    manager.gone_since["calendar.secretname_rota"] = dt_util.utcnow()
    manager.scanner.items = [{"kind": "plug", "device_id": "x", "name": "SECRETNAME", "entity": PLUG}]
    manager.scanner.ignored = {"SECRETNAME"}
    return od, ids


async def test_nothing_private_is_in_the_download(hass: HomeAssistant) -> None:
    od, ids = await _worst_case(hass)
    manager = od.runtime_data
    # The markers are really there, so the test would see one that got through.
    everything = json.dumps([dict(od.options), manager.log, [s.name for s in manager.devices.values()]]).lower()
    for marker in MARKERS:
        assert marker in everything, marker

    data = await async_get_config_entry_diagnostics(hass, od)
    text = _dump(data).lower()

    for marker in MARKERS:
        assert marker not in text, marker
    # No entity id of the home either, whatever its name.
    for state in hass.states.async_all():
        assert state.entity_id not in text, state.entity_id
    # Off Duty keeps no token in its rules or its store, and the one-time ones of the phone buttons are not asked.
    assert "token" not in text
    assert "off_duty_" not in text.replace("unloaded_by_off_duty", "")
    assert set(data["replaced"]) >= {"entity", "host", "label", "area", "notify", "state", "device"}
    # Holiday mode by itself: what is set, with the calendar and the persons as numbers, and what it remembers.
    settings = data["settings"]
    assert (
        settings["holiday_away"] is True and settings["holiday_hours"] == 36 and settings["holiday_end_home"] is False
    )
    assert settings["holiday_near"] == 7.5
    assert settings["holiday_calendar"].startswith("calendar.entity_")
    assert len(settings["holiday_persons"]) == 1 and "entity_" in settings["holiday_persons"][0]
    assert settings["holiday_word"] == {"length": 15}
    assert data["holiday"]["by"] is None and data["holiday"]["events_done"] == 0
    assert {"since", "left", "away_since", "away_done", "event_next_done"} <= set(data["holiday"])

    # What is replaced still shows what belongs together.
    by_id = {device["id"]: device for device in data["devices"]}
    tv, printer = by_id[ids["secretname_tv"]], by_id[ids["secretname_printer"]]
    plug = tv["rule"]["conditions"][0]["entity"]
    assert plug.startswith("switch.entity_")
    assert printer["rule"]["entity"] == plug
    assert data["group_rules"][0]["entity"] == plug
    inner = tv["rule"]["conditions"][3]["conditions"]
    assert inner[0]["word"] == {"length": 10}
    assert inner[1]["host"]["is"] == "address"
    assert printer["rule"]["second"]["host"]["is"] == "name"
    assert inner[1]["host"]["host"] != printer["rule"]["second"]["host"]["host"]
    assert inner[2]["template"]["length"] == len(TEMPLATE)
    assert len(inner[2]["template"]["hash"]) == 12
    # The shape and the numbers of a rule are all there.
    assert tv["rule"]["rule"] == "combined"
    assert tv["rule"]["join"] == "or"
    assert tv["rule"]["wait"] == 5
    assert tv["rule"]["boot_delay"] == 90
    assert tv["rule"]["start_early"] == 3
    assert tv["rule"]["boot_answer"] is True
    assert tv["rule"]["start_after"][0] == ids["secretname_printer"]
    assert data["settings"]["stagger"] == 8
    assert tv["boot_learned"] == {"seconds": 0, "start": 0, "at": None}
    assert [c.get("rule") for c in tv["rule"]["conditions"]] == ["plug_off", "entity", "away", None]
    assert inner[1]["minutes"] == 3
    # What somebody wrote about a device: that there is something, and no more.
    assert tv["rule"]["left_out"] == ["checklist_back", "checklist_off", "exercise_text", "note", "stored_at"]
    # A key this code does not know is named, and its value is left out.
    assert printer["rule"]["left_out"] == ["future_key"]
    assert data["settings"]["left_out"] == ["future_option"]
    assert data["settings"]["notify"]["count"] == 2
    assert data["settings"]["notify"]["phones"] == 1
    assert printer["by_hand"] == {"until": None, "until_seen": False, "holiday": False, "lent": True}
    assert tv["integration"]["domain"] == "fake_tv"


async def test_what_is_in_the_download(hass: HomeAssistant) -> None:
    od, ids = await _worst_case(hass)
    data = await async_get_config_entry_diagnostics(hass, od)

    assert set(data) >= {
        "versions",
        "state",
        "settings",
        "rules",
        "group_rules",
        "counts",
        "last_error",
        "devices",
        "rule_kinds",
        "integrations",
        "pause",
        "holiday",
        "unloaded",
        "causes",
        "suggestions",
        "summary",
        "timers",
        "log",
        "replaced",
    }
    assert data["versions"]["store"] == "1.1"
    assert data["versions"]["options"] == "1.1"
    assert data["versions"]["options_known"] == "1.1"
    assert data["state"] == "loaded"
    assert data["settings"]["boot_delay"] == 60
    assert data["settings"]["summary_time"] == "18:00"
    assert data["counts"]["watched"] == len(data["devices"])
    assert data["counts"]["must_stay_on"] == 1
    assert data["last_error"]["action"] == "missing"
    assert data["suggestions"]["found"] == {"plug": 1}
    assert data["suggestions"]["ignored"] == 1
    assert set(data["timers"]) == {"wait", "wake", "try", "early", "order", "pause", "maintenance"}

    freezer = next(d for d in data["devices"] if d["id"] == ids["secretname_freezer"])
    assert freezer["rule"]["turn_on"] == "always"
    assert freezer["must_stay_on"]["missing"] is False
    assert freezer["integration"]["state"] == "loaded"
    tv = next(d for d in data["devices"] if d["id"] == ids["secretname_tv"])
    assert len(tv["checks"]) == 6
    assert "must_stay_on" not in tv

    # The log: when, which device, which code. No name, no reason.
    assert all(set(line) == {"at", "device_id", "action"} for line in data["log"])
    assert [line["action"] for line in data["log"][-4:-1]] == ["not_back", "turned_on", "missing"]


async def test_the_download_of_an_off_duty_that_is_not_running(hass: HomeAssistant) -> None:
    od, _ids = await _worst_case(hass)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()

    data = await async_get_config_entry_diagnostics(hass, od)
    text = _dump(data).lower()

    assert data["state"] == "not_loaded"
    assert "devices" not in data
    assert len(data["saved_rules"]) == data["rules"] == 4
    assert data["saved_rules"][0]["rule"]["rule"] == "combined"
    for marker in MARKERS:
        assert marker not in text, marker


async def test_the_download_through_home_assistant(hass: HomeAssistant, hass_client: Any) -> None:
    """The way the button asks for it: Home Assistant finds the platform and makes the file."""
    od, _ids = await _worst_case(hass)
    assert await async_setup_component(hass, "diagnostics", {})
    await hass.async_block_till_done()
    client = await hass_client()
    response = await client.get(f"/api/diagnostics/config_entry/{od.entry_id}")
    assert response.status == 200
    file = await response.json()
    assert file["data"]["counts"]["watched"] == len(file["data"]["devices"]) == 5
    text = json.dumps(file["data"]).lower()
    for marker in MARKERS:
        assert marker not in text, marker


async def test_the_download_of_what_v0_3_0_stored(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """An old store has no `took`, no `rule_since` and so on: the download is made all the same."""
    _stored, entry = await _v1_1(hass, hass_storage)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED

    data = await async_get_config_entry_diagnostics(hass, entry)
    text = _dump(data)

    assert data["counts"]["watched"] == len(data["devices"]) > 5
    assert data["suggestions"]["took"] is None
    assert data["log"]
    # The names and entities of that home are not in it either.
    for private in ("Lounge", "tv_plug", "hall_lamp", "printer_plug_power", "freezer_plug"):
        assert private not in text, private
    assert (await system_health_info(hass))["watched"] == data["counts"]["watched"]


async def test_the_download_stays_small_with_200_devices(hass: HomeAssistant) -> None:
    install_fake(hass)
    keys = [f"device_{n}" for n in range(200)]
    for at in range(0, 200, 20):
        await add_fake_entry(hass, keys[at : at + 20])
    hass.states.async_set(PLUG, "on")
    rules = [
        {
            "rule": "plug_off",
            "entity": PLUG,
            "join": "and",
            "second": {"rule": "times", "start": "23:00", "end": "07:00"},
        },
        {"rule": "must_stay_on", "entity": PLUG, "turn_on": "always"},
    ]
    od = await add_off_duty(hass, {device_id(hass, key): rules[n % 2] for n, key in enumerate(keys)})
    manager = od.runtime_data
    for n in range(600):
        manager.log_action(manager.devices[device_id(hass, keys[n % 200])], "set_up", "x" * 200)

    data = await async_get_config_entry_diagnostics(hass, od)
    size = len(_dump(data).encode())

    assert len(data["devices"]) == 200
    assert len(data["log"]) == LOG_LINES
    assert data["log_lines"] == 500
    # About 340 kB when this was written and 515 kB with the keys that came since. Twice the first would be a
    # sign something big got in.
    assert size < 600_000, size


# ---------------------------------------------------------------------- a rule, piece by piece


def test_a_rule_keeps_its_shape_and_loses_its_names(hass: HomeAssistant) -> None:
    hass.config.components.add("switch")
    alias = Aliases(hass)
    assert redacted_rule({"rule": "plug_off", "entity": "switch.tv"}, alias) == {
        "rule": "plug_off",
        "entity": "switch.entity_1",
    }
    # A kind of entity Home Assistant does not know may be a name itself.
    assert redacted_rule({"rule": "entity", "entity": "secret.thing", "state": "on"}, alias) == {
        "rule": "entity",
        "entity": "entity_2",
        "state": "on",
    }
    assert redacted_rule({"rule": "entity", "entity": "switch.tv", "state": "Grandma"}, alias)["state"] == "state_1"
    assert redacted_rule({"rule": "follows", "device": "0123456789abcdef0123456789abcdef"}, alias)["device"] == (
        "0123456789abcdef0123456789abcdef"
    )
    assert redacted_rule({"rule": "follows", "device": "Grandma's TV"}, alias)["device"] == "device_1"
    # A plain key with a value that is not plain.
    assert redacted_rule({"rule": "times", "start": "Grandma's", "days": ["mon", "Grandma"]}, alias) == {
        "rule": "times",
        "start": "(str)",
        "days": ["mon", "(str)"],
    }
    assert redacted_rule("Grandma", alias) == "(str)"
    assert redacted_rule({"rule": "manual", "Grandma's key": 1}, alias) == {"rule": "manual", "left_out": ["key_1"]}
    assert redacted_rule({"rule": "x", "automations": "Grandma", "conditions": "Grandma"}, alias) == {
        "rule": "x",
        "automations": None,
        "conditions": None,
    }
