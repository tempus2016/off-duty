"""The follows rule: a device is off duty whenever another watched device is."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.rules import (
    PowerTrack,
    combine,
    follow_order,
    follow_problem,
    followed,
    rule_says_off,
)

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


def _follows(device: str, **more: Any) -> dict[str, Any]:
    return {"rule": "follows", "device": device, **more}


# ---------------------------------------------------------------------- the pure checks


def test_followed_devices_of_a_rule() -> None:
    assert followed(PLUG_OFF) == []
    assert followed(_follows("pc")) == ["pc"]
    assert followed({**PLUG_OFF, "join": "or", "second": _follows("pc")}) == ["pc"]
    assert followed({**_follows("pc"), "join": "and", "second": _follows("tv")}) == ["pc", "tv"]


def test_what_cannot_be_followed() -> None:
    rules = {
        "pc": PLUG_OFF,
        "freezer": {"rule": "must_stay_on"},
        "monitor": _follows("pc"),
        "lamp": {**PLUG_OFF, "join": "or", "second": _follows("monitor")},
    }
    assert follow_problem(rules, "speakers", "pc") is None
    assert follow_problem(rules, "speakers", "lamp") is None
    assert follow_problem(rules, "pc", "pc") == "follow_self"
    assert follow_problem(rules, "speakers", "gone") == "follow_gone"
    assert follow_problem(rules, "speakers", "freezer") == "follow_must_stay_on"
    # The monitor follows the PC, so the PC cannot follow the monitor, nor the lamp that follows the monitor.
    assert follow_problem(rules, "pc", "monitor") == "follow_loop"
    assert follow_problem(rules, "pc", "lamp") == "follow_loop"
    assert follow_problem(rules, "monitor", "lamp") == "follow_loop"


def test_a_loop_that_is_there_already_does_not_hang_the_check() -> None:
    rules = {"a": _follows("b"), "b": _follows("a"), "c": _follows("a"), "d": PLUG_OFF}
    assert follow_problem(rules, "a", "b") == "follow_loop"
    assert follow_problem(rules, "b", "a") == "follow_loop"
    # Not part of the loop itself.
    assert follow_problem(rules, "c", "a") is None
    assert follow_problem(rules, "d", "a") is None


def test_followed_devices_are_evaluated_first() -> None:
    rules = {"c": _follows("b"), "b": _follows("a"), "a": PLUG_OFF, "x": PLUG_OFF, "y": _follows("gone")}
    order = follow_order(rules)
    assert sorted(order) == sorted(rules)
    assert order.index("a") < order.index("b") < order.index("c")


def test_the_order_survives_loops_and_long_chains() -> None:
    loop = {"a": _follows("b"), "b": _follows("c"), "c": _follows("a"), "me": _follows("me"), "d": _follows("a")}
    assert sorted(follow_order(loop)) == sorted(loop)
    # Longer than Python lets a function call itself.
    chain = {f"d{n}": _follows(f"d{n + 1}") for n in range(5000)} | {"d5000": PLUG_OFF}
    order = follow_order(chain)
    assert order[0] == "d5000" and order[-1] == "d0" and len(order) == 5001
    assert follow_problem(chain, "d5000", "d0") == "follow_loop"


def test_the_reason_names_the_followed_device() -> None:
    now = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
    answer = {"entity_state": "off", "sun_state": None, "switch_on": False, "local": now, "now": now}
    rule = _follows("pc")
    assert rule_says_off(rule, **answer, track=PowerTrack(), followed_off=(True, "Office PC")) == (
        True,
        "Office PC is off duty",
    )
    assert rule_says_off(rule, **answer, track=PowerTrack(), followed_off=(False, "Office PC")) == (False, "")
    assert rule_says_off(rule, **answer, track=PowerTrack()) == (False, "")
    # As a second reason the name keeps its capital; other reasons lose theirs.
    both = {**PLUG_OFF, "join": "and", "second": rule}
    assert combine(both, [(True, "Its plug is off (switch.plug)"), (True, "Office PC is off duty")]) == (
        True,
        "Its plug is off (switch.plug) and Office PC is off duty",
    )
    other = {**rule, "join": "and", "second": PLUG_OFF}
    assert combine(other, [(True, "Office PC is off duty"), (True, "Its plug is off (switch.plug)")]) == (
        True,
        "Office PC is off duty and its plug is off (switch.plug)",
    )


# ---------------------------------------------------------------------- with real entries


async def _pc_and_monitor(hass: HomeAssistant, plug: str = "on", **monitor_rule: Any):
    """An office PC on a plug, and a monitor on its own integration entry that follows the PC."""
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    pc = await add_fake_entry(hass, ["office_pc"])
    monitor = await add_fake_entry(hass, ["desk_monitor"])
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    # The follower is first in the options: the order of evaluation must not depend on that.
    od = await add_off_duty(hass, {monitor_id: _follows(pc_id, **monitor_rule), pc_id: PLUG_OFF})
    return pc, monitor, od


async def test_the_follower_is_off_duty_with_the_other_and_wakes_after_its_own_boot_delay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, boot_delay=10)
    assert monitor.state is ConfigEntryState.LOADED

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    # One pass is enough for both.
    assert pc.state is ConfigEntryState.NOT_LOADED
    assert monitor.state is ConfigEntryState.NOT_LOADED
    sensor = hass.states.get("binary_sensor.off_duty_desk_monitor")
    assert sensor.state == "on"
    assert sensor.attributes["reason"] == "Office Pc is off duty"
    assert sensor.attributes["rule"] == "follows"
    assert sensor.attributes["unloaded"] is True

    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    # The PC is waking up (its boot delay runs): for the monitor it is on duty already.
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").state == "off"
    assert monitor.state is ConfigEntryState.NOT_LOADED
    freezer.tick(timedelta(seconds=11))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert monitor.state is ConfigEntryState.LOADED
    assert pc.state is ConfigEntryState.NOT_LOADED
    freezer.tick(timedelta(seconds=50))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert pc.state is ConfigEntryState.LOADED
    log = [(line["name"], line["action"], line["reason"]) for line in od.runtime_data.log]
    assert ("Desk Monitor", "off_duty", "Office Pc is off duty") in log
    assert ("Desk Monitor", "on_duty", "Rule no longer applies") in log


async def test_a_chain_settles_in_one_pass(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    entries = [await add_fake_entry(hass, [key]) for key in ("pc", "monitor", "speakers", "lamp")]
    pc, monitor, speakers, lamp = (device_id(hass, key) for key in ("pc", "monitor", "speakers", "lamp"))
    od = await add_off_duty(
        hass, {lamp: _follows(speakers), speakers: _follows(monitor), monitor: _follows(pc), pc: PLUG_OFF}
    )
    manager = od.runtime_data
    # Home Assistant is running, so setting up evaluated once already.
    await hass.async_block_till_done()
    assert all(entry.state is ConfigEntryState.NOT_LOADED for entry in entries)

    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert [state.off_duty for state in manager.devices.values()] == [False] * 4
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert [state.off_duty for state in manager.devices.values()] == [True] * 4
    assert manager.devices[lamp].reason == "Speakers is off duty"


@pytest.mark.parametrize("how", ["by_hand", "holiday"])
async def test_it_follows_whatever_the_reason(hass: HomeAssistant, how: str) -> None:
    pc, monitor, od = await _pc_and_monitor(hass)
    pc_id = device_id(hass, "office_pc")
    if how == "by_hand":
        await hass.services.async_call(DOMAIN, "set", {"device_id": [pc_id]}, blocking=True)
    else:
        await hass.services.async_call(DOMAIN, "start_holiday", {"device_id": [pc_id]}, blocking=True)
    await hass.async_block_till_done()
    assert monitor.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").attributes["reason"] == "Office Pc is off duty"

    if how == "by_hand":
        await hass.services.async_call(DOMAIN, "clear", {"device_id": [pc_id]}, blocking=True)
    else:
        await hass.services.async_call(DOMAIN, "end_holiday", {}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").state == "off"


async def test_waking_the_followed_device_wakes_the_follower(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, plug="off")
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.NOT_LOADED
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [device_id(hass, "office_pc")]}, blocking=True)
    await hass.async_block_till_done()
    assert pc.state is ConfigEntryState.LOADED  # a wake by hand skips the delay of the device that was woken
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").state == "off"
    assert monitor.state is ConfigEntryState.NOT_LOADED  # the follower still has its own
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert monitor.state is ConfigEntryState.LOADED


async def test_waking_the_follower_holds_until_the_other_changes(hass: HomeAssistant) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, plug="off")
    await evaluate(hass, od)
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [device_id(hass, "desk_monitor")]}, blocking=True)
    await hass.async_block_till_done()
    assert monitor.state is ConfigEntryState.LOADED
    assert pc.state is ConfigEntryState.NOT_LOADED
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.LOADED

    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.NOT_LOADED


async def test_a_second_condition_can_follow(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.desk", "on")
    await add_fake_entry(hass, ["office_pc"])
    monitor = await add_fake_entry(hass, ["desk_monitor"])
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    rule = {"rule": "plug_off", "entity": "switch.desk", "join": "and", "second": _follows(pc_id)}
    od = await add_off_duty(hass, {monitor_id: rule, pc_id: PLUG_OFF})
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.LOADED
    hass.states.async_set("switch.desk", "off")
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.NOT_LOADED
    reason = hass.states.get("binary_sensor.off_duty_desk_monitor").attributes["reason"]
    assert reason == "Its plug is off (switch.desk) and Office Pc is off duty"


# ---------------------------------------------------------------------- rules that cannot work


async def test_a_loop_in_stored_rules_leaves_both_on_duty(hass: HomeAssistant) -> None:
    """Saving refuses a loop. One that is in the options anyway must not hang, and must not hold itself up."""
    install_fake(hass)
    a_entry = await add_fake_entry(hass, ["a"])
    b_entry = await add_fake_entry(hass, ["b"])
    c_entry = await add_fake_entry(hass, ["c"])
    a, b, c = (device_id(hass, key) for key in "abc")
    od = await add_off_duty(hass, {a: _follows(b), b: _follows(a), c: _follows(c)})
    manager = od.runtime_data
    await evaluate(hass, od)
    assert {s.problem for s in manager.devices.values()} == {"follow_loop", "follow_self"}
    assert [s.off_duty for s in manager.devices.values()] == [False, False, False]

    # Both off duty by hand: without the check each would keep the other off duty for ever.
    await manager.async_set([a, b, c], None, False)
    await hass.async_block_till_done()
    assert a_entry.state is b_entry.state is c_entry.state is ConfigEntryState.NOT_LOADED
    await manager.async_clear([a, b, c])
    await evaluate(hass, od)
    assert [s.off_duty for s in manager.devices.values()] == [False, False, False]
    assert [d["problem"] for d in manager.snapshot()["devices"]] == ["follow_loop", "follow_loop", "follow_self"]


async def test_the_follower_goes_back_on_duty_when_the_other_is_not_watched_any_more(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, plug="off")
    monitor_id = device_id(hass, "desk_monitor")
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.NOT_LOADED

    devices = {monitor_id: od.options["devices"][monitor_id]}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": devices})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    manager = od.runtime_data
    state = manager.devices[monitor_id]
    assert (state.off_duty, state.problem) == (False, "follow_gone")
    assert manager.snapshot()["devices"][0]["problem"] == "follow_gone"
    assert [line["reason"] for line in manager.log if line["action"] == "on_duty"] == ["Its rule no longer works"]
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert monitor.state is ConfigEntryState.LOADED
    assert pc.state is ConfigEntryState.LOADED  # no longer watched


async def test_the_followed_device_is_removed_from_home_assistant(hass: HomeAssistant) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, plug="off")
    await evaluate(hass, od)
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").state == "on"
    dr.async_get(hass).async_remove_device(device_id(hass, "office_pc"))
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[device_id(hass, "desk_monitor")]
    assert (state.off_duty, state.problem) == (False, "follow_gone")


async def test_the_followed_device_becomes_must_stay_on(hass: HomeAssistant) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, plug="off")
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    await evaluate(hass, od)
    devices = {**od.options["devices"], pc_id: {"rule": "must_stay_on"}}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": devices})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[monitor_id]
    assert (state.off_duty, state.problem) == (False, "follow_must_stay_on")


async def test_a_broken_rule_with_a_second_condition_still_uses_that_one(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    monitor = await add_fake_entry(hass, ["desk_monitor"])
    monitor_id = device_id(hass, "desk_monitor")
    od = await add_off_duty(hass, {monitor_id: {**_follows("gone"), "join": "or", "second": PLUG_OFF}})
    await evaluate(hass, od)
    state = od.runtime_data.devices[monitor_id]
    assert (state.off_duty, state.problem) == (True, "follow_gone")
    assert monitor.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- devices that share an integration


@pytest.mark.parametrize("whole", [False, True])
async def test_both_on_the_same_integration(hass: HomeAssistant, freezer: FrozenDateTimeFactory, whole: bool) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    both = await add_fake_entry(hass, ["office_pc", "desk_monitor"])
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    pc_rule = {**PLUG_OFF, "whole_integration": True} if whole else PLUG_OFF
    od = await add_off_duty(hass, {monitor_id: _follows(pc_id), pc_id: pc_rule})
    await evaluate(hass, od)
    assert both.state is ConfigEntryState.LOADED

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    # Every device of the entry is off duty in the same pass, so it is unloaded at once.
    assert both.state is ConfigEntryState.NOT_LOADED
    # The follower's answer does not come from the unloaded integration: it stays off duty.
    await evaluate(hass, od)
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").state == "on"

    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert both.state is ConfigEntryState.LOADED


async def test_a_third_device_without_a_rule_keeps_the_integration_loaded(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    three = await add_fake_entry(hass, ["office_pc", "desk_monitor", "webcam"])
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    od = await add_off_duty(hass, {monitor_id: _follows(pc_id), pc_id: PLUG_OFF})
    await evaluate(hass, od)
    assert three.state is ConfigEntryState.LOADED
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").state == "on"
    assert "marked only" in hass.states.get("binary_sensor.off_duty_desk_monitor").attributes["note"]

    # A follower that includes the others brings the whole integration down with it.
    devices = {monitor_id: _follows(pc_id, whole_integration=True), pc_id: PLUG_OFF}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": devices})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert three.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- reload, names, old data


async def test_a_reload_keeps_the_follower_off_duty_and_logs_nothing(hass: HomeAssistant) -> None:
    pc, monitor, od = await _pc_and_monitor(hass, plug="off")
    await evaluate(hass, od)
    since = hass.states.get("binary_sensor.off_duty_desk_monitor").attributes["since"]
    lines = len(od.runtime_data.log)
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert monitor.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("binary_sensor.off_duty_desk_monitor").attributes["since"] == since
    assert len(od.runtime_data.log) == lines


async def test_the_name_of_the_integration_says_which_device_it_follows(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["office_pc"])
    monitor = await add_fake_entry(hass, ["desk_monitor"])
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    od = await add_off_duty(hass, {monitor_id: _follows(pc_id), pc_id: PLUG_OFF}, show_reason=True)
    await evaluate(hass, od)
    assert monitor.title == "desk_monitor (off duty: follows Office Pc)"


async def test_rules_from_before_this_kind_load_next_to_one(hass: HomeAssistant) -> None:
    """A new kind of rule adds nothing to the others: what a release before it saved is read as it was."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["office_pc"])
    await add_fake_entry(hass, ["desk_monitor"])
    pc_id, monitor_id = device_id(hass, "office_pc"), device_id(hass, "desk_monitor")
    old = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 30}
    od = await add_off_duty(hass, {pc_id: old, monitor_id: _follows(pc_id)})
    await evaluate(hass, od)
    assert od.options["devices"][pc_id] == old
    assert od.runtime_data.devices[pc_id].rule == old
    assert od.runtime_data.devices[monitor_id].off_duty is True


# ---------------------------------------------------------------------- saving


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_saving_refuses_what_cannot_be_followed(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    for key in ("office_pc", "desk_monitor", "speakers", "freezer", "lamp"):
        await add_fake_entry(hass, [key])
    pc, monitor, speakers, freezer, lamp = (
        device_id(hass, key) for key in ("office_pc", "desk_monitor", "speakers", "freezer", "lamp")
    )
    od = await add_off_duty(hass, {pc: PLUG_OFF, freezer: {"rule": "must_stay_on"}})
    client = await hass_ws_client(hass)

    async def save(device: str, rule: dict, **more: Any) -> dict[str, Any]:
        answer = await _call(client, "rule/set", device_id=device, rule=rule, **more)
        await hass.async_block_till_done()
        return answer

    assert (await save(monitor, _follows(pc)))["success"]
    assert (await save(speakers, {**PLUG_OFF, "join": "or", "second": _follows(monitor)}))["success"]
    before = dict(od.options["devices"])

    assert (await save(monitor, _follows(monitor)))["error"]["code"] == "follow_self"
    assert (await save(monitor, _follows(lamp)))["error"]["code"] == "follow_gone"
    assert (await save(monitor, _follows("no such device")))["error"]["code"] == "follow_gone"
    assert (await save(monitor, _follows(freezer)))["error"]["code"] == "follow_must_stay_on"
    # Straight back, and round a chain of three, also as a second condition.
    assert (await save(pc, _follows(monitor)))["error"]["code"] == "follow_loop"
    assert (await save(pc, _follows(speakers)))["error"]["code"] == "follow_loop"
    error = (await save(pc, {**PLUG_OFF, "join": "and", "second": _follows(speakers)}))["error"]
    assert error["code"] == "follow_loop"
    assert error["message"] == "That device follows this one, so the two would wait for each other."
    assert (await save(monitor, {"rule": "follows"}))["error"]["code"] == "invalid_format"
    assert (await save(monitor, {"rule": "follows", "device": ""}))["error"]["code"] == "invalid_format"
    assert od.options["devices"] == before


async def test_one_rule_for_several_devices_cannot_make_a_device_follow_itself(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    for key in ("office_pc", "desk_monitor", "speakers", "lamp"):
        await add_fake_entry(hass, [key])
    pc, monitor, speakers, lamp = (device_id(hass, key) for key in ("office_pc", "desk_monitor", "speakers", "lamp"))
    od = await add_off_duty(hass, {pc: PLUG_OFF, lamp: _follows(pc)})
    client = await hass_ws_client(hass)

    # The followed device is among the others: nothing is saved, and the answer says which one.
    error = (await _call(client, "rule/set", device_id=monitor, rule=_follows(pc), also=[speakers, pc]))["error"]
    assert error["code"] == "follow_self"
    assert error["translation_placeholders"] == {"name": "Office Pc"}
    assert set(od.options["devices"]) == {pc, lamp}
    # One of the others is followed by the device the rule follows.
    error = (await _call(client, "rule/set", device_id=monitor, rule=_follows(lamp), also=[pc]))["error"]
    assert error["code"] == "follow_loop"
    assert error["translation_placeholders"] == {"name": "Office Pc"}
    assert set(od.options["devices"]) == {pc, lamp}

    assert (await _call(client, "rule/set", device_id=monitor, rule=_follows(pc), also=[speakers]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][monitor] == od.options["devices"][speakers] == _follows(pc)


async def test_the_options_flow_offers_only_what_can_be_followed(hass: HomeAssistant) -> None:
    install_fake(hass)
    for key in ("office_pc", "desk_monitor", "freezer"):
        await add_fake_entry(hass, [key])
    pc, monitor, freezer = (device_id(hass, key) for key in ("office_pc", "desk_monitor", "freezer"))
    od = await add_off_duty(hass, {freezer: {"rule": "must_stay_on"}})
    options = hass.config_entries.options

    async def start(device: str) -> dict[str, Any]:
        result = await options.async_init(od.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        return await options.async_configure(result["flow_id"], {"device": device, "rule": "follows"})

    # Only a must-stay-on device is watched: nothing to follow.
    result = await start(monitor)
    assert result["step_id"] == "add_device"
    assert result["errors"] == {"rule": "follow_none"}
    options.async_abort(result["flow_id"])

    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {**od.options["devices"], **{pc: PLUG_OFF}}}
    )
    await hass.async_block_till_done()
    result = await start(monitor)
    assert result["step_id"] == "rule"
    choices = result["data_schema"].schema["device"].config["options"]
    assert [choice["value"] for choice in choices] == [pc]
    result = await options.async_configure(result["flow_id"], {"device": pc, "boot_delay": 20})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert od.options["devices"][monitor] == {"rule": "follows", "device": pc, "boot_delay": 20}

    # The PC cannot follow the monitor back, and there is nothing else.
    result = await start(pc)
    assert result["errors"] == {"rule": "follow_none"}
