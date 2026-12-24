"""A rule may have to hold for some minutes before its device goes off duty (`wait`)."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, EVENT_CHANGED
from custom_components.off_duty.rules import conditions, parts, stored, wait_of
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
WAITS = {**PLUG_OFF, "wait": 1}
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _tv(hass: HomeAssistant, rule: dict = WAITS, plug: str = "on"):
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Let time go by. Nothing is evaluated by hand: Off Duty's own timers have to do it."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


# ---------------------------------------------------------------------- the rule itself


def test_the_wait_is_of_the_rule_not_of_a_condition() -> None:
    both = {**WAITS, "join": "and", "second": {"rule": "sun_down"}}
    assert conditions(both) == [PLUG_OFF, {"rule": "sun_down"}]
    assert parts(WAITS) == parts(PLUG_OFF)
    combined = {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"rule": "sun_down"}], "wait": 5}
    # Two conditions are kept the old way, and the wait stays with the rule.
    assert stored(combined) == {**PLUG_OFF, "join": "or", "second": {"rule": "sun_down"}, "wait": 5}
    three = {**combined, "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "away"}]}
    assert stored(three)["wait"] == 5


@pytest.mark.parametrize(
    ("rule", "minutes"),
    [
        (PLUG_OFF, 0),
        (WAITS, 1),
        ({**PLUG_OFF, "wait": 0}, 0),
        ({**PLUG_OFF, "wait": 2.5}, 2.5),
        ({**PLUG_OFF, "wait": "soon"}, 0),
        ({**PLUG_OFF, "wait": -3}, 0),
        # What somebody does on purpose counts at once, whatever is in edited storage.
        ({"rule": "switch", "wait": 5}, 0),
        ({"rule": "manual", "wait": 5}, 0),
        ({"rule": "must_stay_on", "wait": 5}, 0),
    ],
)
def test_how_long_a_rule_waits(rule: dict, minutes: float) -> None:
    assert wait_of(rule) == timedelta(minutes=minutes)


def test_which_rules_can_have_a_wait() -> None:
    assert RULE_SCHEMA({**PLUG_OFF, "wait": "3"}) == {**PLUG_OFF, "wait": 3.0}
    assert RULE_SCHEMA({**PLUG_OFF, "wait": 120, "boot_delay": 5})["wait"] == 120
    three = {"rule": "combined", "join": "and", "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "away"}]}
    assert RULE_SCHEMA({**three, "wait": 10})["wait"] == 10
    assert GROUP_RULE_SCHEMA({**PLUG_OFF, "wait": 10})["wait"] == 10
    assert GROUP_RULE_SCHEMA({**three, "wait": 10})["wait"] == 10
    for refused in (
        {**PLUG_OFF, "wait": 121},
        {**PLUG_OFF, "wait": -1},
        {**PLUG_OFF, "wait": "soon"},
        {"rule": "manual", "wait": 3},
        {"rule": "switch", "wait": 3},
        {"rule": "switch", "join": "or", "second": PLUG_OFF, "wait": 3},
        {"rule": "must_stay_on", "wait": 3},
    ):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(refused)


# ---------------------------------------------------------------------- waiting


async def test_a_short_dip_unloads_nothing_and_logs_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    events = async_capture_events(hass, EVENT_CHANGED)
    started = datetime.now(UTC)

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert (state.off_duty, state.unloaded) == (False, False)
    assert tv.state is ConfigEntryState.LOADED
    assert hass.states.get(OFF_DUTY).state == "off"
    shown = _shown(od, state.device_id)
    assert shown["off_duty"] is False
    assert shown["waiting_reason"] == "Its plug is off (switch.plug)"
    assert datetime.fromisoformat(shown["waiting_until"]) - datetime.fromisoformat(shown["held_since"]) == timedelta(
        minutes=1
    )
    assert datetime.fromisoformat(shown["held_since"]) >= started

    await _pass(hass, freezer, 20)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _pass(hass, freezer, 300)
    assert tv.state is ConfigEntryState.LOADED
    assert not state.off_duty and state.held_since is None and state.waiting_until is None
    shown = _shown(od, state.device_id)
    assert (shown["waiting_until"], shown["held_since"], shown["waiting_reason"]) == (None, None, "")
    assert od.runtime_data.log == [] and events == []
    assert not od.runtime_data._wait_timers


async def test_the_timer_unloads_at_the_end_of_the_wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    # A tick takes 15 s: without a timer of its own, a wait of 1 min would end after up to 1 min 15 s.
    await _pass(hass, freezer, 7)
    hass.states.async_set("switch.plug", "off")
    await hass.async_block_till_done()
    assert state.waiting_until is not None
    await _pass(hass, freezer, 58)
    assert tv.state is ConfigEntryState.LOADED and not state.off_duty
    await _pass(hass, freezer, 3)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert state.off_duty and state.reason == "Its plug is off (switch.plug)"
    assert state.waiting_until is None and _shown(od, state.device_id)["waiting_until"] is None
    assert hass.states.get(OFF_DUTY).state == "on"
    assert [line["action"] for line in od.runtime_data.log] == ["off_duty", "unloaded"]
    # Off duty since the wait ended, not since the plug went off.
    assert state.since - state.held_since >= timedelta(minutes=1)


async def test_a_break_starts_the_count_again(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 50)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _pass(hass, freezer, 2)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 50)
    assert tv.state is ConfigEntryState.LOADED and not state.off_duty
    await _pass(hass, freezer, 15)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_an_unavailable_plug_does_not_break_the_count(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 30)
    hass.states.async_set("switch.plug", "unavailable")
    await evaluate(hass, od)
    await _pass(hass, freezer, 35)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_back_on_duty_is_not_delayed_by_the_wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**WAITS, "boot_delay": 0})
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 61)
    assert tv.state is ConfigEntryState.NOT_LOADED
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not state.off_duty
    await _pass(hass, freezer, 2)
    assert tv.state is ConfigEntryState.LOADED


async def test_an_integration_that_is_still_unloaded_does_not_wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Off again during the boot delay: there is nothing to unload, so nothing to protect."""
    tv, od, state = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 61)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not state.off_duty and state.unloaded
    await _pass(hass, freezer, 10)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert state.off_duty and state.waiting_until is None
    await _pass(hass, freezer, 120)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert [line["action"] for line in od.runtime_data.log].count("set_up") == 0


async def test_a_wait_comes_after_the_minutes_of_a_condition(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set("sensor.watts", "80", {"unit_of_measurement": "W"})
    power = {"rule": "plug_power", "entity": "sensor.watts", "watts": 3, "minutes": 2, "wait": 1}
    tv, od, state = await _tv(hass, power)
    hass.states.async_set("sensor.watts", "1", {"unit_of_measurement": "W"})
    await evaluate(hass, od)
    await _pass(hass, freezer, 115)
    assert state.waiting_until is None and not state.off_duty
    await _pass(hass, freezer, 20)
    assert state.waiting_until is not None and not state.off_duty
    await _pass(hass, freezer, 62)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


async def test_a_rule_of_several_conditions_waits_as_a_whole(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set("input_boolean.away", "off")
    both = {**WAITS, "join": "and", "second": {"rule": "entity", "entity": "input_boolean.away", "state": "on"}}
    tv, od, state = await _tv(hass, both, plug="off")
    await _pass(hass, freezer, 300)
    # One condition alone starts nothing.
    assert state.held_since is None and not state.off_duty
    hass.states.async_set("input_boolean.away", "on")
    await evaluate(hass, od)
    assert state.waiting_reason == "Its plug is off (switch.plug) and input_boolean.away is on"
    await _pass(hass, freezer, 61)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- at once


async def test_now_ends_the_wait(hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**PLUG_OFF, "wait": 30})
    client = await hass_ws_client(hass)
    # Nothing to skip: nothing happens.
    assert (await _call(client, "wait/skip", device_id=state.device_id))["success"]
    assert (await _call(client, "wait/skip", device_id="gone"))["success"]
    assert not state.off_duty and state.held_since is None

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 30)
    assert (await _call(client, "wait/skip", device_id=state.device_id))["success"]
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    assert not od.runtime_data._wait_timers

    # The next time it waits again.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _pass(hass, freezer, 61)
    assert tv.state is ConfigEntryState.LOADED
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert not state.off_duty and state.waiting_until is not None


async def test_now_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "wait/skip", device_id="x"))["error"]["code"] == "unauthorized"


async def test_by_hand_and_holiday_do_not_wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED

    await hass.services.async_call(DOMAIN, "clear", {"device_id": [state.device_id]}, blocking=True)
    await _pass(hass, freezer, 61)
    assert tv.state is ConfigEntryState.LOADED
    await od.runtime_data.async_start_holiday([state.device_id], None)
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


async def test_by_hand_ends_into_a_rule_that_holds_without_a_gap(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Off duty already when what was set by hand ends: the device does not come on duty to wait."""
    tv, od, state = await _tv(hass, {**PLUG_OFF, "wait": 30})
    await od.runtime_data.async_set([state.device_id], None, False)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 60)
    await od.runtime_data.async_clear([state.device_id])
    await hass.async_block_till_done()
    assert state.off_duty and state.reason == "Its plug is off (switch.plug)"
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert [line["action"] for line in od.runtime_data.log] == ["off_duty", "unloaded"]


async def test_wake_holds_against_a_rule_that_is_waiting(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await od.runtime_data.async_wake([state.device_id])
    await _pass(hass, freezer, 120)
    assert state.woken and not state.off_duty and state.waiting_until is None
    assert tv.state is ConfigEntryState.LOADED
    # Until the rule next changes: then it waits as ever.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert not state.woken and state.waiting_until is not None
    await _pass(hass, freezer, 61)
    assert tv.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- other devices


async def test_a_follower_waits_for_the_real_state_and_then_its_own_wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    hass.states.async_set("switch.plug", "on")
    tv_entry = await add_fake_entry(hass, ["lounge_tv"])
    cam_entry = await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    od = await add_off_duty(hass, {cam: {"rule": "follows", "device": tv, "wait": 2}, tv: WAITS})
    await evaluate(hass, od)
    devices = od.runtime_data.devices

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    # While the TV waits it is on duty, so the camera has nothing to follow yet.
    assert devices[tv].waiting_until and devices[cam].held_since is None
    await _pass(hass, freezer, 61)
    assert devices[tv].off_duty and tv_entry.state is ConfigEntryState.NOT_LOADED
    assert devices[cam].waiting_until and cam_entry.state is ConfigEntryState.LOADED
    assert devices[cam].waiting_reason == "Lounge Tv is off duty"
    await _pass(hass, freezer, 121)
    assert devices[cam].off_duty and cam_entry.state is ConfigEntryState.NOT_LOADED


async def test_an_integration_is_only_unloaded_when_every_device_has_waited(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hub = await add_fake_entry(hass, ["lounge_tv", "kitchen_tv"])
    lounge, kitchen = device_id(hass, "lounge_tv"), device_id(hass, "kitchen_tv")
    od = await add_off_duty(hass, {lounge: PLUG_OFF, kitchen: {**PLUG_OFF, "wait": 2}})
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert devices[lounge].off_duty and not devices[kitchen].off_duty
    assert hub.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 121)
    assert devices[kitchen].off_duty and hub.state is ConfigEntryState.NOT_LOADED


async def test_devices_it_includes_wait_with_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    printer = await add_fake_entry(hass, ["printer", "spool"])
    od = await add_off_duty(hass, {device_id(hass, "printer"): {**WAITS, "whole_integration": True}})
    await evaluate(hass, od)
    assert printer.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 61)
    assert printer.state is ConfigEntryState.NOT_LOADED


async def test_a_label_rule_waits_for_each_of_its_devices(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    from homeassistant.helpers import device_registry as dr

    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(dev, labels={label})
    od = await add_off_duty(hass, {}, groups=[{"label": label, **WAITS}])
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].waiting_until and tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 61)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_no_alert_that_it_did_not_come_back_while_its_rule_holds_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, {**PLUG_OFF, "wait": 60, "boot_delay": 0})
    await od.runtime_data.async_set([state.device_id], None, False)
    # It does not start: its integration is set up, and keeps trying.
    hass.data["fake_tv_fail"] = True
    await od.runtime_data.async_clear([state.device_id])
    await _pass(hass, freezer, 2)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    assert state.expected_since is not None and not state.unloaded
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert state.waiting_until and state.expected_since is None
    await _pass(hass, freezer, 30 * 60)
    assert not state.not_back and not state.off_duty
    await _pass(hass, freezer, 31 * 60)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- reload, restart, old data


async def test_the_count_goes_on_through_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    held = state.held_since
    await _pass(hass, freezer, 30)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await evaluate(hass, od)
    assert state.held_since == held and state.waiting_until == held + timedelta(minutes=1)
    assert tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 31)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    assert [line["action"] for line in od.runtime_data.log] == ["off_duty", "unloaded"]


async def test_a_longer_wait_saved_in_the_middle_counts_from_the_same_moment(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    client = await hass_ws_client(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    held = state.held_since
    await _pass(hass, freezer, 30)
    assert (await _call(client, "rule/set", device_id=state.device_id, rule={**PLUG_OFF, "wait": 2}))["success"]
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await evaluate(hass, od)
    assert state.waiting_until == held + timedelta(minutes=2)
    # Another rule is another count.
    other = {"rule": "entity", "entity": "switch.plug", "state": "off", "wait": 2}
    assert (await _call(client, "rule/set", device_id=state.device_id, rule=other))["success"]
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await evaluate(hass, od)
    assert state.held_since > held


def _stored(dev: str, state: dict[str, Any]) -> dict[str, Any]:
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: state}}}


async def test_the_time_waited_before_a_restart_counts(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = {**PLUG_OFF, "wait": 5}
    held = datetime.now(UTC) - timedelta(minutes=4)
    hass_storage["off_duty"] = _stored(
        dev,
        {
            "rule": rule,
            "off_duty": False,
            "reason": "",
            "since": None,
            "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
            "held_since": held.isoformat(),
        },
    )
    # The plug is not there yet while Home Assistant starts: the last answer stands.
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: rule})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    assert state.held_since == held and state.waiting_until == held + timedelta(minutes=5)
    hass.states.async_set("switch.plug", "off")
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await hass.async_block_till_done()
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 61)
    assert state.off_duty, "4 minutes before the restart and 1 after it"
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_a_rule_that_stopped_holding_during_a_restart_counts_again(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = {**PLUG_OFF, "wait": 5}
    hass_storage["off_duty"] = _stored(
        dev,
        {
            "rule": rule,
            "off_duty": False,
            "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
            "held_since": (datetime.now(UTC) - timedelta(minutes=4)).isoformat(),
        },
    )
    hass.states.async_set("switch.plug", "on")
    od = await add_off_duty(hass, {dev: rule})
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].held_since is None


async def test_a_store_from_before_the_wait_loads_and_unloads_nothing_twice(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Written by a version without waits, and then the rule of a device that is off duty gets one."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    since = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    hass_storage["off_duty"] = _stored(
        dev,
        {
            "rule": PLUG_OFF,
            "off_duty": True,
            "reason": "Its plug is off (switch.plug)",
            "since": since,
            "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
        },
    )
    od = await add_off_duty(hass, {dev: {**PLUG_OFF, "wait": 30}})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert state.off_duty and state.since.isoformat() == since and state.waiting_until is None
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert [line["action"] for line in od.runtime_data.log] == ["unloaded"]
    assert "held_since" in od.runtime_data._data()["states"][dev]


# ---------------------------------------------------------------------- saving


async def test_other_devices_get_the_wait_too(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    od = await add_off_duty(hass, {cam: {**PLUG_OFF, "boot_delay": 5, "wait": 9}})
    client = await hass_ws_client(hass)
    rule = {"rule": "dates", "start": "10-01", "end": "05-01", "wait": 3, "boot_delay": 300}
    assert (await _call(client, "rule/set", device_id=tv, rule=rule, also=[cam]))["success"]
    await hass.async_block_till_done()
    # The wait is part of when a device is off duty, so it is copied. The boot delay is each device's own.
    assert od.options["devices"][cam] == {"rule": "dates", "start": "10-01", "end": "05-01", "wait": 3, "boot_delay": 5}
    # Saved without one: the copy has none either.
    plain = {"rule": "dates", "start": "10-01", "end": "05-01"}
    assert (await _call(client, "rule/set", device_id=tv, rule=plain, also=[cam]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][cam] == {**plain, "boot_delay": 5}


async def test_the_options_flow_asks_for_the_wait(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "lounge_tv")
    options = hass.config_entries.options

    for kind, asked in (("manual", False), ("switch", False), ("must_stay_on", False), ("plug_off", True)):
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": dev, "rule": kind})
        assert ("wait" in result["data_schema"].schema) is asked, kind
    result = await options.async_configure(result["flow_id"], {"entity": "switch.plug", "wait": 3})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == {**PLUG_OFF, "wait": 3.0}

    # Left at 0 or empty: nothing is saved, as before.
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": dev, "rule": "plug_off"})
    result = await options.async_configure(result["flow_id"], {"entity": "switch.plug", "wait": 0})
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == PLUG_OFF
