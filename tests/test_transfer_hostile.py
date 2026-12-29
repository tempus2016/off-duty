"""A file of rules that was made to do harm: to keep Home Assistant busy, to get a rule in that does more
than it shows, to break the saving of every integration, or to make the preview say something else."""

# ruff: noqa: F811
# The fixture `home` is the one of test_transfer.py: imported, and then asked for by its name.

from __future__ import annotations

import asyncio
import json
import logging
import time
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty import transfer
from custom_components.off_duty.const import MAX_AUTOMATIONS, MAX_CONDITIONS
from custom_components.off_duty.transfer import (
    FILE_REFUSED,
    INVALID,
    MAX_ITEMS,
    MAX_KEYS,
    MAX_NAME,
    MAX_REASON,
    MAX_RULES,
    MAX_TEXT,
    NOT_JSON,
    TOO_MANY,
)

from .conftest import add_off_duty, evaluate
from .test_transfer import (
    DATES,
    MUST,
    PLUG_OFF,
    SETTINGS,
    TEMPLATE,
    TIMES,
    _apply,
    _call,
    _check,
    _file,
    _named,
    _statuses,
    home,  # noqa: F401
)

# How long the event loop may be held by one file, in seconds. The files below took 2 to 61 seconds before
# there were limits; with them each takes a few hundredths. Wide, so a slow test machine does not fail it.
BUDGET = 2.0
# The largest answer to a file, in characters. A file of rules that cannot be imported gave 8 MB before.
MAX_ANSWER = 1_000_000


def _text(rules: list[dict], **more: Any) -> str:
    file = _file([(item.get("device", {}), item["rule"]) for item in rules], **more)
    text = json.dumps(file, separators=(",", ":"))
    assert len(text) <= MAX_TEXT, len(text)
    return text


def _group_of(count: int, condition: Any) -> dict:
    """One rule with a group of this many conditions."""
    return {"rule": "combined", "join": "and", "conditions": [{"join": "or", "conditions": [condition] * count}]}


async def _bulk(hass: HomeAssistant, count: int) -> None:
    """This many devices of one integration, named "Bulk 0" and on."""
    entry = MockConfigEntry(domain="bulk", title="Bulk")
    entry.add_to_hass(hass)
    dev_reg = dr.async_get(hass)
    for at in range(count):
        dev_reg.async_get_or_create(config_entry_id=entry.entry_id, identifiers={("bulk", str(at))}, name=f"Bulk {at}")


async def _timed(hass: HomeAssistant, od: MockConfigEntry, text: str) -> tuple[float, Any]:
    """How long the event loop is held by this file, and what came of it: the plan, or why it is refused."""
    # Reading is done in another thread, where it holds nothing up. It still has to end.
    began = time.perf_counter()
    try:
        file = await hass.async_add_executor_job(transfer.read, text)
    except transfer.FileRefused as err:
        assert time.perf_counter() - began < BUDGET * 2
        return 0.0, err.key
    assert time.perf_counter() - began < BUDGET * 2
    began = time.perf_counter()
    found = await transfer.plan(hass, od.runtime_data, file)
    return time.perf_counter() - began, found


# ---------------------------------------------------------------------- 1: a file that keeps Home Assistant busy


@pytest.mark.parametrize(
    ("rule", "why"),
    [
        (_group_of(300_000, {}), "list"),
        (_group_of(100_000, {}), "list"),
        (_group_of(60_000, {"rule": "x"}), "list"),
        ({"rule": "combined", "join": "and", "conditions": [{}] * 100_000}, "list"),
        ({"rule": "times", "start": "23:00", "end": "07:00", "days": ["mon"] * 100_000}, "list"),
        ({**PLUG_OFF, "automations": ["automation.a"] * 60_000}, "list"),
        ({**PLUG_OFF, **{f"k{n}": 1 for n in range(90_000)}}, "dictionary"),
        ({**PLUG_OFF, "second": {f"k{n}": 1 for n in range(90_000)}}, "dictionary"),
    ],
    ids=[
        "group 300000",
        "group 100000",
        "group 60000 unknown",
        "conditions",
        "days",
        "automations",
        "keys",
        "keys of the second",
    ],
)
async def test_a_rule_with_a_list_of_any_length_is_left_out_at_once(
    hass: HomeAssistant, home: dict[str, str], rule: dict, why: str
) -> None:
    od = await add_off_duty(hass, {})
    text = _text([{"device": _named("Lounge Tv"), "rule": rule}, {"device": _named("Heater"), "rule": DATES}])

    took, found = await _timed(hass, od, text)

    assert took < BUDGET, took
    assert [item.status for item in found.items] == ["refused", "new"]
    assert found.items[0].problem == "invalid" and why in found.items[0].about["error"]


def test_what_a_rule_may_have_is_counted_before_a_schema_sees_it() -> None:
    """The limits are the ones of a real rule, so no rule the editor can make is left out."""
    longest = {
        **PLUG_OFF,
        "automations": [f"automation.a{n}" for n in range(MAX_AUTOMATIONS)],
        "second": {"rule": "times", "start": "23:00", "end": "07:00", "days": ["mon"] * 7},
    }
    assert transfer._too_long(longest) is None
    assert transfer._too_long(_group_of(MAX_CONDITIONS, {"rule": "sun_down"})) is None
    assert MAX_ITEMS >= max(MAX_AUTOMATIONS, MAX_CONDITIONS, 7)
    assert "list" in transfer._too_long({**PLUG_OFF, "automations": ["x"] * (MAX_ITEMS + 1)})
    assert "dictionary" in transfer._too_long({f"k{n}": 1 for n in range(MAX_KEYS + 1)})
    # However deep it is: without calling itself.
    deep: Any = {}
    for _ in range(50_000):
        deep = {"second": deep}
    assert "conditions" in transfer._too_long(deep)


@pytest.mark.parametrize(
    "text",
    [
        _text([{"rule": {}}] * 36_000),
        _text(
            [{"device": {"name": f"N{n}", "integration": "bulk"}, "rule": {"rule": "manual"}} for n in range(10_500)]
        ),
        _text([{"rule": {}}] * (MAX_RULES + 1)),
        json.dumps(_file(groups=[{"label": {"name": "x"}, "rule": {}}] * (MAX_RULES + 1))),
    ],
    ids=["36000 empty", "10500 not found", "one too many", "one label too many"],
)
async def test_a_file_with_more_rules_than_a_house_has_is_refused_whole(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], text: str
) -> None:
    await _bulk(hass, 500)
    od = await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    client = await hass_ws_client(hass)

    began = time.perf_counter()
    answers = (await _check(client, text), await _apply(hass, client, text, rules=[0]))
    assert time.perf_counter() - began < BUDGET * 2

    for answer in answers:
        assert answer["error"]["code"] == TOO_MANY
        assert answer["error"]["message"] == FILE_REFUSED[TOO_MANY]
    assert f"{MAX_RULES:,}" in FILE_REFUSED[TOO_MANY]
    assert od.options["devices"] == {home["lounge_tv"]: PLUG_OFF}


@pytest.mark.parametrize(
    "rules",
    [
        [{"rule": {"rule": "x"}}] * MAX_RULES,
        [{"rule": {}}] * MAX_RULES,
        [{"device": {"name": "N" * 255, "integration": "bulk"}, "rule": {"rule": "x" * 100}}] * MAX_RULES,
        [{"device": {"name": f"N{n}", "integration": "bulk"}, "rule": {"rule": "manual"}} for n in range(MAX_RULES)],
        [{"device": {"name": f"Bulk {n % 500}", "integration": "bulk"}, "rule": TIMES} for n in range(MAX_RULES)],
        [{"device": {"name": f"Bulk {n}", "integration": "bulk"}, "rule": TIMES} for n in range(500)],
    ],
)
async def test_the_most_rules_a_file_may_have_are_judged_fast_and_answered_short(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], rules: list[dict]
) -> None:
    await _bulk(hass, 500)
    od = await add_off_duty(hass, {})
    groups = [{"label": {"name": f"L{n}"}, "rule": {"rule": "x"}} for n in range(MAX_RULES)]
    text = _text(rules, groups=groups)

    took, found = await _timed(hass, od, text)
    assert took < BUDGET, took
    assert len(found.items) == len(rules) + MAX_RULES

    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/import/check", "text": text})
    answer = await client.receive_str()
    assert json.loads(answer)["success"]
    assert len(answer) < MAX_ANSWER, len(answer)


async def test_the_answer_repeats_little_of_a_file(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    client = await hass_ws_client(hass)
    long = "N" * 255
    file = _file(
        [
            ({"name": long, "integration": "fake_tv"}, DATES),
            (_named("Fountain"), {"rule": "plug_off", "entity": "x" * 5000}),
            (_named("Lounge Tv"), PLUG_OFF),
            (_named("Heater"), DATES),
        ]
    )
    items = (await _check(client, file))["result"]["items"]

    # What cannot be imported: its name cut, its rule not repeated.
    assert items[0] == {"index": 0, "kind": "device", "name": "N" * MAX_NAME, "status": "not_found"}
    assert items[1]["status"] == "refused" and "rule" not in items[1]
    assert len(items[1]["about"]["error"]) <= MAX_REASON
    assert items[2] == {"index": 2, "kind": "device", "name": "Lounge Tv", "status": "same"}
    # What can be: all of it, to read.
    assert items[3]["rule"] == DATES and items[3]["acts"] == []


async def test_a_file_is_read_outside_the_event_loop(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    loop = asyncio.get_running_loop()
    seen: list[bool] = []
    real = transfer.read

    def read(text: Any) -> Any:
        try:
            seen.append(asyncio.get_running_loop() is loop)
        except RuntimeError:
            seen.append(False)
        return real(text)

    file = _file([(_named("Heater"), DATES)])
    with patch.object(transfer, "read", read):
        assert _statuses(await _check(client, file)) == ["new"]
        assert (await _apply(hass, client, file, rules=[0]))["success"]
    assert seen == [False, False]


async def test_the_devices_of_the_house_are_looked_through_once(hass: HomeAssistant, home: dict[str, str]) -> None:
    await _bulk(hass, 50)
    od = await add_off_duty(hass, {})
    rules = [{"device": {"name": f"Bulk {n}", "integration": "bulk"}, "rule": TIMES} for n in range(50)]
    file = transfer.read(_text(rules))
    names = 0
    real = transfer.device_name

    def counted(device: Any) -> str:
        nonlocal names
        names += 1
        return real(device)

    with patch.object(transfer, "device_name", counted):
        found = await transfer.plan(hass, od.runtime_data, file)

    assert [item.status for item in found.items] == ["new"] * 50
    # Once for the lookup and once for each rule that found its device: not every device for every rule.
    assert names <= len(dr.async_get(hass).devices) + 50


async def test_saving_a_rule_refuses_a_long_list_before_it_looks_at_the_items(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    tv = home["lounge_tv"]

    for rule in (
        _group_of(1000, {}),
        {"rule": "combined", "join": "and", "conditions": [{}] * 1000},
        {**TIMES, "days": ["nope"] * 1000},
        {**PLUG_OFF, "automations": ["nope"] * 1000},
    ):
        answer = await _call(client, "rule/set", device_id=tv, rule=rule)
        # About how long it is, not about what is in it: the items were never looked at.
        assert "length of value must be at most" in answer["error"]["message"], answer

    began = time.perf_counter()
    for count in (1000, 100_000):
        assert not (await _call(client, "rule/set", device_id=tv, rule=_group_of(count, {})))["success"]
        assert not (await _call(client, "preview", rule=_group_of(count, {})))["success"]
    assert time.perf_counter() - began < BUDGET


async def test_a_rule_is_held_against_the_schema_of_its_kind_only(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    answer = await _call(client, "rule/set", device_id=home["lounge_tv"], rule={"rule": "explode"})
    assert "not a kind of rule" in answer["error"]["message"]
    answer = await _call(client, "rule/set", device_id=home["lounge_tv"], rule={"rule": "plug_off"})
    assert "entity" in answer["error"]["message"]


# ---------------------------------------------------------------------- 2: a rule that does more than it shows


async def test_a_rule_that_switches_something_is_pointed_out(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    hass.states.async_set("switch.oven", "off")
    hass.states.async_set("automation.alarm", "on")
    hass.states.async_set("automation.lights", "on")
    od = await add_off_duty(
        hass,
        {
            home["printer"]: {**PLUG_OFF, "mark_only": True, "automations": ["automation.lights"]},
            home["freezer"]: MUST,
            home["heater"]: {"rule": "must_stay_on"},
            home["fountain"]: {**DATES, "mark_only": True},
        },
        groups=[{"label": home["label"], **TIMES, "mark_only": True}],
    )
    client = await hass_ws_client(hass)
    oven = {"rule": "must_stay_on", "entity": "switch.oven", "turn_on": "always"}
    wide = {**PLUG_OFF, "automations": ["automation.lights", "automation.alarm"], "whole_integration": True}
    file = _file(
        [
            (_named("Lounge Tv"), oven),
            (_named("Printer"), wide),
            (_named("Freezer"), {"rule": "must_stay_on"}),
            (_named("Heater"), {"rule": "must_stay_on", "quiet_hours": 5}),
            (_named("Fountain"), {**DATES, "mark_only": True, "boot_delay": 5}),
            (_named("Ams"), DATES),
        ],
        groups=[
            {"label": {"name": "Seasonal"}, "rule": {**TIMES, "automations": ["automation.alarm"]}},
            {"area": {"name": "Nowhere"}, "rule": DATES},
        ],
    )

    looked = await _check(client, file)
    assert _statuses(looked) == ["new", "replace", "replace", "replace", "replace", "new", "replace", "not_found"]
    acts = [item.get("acts") for item in looked["result"]["items"]]
    # It turns a switch on again: the switch is named.
    assert acts[0] == [{"what": "turn_on", "entity": "switch.oven", "when": "always"}]
    # Only the automation it does not switch today, the two other devices of the printer's integration, and
    # that today the printer is only marked.
    assert acts[1] == [
        {"what": "automations", "entities": ["automation.alarm"]},
        {"what": "whole_integration", "count": 2},
        {"what": "unloads"},
    ]
    # Any change to a rule "must stay on": here the switch that was turned on again is gone.
    assert acts[2] == [{"what": "stay_on"}]
    assert acts[3] == [{"what": "stay_on"}]
    # A plain change of a plain rule, and a plain new one: nothing.
    assert acts[4] == [] and acts[5] == []
    # The rule of a label: the same.
    assert acts[6] == [{"what": "automations", "entities": ["automation.alarm"]}, {"what": "unloads"}]
    assert acts[7] is None
    assert od.options["devices"][home["freezer"]] == MUST


async def test_a_rule_of_its_own_in_the_place_of_the_one_of_a_label_that_only_marks(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {}, groups=[{"label": home["label"], **TIMES, "mark_only": True}])
    client = await hass_ws_client(hass)
    looked = await _check(client, _file([(_named("Speakers"), DATES)]))
    assert _statuses(looked) == ["new"]
    assert looked["result"]["items"][0]["acts"] == [{"what": "unloads"}]


@pytest.mark.parametrize("group", [False, True])
async def test_a_rule_that_ends_a_trial_is_not_ticked(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], group: bool
) -> None:
    """On trial it unloads nothing. The same rule from a file is real."""
    tried = {**TIMES, "trial_until": (dt_util.utcnow() + timedelta(days=3)).isoformat()}
    if group:
        await add_off_duty(hass, {}, groups=[{"label": home["label"], **tried}])
        file = _file(groups=[{"label": {"name": "Seasonal"}, "rule": TIMES}])
    else:
        await add_off_duty(hass, {home["lounge_tv"]: tried})
        file = _file([(_named("Lounge Tv"), TIMES)])
    looked = await _check(await hass_ws_client(hass), file)
    assert _statuses(looked) == ["replace"]
    assert looked["result"]["items"][0]["acts"] == [{"what": "trial"}]


def test_the_panel_ticks_nothing_that_switches_something() -> None:
    from .test_transfer import PANEL

    for what in (
        "turn_on",
        "wake_switch",
        "spare",
        "run_before",
        "run_after",
        "stop_app",
        "checklist",
        "automations",
        "whole_integration",
        "unloads",
        "trial",
        "stay_on",
    ):
        assert f'"{what}"' in PANEL or f"{what}:" in PANEL, what
    assert 'row("acts", false' in PANEL
    assert f'N("{FILE_REFUSED[TOO_MANY]}")' in PANEL


# ---------------------------------------------------------------------- 4: undo, and what happened since


async def test_undoing_an_import_keeps_work_that_was_started_since(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """Somebody has their hands in the freezer. The state from before the import must not end that."""
    od = await add_off_duty(hass, {home["freezer"]: MUST})
    await evaluate(hass, od)
    client = await hass_ws_client(hass)
    file = _file([(_named("Freezer"), {**MUST, "turn_on": "after_outage"})])
    key = (await _apply(hass, client, file, rules=[0]))["result"]["undo"]

    assert (await _call(client, "maintenance/start", device_id=home["freezer"], minutes=60))["success"]
    since = od.runtime_data.devices[home["freezer"]].maintenance_since
    assert since

    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    state = od.runtime_data.devices[home["freezer"]]
    assert od.options["devices"][home["freezer"]] == MUST
    assert state.maintenance and state.maintenance_since == since and state.maintenance_until


async def test_undoing_an_import_does_not_bring_back_work_that_ended_since(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {home["freezer"]: MUST})
    await od.runtime_data.async_start_maintenance([home["freezer"]])
    client = await hass_ws_client(hass)
    file = _file([(_named("Freezer"), {**MUST, "turn_on": "after_outage"})])
    key = (await _apply(hass, client, file, rules=[0]))["result"]["undo"]
    assert od.runtime_data.devices[home["freezer"]].maintenance

    assert (await _call(client, "maintenance/end", device_id=home["freezer"]))["success"]
    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    assert not od.runtime_data.devices[home["freezer"]].maintenance


async def test_undoing_an_import_keeps_work_from_before_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """The import took "must stay on" away, and the work with it. The undo brings both back."""
    od = await add_off_duty(hass, {home["freezer"]: MUST})
    await od.runtime_data.async_start_maintenance([home["freezer"]])
    since = od.runtime_data.devices[home["freezer"]].maintenance_since
    client = await hass_ws_client(hass)
    key = (await _apply(hass, client, _file([(_named("Freezer"), DATES)]), rules=[0]))["result"]["undo"]
    assert not od.runtime_data.devices[home["freezer"]].maintenance

    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    assert od.runtime_data.devices[home["freezer"]].maintenance_since == since


async def test_undoing_an_import_keeps_what_was_set_by_hand_since(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    hass.states.async_set("switch.tv_plug", "on")
    od = await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF, home["heater"]: PLUG_OFF})
    client = await hass_ws_client(hass)
    file = _file(
        [(_named("Lounge Tv"), {**PLUG_OFF, "boot_delay": 5}), (_named("Heater"), {**PLUG_OFF, "boot_delay": 5})]
    )
    key = (await _apply(hass, client, file, rules=[0, 1]))["result"]["undo"]

    # Since the import: the TV is set off duty by hand.
    await od.runtime_data.async_set([home["lounge_tv"]], None, False)
    assert home["lounge_tv"] in od.runtime_data.overrides

    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    manager = od.runtime_data
    assert od.options["devices"][home["lounge_tv"]] == PLUG_OFF
    assert home["lounge_tv"] in manager.overrides and manager.devices[home["lounge_tv"]].off_duty
    assert home["heater"] not in manager.overrides


async def test_undoing_an_import_does_not_bring_back_what_was_ended_by_hand_since(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    hass.states.async_set("switch.tv_plug", "on")
    od = await add_off_duty(hass, {home["lounge_tv"]: PLUG_OFF})
    await od.runtime_data.async_set([home["lounge_tv"]], None, False)
    client = await hass_ws_client(hass)
    file = _file([(_named("Lounge Tv"), {**PLUG_OFF, "boot_delay": 5})])
    key = (await _apply(hass, client, file, rules=[0]))["result"]["undo"]
    assert home["lounge_tv"] in od.runtime_data.overrides

    await od.runtime_data.async_wake([home["lounge_tv"]])
    assert home["lounge_tv"] not in od.runtime_data.overrides

    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    assert home["lounge_tv"] not in od.runtime_data.overrides
    assert not od.runtime_data.devices[home["lounge_tv"]].off_duty


@pytest.mark.parametrize("command", ["rule/remove", "rules/remove"])
async def test_undoing_a_delete_does_not_bring_back_what_was_ended_by_hand_since(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], command: str
) -> None:
    """The speakers lose their own rule and get the one of their label. Woken by hand then: they stay woken."""
    hass.states.async_set("switch.tv_plug", "on")
    od = await add_off_duty(hass, {home["speakers"]: PLUG_OFF}, groups=[{"label": home["label"], **DATES}])
    speakers = home["speakers"]
    await od.runtime_data.async_set([speakers], None, False)
    client = await hass_ws_client(hass)
    answer = await _call(client, command, device_id=speakers if command == "rule/remove" else [speakers])
    await hass.async_block_till_done()
    key = answer["result"]["undo"]
    assert od.runtime_data.devices[speakers].source and speakers in od.runtime_data.overrides

    await od.runtime_data.async_wake([speakers])
    assert speakers not in od.runtime_data.overrides
    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    manager = od.runtime_data
    assert od.options["devices"] == {speakers: PLUG_OFF}
    assert speakers not in manager.overrides and not manager.devices[speakers].off_duty


async def test_undoing_a_delete_brings_back_what_was_set_by_hand(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """Nothing happened since: as before the delete, also for a device that is not watched in between."""
    hass.states.async_set("switch.tv_plug", "on")
    mine = {home["speakers"]: PLUG_OFF, home["heater"]: PLUG_OFF}
    od = await add_off_duty(hass, mine, groups=[{"label": home["label"], **DATES}])
    await od.runtime_data.async_set(list(mine), None, False)
    client = await hass_ws_client(hass)
    key = (await _call(client, "rules/remove", device_id=list(mine)))["result"]["undo"]
    await hass.async_block_till_done()
    assert (await _call(client, "undo", undo=key))["success"]
    await hass.async_block_till_done()
    manager = od.runtime_data
    assert set(manager.overrides) == set(mine) and all(manager.devices[k].off_duty for k in mine)


# ---------------------------------------------------------------------- 5: what could not be saved again


@pytest.mark.parametrize(
    "state",
    ['"\\ud800"', '"a\\udfffb"', "NaN", "Infinity", "1e999"],
    ids=["half", "half inside", "NaN", "Infinity", "1e999"],
)
async def test_a_text_that_cannot_be_saved_again_never_reaches_the_options(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], state: str
) -> None:
    """Every config entry is in one file. A text that cannot be written would stop all of them being saved."""
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    rule = '{"rule": "entity", "entity": "switch.tv_plug", "state": %s}' % state
    text = json.dumps(_file([(_named("Lounge Tv"), {"rule": "manual"})])).replace('{"rule": "manual"}', rule)
    assert rule in text

    for answer in (await _check(client, text), await _apply(hass, client, text, rules=[0])):
        assert answer["error"]["code"] == NOT_JSON, answer
    assert od.options["devices"] == {}


@pytest.mark.parametrize("where", ["name", "key", "settings"])
async def test_half_a_character_anywhere_in_the_file_refuses_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], where: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    text = json.dumps(_file([(_named("Lounge Tv"), DATES)], settings={"boot_delay": 5}))
    text = {
        "name": text.replace('"Lounge Tv"', '"Lounge\\ud83d Tv"'),
        "key": text.replace('"exported"', '"exported\\udc00"'),
        "settings": text.replace('"boot_delay": 5', '"summary_time": "\\ud800"'),
    }[where]
    for answer in (await _check(client, text), await _apply(hass, client, text, rules=[0], settings=True)):
        assert answer["error"]["code"] == NOT_JSON, answer


async def test_a_whole_character_in_two_halves_is_fine(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    rule = {"rule": "entity", "entity": "switch.tv_plug", "state": "\U0001f4fa"}
    text = json.dumps(_file([(_named("Lounge Tv"), rule)]))
    assert "\\ud83d\\udcfa" in text
    assert (await _apply(hass, client, text, rules=[0]))["success"]
    assert od.options["devices"][home["lounge_tv"]]["state"] == "\U0001f4fa"


# ---------------------------------------------------------------------- 6: one rule that breaks


@pytest.mark.parametrize(
    "until",
    ["0001-01-01T00:00:00+14:00", "9999-12-31T23:59:59-14:00", "0001-01-01T00:00:00+00:00", "not a date", 5],
)
async def test_a_date_that_cannot_be_is_one_rule_left_out(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], until: Any
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = _file([(_named("Lounge Tv"), {**PLUG_OFF, "trial_until": until}), (_named("Heater"), DATES)])

    looked = await _check(client, file)
    statuses = _statuses(looked)
    assert statuses[1] == "new"
    if statuses[0] == "refused":
        assert looked["result"]["items"][0]["problem"] == "invalid"
    assert (await _apply(hass, client, file, rules=[1]))["success"]
    assert od.options["devices"] == {home["heater"]: DATES}
    # And in the editor: refused as a rule that is not one, not as a mistake of Off Duty.
    answer = await _call(client, "rule/set", device_id=home["lounge_tv"], rule={**PLUG_OFF, "trial_until": until})
    assert answer["success"] or answer["error"]["code"] == "invalid_format", answer


async def test_the_first_and_the_last_day_there_is_do_not_break_a_trial(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = _file(
        [
            (_named("Lounge Tv"), {**PLUG_OFF, "trial_until": "0001-01-01T00:00:00+14:00"}),
            (_named("Heater"), {**PLUG_OFF, "trial_until": "9999-12-31T23:59:59-14:00"}),
        ]
    )
    looked = await _check(client, file)
    assert _statuses(looked) == ["refused", "refused"]
    why = [item["about"]["error"] for item in looked["result"]["items"]]
    assert why[0].startswith("not a moment in time") and why[1].startswith("a trial lasts")


@pytest.mark.parametrize("breaks", ["RULE_SCHEMA", "inputs", "_acts", "_problem"])
async def test_a_rule_that_breaks_something_is_left_out_and_the_rest_is_judged(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], caplog: pytest.LogCaptureFixture, breaks: str
) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    real = getattr(transfer, breaks)
    secret = "switch.nobody_should_read_this"

    def broken(*args: Any, **more: Any) -> Any:
        if any(secret in str(arg) for arg in args[:2]):
            raise OverflowError(secret)
        return real(*args, **more)

    bad = {"rule": "plug_off", "entity": secret}
    file = _file([(_named("Lounge Tv"), bad), (_named("Heater"), DATES), (_named("Fountain"), bad)])
    caplog.set_level(logging.WARNING)
    with patch.object(transfer, breaks, broken):
        looked = await _check(client, file)
        assert _statuses(looked) == ["refused", "new", "refused"]
        assert looked["result"]["items"][0]["problem"] == "invalid"
        told = [record for record in caplog.records if record.name.endswith("off_duty.transfer")]
        # Once for the file, with the kind of mistake and nothing of the file.
        assert len(told) == 1 and "2 rules" in told[0].getMessage() and "OverflowError" in told[0].getMessage()
        assert secret not in caplog.text

        # The rest can be imported. The broken one cannot, and nothing is saved when it is asked for.
        answer = await _apply(hass, client, file, rules=[0, 1])
        assert not answer["success"] and answer["error"]["code"] != "unknown_error"
        assert od.options["devices"] == {}
        assert (await _apply(hass, client, file, rules=[1]))["success"]
    assert od.options["devices"] == {home["heater"]: DATES}


async def test_a_number_without_an_end_in_the_settings_refuses_the_file(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    text = json.dumps(_file(settings={"boot_delay": 5})).replace('"boot_delay": 5', '"boot_delay": 1e999')
    assert (await _check(client, text))["error"]["code"] in (NOT_JSON, INVALID)


# ---------------------------------------------------------------------- 7: the settings, each as it is and would be


async def test_the_settings_an_import_would_change_are_listed_with_what_they_are_now(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {}, not_back_minutes=10.0, summary_day="fri")
    client = await hass_ws_client(hass)
    settings = {
        "boot_delay": 60,
        "missing_minutes": 1440,
        "not_back_minutes": 0,
        "summary": True,
        "summary_day": "fri",
        # As Off Duty starts out, and not in the options here: nothing to see.
        "suggestions": True,
        "group_alerts": True,
        "show_reason": False,
        "notify_repeat": 0,
        "summary_time": "18:00",
    }
    file = _file(settings=settings)

    looked = await _check(client, file)
    assert looked["result"]["settings"] == [
        {"key": "missing_minutes", "old": 5, "new": 1440.0},
        {"key": "not_back_minutes", "old": 10.0, "new": 0.0},
        {"key": "summary", "old": False, "new": True},
    ]

    assert (await _apply(hass, client, file, settings=True))["success"]
    assert {key: od.options[key] for key in settings} == settings | {"missing_minutes": 1440.0, "not_back_minutes": 0.0}
    assert (await _check(client, file))["result"]["settings"] == []


async def test_the_settings_of_the_file_are_not_where_alerts_go(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {}, **SETTINGS)
    client = await hass_ws_client(hass)
    looked = await _check(client, _file(settings={**SETTINGS, "boot_delay": 5}))
    assert looked["result"]["settings"] == [{"key": "boot_delay", "old": 45, "new": 5}]
    assert (await _check(client, _file(settings={"notify": ["notify.phone"]})))["error"]["code"] == INVALID


async def test_a_template_rule_that_would_end_must_stay_on_says_both(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {home["freezer"]: MUST})
    client = await hass_ws_client(hass)
    item = (await _check(client, _file([(_named("Freezer"), TEMPLATE)])))["result"]["items"][0]
    assert item["template"] and item["stay_on"] and item["acts"] == [{"what": "stay_on"}]
