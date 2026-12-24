"""A rule with "Only mark it": the device is marked off duty, and its integration is never unloaded for it."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.off_duty.const import DOMAIN, EVENT_CHANGED

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
MARKED = {**PLUG_OFF, "mark_only": True}
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"
NOTE = "Marked only, integration stays loaded"
NOT_LOADED, LOADED = ConfigEntryState.NOT_LOADED, ConfigEntryState.LOADED


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _tv(hass: HomeAssistant, rule: dict = MARKED, plug: str = "off", **options: Any):
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, **options)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    await evaluate(hass, od)


def _log(od: Any) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in od.runtime_data.log]


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


# ---------------------------------------------------------------------- marked, not unloaded


async def test_the_device_is_marked_and_its_integration_stays_loaded(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): MARKED})
    await evaluate(hass, od)
    state = od.runtime_data.devices[device_id(hass, "lounge_tv")]
    events = async_capture_events(hass, EVENT_CHANGED)
    assert hass.states.get(OFF_DUTY).state == "off"
    assert hass.states.get(OFF_DUTY).attributes["note"] is None

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert tv.state is LOADED
    sensor = hass.states.get(OFF_DUTY)
    assert sensor.state == "on"
    assert sensor.attributes["reason"] == "Its plug is off (switch.plug)"
    assert sensor.attributes["since"] is not None
    assert sensor.attributes["rule"] == "plug_off"
    # What tells marked from unloaded.
    assert sensor.attributes["unloaded"] is False and sensor.attributes["note"] == NOTE
    assert [(e.data["off_duty"], e.data["reason"]) for e in events] == [(True, "Its plug is off (switch.plug)")]
    assert _log(od)[-1] == ("off_duty", "Its plug is off (switch.plug)")
    shown = _shown(od, state.device_id)
    assert shown["off_duty"] is True and shown["unloaded"] is False and shown["note"] == NOTE
    assert hass.states.get("sensor.off_duty_devices_off_duty").state == "1"

    # Back at once: there is no boot delay, because nothing was unloaded.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert tv.state is LOADED
    assert hass.states.get(OFF_DUTY).state == "off"
    assert hass.states.get(OFF_DUTY).attributes["note"] is None
    assert _shown(od, state.device_id)["setup_at"] is None
    assert [action for action, _ in _log(od)][-2:] == ["off_duty", "on_duty"]
    assert "unloaded" not in [action for action, _ in _log(od)]


async def test_no_alert_and_no_tries_when_it_does_not_come_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, not_back_minutes=1)
    assert state.off_duty and tv.state is LOADED
    # The device is really off: its entity says so.
    hass.states.async_set("sensor.lounge_tv", STATE_UNAVAILABLE)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not state.off_duty and state.expected_since is None
    for _ in range(10):
        await _later(hass, freezer, od, 60)
    assert not state.not_back and state.tries == 0 and state.try_at is None
    assert state.boot_from is None and state.starts == []
    assert "not_back" not in [action for action, _ in _log(od)]
    assert hass.states.get(OFF_DUTY).attributes["not_back"] is False


async def test_the_wait_counts_before_it_is_marked(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**MARKED, "wait": 2}, plug="on")
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert not state.off_duty and state.waiting_until is not None
    await _later(hass, freezer, od, 121)
    assert state.off_duty and state.note == NOTE and tv.state is LOADED


async def test_a_trial_wins_and_made_real_it_is_marked_only(hass: HomeAssistant, hass_ws_client: Any) -> None:
    until = (dt_util.utcnow() + timedelta(days=3)).isoformat()
    tv, od, state = await _tv(hass, {**MARKED, "trial_until": until})
    assert not state.off_duty and state.trial.start is not None and tv.state is LOADED
    assert hass.states.get(OFF_DUTY).state == "off"

    client = await hass_ws_client(hass)
    assert (await _call(client, "trial/end", device_id=state.device_id))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.options["devices"][state.device_id] == MARKED
    assert od.runtime_data.devices[state.device_id].off_duty and tv.state is LOADED


async def test_the_setting_is_not_part_of_a_condition(hass: HomeAssistant) -> None:
    from custom_components.off_duty.rules import conditions, parts

    assert conditions(MARKED) == [PLUG_OFF]
    assert parts(MARKED) == parts(PLUG_OFF)


async def test_a_pause_puts_it_on_duty_like_the_others(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    await hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await hass.async_block_till_done()
    assert not state.off_duty and state.paused_off and tv.state is LOADED
    assert hass.states.get(OFF_DUTY).state == "off"
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await hass.async_block_till_done()
    assert state.off_duty and state.note == NOTE and tv.state is LOADED


async def test_the_reason_is_never_put_in_the_name(hass: HomeAssistant) -> None:
    tv, _, state = await _tv(hass, show_reason=True)
    assert state.off_duty and tv.title == "lounge_tv"


# ---------------------------------------------------------------------- by hand, holiday, switch


async def test_set_by_hand_on_a_mark_only_rule_only_marks(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, {"rule": "manual", "mark_only": True})
    assert not state.off_duty
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert tv.state is LOADED
    sensor = hass.states.get(OFF_DUTY)
    assert sensor.state == "on" and sensor.attributes["reason"] == "Set by hand"
    assert sensor.attributes["note"] == NOTE
    await hass.services.async_call(DOMAIN, "clear", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(OFF_DUTY).state == "off" and tv.state is LOADED


async def test_a_holiday_on_a_mark_only_rule_only_marks(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="on")
    await hass.services.async_call(DOMAIN, "start_holiday", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert tv.state is LOADED
    sensor = hass.states.get(OFF_DUTY)
    assert sensor.state == "on" and sensor.attributes["reason"] == "On holiday"
    assert sensor.attributes["note"] == NOTE
    await hass.services.async_call(DOMAIN, "end_holiday", {}, blocking=True)
    await hass.async_block_till_done()
    assert hass.states.get(OFF_DUTY).state == "off" and tv.state is LOADED


async def test_a_rule_with_a_switch_can_be_mark_only(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, {"rule": "switch", "mark_only": True})
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.off_duty_lounge_tv"}, blocking=True)
    await hass.async_block_till_done()
    assert state.off_duty and state.note == NOTE and tv.state is LOADED


# ---------------------------------------------------------------------- an integration with more devices


async def test_it_keeps_a_shared_integration_loaded(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    both = await add_fake_entry(hass, ["lounge_tv", "kitchen_tv"])
    lounge, kitchen = device_id(hass, "lounge_tv"), device_id(hass, "kitchen_tv")
    od = await add_off_duty(hass, {lounge: MARKED, kitchen: PLUG_OFF})
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert devices[lounge].off_duty and devices[kitchen].off_duty
    assert both.state is LOADED
    assert devices[lounge].note == NOTE
    # The other one is marked too, as when the first one is on duty.
    assert devices[kitchen].note == "Kept loaded for another device: marked only"
    assert not devices[kitchen].unloaded
    assert hass.states.get("binary_sensor.off_duty_kitchen_tv").state == "on"

    # Without the setting both are off duty for real.
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {lounge: PLUG_OFF, kitchen: PLUG_OFF}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert both.state is NOT_LOADED


async def test_a_sibling_that_includes_the_whole_integration_does_not_unload_it(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.other", "on")
    printer = await add_fake_entry(hass, ["lounge_tv", "filament_unit", "spool"])
    tv, unit = device_id(hass, "lounge_tv"), device_id(hass, "filament_unit")
    whole = {**PLUG_OFF, "boot_delay": 0, "whole_integration": True}
    # The unit's own rule counts: it is on duty, so the integration stays loaded.
    od = await add_off_duty(hass, {tv: whole, unit: {"rule": "plug_off", "entity": "switch.other", "mark_only": True}})
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert devices[tv].off_duty and not devices[unit].off_duty
    assert printer.state is LOADED
    assert devices[tv].note == "Shares its integration with other devices: marked only"

    # Off duty as well: still loaded, because the unit is only marked.
    hass.states.async_set("switch.other", "off")
    await evaluate(hass, od)
    assert devices[tv].off_duty and devices[unit].off_duty
    assert printer.state is LOADED
    assert devices[unit].note == NOTE
    assert devices[tv].note == "Kept loaded for another device: marked only"
    # The spool has no rule and still follows the printer, for Shepherd.
    assert hass.states.get(OFF_DUTY).attributes["included_devices"] == [device_id(hass, "spool")]


async def test_mark_only_with_the_whole_integration_marks_and_lists_the_others(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    printer = await add_fake_entry(hass, ["lounge_tv", "spool"])
    tv = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {tv: {**MARKED, "whole_integration": True}})
    await evaluate(hass, od)
    assert printer.state is LOADED
    sensor = hass.states.get(OFF_DUTY)
    assert sensor.state == "on" and sensor.attributes["note"] == NOTE
    assert sensor.attributes["included_devices"] == [device_id(hass, "spool")]


async def test_an_integration_unloaded_before_is_set_up_when_the_rule_becomes_mark_only(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, PLUG_OFF)
    assert tv.state is NOT_LOADED
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: MARKED}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await _later(hass, freezer, od, 61)
    state = od.runtime_data.devices[state.device_id]
    assert tv.state is LOADED
    assert state.off_duty and state.note == NOTE
    # Not a start to learn a boot delay from, and nobody is expected back.
    assert state.starts == [] and state.expected_since is None


# ---------------------------------------------------------------------- labels and rooms


async def test_a_rule_for_a_label_can_be_mark_only(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(device_id(hass, "lounge_tv"), labels={label})
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "group/set", label=label, rule=MARKED))["success"]
    await hass.async_block_till_done()
    assert od.options["groups"] == [{"label": label, **MARKED}]
    await evaluate(hass, od)
    state = od.runtime_data.devices[device_id(hass, "lounge_tv")]
    assert state.off_duty and state.note == NOTE and tv.state is LOADED
    assert hass.states.get(OFF_DUTY).attributes["from"] == f"label:{label}"


# ---------------------------------------------------------------------- saving


async def test_must_stay_on_cannot_be_mark_only(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    dev = device_id(hass, "lounge_tv")
    error = (await _call(client, "rule/set", device_id=dev, rule={"rule": "must_stay_on", "mark_only": True}))["error"]
    assert error["code"] == "invalid_format"
    assert od.options["devices"] == {}


@pytest.mark.parametrize(
    "rule",
    [
        MARKED,
        {"rule": "manual", "mark_only": True},
        {"rule": "switch", "mark_only": True},
        {**MARKED, "join": "and", "second": {"rule": "times", "start": "23:00", "end": "07:00"}},
        {**MARKED, "wait": 5.0, "whole_integration": True},
        {
            "rule": "combined",
            "join": "or",
            "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "times", "start": "23:00", "end": "07:00"}],
            "mark_only": True,
        },
    ],
)
async def test_every_off_on_purpose_rule_can_be_mark_only(hass: HomeAssistant, hass_ws_client: Any, rule: dict) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    dev = device_id(hass, "lounge_tv")
    assert (await _call(client, "rule/set", device_id=dev, rule=rule))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == rule


async def test_a_rule_without_the_tick_is_stored_without_the_key(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    dev = device_id(hass, "lounge_tv")
    assert (await _call(client, "rule/set", device_id=dev, rule={**PLUG_OFF, "mark_only": False}))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == PLUG_OFF


async def test_a_copy_is_mark_only_too_and_a_device_that_was_stays_so(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["kitchen_tv"])
    lounge, kitchen = device_id(hass, "lounge_tv"), device_id(hass, "kitchen_tv")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=lounge, rule=MARKED, also=[kitchen]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {lounge: MARKED, kitchen: MARKED}

    # A rule that unloads, copied to a device that is only marked: that one stays only marked.
    night = {"rule": "times", "start": "23:00", "end": "07:00"}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {kitchen: MARKED}})
    await hass.async_block_till_done()
    assert (await _call(client, "rule/set", device_id=lounge, rule=night, also=[kitchen]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {kitchen: {**night, "mark_only": True}, lounge: night}


async def test_the_options_flow_asks_for_it(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    entry = await add_off_duty(hass, {})
    options = hass.config_entries.options
    dev = device_id(hass, "lounge_tv")
    for rule, asked in (("must_stay_on", False), ("plug_off", True)):
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": dev, "rule": rule})
        assert ("mark_only" in result["data_schema"].schema) is asked
    result = await options.async_configure(result["flow_id"], {"entity": "switch.plug", "mark_only": True})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == MARKED
    await evaluate(hass, entry)
    assert tv.state is LOADED and hass.states.get(OFF_DUTY).state == "on"


# ---------------------------------------------------------------------- data from before


async def test_rules_from_before_unload_as_ever_and_the_setting_survives_a_reload(hass: HomeAssistant) -> None:
    # A rule from before has no such key: it unloads.
    tv, od, state = await _tv(hass, PLUG_OFF)
    assert state.off_duty and tv.state is NOT_LOADED
    assert od.options["devices"][state.device_id] == PLUG_OFF


async def test_a_reload_keeps_it_marked_and_adds_nothing_to_the_log(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    since, lines = state.since, len(od.runtime_data.log)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[state.device_id]
    assert state.off_duty and state.since == since and state.note == NOTE
    assert len(od.runtime_data.log) == lines
    assert tv.state is LOADED and FAKE in hass.config.components
