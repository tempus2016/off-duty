"""The earlier versions of a rule: when one is kept, and going back to it (versions.py and go_back.py)."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty import versions as module
from custom_components.off_duty.config_flow import OffDutyConfigFlow
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.renames import WAIT
from custom_components.off_duty.versions import MAX_VERSIONS, history
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

STORE = "off_duty.history"
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
OTHER = {"rule": "plug_off", "entity": "switch.other"}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}
MANUAL = {"rule": "manual"}
MUST = {"rule": "must_stay_on"}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _do(hass: HomeAssistant, client: Any, command: str, **data: Any) -> Any:
    answer = await _call(client, command, **data)
    await hass.async_block_till_done()
    assert answer["success"], answer
    return answer["result"]


def _rules(hass: HomeAssistant, key: str) -> list[dict[str, Any]]:
    return [one["rule"] for one in history(hass).of(key)]


async def _back(hass: HomeAssistant, client: Any, at: int, **target: Any) -> dict[str, Any]:
    """Use the version in this place again, 0 being the rule of today. The whole answer."""
    shown = (await _call(client, "rule/versions", **target))["result"]
    answer = await _call(client, "rule/back", version=shown[at]["id"], today=shown[0]["id"], **target)
    await hass.async_block_till_done()
    return answer


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("switch.other", "on")
    for key in ("tv", "lamp", "fan"):
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in ("tv", "lamp", "fan")}


@pytest.fixture
def seasonal(hass: HomeAssistant) -> str:
    return lr.async_get(hass).async_create("Seasonal").label_id


# ---------------------------------------------------------------------- when a version is kept


async def test_a_rule_from_before_this_has_a_version_without_a_time(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {home["tv"]: PLUG})
    assert [(one["at"], one["rule"]) for one in history(hass).of(home["tv"])] == [(None, PLUG)]
    client = await hass_ws_client(hass)
    freezer.tick(60)
    await _do(hass, client, "rule/set", device_id=home["lamp"], rule=WINTER)
    await _do(hass, client, "rule/set", device_id=home["tv"], rule=OTHER)
    now = dt_util.utcnow().isoformat()
    assert [one["at"] for one in history(hass).of(home["tv"])] == [None, now]
    # One that was made just now does have a time.
    assert [one["at"] for one in history(hass).of(home["lamp"])] == [now]
    shown = {d["id"]: d["earlier"] for d in od.runtime_data.snapshot()["devices"]}
    assert shown == {home["tv"]: 1, home["lamp"]: 0}


async def test_every_way_to_change_a_rule_is_seen(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, seasonal: str, freezer: FrozenDateTimeFactory
) -> None:
    tv, lamp, fan = home.values()
    od = await add_off_duty(hass, {tv: PLUG, lamp: PLUG}, groups=[{"label": seasonal, **WINTER}])
    client = await hass_ws_client(hass)

    # The editor, for other devices too.
    await _do(hass, client, "rule/set", device_id=tv, rule=OTHER, also=[lamp])
    assert _rules(hass, tv) == _rules(hass, lamp) == [PLUG, OTHER]
    # Several at once.
    await _do(hass, client, "rules/boot_delay", device_id=[tv, lamp], boot_delay=90)
    assert _rules(hass, tv)[2:] == _rules(hass, lamp)[2:] == [{**OTHER, "boot_delay": 90}]
    # A file.
    file = await _do(hass, client, "export")
    file["rules"][0]["rule"] = WINTER
    await _do(hass, client, "import/apply", text=json.dumps(file), rules=[0], groups=[])
    assert (_rules(hass, tv)[3:], len(_rules(hass, lamp))) == ([WINTER], 3)
    # The settings of Home Assistant.
    configure = hass.config_entries.options.async_configure
    flow = (await hass.config_entries.options.async_init(od.entry_id))["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    await configure(flow, {"device": tv, "rule": "manual"})
    await configure(flow, {"note": "By hand from now on"})
    await hass.async_block_till_done()
    assert _rules(hass, tv)[4:] == [{**MANUAL, "note": "By hand from now on"}]
    # A trial, and its end.
    await _do(hass, client, "rule/set", device_id=tv, rule={**PLUG, "trial_days": 7})
    await _do(hass, client, "trial/end", device_id=tv)
    assert "trial_until" in _rules(hass, tv)[5] and _rules(hass, tv)[6:] == [PLUG]
    # A label.
    await _do(hass, client, "group/set", label=seasonal, rule=PLUG)
    assert _rules(hass, f"label:{seasonal}") == [WINTER, PLUG]
    assert od.runtime_data.snapshot()["groups"][0]["earlier"] == 1
    # A suggestion.
    with patch.object(od.runtime_data.scanner, "to_watch", return_value=[fan]):
        await _do(hass, client, "suggestions/watch", device_id=[fan])
    assert _rules(hass, fan) == [MUST]


async def test_only_a_text_that_changed_is_a_version_as_well(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    await add_off_duty(hass, {home["tv"]: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=home["tv"], rule={**PLUG, "note": "Kids"})
    assert _rules(hass, home["tv"]) == [PLUG, {**PLUG, "note": "Kids"}]


async def test_no_version_for_what_is_no_change(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, hass_storage: dict[str, Any]
) -> None:
    tv = home["tv"]
    od = await add_off_duty(hass, {tv: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=WINTER)
    before = history(hass).of(tv)
    # The same rule again, another setting, a reload.
    await _do(hass, client, "rule/set", device_id=tv, rule=dict(reversed(WINTER.items())))
    await _do(hass, client, "settings", boot_delay=30, missing_minutes=5, notify=[])
    await hass.config_entries.async_reload(od.entry_id)
    # And a restart of Home Assistant: from the file.
    hass.data[DOMAIN].pop("history")
    await hass.config_entries.async_reload(od.entry_id)
    assert history(hass).of(tv) == before == hass_storage[STORE]["data"]["rules"][tv]


async def test_the_last_ten_are_kept(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    await add_off_duty(hass, {home["tv"]: PLUG})
    client = await hass_ws_client(hass)
    for seconds in range(MAX_VERSIONS + 3):
        await _do(hass, client, "rules/boot_delay", device_id=[home["tv"]], boot_delay=seconds)
    assert [rule["boot_delay"] for rule in _rules(hass, home["tv"])] == list(range(3, MAX_VERSIONS + 3))


# ---------------------------------------------------------------------- an entity gets another id


async def _rename(hass: HomeAssistant, freezer: FrozenDateTimeFactory, old: str, new: str) -> None:
    er.async_get(hass).async_update_entity(old, new_entity_id=new)
    await hass.async_block_till_done()
    freezer.tick(WAIT + 1)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def test_a_rename_is_no_version_and_is_followed_in_every_one(
    hass: HomeAssistant,
    home: dict[str, str],
    hass_ws_client: Any,
    hass_storage: dict[str, Any],
    freezer: FrozenDateTimeFactory,
) -> None:
    tv = home["tv"]
    for name in ("first", "second"):
        er.async_get(hass).async_get_or_create("switch", "test", name, suggested_object_id=name)
        hass.states.async_set(f"switch.{name}", "on")
    od = await add_off_duty(hass, {tv: {"rule": "plug_off", "entity": "switch.first"}})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule={"rule": "plug_off", "entity": "switch.second"})
    # The one of an earlier version only, so the rules stay as they are; then the one of today.
    await _rename(hass, freezer, "switch.first", "switch.uno")
    assert [rule["entity"] for rule in _rules(hass, tv)] == ["switch.uno", "switch.second"]
    await _rename(hass, freezer, "switch.second", "switch.due")
    assert [rule["entity"] for rule in _rules(hass, tv)] == ["switch.uno", "switch.due"]
    # While Off Duty is not running: followed when it starts, and still no change of the rule.
    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    hass.data[DOMAIN].pop("history")
    await _rename(hass, freezer, "switch.due", "switch.tre")
    await hass.config_entries.async_set_disabled_by(od.entry_id, None)
    await hass.async_block_till_done()
    assert [rule["entity"] for rule in _rules(hass, tv)] == ["switch.uno", "switch.tre"]
    assert "switch.tre" in str(hass_storage[STORE])
    hass.states.async_set("switch.uno", "on")
    assert (await _back(hass, client, 1, device_id=tv))["success"]
    assert od.options["devices"][tv]["entity"] == "switch.uno"


async def test_two_that_are_the_same_after_a_rename_are_one(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    await add_off_duty(hass, {home["tv"]: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=home["tv"], rule=OTHER)
    history(hass).async_renamed([("switch.plug", "switch.other")])
    assert _rules(hass, home["tv"]) == [OTHER]


# ---------------------------------------------------------------------- the file


async def test_the_versions_go_through_the_steps_of_an_update(
    hass: HomeAssistant, home: dict[str, str], hass_storage: dict[str, Any], seasonal: str
) -> None:
    """An Off Duty that keeps rules in another shape: that is no change of the rule, and the old ones still work."""

    def step(options: dict[str, Any]) -> dict[str, Any]:
        for rule in (*options.get("devices", {}).values(), *options.get("groups", [])):
            if "plug" in rule:
                rule["entity"] = rule.pop("plug")
        return options

    old = {"rule": "plug_off", "plug": "switch.other"}
    at = "2026-12-01T10:00:00+00:00"
    label = f"label:{seasonal}"
    ones = [{"id": "a", "at": None, "rule": old}, {"id": "b", "at": at, "rule": {**old, "plug": "switch.plug"}}]
    hass_storage[STORE] = {
        "version": 1,
        "minor_version": 1,
        "key": STORE,
        "data": {"options_version": [1, 1], "rules": {home["tv"]: ones, label: ones}},
    }
    with (
        patch.object(module, "ENTRY_STEPS", [((1, 2), step)]),
        patch.object(OffDutyConfigFlow, "MINOR_VERSION", 2),
    ):
        entry = MockConfigEntry(
            domain=DOMAIN,
            minor_version=2,
            options={"devices": {home["tv"]: PLUG}, "groups": [{"label": seasonal, **PLUG}]},
        )
        entry.add_to_hass(hass)
        assert await hass.config_entries.async_setup(entry.entry_id)
        await hass.async_block_till_done()
        assert _rules(hass, home["tv"]) == _rules(hass, label) == [OTHER, PLUG]
        assert hass_storage[STORE]["data"]["options_version"] == [1, 2]


@pytest.mark.parametrize(
    "data",
    [
        [],
        {},
        {"rules": []},
        {"rules": {"x": 5, "y": [None, {}, {"id": 1}]}, "options_version": "x"},
        {"rules": {"TV": [{"id": "a", "at": "soon", "rule": PLUG}, {"id": "b", "at": None, "rule": []}]}},
        {
            "rules": {"TV": [{"id": "a", "at": None, "rule": {"rule": "of_later", "deep": [[1]]}}]},
            "options_version": [9],
        },
    ],
)
async def test_a_file_that_is_not_right_never_stops_off_duty(
    hass: HomeAssistant, home: dict[str, str], hass_storage: dict[str, Any], hass_ws_client: Any, data: Any
) -> None:
    data = json.loads(json.dumps(data).replace("TV", home["tv"]))
    hass_storage[STORE] = {"version": 1, "minor_version": 1, "key": STORE, "data": data}
    od = await add_off_duty(hass, {home["tv"]: PLUG})
    assert od.state is ConfigEntryState.LOADED
    assert _rules(hass, home["tv"])[-1] == PLUG
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=home["tv"], rule=WINTER)
    assert _rules(hass, home["tv"])[-2:] == [PLUG, WINTER]
    assert hass_storage[STORE]["data"]["rules"][home["tv"]][-1]["rule"] == WINTER


async def test_the_file_of_a_newer_off_duty_stays_as_it_is(
    hass: HomeAssistant, home: dict[str, str], hass_storage: dict[str, Any], hass_ws_client: Any
) -> None:
    newer = {"version": 2, "minor_version": 1, "key": STORE, "data": {"something": "else"}}
    hass_storage[STORE] = dict(newer)
    od = await add_off_duty(hass, {home["tv"]: PLUG})
    assert od.state is ConfigEntryState.LOADED
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=home["tv"], rule=WINTER)
    # Until Home Assistant stops they are still there to go back to.
    assert _rules(hass, home["tv"]) == [PLUG, WINTER]
    assert hass_storage[STORE] == newer


async def test_the_file_of_a_newer_minor_version_is_used(
    hass: HomeAssistant, home: dict[str, str], hass_storage: dict[str, Any]
) -> None:
    ones = [{"id": "a", "at": None, "rule": OTHER, "why": "x"}, {"id": "b", "at": None, "rule": PLUG}]
    data = {"options_version": [1, 9], "rules": {home["tv"]: ones}}
    hass_storage[STORE] = {"version": 1, "minor_version": 9, "key": STORE, "data": data}
    await add_off_duty(hass, {home["tv"]: PLUG})
    assert history(hass).of(home["tv"]) == ones


async def test_two_hundred_rules_and_the_longest_ones(hass: HomeAssistant, home: dict[str, str]) -> None:
    kept = module.History(hass)
    typical = {"rule": "plug_off", "entity": "switch.x", "second": WINTER, "note": "x" * 60, "wait": 5}
    for at in range(MAX_VERSIONS):
        await kept.async_look({f"d{n}": {**typical, "boot_delay": at} for n in range(200)}, [])
    assert kept.counts == {"rules": 200, "versions": 2000}
    assert len(json.dumps(kept._data())) < module.MAX_SIZE / 5  # noqa: SLF001
    # As long as a rule can be: the oldest versions go, and never the rule of today.
    long = {"rule": "combined", "conditions": [{"rule": "template", "template": "x" * 5000}] * 6, "note": "x" * 500}
    for at in range(4):
        rules = {f"d{n}": {**long, "boot_delay": at} for n in range(60)}
        await kept.async_look(rules, [])
    assert len(json.dumps(kept._data())) < module.MAX_SIZE * 1.05  # noqa: SLF001
    assert all(kept.of(key)[-1]["rule"] == rule for key, rule in rules.items())
    assert 60 < kept.counts["versions"] < 240


async def test_it_goes_with_off_duty(
    hass: HomeAssistant, home: dict[str, str], hass_storage: dict[str, Any], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, {home["tv"]: PLUG})
    assert STORE in hass_storage
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert STORE not in hass_storage and history(hass).counts == {"rules": 0, "versions": 0}


# ---------------------------------------------------------------------- a rule that is deleted


async def test_a_deleted_rule_takes_them_along_and_an_undo_brings_them_back(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, hass_storage: dict[str, Any], seasonal: str
) -> None:
    tv = home["tv"]
    # With a key this version does not know.
    strange = {**PLUG, "from_later": {"a": [1]}}
    await add_off_duty(hass, {tv: strange}, groups=[{"label": seasonal, **WINTER}])
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule={**OTHER, "note": "Private"})
    await _do(hass, client, "group/set", label=seasonal, rule=PLUG)
    for command, target, key in (
        ("rule/remove", {"device_id": tv}, tv),
        ("rules/remove", {"device_id": [tv]}, tv),
        ("group/remove", {"label": seasonal}, f"label:{seasonal}"),
    ):
        before = history(hass).of(key)
        assert len(before) == 2
        undo = (await _do(hass, client, command, **target))["undo"]
        assert history(hass).of(key) == [] and key not in hass_storage[STORE]["data"]["rules"]
        await _do(hass, client, "undo", undo=undo)
        assert history(hass).of(key) == before == hass_storage[STORE]["data"]["rules"][key]


async def test_a_new_rule_after_a_deleted_one_begins_again(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    await add_off_duty(hass, {home["tv"]: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/remove", device_id=home["tv"])
    await _do(hass, client, "rule/set", device_id=home["tv"], rule=WINTER)
    assert _rules(hass, home["tv"]) == [WINTER]


# ---------------------------------------------------------------------- going back


async def test_going_back_is_one_change_and_can_be_undone(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv = home["tv"]
    first = {**PLUG, "note": "Kids", "stored_at": "Loft"}
    od = await add_off_duty(hass, {tv: first, home["lamp"]: WINTER})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=OTHER)
    before = history(hass).of(tv)
    with patch.object(hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry) as save:
        answer = await _back(hass, client, 1, device_id=tv)
    assert answer["success"] and save.call_count == 1
    assert od.options["devices"] == {tv: first, home["lamp"]: WINTER}
    # The one that was left can be gone back to as well.
    assert _rules(hass, tv) == [first, OTHER, first]
    await _do(hass, client, "undo", undo=answer["result"]["undo"])
    assert od.options["devices"][tv] == OTHER
    assert history(hass).of(tv) == before
    # What was undone cannot be used: that version is no more.
    answer = await _call(client, "rule/back", device_id=tv, version="x", today=before[-1]["id"])
    assert answer["error"]["code"] == "version_gone"


async def test_the_rule_of_today_is_nothing_to_go_back_to(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, {home["tv"]: PLUG})
    client = await hass_ws_client(hass)
    manager = od.runtime_data
    answer = await _back(hass, client, 0, device_id=home["tv"])
    assert answer["result"] == {"undo": None} and od.runtime_data is manager


async def test_the_rule_of_a_label_goes_back_in_its_place(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, seasonal: str
) -> None:
    from homeassistant.helpers import device_registry as dr

    dr.async_get(hass).async_update_device(home["tv"], labels={seasonal})
    second = lr.async_get(hass).async_create("Guests").label_id
    groups = [{"label": seasonal, **WINTER}, {"label": second, **PLUG}]
    od = await add_off_duty(hass, {}, groups=groups)
    client = await hass_ws_client(hass)
    await _do(hass, client, "group/set", label=seasonal, rule=PLUG)
    answer = await _back(hass, client, 1, label=seasonal)
    assert answer["success"] and od.options["groups"] == groups
    assert od.runtime_data.devices[home["tv"]].rule == WINTER
    await _do(hass, client, "undo", undo=answer["result"]["undo"])
    assert od.options["groups"] == [{"label": seasonal, **PLUG}, groups[1]]
    # A device with the rule of a label has no versions of its own.
    assert (await _call(client, "rule/versions", device_id=home["tv"]))["error"]["code"] == "not_found"
    lr.async_get(hass).async_delete(seasonal)
    await hass.async_block_till_done()
    assert (await _back(hass, client, 1, label=seasonal))["error"]["code"] == "not_found"


async def test_what_it_does_more_is_told_next_to_the_rule_of_today(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv = home["tv"]
    hass.states.async_set("script.bye", "off")
    hass.states.async_set("script.gone", "off")
    first = {**PLUG, "wake_switch": "switch.other", "run_before": "script.bye", "run_after": "script.gone"}
    first["stop_app"] = "a_slicer"
    await add_off_duty(hass, {tv: first})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule={**PLUG, "mark_only": True, "run_before": "script.bye"})
    hass.states.async_remove("script.gone")
    today, earlier = await _do(hass, client, "rule/versions", device_id=tv)
    assert (today["same"], today["acts"], today["missing"]) == (True, [], [])
    assert earlier["acts"] == [
        {"what": "wake_switch", "entity": "switch.other"},
        {"what": "run_after", "entity": "script.gone"},
        {"what": "stop_app", "app": "a_slicer"},
        {"what": "unloads"},
    ]
    assert (earlier["same"], earlier["known"], earlier["missing"]) == (False, True, ["script.gone"])
    await _do(hass, client, "rule/set", device_id=tv, rule=MUST)
    assert [one["stay_on"] for one in await _do(hass, client, "rule/versions", device_id=tv)] == [False, True, True]


@pytest.mark.parametrize(
    "key, entity", [("run_after", "script.bye"), ("wake_switch", "switch.bye"), ("entity", "switch.bye")]
)
async def test_nothing_is_saved_when_what_it_uses_is_gone(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, key: str, entity: str
) -> None:
    tv = home["tv"]
    hass.states.async_set(entity, "off")
    od = await add_off_duty(hass, {tv: {**PLUG, key: entity}})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=WINTER)
    hass.states.async_remove(entity)
    manager = od.runtime_data
    error = (await _back(hass, client, 1, device_id=tv))["error"]
    assert (error["code"], error["translation_placeholders"]) == ("version_missing", {"entity": entity})
    assert od.options["devices"][tv] == WINTER and od.runtime_data is manager


async def test_the_checks_of_the_editor_hold_for_an_old_rule(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv, lamp, _fan = home.values()
    od = await add_off_duty(hass, {tv: {"rule": "follows", "device": lamp}, lamp: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=PLUG)
    await _do(hass, client, "rule/set", device_id=lamp, rule={"rule": "follows", "device": tv})
    assert (await _back(hass, client, 1, device_id=tv))["error"]["code"] == "follow_loop"
    assert od.options["devices"][tv] == PLUG


async def test_a_rule_nobody_knows_any_more_is_refused(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv = home["tv"]
    od = await add_off_duty(hass, {tv: {"rule": "of_later", "conditions": 5}})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=PLUG)
    earlier = (await _do(hass, client, "rule/versions", device_id=tv))[1]
    assert (earlier["known"], earlier["acts"], earlier["missing"]) == (False, [], [])
    assert (await _back(hass, client, 1, device_id=tv))["error"]["code"] == "version_unknown"
    assert od.options["devices"][tv] == PLUG


async def test_a_rule_that_changed_since_it_was_shown_is_left_alone(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv = home["tv"]
    od = await add_off_duty(hass, {tv: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=OTHER)
    today, earlier = await _do(hass, client, "rule/versions", device_id=tv)
    await _do(hass, client, "rule/set", device_id=tv, rule=WINTER)
    answer = await _call(client, "rule/back", device_id=tv, version=earlier["id"], today=today["id"])
    assert answer["error"]["code"] == "version_changed" and od.options["devices"][tv] == WINTER

    # And one that changes while a template is worked out.
    async def slow(*_args: Any) -> dict:
        hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 5})
        return {}

    with patch("custom_components.off_duty.websocket._checked", slow):
        assert (await _back(hass, client, 2, device_id=tv))["error"]["code"] in ("version_changed", "not_loaded")
    assert od.options["devices"][tv] == WINTER


# ---------------------------------------------------------------------- what belongs to the rule


async def test_a_trial_that_is_over_begins_again(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    tv = home["tv"]
    hass.states.async_set("switch.plug", "off")
    od = await add_off_duty(hass, {tv: WINTER})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule={**PLUG, "trial_days": 3})
    until = od.options["devices"][tv]["trial_until"]
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].trial.start
    await _do(hass, client, "rule/set", device_id=tv, rule=MANUAL)
    # While it could still go on: the end it had.
    assert (await _back(hass, client, 1, device_id=tv))["success"]
    assert od.options["devices"][tv]["trial_until"] == until
    await _do(hass, client, "rule/set", device_id=tv, rule=MANUAL)
    freezer.tick(timedelta(days=4))
    assert (await _back(hass, client, 1, device_id=tv))["success"]
    now = dt_util.utcnow().replace(microsecond=0)
    assert od.options["devices"][tv] == {**PLUG, "trial_until": (now + timedelta(days=7)).isoformat()}
    await evaluate(hass, od)
    # It unloads nothing.
    assert hass.config_entries.async_entries("fake_tv")[0].state is ConfigEntryState.LOADED


async def test_what_was_set_by_hand_ends_with_another_kind_of_rule_and_comes_back_with_the_undo(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv = home["tv"]
    od = await add_off_duty(hass, {tv: PLUG})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule=MANUAL)
    await hass.services.async_call(DOMAIN, "set", {"device_id": tv}, blocking=True)
    await hass.async_block_till_done()
    since = od.runtime_data.devices[tv].since
    assert od.runtime_data.devices[tv].off_duty and since
    undo = (await _back(hass, client, 1, device_id=tv))["result"]["undo"]
    await evaluate(hass, od)
    assert tv not in od.runtime_data.overrides and not od.runtime_data.devices[tv].off_duty
    await _do(hass, client, "undo", undo=undo)
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].off_duty and od.runtime_data.devices[tv].since == since


async def test_a_wait_begins_again_with_the_time_of_the_old_rule(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    tv = home["tv"]
    od = await add_off_duty(hass, {tv: {**PLUG, "wait": 30}})
    client = await hass_ws_client(hass)
    await _do(hass, client, "rule/set", device_id=tv, rule={**OTHER, "wait": 5})
    hass.states.async_set("switch.other", "off")
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].waiting_until
    freezer.tick(120)
    hass.states.async_set("switch.plug", "off")
    assert (await _back(hass, client, 1, device_id=tv))["success"]
    await evaluate(hass, od)
    state = od.runtime_data.devices[tv]
    assert not state.off_duty and state.waiting_until == dt_util.utcnow() + timedelta(minutes=30)


# ---------------------------------------------------------------------- who may see them


async def test_for_administrators_only(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    user = await hass.auth.async_create_user("Sim Reader", group_ids=[GROUP_ID_USER])
    od = await add_off_duty(hass, {home["tv"]: {**PLUG, "note": "MARKERZZ"}}, readers=[user.id])
    client = await hass_ws_client(hass)
    seen: list[str] = []
    hass.bus.async_listen("*", callback(lambda event: seen.append(str(event.data))))
    await _do(hass, client, "rule/set", device_id=home["tv"], rule=WINTER)
    one, two = await _do(hass, client, "rule/versions", device_id=home["tv"])
    token = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(user, "http://example.com"))
    reader = await hass_ws_client(hass, token)
    for command, more in (("rule/versions", {}), ("rule/back", {"version": two["id"], "today": one["id"]})):
        assert (await _call(reader, command, device_id=home["tv"], **more))["error"]["code"] == "unauthorized"
    diagnostics = await async_get_config_entry_diagnostics(hass, od)
    assert diagnostics["rule_versions"] == {"rules": 1, "versions": 2}
    file = await _do(hass, client, "export")
    for text in (diagnostics, file, od.runtime_data.log, seen, [s.as_dict() for s in hass.states.async_all()]):
        assert "MARKERZZ" not in str(text)


# ---------------------------------------------------------------------- the panel


@pytest.mark.parametrize("kind", ["must_stay_on", "manual"])
def test_the_panel_can_say_every_setting_of_a_rule(kind: str) -> None:
    """A new setting of a rule needs a line in `_ruleSettings`. Without one two versions look the same and are not."""
    panel = (Path(module.__file__).parent / "www/off-duty-panel.js").read_text()
    settings = panel.split("  _ruleSettings(", 1)[1].split("\n  }\n", 1)[0]
    (schemas,) = [cell.cell_contents for cell in RULE_SCHEMA.validators[0].__closure__]
    # The kind and the waits are in the sentence, and a condition besides it too. `trial_days` is never kept.
    said = {"rule", "wait", "waits", "wait_else", "join", "second", "trial_days"}
    if kind == "must_stay_on":
        # It has no boot delay and no tries of its own in the editor.
        said |= {"boot_delay", "tries"}
    named = {key for key in map(str, schemas[kind].schema) if f"rule.{key}" in settings or f'"{key}"' in settings}
    assert set(map(str, schemas[kind].schema)) - said - named == set()
    assert "note" in named
