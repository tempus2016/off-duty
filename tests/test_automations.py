"""Automations a rule switches off while its device is off duty, and on again when it is back.

What is tested here:

- Going off duty switches off the automations of the rule that are on, without stopping a run, and says so
  in the log, the overview and on the binary sensor.
- One that was off already is never switched on by Off Duty.
- Back on duty: switched on only after the integration is set up again, not when the rule ends. A start that
  fails keeps them off until it works, or until somebody wakes the device.
- A device that is only marked gets them back the moment it is on duty.
- One that somebody switches on by hand during the period is left on, is not switched off again in that
  period, and is not switched on by Off Duty after somebody switched it off again.
- An automation that two devices name stays off until both are back.
- A reload and a restart of Home Assistant while they are off: nothing is touched, and they come back later.
- A store from before this loads.
- Home Assistant stopping switches nothing on; disabling or removing Off Duty does.
- Stop watching the device, changing its rule to must stay on, and taking an automation out of the rule
  switch on again; adding one during the period switches it off.
- An automation that was deleted is forgotten quietly.
- A rule on trial, a rule that still waits and a paused Off Duty switch nothing off; a pause switches on again.
- Switching on that fails is logged once and tried again on every pass. One that cannot be switched off is
  not remembered. An error while switching does not stop the rest of Off Duty.
- Saving: only automations that exist and are not disabled, 20 at most, not for must stay on, not copied to
  other devices, also for a label; the options flow; what the editor is offered.
"""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_CALL_SERVICE, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.off_duty.automations import GONE_AFTER, Automations
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.rules import conditions, parts, stored
from custom_components.off_duty.websocket import _copied_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

DONE, CHECK, LIGHTS = "automation.print_done", "automation.nozzle_check", "automation.workshop_lights"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
RULE = {**PLUG_OFF, "automations": [DONE, CHECK, LIGHTS]}
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"
NOT_LOADED, LOADED = ConfigEntryState.NOT_LOADED, ConfigEntryState.LOADED


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _automations(hass: HomeAssistant, **on: bool) -> None:
    """Invented automations, on or off. The first one uses the TV's entity."""
    config = [
        {
            "id": key,
            "alias": key,
            "initial_state": is_on,
            "triggers": [{"trigger": "state", "entity_id": "sensor.lounge_tv" if index == 0 else "sensor.other"}],
            "actions": [],
        }
        for index, (key, is_on) in enumerate(on.items())
    ]
    assert await async_setup_component(hass, "automation", {"automation": config})
    await hass.async_block_till_done()


async def _tv(hass: HomeAssistant, rule: dict = RULE, plug: str = "on", **options: Any):
    """A TV with a rule, and three automations: the last one is off already."""
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    await _automations(hass, print_done=True, nozzle_check=True, workshop_lights=False)
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, **options)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _plug(hass: HomeAssistant, od: Any, value: str) -> None:
    hass.states.async_set("switch.plug", value)
    await evaluate(hass, od)


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    await evaluate(hass, od)


async def _switch(hass: HomeAssistant, entity_id: str, on: bool) -> None:
    await hass.services.async_call("automation", "turn_on" if on else "turn_off", {"entity_id": entity_id})
    await hass.async_block_till_done()


def _are(hass: HomeAssistant) -> list[str]:
    return [hass.states.get(entity_id).state for entity_id in (DONE, CHECK, LIGHTS)]


def _log(od: Any) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in od.runtime_data.log]


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


# ---------------------------------------------------------------------- off duty, and back


async def test_off_duty_switches_off_the_ones_that_are_on(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    assert _are(hass) == ["on", "on", "off"]
    assert _shown(od, state.device_id)["automations_off"] == []
    calls = async_capture_events(hass, EVENT_CALL_SERVICE)

    await _plug(hass, od, "off")
    assert state.off_duty and tv.state is NOT_LOADED
    assert _are(hass) == ["off", "off", "off"]
    # A run that is going on may finish.
    sent = [(c.data["service"], c.data["service_data"]) for c in calls if c.data["domain"] == "automation"]
    assert sent == [
        ("turn_off", {"entity_id": DONE, "stop_actions": False}),
        ("turn_off", {"entity_id": CHECK, "stop_actions": False}),
    ]
    mgr = od.runtime_data
    # Only the two it switched off are remembered, and that is in the store.
    assert mgr.automations.held_by(state.device_id) == [DONE, CHECK]
    assert mgr._data()["automations"] == {
        "periods": {state.device_id: {"seen": [DONE, CHECK, LIGHTS], "held": [DONE, CHECK]}},
        "pending": {},
    }
    assert ("automations_off", f"2 switched off: {DONE}, {CHECK}") in _log(od)
    assert _shown(od, state.device_id)["automations_off"] == [DONE, CHECK]
    assert hass.states.get(OFF_DUTY).attributes["automations_off"] == [DONE, CHECK]


async def test_back_on_duty_they_are_switched_on_after_the_integration_started(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    await _plug(hass, od, "on")
    # The rule ended, the boot delay runs: the entities they use are not there yet.
    assert not state.off_duty and tv.state is NOT_LOADED
    assert _are(hass) == ["off", "off", "off"]
    await _later(hass, freezer, od, 30)
    assert _are(hass) == ["off", "off", "off"]

    await _later(hass, freezer, od, 31)
    assert tv.state is LOADED
    # Exactly the two Off Duty switched off. The third was off before, and stays off.
    assert _are(hass) == ["on", "on", "off"]
    assert od.runtime_data.automations.saved() is None
    assert _log(od)[-1] == ("automations_on", f"2 switched on again: {DONE}, {CHECK}")
    assert _shown(od, state.device_id)["automations_off"] == []
    # And nothing more happens to them.
    await _later(hass, freezer, od, 60)
    assert _are(hass) == ["on", "on", "off"]


async def test_one_that_was_off_already_is_never_switched_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    for _ in range(3):
        await _plug(hass, od, "off")
        assert LIGHTS not in od.runtime_data.automations.remembered
        await _plug(hass, od, "on")
        await _later(hass, freezer, od, 61)
        assert _are(hass) == ["on", "on", "off"]


async def test_a_start_that_fails_keeps_them_off_until_it_works(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    hass.data["fake_tv_fail"] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    for _ in range(5):
        await _later(hass, freezer, od, 60)
        assert _are(hass) == ["off", "off", "off"]
    # Home Assistant tries again, and now it starts.
    hass.data["fake_tv_fail"] = False
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is LOADED and _are(hass) == ["on", "on", "off"]


async def test_after_the_last_try_they_stay_off_until_somebody_wakes_the_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, {**RULE, "tries": 1})
    await _plug(hass, od, "off")
    hass.data["fake_tv_fail"] = "error"
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.SETUP_ERROR and state.tries == 0
    await _later(hass, freezer, od, 600)
    assert _are(hass) == ["off", "off", "off"]
    assert od.runtime_data.automations.held_by(state.device_id) == [DONE, CHECK]

    await od.runtime_data.async_wake([state.device_id])
    await hass.async_block_till_done()
    assert _are(hass) == ["on", "on", "off"]


async def test_a_wake_switches_them_on_at_once(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="off")
    assert _are(hass) == ["off", "off", "off"]
    hass.data["fake_tv_fail"] = True
    await od.runtime_data.async_wake([state.device_id])
    await hass.async_block_till_done()
    # Whatever its integration does: somebody said the device is there.
    assert tv.state is ConfigEntryState.SETUP_RETRY and _are(hass) == ["on", "on", "off"]


async def test_a_device_that_is_only_marked_gets_them_back_at_once(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, {**RULE, "mark_only": True})
    await _plug(hass, od, "off")
    assert state.off_duty and tv.state is LOADED and _are(hass) == ["off", "off", "off"]
    await _plug(hass, od, "on")
    assert _are(hass) == ["on", "on", "off"]


async def test_set_by_hand_switches_them_off_as_well(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await od.runtime_data.async_set([state.device_id], None, False)
    await hass.async_block_till_done()
    assert state.off_duty and _are(hass) == ["off", "off", "off"]
    await od.runtime_data.async_clear([state.device_id])
    await _later(hass, freezer, od, 61)
    assert tv.state is LOADED and _are(hass) == ["on", "on", "off"]


# ---------------------------------------------------------------------- somebody else switches one


async def test_one_switched_on_by_hand_is_left_on_for_the_rest_of_the_period(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    await _switch(hass, DONE, True)
    # Forgotten at once, before the next pass.
    assert od.runtime_data.automations.held_by(state.device_id) == [CHECK]
    for _ in range(4):
        await _later(hass, freezer, od, 15)
    assert _are(hass) == ["on", "off", "off"]

    # The same for one that was off before the period: it is not Off Duty's to switch off now.
    await _switch(hass, LIGHTS, True)
    await _later(hass, freezer, od, 15)
    assert _are(hass) == ["on", "off", "on"]

    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert _are(hass) == ["on", "on", "on"]
    # The next period is a new one.
    await _plug(hass, od, "off")
    assert _are(hass) == ["off", "off", "off"]


async def test_one_switched_on_and_off_again_by_hand_is_not_switched_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    # Both before Off Duty looks again.
    await _switch(hass, DONE, True)
    await _switch(hass, DONE, False)
    await _later(hass, freezer, od, 15)
    assert od.runtime_data.automations.held_by(state.device_id) == [CHECK]
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    # Off is what somebody chose.
    assert _are(hass) == ["off", "on", "off"]


async def test_one_switched_on_while_home_assistant_was_down_is_left_alone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Without the change of its state: the next pass sees that it is on."""
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    memory = od.runtime_data.automations
    with patch.object(Automations, "forget", return_value=False):
        hass.states.async_set(DONE, "on")
        await hass.async_block_till_done()
    assert memory.held_by(state.device_id) == [DONE, CHECK]
    await _later(hass, freezer, od, 15)
    assert memory.held_by(state.device_id) == [CHECK]
    assert hass.states.get(DONE).state == "on"


# ---------------------------------------------------------------------- two devices, one automation


async def _two(hass: HomeAssistant):
    """A TV and a printer, each with its own plug and integration. Both rules name the first automation."""
    install_fake(hass)
    install_fake(hass, "fake_printer")
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("switch.printer_plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    printer = await add_fake_entry(hass, ["printer"], "fake_printer")
    await _automations(hass, print_done=True, nozzle_check=True, workshop_lights=False)
    rules = {
        device_id(hass, "lounge_tv"): {**PLUG_OFF, "automations": [DONE, CHECK]},
        device_id(hass, "printer", "fake_printer"): {
            "rule": "plug_off",
            "entity": "switch.printer_plug",
            "automations": [DONE],
        },
    }
    od = await add_off_duty(hass, rules, boot_delay=0)
    await evaluate(hass, od)
    return tv, printer, od


async def test_a_shared_automation_stays_off_until_both_devices_are_back(hass: HomeAssistant) -> None:
    tv, printer, od = await _two(hass)
    memory = od.runtime_data.automations
    tv_id, printer_id = device_id(hass, "lounge_tv"), device_id(hass, "printer", "fake_printer")

    await _plug(hass, od, "off")
    assert _are(hass) == ["off", "off", "off"]
    hass.states.async_set("switch.printer_plug", "off")
    await evaluate(hass, od)
    # It was off because of the TV: the printer holds it off as well now.
    assert memory.held_by(printer_id) == [DONE] and memory.held_by(tv_id) == [DONE, CHECK]

    await _plug(hass, od, "on")
    await evaluate(hass, od)
    assert tv.state is LOADED and printer.state is NOT_LOADED
    # The TV is back: its own one is on again, the shared one waits for the printer.
    assert _are(hass) == ["off", "on", "off"]
    assert memory.held_by(printer_id) == [DONE] and memory.pending == {}

    hass.states.async_set("switch.printer_plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert printer.state is LOADED and _are(hass) == ["on", "on", "off"]
    assert memory.saved() is None


async def test_a_shared_automation_the_other_way_round(hass: HomeAssistant) -> None:
    tv, printer, od = await _two(hass)
    hass.states.async_set("switch.printer_plug", "off")
    await evaluate(hass, od)
    await _plug(hass, od, "off")
    assert _are(hass) == ["off", "off", "off"]
    # The printer first: the TV still holds the shared one off.
    hass.states.async_set("switch.printer_plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert printer.state is LOADED and _are(hass) == ["off", "off", "off"]
    await _plug(hass, od, "on")
    await evaluate(hass, od)
    assert _are(hass) == ["on", "on", "off"]


# ---------------------------------------------------------------------- reload, restart, removal


async def test_a_reload_while_they_are_off_changes_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, plug="off")
    lines = len(od.runtime_data.log)
    calls = async_capture_events(hass, EVENT_CALL_SERVICE)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    mgr = od.runtime_data
    assert _are(hass) == ["off", "off", "off"] and tv.state is NOT_LOADED
    assert mgr.automations.held_by(state.device_id) == [DONE, CHECK]
    assert len(mgr.log) == lines and not [c for c in calls if c.data["domain"] == "automation"]
    # The new manager knows which ones to switch on.
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert _are(hass) == ["on", "on", "off"]


def _stored(dev: str, off_duty: bool = True, **data: Any) -> dict[str, Any]:
    state = {
        "rule": RULE,
        "off_duty": off_duty,
        "reason": "Its plug is off (switch.plug)" if off_duty else "",
        "since": (dt_util.utcnow() - timedelta(hours=1)).isoformat(),
        "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
        "held_since": (dt_util.utcnow() - timedelta(hours=1)).isoformat(),
    }
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: state}, **data}}


async def _restart(hass: HomeAssistant, hass_storage: dict[str, Any], plug: str, **data: Any):
    """Home Assistant starts with the TV off duty. As every automation, ours come back as they were: off."""
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    await _automations(hass, print_done=False, nozzle_check=False, workshop_lights=False)
    hass_storage["off_duty"] = _stored(dev, **data)
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: RULE})
    await evaluate(hass, od)
    # While Home Assistant starts, nothing is switched.
    assert _are(hass) == ["off", "off", "off"]
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[dev]


async def test_a_restart_while_they_are_off_and_then_back_on_duty(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    await hass.config_entries.async_unload(tv.entry_id)
    await hass.config_entries.async_remove(tv.entry_id)
    memory = {"periods": {dev: {"seen": [DONE, CHECK, LIGHTS], "held": [DONE, CHECK]}}, "pending": {}}
    tv, od, state = await _restart(hass, hass_storage, "off", automations=memory)
    assert state.device_id == dev
    assert state.off_duty and tv.state is NOT_LOADED
    assert _are(hass) == ["off", "off", "off"]
    assert od.runtime_data.automations.held_by(dev) == [DONE, CHECK]
    assert "automations_off" not in [action for action, _ in _log(od)]

    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is LOADED and _are(hass) == ["on", "on", "off"]


async def test_a_store_from_before_loads_and_the_period_goes_on_without_them(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Off duty since before the update, with automations that somebody had off: none of them is Off Duty's."""
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    await hass.config_entries.async_remove(tv.entry_id)
    tv, od, state = await _restart(hass, hass_storage, "off")
    assert state.off_duty and od.runtime_data.automations.held_by(dev) == []
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is LOADED and _are(hass) == ["off", "off", "off"]


@pytest.mark.parametrize("saved", [None, {}, [], "x", {"periods": None, "pending": None}, {"periods": {"d": 1}}])
def test_whatever_the_store_has_is_read_without_an_error(hass: HomeAssistant, saved: Any) -> None:
    memory = Automations(hass)
    memory.restore(saved)
    assert memory.saved() is None and memory.remembered == set()


async def test_home_assistant_stopping_switches_nothing_on(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="off")
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert _are(hass) == ["off", "off", "off"]
    assert od.runtime_data._data()["automations"]["periods"][state.device_id]["held"] == [DONE, CHECK]


@pytest.mark.parametrize("how", ["disable", "remove"])
async def test_off_duty_going_away_switches_them_on_again(
    hass: HomeAssistant, hass_storage: dict[str, Any], how: str
) -> None:
    tv, od, state = await _tv(hass, plug="off")
    assert _are(hass) == ["off", "off", "off"]
    if how == "disable":
        await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    else:
        await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert tv.state is LOADED
    # Only its own two, as ever.
    assert _are(hass) == ["on", "on", "off"]
    if how == "disable":
        assert hass_storage[DOMAIN]["data"]["automations"] is None


async def test_removing_off_duty_leaves_alone_what_somebody_switched_on_or_deleted(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="off")
    await _switch(hass, DONE, True)
    await _switch(hass, DONE, False)
    er.async_get(hass).async_remove(CHECK)
    await hass.async_block_till_done()
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert hass.states.get(DONE).state == "off" and hass.states.get(CHECK) is None


# ---------------------------------------------------------------------- the rule changes


async def test_stop_watching_switches_them_on_again(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="off")
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is LOADED and _are(hass) == ["on", "on", "off"]
    assert od.runtime_data.automations.saved() is None
    # The device has no line of its own any more.
    line = od.runtime_data.log[-1]
    assert (line["device_id"], line["action"]) == (None, "automations_on")


async def test_taking_one_out_of_the_rule_switches_it_on_again(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, od, state = await _tv(hass, plug="off")
    client = await hass_ws_client(hass)
    rule = {**PLUG_OFF, "automations": [CHECK, LIGHTS]}
    assert (await _call(client, "rule/set", device_id=state.device_id, rule=rule))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is NOT_LOADED and od.runtime_data.devices[state.device_id].off_duty
    assert _are(hass) == ["on", "off", "off"]
    assert od.runtime_data.automations.held_by(state.device_id) == [CHECK]

    # And without any, the rest.
    assert (await _call(client, "rule/set", device_id=state.device_id, rule=PLUG_OFF))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.options["devices"][state.device_id] == PLUG_OFF
    assert _are(hass) == ["on", "on", "off"] and od.runtime_data.automations.saved() is None


async def test_adding_one_during_the_period_switches_it_off(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, od, state = await _tv(hass, {**PLUG_OFF, "automations": [DONE]}, plug="off")
    assert _are(hass) == ["off", "on", "off"]
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=state.device_id, rule=RULE))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert _are(hass) == ["off", "off", "off"]
    assert od.runtime_data.automations.held_by(state.device_id) == [DONE, CHECK]


async def test_a_device_that_must_stay_on_from_now_gets_them_back(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, od, state = await _tv(hass, plug="off")
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=state.device_id, rule={"rule": "must_stay_on"}))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert _are(hass) == ["on", "on", "off"]


async def test_a_deleted_automation_is_forgotten_quietly(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, plug="off")
    lines = len(od.runtime_data.log)
    er.async_get(hass).async_remove(DONE)
    await hass.async_block_till_done()
    assert hass.states.get(DONE) is None
    # A reload of the automations takes one away for a moment: not forgotten yet.
    await _later(hass, freezer, od, 15)
    assert od.runtime_data.automations.held_by(state.device_id) == [DONE, CHECK]
    await _later(hass, freezer, od, GONE_AFTER.total_seconds())
    assert od.runtime_data.automations.held_by(state.device_id) == [CHECK]
    assert len(od.runtime_data.log) == lines

    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert hass.states.get(CHECK).state == "on" and od.runtime_data.automations.saved() is None
    # The rule still names it: nothing happens for it in the next period either.
    await _plug(hass, od, "off")
    assert od.runtime_data.automations.held_by(state.device_id) == [CHECK]
    assert "automation_failed" not in [action for action, _ in _log(od)]


async def test_one_deleted_while_it_waits_to_be_switched_on_is_forgotten(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, {**RULE, "mark_only": True}, plug="off")
    er.async_get(hass).async_remove(DONE)
    await _plug(hass, od, "on")
    memory = od.runtime_data.automations
    assert memory.pending == {DONE: state.device_id} and hass.states.get(CHECK).state == "on"
    await _later(hass, freezer, od, GONE_AFTER.total_seconds() + 1)
    assert memory.saved() is None


# ---------------------------------------------------------------------- trial, wait, pause


async def test_a_rule_on_trial_switches_nothing_off(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    until = (dt_util.utcnow() + timedelta(days=3)).isoformat()
    tv, od, state = await _tv(hass, {**RULE, "trial_until": until}, plug="off")
    assert state.trial.start is not None and not state.off_duty
    await _later(hass, freezer, od, 60)
    assert _are(hass) == ["on", "on", "off"] and od.runtime_data.automations.saved() is None


async def test_nothing_is_switched_off_while_the_rule_waits(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, {**RULE, "wait": 2})
    await _plug(hass, od, "off")
    assert state.waiting_until is not None and _are(hass) == ["on", "on", "off"]
    await _later(hass, freezer, od, 121)
    assert state.off_duty and _are(hass) == ["off", "off", "off"]


async def test_a_pause_switches_nothing_off_and_switches_on_what_was_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, plug="off")
    assert _are(hass) == ["off", "off", "off"]
    # The device is as off as before, so its integration may not start: they come back all the same.
    hass.data["fake_tv_fail"] = True
    await od.runtime_data.async_pause(None)
    await hass.async_block_till_done()
    assert state.paused_off and _are(hass) == ["on", "on", "off"]
    await _later(hass, freezer, od, 60)
    assert _are(hass) == ["on", "on", "off"]

    hass.data["fake_tv_fail"] = False
    await od.runtime_data.async_resume()
    await hass.async_block_till_done()
    assert state.off_duty and _are(hass) == ["off", "off", "off"]


async def test_a_device_that_goes_off_during_a_pause_keeps_its_automations(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    await od.runtime_data.async_pause(None)
    await _plug(hass, od, "off")
    assert state.paused_off and _are(hass) == ["on", "on", "off"]


# ---------------------------------------------------------------------- when switching fails


async def test_switching_on_that_fails_is_logged_once_and_tried_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    tv, od, state = await _tv(hass, {**RULE, "mark_only": True}, plug="off")
    entity = "homeassistant.components.automation.AutomationEntity.async_turn_on"
    with patch(entity, side_effect=HomeAssistantError("no")):
        await _plug(hass, od, "on")
        for _ in range(3):
            await _later(hass, freezer, od, 15)
    assert _are(hass) == ["off", "off", "off"]
    failed = [reason for action, reason in _log(od) if action == "automation_failed"]
    assert failed == [f"Could not switch on {DONE} again", f"Could not switch on {CHECK} again"]
    assert "Could not call automation.turn_on" in caplog.text
    # Still remembered, also in the store.
    assert od.runtime_data._data()["automations"]["pending"] == {DONE: state.device_id, CHECK: state.device_id}

    await _later(hass, freezer, od, 15)
    assert _are(hass) == ["on", "on", "off"] and od.runtime_data.automations.saved() is None


async def test_one_that_cannot_be_switched_off_is_not_remembered(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    entity = "homeassistant.components.automation.AutomationEntity.async_turn_off"
    with patch(entity, side_effect=HomeAssistantError("no")):
        await _plug(hass, od, "off")
    assert _are(hass) == ["on", "on", "off"]
    assert od.runtime_data.automations.held_by(state.device_id) == []
    assert ("automation_failed", f"Could not switch off {DONE}") in _log(od)


# ---------------------------------------------------------------------- saving


def test_the_setting_is_not_part_of_a_condition() -> None:
    assert conditions(RULE) == [PLUG_OFF]
    assert parts(RULE) == parts(PLUG_OFF)
    combined = {
        "rule": "combined",
        "join": "and",
        "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "times", "start": "23:00", "end": "07:00"}],
        "automations": [DONE],
    }
    assert stored(combined)["automations"] == [DONE]
    assert stored({**combined, "conditions": [PLUG_OFF]}) == {**PLUG_OFF, "automations": [DONE]}


def test_they_are_not_copied_to_other_devices() -> None:
    assert _copied_rule(RULE, {}) == PLUG_OFF
    # And a device keeps its own.
    assert _copied_rule(RULE, {"rule": "manual", "automations": [LIGHTS]}) == {**PLUG_OFF, "automations": [LIGHTS]}


async def test_saving_for_other_devices_too_does_not_copy_them(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, printer, od = await _two(hass)
    tv_id, printer_id = device_id(hass, "lounge_tv"), device_id(hass, "printer", "fake_printer")
    client = await hass_ws_client(hass)
    rule = {"rule": "sun_down", "automations": [CHECK]}
    assert (await _call(client, "rule/set", device_id=tv_id, rule=rule, also=[printer_id]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {tv_id: rule, printer_id: {"rule": "sun_down", "automations": [DONE]}}


async def test_what_may_be_saved(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, od, state = await _tv(hass, PLUG_OFF)
    client = await hass_ws_client(hass)
    dev = state.device_id

    async def save(rule: dict) -> dict[str, Any]:
        return await _call(client, "rule/set", device_id=dev, rule=rule)

    # Not an automation, the same one twice, more than 20, and never for a device that must stay on.
    for wrong in (["switch.plug"], [DONE, DONE], [f"automation.a{n}" for n in range(21)], "automation.print_done"):
        assert (await save({**PLUG_OFF, "automations": wrong}))["error"]["code"] == "invalid_format"
    assert (await save({"rule": "must_stay_on", "automations": [DONE]}))["error"]["code"] == "invalid_format"

    # One that is not there.
    answer = await save({**PLUG_OFF, "automations": [DONE, "automation.nobody"]})
    assert answer["error"]["code"] == "automation_gone"
    assert answer["error"]["translation_placeholders"] == {"entity": "automation.nobody"}
    # One that is disabled in Home Assistant.
    er.async_get(hass).async_update_entity(CHECK, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    answer = await save({**PLUG_OFF, "automations": [CHECK]})
    assert answer["error"]["code"] == "automation_disabled"
    assert od.options["devices"][dev] == PLUG_OFF

    # An empty list is no list. Every kind of rule but must stay on may have one.
    assert (await save({**PLUG_OFF, "automations": []}))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == PLUG_OFF
    for kind in ({"rule": "manual"}, {"rule": "switch"}, {**PLUG_OFF, "mark_only": True}):
        assert (await save({**kind, "automations": [DONE]}))["success"]
        await hass.async_block_till_done()
        assert od.options["devices"][dev] == {**kind, "automations": [DONE]}


async def test_one_that_was_deleted_since_does_not_stop_a_rule_from_being_changed(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    tv, od, state = await _tv(hass)
    er.async_get(hass).async_remove(DONE)
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    rule = {**RULE, "boot_delay": 30}
    assert (await _call(client, "rule/set", device_id=state.device_id, rule=rule))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][state.device_id] == rule


async def test_a_rule_for_a_label_can_have_them(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    await _automations(hass, print_done=True, nozzle_check=True, workshop_lights=False)
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(device_id(hass, "lounge_tv"), labels={label})
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    answer = await _call(client, "group/set", label=label, rule={**PLUG_OFF, "automations": ["automation.nobody"]})
    assert answer["error"]["code"] == "automation_gone"
    assert (await _call(client, "group/set", label=label, rule=RULE))["success"]
    await hass.async_block_till_done()
    assert od.options["groups"] == [{"label": label, **RULE}]
    await evaluate(hass, od)
    assert tv.state is NOT_LOADED and _are(hass) == ["off", "off", "off"]
    assert od.runtime_data.automations.held_by(device_id(hass, "lounge_tv")) == [DONE, CHECK]


async def test_the_options_flow_asks_for_them(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    await _automations(hass, print_done=True, nozzle_check=True)
    entry = await add_off_duty(hass, {})
    options = hass.config_entries.options
    dev = device_id(hass, "lounge_tv")
    for rule, asked in (("must_stay_on", False), ("plug_off", True)):
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": dev, "rule": rule})
        assert ("automations" in result["data_schema"].schema) is asked
    wrong = {"entity": "switch.plug", "automations": [DONE, "automation.nobody"]}
    result = await options.async_configure(result["flow_id"], wrong)
    assert result["errors"] == {"automations": "automation_gone"}
    result = await options.async_configure(result["flow_id"], {"entity": "switch.plug", "automations": [DONE, CHECK]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == {**PLUG_OFF, "automations": [DONE, CHECK]}


async def test_the_editor_is_offered_every_automation_and_which_ones_use_the_device(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    tv, od, state = await _tv(hass)
    client = await hass_ws_client(hass)
    info = (await _call(client, "device", device_id=state.device_id))["result"]
    assert info["automations"] == [
        {"id": CHECK, "name": "nozzle_check", "related": False},
        {"id": DONE, "name": "print_done", "related": True},
        {"id": LIGHTS, "name": "workshop_lights", "related": False},
    ]


async def test_an_error_while_switching_does_not_stop_off_duty(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    tv, od, state = await _tv(hass)
    with patch.object(Automations, "async_sync", side_effect=RuntimeError("boom")):
        await _plug(hass, od, "off")
    # The device is off duty and unloaded all the same, and the next pass switches them off.
    assert state.off_duty and tv.state is NOT_LOADED and "Could not switch automations" in caplog.text
    assert _are(hass) == ["on", "on", "off"]
    await evaluate(hass, od)
    assert _are(hass) == ["off", "off", "off"]
