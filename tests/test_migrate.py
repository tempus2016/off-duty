"""What released versions wrote must still load: the rules, and what Off Duty knew about each device.

The files in `fixtures/` are frozen copies of what a release really wrote (`.storage/off_duty` and
Off Duty's entry in `.storage/core.config_entries`), with a name in place of each device and entry id.
v0.3.0 wrote `store_v1_1.json` and `entry_v1_1.json`; v1.0.1 wrote `store_v1_0_1.json` and `entry_v1_0_1.json`,
under the same version 1.1, with the kinds of rules and the settings that came in between.

RULES FOR LATER CHANGES
- Never edit a fixture so that a test passes again. A fixture that no longer loads is the bug.
- A change that only adds a key keeps these tests green as they are: they check that everything in
  the fixture is still there, not that nothing was added.
- A change to the shape of the stored data or of the options needs a step in `migrate.py`, a new
  fixture next to these (`store_v1_2.json`, ...) with the shape the release before it wrote, and its
  own test here that loads the OLD fixture and names what each old value became.
- A new kind of rule, state or setting: add it to the NEWEST fixture of the version that introduced it.
"""

from __future__ import annotations

import json
import logging
from collections.abc import Iterator
from copy import deepcopy
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty import migrate
from custom_components.off_duty.config_flow import OffDutyConfigFlow
from custom_components.off_duty.const import DOMAIN, RULES, STORAGE_MINOR_VERSION, STORAGE_VERSION
from custom_components.off_duty.manager import OffDutyManager, unloaded_entries
from custom_components.off_duty.rules import conditions
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import add_fake_entry, device_id, install_fake

FIXTURES = Path(__file__).parent / "fixtures"

# One integration entry for each line. The printer's entry has two more devices, which follow its rule.
HOME = [
    ["lounge_tv"],
    ["printer", "ams", "spool"],
    ["heater"],
    ["monitor"],
    ["garden_lights"],
    ["speakers"],
    ["projector"],
    ["fountain"],
    ["caravan"],
    ["camera"],
    ["freezer"],
    ["router"],
    ["server"],
]
WATCHED = [keys[0] for keys in HOME]
# What the fixtures were written at: a Wednesday, 04:00 in the time zone of the tests.
NOW = "2026-12-23T12:00:00+00:00"
TV_SUFFIX = " (off duty: its plug is off)"
STORE_COPY = "off_duty.backup_store_v1_1"
OPTIONS_COPY = "off_duty.backup_options_v1_1"


async def _home(hass: HomeAssistant) -> dict[str, str]:
    """Build the home the fixtures describe. Returns the real id for each name in them."""
    install_fake(hass)
    ids: dict[str, str] = {}
    entries: dict[str, MockConfigEntry] = {}
    for keys in HOME:
        entries[keys[0]] = await add_fake_entry(hass, keys)
        ids[f"ENTRY_{keys[0]}"] = entries[keys[0]].entry_id
        ids.update({f"DEV_{key}": device_id(hass, key) for key in keys})
    for entity, state in {
        "switch.tv_plug": "off",
        "sun.sun": "below_horizon",
        "input_boolean.hall_lamp": "on",
        "switch.speaker_plug": "on",
        "switch.camera_plug": "on",
        "switch.freezer_plug": "off",
        "switch.server_plug": "on",
    }.items():
        hass.states.async_set(entity, state)
    hass.states.async_set("sensor.printer_plug_power", "1.2", {"unit_of_measurement": "W"})
    # These three are not there: one is set by hand until it is seen, one is missing, one did not come back.
    for key in ("camera", "router", "speakers"):
        await hass.config_entries.async_unload(entries[key].entry_id)
    # The TV's integration was unloaded by Off Duty, which put the reason behind its name.
    tv = entries["lounge_tv"]
    await hass.config_entries.async_unload(tv.entry_id)
    hass.config_entries.async_update_entry(tv, title=tv.title + TV_SUFFIX)
    unloaded_entries(hass)[tv.entry_id] = {"setup_at": None}
    await hass.async_block_till_done()
    return ids


def _fixture(name: str, ids: dict[str, str]) -> dict[str, Any]:
    text = (FIXTURES / name).read_text(encoding="utf-8")
    for token, real in ids.items():
        text = text.replace(f'"{token}"', f'"{real}"')
    return json.loads(text)


def _entry(saved: dict[str, Any]) -> MockConfigEntry:
    return MockConfigEntry(
        domain=DOMAIN,
        title=saved["title"],
        data=saved["data"],
        options=saved["options"],
        version=saved["version"],
        minor_version=saved["minor_version"],
    )


async def _setup(hass: HomeAssistant, entry: MockConfigEntry) -> None:
    entry.add_to_hass(hass)
    assert await async_setup_component(hass, DOMAIN, {})
    await hass.async_block_till_done()


async def _v1_1(hass: HomeAssistant, hass_storage: dict[str, Any]) -> tuple[dict[str, Any], MockConfigEntry]:
    """The home, with what v0.3.0 stored about it. Returns the stored file and the entry, not set up yet."""
    ids = await _home(hass)
    stored = _fixture("store_v1_1.json", ids)
    hass_storage[DOMAIN] = deepcopy(stored)
    return stored, _entry(_fixture("entry_v1_1.json", ids))


def _missing(actual: Any, expected: Any, path: str = "") -> list[str]:
    """Where `actual` no longer has what `expected` has. More keys in a dictionary are fine."""
    if isinstance(expected, dict):
        if not isinstance(actual, dict):
            return [f"{path}: {actual!r} is not a dictionary"]
        found = [f"{path}.{key}: gone" for key in expected if key not in actual]
        return found + [
            m for key in expected if key in actual for m in _missing(actual[key], expected[key], f"{path}.{key}")
        ]
    if isinstance(expected, list):
        if not isinstance(actual, list) or len(actual) != len(expected):
            return [f"{path}: {actual!r} != {expected!r}"]
        return [
            m for at, (a, e) in enumerate(zip(actual, expected, strict=True)) for m in _missing(a, e, f"{path}[{at}]")
        ]
    return [] if actual == expected else [f"{path}: {actual!r} != {expected!r}"]


def _copies(hass_storage: dict[str, Any]) -> list[str]:
    return sorted(key for key in hass_storage if key.startswith(migrate.BACKUP_PREFIX))


# ---------------------------------------------------------------------- the fixtures themselves


def test_the_fixtures_have_every_kind_of_rule_and_state() -> None:
    """They are the net for every later change, so they must not have holes."""
    stored = json.loads((FIXTURES / "store_v1_1.json").read_text())
    entry = json.loads((FIXTURES / "entry_v1_1.json").read_text())
    rules = entry["options"]["devices"]
    assert (stored["version"], stored["minor_version"]) == (1, 1) == (entry["version"], entry["minor_version"])
    assert set(rules) == {f"DEV_{key}" for key in WATCHED} == set(stored["data"]["states"])
    # The follows, away, calendar, no_answer, template, number, idle and room rules came after v0.3.0 wrote these files, with nothing new in the store: tests/test_follows.py
    # loads one next to an older rule, and tests/test_away.py has its own stored states.
    assert {rule["rule"] for rule in rules.values()} == set(RULES) - {
        "follows",
        "away",
        "calendar",
        "no_answer",
        "template",
        "number",
        "idle",
        "room",
        "gone",
    }
    assert {rule["join"] for rule in rules.values() if "second" in rule} == {"and", "or"}
    for key in ("boot_delay", "days", "whole_integration", "turn_on", "watts", "minutes", "state"):
        assert any(key in rule for rule in rules.values()), key
    assert {rule.get("turn_on") for rule in rules.values()} == {None, "after_outage", "always"}
    # The stored rule is a copy of the one in the options.
    assert all(state["rule"] == rules[device] for device, state in stored["data"]["states"].items())
    states = stored["data"]["states"].values()
    for key in next(iter(states)):
        if key not in ("rule", "switch_gone"):
            assert len({json.dumps(state[key]) for state in states}) > 1, f"every device has the same {key}"
    assert any(check["below_since"] for state in states for check in state["checks"])
    overrides = stored["data"]["overrides"].values()
    assert any(o.get("holiday") for o in overrides) and any(o["until_seen"] for o in overrides)
    assert any(o["until"] and not o.get("holiday") for o in overrides)
    assert stored["data"]["holiday_devices"] and stored["data"]["switches"] and stored["data"]["names"]
    assert {item["kind"] for item in stored["data"]["suggestions"]["items"]} == {
        "plug",
        "power",
        "times",
        "offline",
        "label",
    }
    assert stored["data"]["suggestions"]["ignored"]
    assert any(line["device_id"] is None for line in stored["data"]["log"])


# ---------------------------------------------------------------------- loading what v0.3.0 wrote


async def test_v0_3_0_data_loads_with_nothing_lost(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Load only: no rule is evaluated, so what comes out is what went in."""
    stored, entry = await _v1_1(hass, hass_storage)
    options = deepcopy(dict(entry.options))
    with patch.object(OffDutyManager, "async_evaluate", AsyncMock()):
        await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        manager: OffDutyManager = entry.runtime_data
        assert dict(entry.options) == options
        assert (entry.version, entry.minor_version) == (1, 1)
        assert {device: state.rule for device, state in manager.devices.items()} == options["devices"]
        assert _missing(manager._data(), stored["data"]) == []

        # Written again as it is on a reload: still everything, and under the same version.
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    assert _missing(hass_storage[DOMAIN], stored) == []
    assert (hass_storage[DOMAIN]["version"], hass_storage[DOMAIN]["minor_version"]) == (
        STORAGE_VERSION,
        STORAGE_MINOR_VERSION,
    )
    # Nothing was updated, so there is no copy and no line about it.
    assert _copies(hass_storage) == []
    assert "data_updated" not in {line["action"] for line in hass_storage[DOMAIN]["data"]["log"]}


async def test_v0_3_0_data_carries_on_where_it_was(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """The real thing: every rule is evaluated in the home the data describes, and nothing starts again."""
    freezer.move_to(NOW)
    stored, entry = await _v1_1(hass, hass_storage)
    old = stored["data"]
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    manager: OffDutyManager = entry.runtime_data
    now = manager._data()

    # Each device is as it was, since when it was: nothing counts as a change.
    assert _missing(now["states"], old["states"]) == []
    assert now["log"][: len(old["log"])] == old["log"]
    assert {line["action"] for line in now["log"][len(old["log"]) :]} <= {"unloaded"}
    # The ignored devices are kept sorted, and one of their ids is new in every run: their order says nothing.
    for data in (now, old):
        data["suggestions"] = {**data["suggestions"], "ignored": sorted(data["suggestions"]["ignored"])}
    for key in ("overrides", "holiday_devices", "suggestions", "switches", "names"):
        assert _missing(now[key], old[key]) == [], key

    ids = {key: device_id(hass, key) for key in ("lounge_tv", "printer", "ams", "spool", "heater", "caravan")}
    assert manager.on_holiday == [ids["heater"]]
    assert manager.holiday_devices == [ids["heater"], ids["caravan"]]
    assert manager.scanner.ignored == set(old["suggestions"]["ignored"])
    assert hass.states.get("switch.off_duty_fountain").state == "on"

    # What Shepherd reads.
    tv = hass.states.get("binary_sensor.off_duty_lounge_tv")
    assert tv.state == "on"
    assert tv.attributes["device_id"] == ids["lounge_tv"]
    assert tv.attributes["rule"] == "plug_off"
    assert tv.attributes["since"] == old["states"][ids["lounge_tv"]]["since"]
    assert tv.attributes["reason"] == "Its plug is off (switch.tv_plug)"
    printer = hass.states.get("binary_sensor.off_duty_printer")
    assert printer.attributes["included_devices"] == sorted([ids["ams"], ids["spool"]])
    # One of each: off duty, back on duty, must stay on and there, must stay on and not there.
    assert hass.states.get("binary_sensor.off_duty_garden_lights").state == "off"
    assert hass.states.get("binary_sensor.off_duty_server_missing").state == "off"
    for name in ("freezer", "router"):
        missing = hass.states.get(f"binary_sensor.off_duty_{name}_missing")
        assert missing.state == "on"
        assert missing.attributes["rule"] == "must_stay_on"


# ---------------------------------------------------------------------- loading what v1.0.1 wrote


@pytest.fixture
def silent_network() -> Iterator[None]:
    """The laptop of the home of v1.0.1 does not answer."""
    silent = SimpleNamespace(packets_sent=2, is_alive=False)
    with (
        patch("custom_components.off_duty.pings.async_ping", AsyncMock(return_value=silent)),
        patch("custom_components.off_duty.pings._resolve", AsyncMock(return_value=["192.168.1.40"])),
    ):
        yield


def _v1_0_1_kinds(options: dict[str, Any]) -> set[str]:
    rules = [*options["devices"].values(), *options["groups"]]
    return {rule["rule"] for rule in rules} | {one["rule"] for rule in rules for one in conditions(rule)}


async def _v1_0_1(hass: HomeAssistant, hass_storage: dict[str, Any]) -> tuple[dict[str, Any], MockConfigEntry]:
    """A home with one device for each kind of rule of v1.0.1, and what v1.0.1 stored about it."""
    install_fake(hass)
    raw = json.loads((FIXTURES / "store_v1_0_1.json").read_text(encoding="utf-8"))
    ids: dict[str, str] = {}
    for key in (device.removeprefix("DEV_") for device in raw["data"]["states"]):
        fake = await add_fake_entry(hass, [key])
        ids[f"ENTRY_{key}"], ids[f"DEV_{key}"] = fake.entry_id, device_id(hass, key)
    lr.async_get(hass).async_create("Sim Seasonal")
    ar.async_get(hass).async_create("Sim Shed")
    dr.async_get(hass).async_update_device(ids["DEV_wreath"], labels={"sim_seasonal"})
    dr.async_get(hass).async_update_device(ids["DEV_heat_mat"], area_id="sim_shed")
    for entity, state in {
        "switch.off_plug": "off",
        "switch.on_plug": "on",
        "switch.freezer_plug": "off",
        "input_boolean.party": "on",
        "person.alex": "not_home",
        "calendar.school": "off",
        "automation.camera": "on",
        "automation.caravan": "on",
    }.items():
        hass.states.async_set(entity, state)
    hass.states.async_set("sun.sun", "below_horizon", {"elevation": -20.0})
    hass.states.async_set("sensor.plug_power", "1.2", {"unit_of_measurement": "W"})
    # Off Duty had unloaded these, and put the reason behind their names. The router is missing.
    stored = _fixture("store_v1_0_1.json", ids)
    for entry_id, reason in stored["data"]["names"].items():
        fake = hass.config_entries.async_get_entry(entry_id)
        await hass.config_entries.async_unload(entry_id)
        hass.config_entries.async_update_entry(fake, title=fake.title + reason)
        unloaded_entries(hass)[entry_id] = {"setup_at": None}
    await hass.config_entries.async_unload(ids["ENTRY_router"])
    await hass.async_block_till_done()
    hass_storage[DOMAIN] = deepcopy(stored)
    return stored, _entry(_fixture("entry_v1_0_1.json", ids))


def test_the_v1_0_1_fixture_has_every_kind_of_rule_of_that_version() -> None:
    options = json.loads((FIXTURES / "entry_v1_0_1.json").read_text())["options"]
    later = {"number", "idle", "room", "gone"}
    assert _v1_0_1_kinds(options) == (set(RULES) - later) | {"combined"}
    # As it is, or opened from the way it was stored: nothing in it that the editor of today would refuse.
    for rule in options["devices"].values():
        assert RULE_SCHEMA(deepcopy(rule)) == rule
    for rule in options["groups"]:
        target = {key: rule[key] for key in ("label", "area") if key in rule}
        assert GROUP_RULE_SCHEMA({k: v for k, v in rule.items() if k not in target}) | target == rule


@pytest.mark.usefixtures("silent_network")
async def test_v1_0_1_data_loads_with_nothing_lost(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    stored, entry = await _v1_0_1(hass, hass_storage)
    options = deepcopy(dict(entry.options))
    with patch.object(OffDutyManager, "async_evaluate", AsyncMock()):
        await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        manager: OffDutyManager = entry.runtime_data
        assert dict(entry.options) == options
        assert {k: s.rule for k, s in manager.devices.items()} == {
            k: s["rule"] for k, s in stored["data"]["states"].items()
        }
        assert _missing(manager._data(), stored["data"]) == []
        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    assert _missing(hass_storage[DOMAIN], stored) == []
    assert _copies(hass_storage) == []


@pytest.mark.usefixtures("silent_network")
async def test_v1_0_1_data_carries_on_where_it_was(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-23T12:00:15+00:00")
    stored, entry = await _v1_0_1(hass, hass_storage)
    await _setup(hass, entry)
    manager: OffDutyManager = entry.runtime_data
    now = manager._data()
    for key in (
        "rule",
        "off_duty",
        "since",
        "reason",
        "woken",
        "woken_until",
        "missing",
        "held_since",
        "switched_off",
    ):
        assert {k: s[key] for k, s in now["states"].items()} == {
            k: s[key] for k, s in stored["data"]["states"].items()
        }, key
    for key in ("overrides", "holiday_devices", "switches", "names"):
        assert now[key] == stored["data"][key], key
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()


# ---------------------------------------------------------------------- a later version of the stored data


def _add_store_step(monkeypatch: pytest.MonkeyPatch, step: migrate.Step) -> None:
    """Pretend this Off Duty writes version 1.2 of the stored data."""
    monkeypatch.setattr(migrate, "STORAGE_MINOR_VERSION", 2)
    monkeypatch.setattr(migrate, "STORE_STEPS", [((1, 2), step)])


async def test_a_step_updates_the_stored_data_and_keeps_a_copy(
    hass: HomeAssistant, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, entry = await _v1_1(hass, hass_storage)
    calls = []

    def step(data: dict[str, Any]) -> dict[str, Any]:
        calls.append(1)
        data["states"] = {device: {**state, "new_key": True} for device, state in data["states"].items()}
        return data

    _add_store_step(monkeypatch, step)
    with patch.object(OffDutyManager, "async_evaluate", AsyncMock()):
        await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        manager: OffDutyManager = entry.runtime_data
        line = manager.log[-1]
        assert _missing({**manager._data(), "log": manager.log[:-1]}, stored["data"]) == []
        assert len(manager.devices) == len(WATCHED)

        # The copy is the old file, word for word, under the old version.
        assert _copies(hass_storage) == [STORE_COPY]
        assert hass_storage[STORE_COPY] == {**stored, "key": STORE_COPY}

        assert (line["device_id"], line["name"], line["action"]) == (None, "Off Duty", "data_updated")
        assert line["reason"] == "From version 1.1 to 1.2 · 13 rules kept, a copy of the old file is saved"

        assert await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
        assert (hass_storage[DOMAIN]["version"], hass_storage[DOMAIN]["minor_version"]) == (1, 2)
        assert hass_storage[DOMAIN]["data"]["log"][-1] == line

        # The next start has nothing to do.
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert calls == [1]
        assert [li["action"] for li in entry.runtime_data.log].count("data_updated") == 1
        assert entry.runtime_data.log[-1] == line
        assert _missing({**entry.runtime_data._data(), "log": manager.log[:-1]}, stored["data"]) == []


async def test_a_step_that_fails_leaves_the_stored_data_alone(
    hass: HomeAssistant, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, entry = await _v1_1(hass, hass_storage)

    def step(data: dict[str, Any]) -> dict[str, Any]:
        data["states"].clear()
        raise KeyError("a key the step expected")

    _add_store_step(monkeypatch, step)
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert hass_storage[DOMAIN] == stored
    assert _copies(hass_storage) == []
    assert dict(entry.options) == _entry_options(entry, stored)


def _entry_options(entry: MockConfigEntry, stored: dict[str, Any]) -> dict[str, Any]:
    """The options with the rules the stored states were written for."""
    return {**entry.options, "devices": {device: state["rule"] for device, state in stored["data"]["states"].items()}}


def test_steps_run_in_order_and_only_the_ones_that_are_due() -> None:
    steps = [((1, 2), lambda d: {**d, "ran": [*d["ran"], "1.2"]}), ((2, 1), lambda d: {**d, "ran": [*d["ran"], "2.1"]})]
    start = {"ran": []}
    assert migrate._run(steps, (1, 1), (2, 1), start)["ran"] == ["1.2", "2.1"]
    assert migrate._run(steps, (1, 2), (2, 1), start)["ran"] == ["2.1"]
    assert migrate._run(steps, (1, 1), (1, 2), start)["ran"] == ["1.2"]
    assert migrate._run(steps, (2, 1), (2, 1), start)["ran"] == []
    assert start == {"ran": []}


def test_every_version_has_its_step() -> None:
    """A version that was raised without a step would throw away nothing, but update nothing either."""
    for steps, current in (
        (migrate.STORE_STEPS, (STORAGE_VERSION, STORAGE_MINOR_VERSION)),
        (migrate.ENTRY_STEPS, (OffDutyConfigFlow.VERSION, OffDutyConfigFlow.MINOR_VERSION)),
    ):
        versions = [version for version, _ in steps]
        assert versions == sorted(set(versions))
        assert (versions[-1] if versions else (1, 1)) == current


# ---------------------------------------------------------------------- data from a newer Off Duty


async def test_stored_data_from_a_newer_minor_version_is_used_and_copied(
    hass: HomeAssistant, hass_storage: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    """After a downgrade. This code writes the file in its own shape, so what it does not know goes in a copy."""
    stored, entry = await _v1_1(hass, hass_storage)
    newer = deepcopy(stored)
    newer["minor_version"] = 7
    newer["data"]["from_the_future"] = {"kept": True}
    hass_storage[DOMAIN] = deepcopy(newer)
    with patch.object(OffDutyManager, "async_evaluate", AsyncMock()):
        await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        assert _missing(entry.runtime_data._data(), stored["data"]) == []
        assert _copies(hass_storage) == ["off_duty.backup_store_v1_7"]
        assert hass_storage["off_duty.backup_store_v1_7"] == {**newer, "key": "off_duty.backup_store_v1_7"}
        assert "from a newer Off Duty (version 1.7" in caplog.text
        assert "data_updated" not in {line["action"] for line in entry.runtime_data.log}
        await hass.config_entries.async_unload(entry.entry_id)
        await hass.async_block_till_done()
    # Home Assistant gives the file the version of the code that wrote it last.
    assert hass_storage[DOMAIN]["minor_version"] == STORAGE_MINOR_VERSION
    assert _missing(hass_storage[DOMAIN]["data"], stored["data"]) == []


async def test_stored_data_from_a_newer_major_version_is_refused_and_not_touched(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    stored, entry = await _v1_1(hass, hass_storage)
    newer = {**deepcopy(stored), "version": 2}
    hass_storage[DOMAIN] = deepcopy(newer)
    options = deepcopy(dict(entry.options))
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    assert "newer version (2) than this one can read (1)" in entry.reason
    assert hass_storage[DOMAIN] == newer
    assert dict(entry.options) == options
    assert _copies(hass_storage) == []

    # Off Duty can still be removed.
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert DOMAIN not in hass_storage


# ---------------------------------------------------------------------- a later version of the rules and settings


async def test_a_step_updates_the_rules_and_keeps_a_copy(
    hass: HomeAssistant, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, entry = await _v1_1(hass, hass_storage)
    old = deepcopy(dict(entry.options))

    def step(options: dict[str, Any]) -> dict[str, Any]:
        options["devices"] = {device: {**rule, "new_key": 1} for device, rule in options["devices"].items()}
        return options

    monkeypatch.setattr(OffDutyConfigFlow, "MINOR_VERSION", 2)
    monkeypatch.setattr(migrate, "ENTRY_STEPS", [((1, 2), step)])
    with patch.object(OffDutyManager, "async_evaluate", AsyncMock()):
        await _setup(hass, entry)
        assert entry.state is ConfigEntryState.LOADED
        assert (entry.version, entry.minor_version) == (1, 2)
        assert _missing(dict(entry.options), old) == []
        assert all(rule["new_key"] == 1 for rule in entry.options["devices"].values())

        assert _copies(hass_storage) == [OPTIONS_COPY]
        assert hass_storage[OPTIONS_COPY]["data"] == {"data": {}, "options": old}
        assert (hass_storage[OPTIONS_COPY]["version"], hass_storage[OPTIONS_COPY]["minor_version"]) == (1, 1)

        manager: OffDutyManager = entry.runtime_data
        assert len(manager.devices) == len(WATCHED)
        line = manager.log[-1]
        assert (line["device_id"], line["name"], line["action"]) == (None, "Off Duty", "data_updated")
        assert line["reason"] == (
            "Rules and settings from version 1.1 to 1.2 · 13 rules kept, a copy of the old ones is saved"
        )

        # A reload is not an update.
        assert await hass.config_entries.async_reload(entry.entry_id)
        await hass.async_block_till_done()
        assert [li["action"] for li in entry.runtime_data.log].count("data_updated") == 1


async def test_a_step_that_fails_leaves_the_rules_alone(
    hass: HomeAssistant, hass_storage: dict[str, Any], monkeypatch: pytest.MonkeyPatch
) -> None:
    stored, entry = await _v1_1(hass, hass_storage)
    old = deepcopy(dict(entry.options))

    def step(options: dict[str, Any]) -> dict[str, Any]:
        options["devices"].clear()
        raise KeyError("a key the step expected")

    monkeypatch.setattr(OffDutyConfigFlow, "MINOR_VERSION", 2)
    monkeypatch.setattr(migrate, "ENTRY_STEPS", [((1, 2), step)])
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.MIGRATION_ERROR
    assert (entry.version, entry.minor_version) == (1, 1)
    assert dict(entry.options) == old
    assert hass_storage[DOMAIN] == stored
    assert _copies(hass_storage) == []


async def test_rules_from_a_newer_minor_version_are_used_as_they_are(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    _stored, entry = await _v1_1(hass, hass_storage)
    newer = _entry({**entry.as_dict(), "minor_version": 5, "options": {**entry.options, "from_the_future": True}})
    options = deepcopy(dict(newer.options))
    with patch.object(OffDutyManager, "async_evaluate", AsyncMock()):
        await _setup(hass, newer)
        assert newer.state is ConfigEntryState.LOADED
        assert (newer.version, newer.minor_version) == (1, 5)
        assert dict(newer.options) == options
        assert len(newer.runtime_data.devices) == len(WATCHED)
        assert _copies(hass_storage) == []


async def test_rules_from_a_newer_major_version_are_refused_and_not_touched(
    hass: HomeAssistant, hass_storage: dict[str, Any], caplog: pytest.LogCaptureFixture
) -> None:
    stored, entry = await _v1_1(hass, hass_storage)
    newer = _entry({**entry.as_dict(), "version": 2})
    options = deepcopy(dict(newer.options))
    await _setup(hass, newer)
    assert newer.state is ConfigEntryState.MIGRATION_ERROR
    assert (newer.version, newer.minor_version) == (2, 1)
    assert dict(newer.options) == options
    assert hass_storage[DOMAIN] == stored
    assert _copies(hass_storage) == []

    # Home Assistant refuses such an entry before it asks. Asked all the same, Off Duty says no and why.
    caplog.clear()
    with caplog.at_level(logging.ERROR):
        assert await migrate.async_migrate_entry(hass, newer) is False
    assert "from a newer Off Duty (version 2.1, this one knows 1.1)" in caplog.text
    assert dict(newer.options) == options


# ---------------------------------------------------------------------- removing Off Duty


async def test_removing_off_duty_removes_the_copies(hass: HomeAssistant, tmp_path: Path) -> None:
    hass.config.config_dir = str(tmp_path)
    storage = tmp_path / ".storage"
    storage.mkdir()
    for name in (STORE_COPY, OPTIONS_COPY, "off_duty_other", "core.config_entries"):
        (storage / name).write_text("{}")
    await migrate.OffDutyStore(hass).async_remove()
    assert sorted(path.name for path in storage.iterdir()) == ["core.config_entries", "off_duty_other"]
