"""A pause stops all unloading while somebody is fault finding. Must stay on keeps watching."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, EVENT_CHANGED, EVENT_NOT_BACK
from custom_components.off_duty.manager import DeviceState, OffDutyManager

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"
PAUSED = "switch.off_duty_paused"
FAIL = f"{FAKE}_fail"
NOT_LOADED, LOADED = ConfigEntryState.NOT_LOADED, ConfigEntryState.LOADED


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _tv(hass: HomeAssistant, rule: dict = PLUG_OFF, plug: str = "off", **options: Any):
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, **options)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Let time go by. Nothing is evaluated by hand: Off Duty's own timers have to do it."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    await evaluate(hass, od)


async def _pause(hass: HomeAssistant, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, "pause", data, blocking=True)
    await hass.async_block_till_done()


async def _resume(hass: HomeAssistant) -> None:
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await hass.async_block_till_done()


def _log(od: Any) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in od.runtime_data.log]


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


def _issues(hass: HomeAssistant) -> list[str]:
    return [issue_id for (domain, issue_id) in ir.async_get(hass).issues if domain == DOMAIN]


# ---------------------------------------------------------------------- pausing and resuming


async def test_a_pause_sets_everything_up_at_once_and_resume_unloads_it_again(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    mgr = od.runtime_data
    events = async_capture_events(hass, EVENT_CHANGED)
    assert state.off_duty and tv.state is NOT_LOADED
    assert hass.states.get(PAUSED).state == "off"

    await _pause(hass)
    assert mgr.paused and mgr.paused_until is None
    # At once: not after the boot delay of 60 s.
    assert tv.state is LOADED
    assert not state.off_duty and state.reason == "" and state.paused_off
    sensor = hass.states.get(OFF_DUTY)
    assert sensor.state == "off"
    assert sensor.attributes["reason"] is None and sensor.attributes["paused"] is True
    assert hass.states.get(PAUSED).state == "on"
    assert hass.states.get(PAUSED).attributes == {
        "until": None,
        "devices": 1,
        "icon": "mdi:pause-circle-outline",
        "friendly_name": "Off Duty Paused",
    }
    assert [(e.data["off_duty"], e.data["reason"]) for e in events] == [(False, "")]
    assert _log(od)[-3:] == [
        ("paused", "Until you resume"),
        ("on_duty", "Off Duty is paused"),
        ("set_up", "Off Duty is paused"),
    ]
    assert od.runtime_data.log[-3]["device_id"] is None and od.runtime_data.log[-3]["name"] == "Off Duty"
    pause = mgr.snapshot()["pause"]
    assert pause == {"on": True, "until": None, "count": 1, "entity": PAUSED}
    shown = _shown(od, state.device_id)
    assert shown["paused_off"] is True and shown["paused_reason"] == "Its plug is off (switch.plug)"
    assert shown["off_duty"] is False and shown["unloaded"] is False
    assert hass.states.get("sensor.off_duty_devices_off_duty").state == "0"

    # Nothing is unloaded however long it lasts.
    for _ in range(3):
        await evaluate(hass, od)
    assert tv.state is LOADED

    await _resume(hass)
    assert not mgr.paused
    assert state.off_duty and not state.paused_off and tv.state is NOT_LOADED
    assert state.reason == "Its plug is off (switch.plug)"
    assert hass.states.get(OFF_DUTY).state == "on" and hass.states.get(OFF_DUTY).attributes["paused"] is False
    assert hass.states.get(PAUSED).state == "off"
    assert _log(od)[-3:] == [
        ("resumed", "By hand"),
        ("off_duty", "Its plug is off (switch.plug)"),
        ("unloaded", "Its plug is off (switch.plug)"),
    ]
    assert mgr.snapshot()["pause"] == {"on": False, "until": None, "count": 0, "entity": PAUSED}
    assert _shown(od, state.device_id)["paused_off"] is False


async def test_a_rule_that_starts_to_hold_during_a_pause_unloads_nothing(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="on")
    await _pause(hass)
    assert od.runtime_data.paused_count == 0
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert tv.state is LOADED and not state.off_duty and state.paused_off
    assert od.runtime_data.paused_count == 1
    # Nothing changed for the device, so nothing is logged about it.
    assert _log(od)[-1] == ("paused", "Until you resume")
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not state.paused_off and od.runtime_data.paused_count == 0
    await _resume(hass)
    assert tv.state is LOADED and not state.off_duty


async def test_by_hand_and_a_holiday_wait_for_the_end_of_the_pause(hass: HomeAssistant) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    hass.states.async_set("switch.plug", "on")
    tv_entry = await add_fake_entry(hass, ["lounge_tv"])
    cam_entry = await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    od = await add_off_duty(hass, {tv: PLUG_OFF, cam: PLUG_OFF})
    mgr = od.runtime_data
    # One set by hand before the pause, a holiday that starts during it.
    await hass.services.async_call(DOMAIN, "set", {"device_id": [tv]}, blocking=True)
    await hass.async_block_till_done()
    assert tv_entry.state is NOT_LOADED

    await _pause(hass)
    assert tv_entry.state is LOADED and mgr.devices[tv].paused_reason == "Set by hand"
    await hass.services.async_call(DOMAIN, "start_holiday", {"device_id": [cam]}, blocking=True)
    await hass.async_block_till_done()
    assert cam_entry.state is LOADED and not mgr.devices[cam].off_duty
    assert mgr.devices[cam].paused_reason == "On holiday"
    # A pause does not cancel them.
    assert set(mgr.overrides) == {tv, cam} and mgr.on_holiday == [cam]
    assert _shown(od, tv)["by_hand"] is True
    assert mgr.paused_count == 2

    await _resume(hass)
    assert tv_entry.state is NOT_LOADED and cam_entry.state is NOT_LOADED
    assert mgr.devices[tv].reason == "Set by hand" and mgr.devices[cam].reason == "On holiday"


async def test_a_rule_for_a_label_and_a_follower_are_paused_too(hass: HomeAssistant) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    hass.states.async_set("switch.plug", "off")
    tv_entry = await add_fake_entry(hass, ["lounge_tv"])
    cam_entry = await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(tv, labels={label})
    od = await add_off_duty(
        hass, {cam: {"rule": "follows", "device": tv, "wait": 5}}, groups=[{"label": label, **PLUG_OFF}]
    )
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    # The camera's own wait.
    devices[cam].held_since = datetime.now(UTC) - timedelta(minutes=6)
    await evaluate(hass, od)
    assert tv_entry.state is NOT_LOADED and cam_entry.state is NOT_LOADED
    held = devices[cam].held_since

    await _pause(hass)
    await evaluate(hass, od)
    assert tv_entry.state is LOADED and cam_entry.state is LOADED
    assert devices[tv].paused_off and devices[cam].paused_off
    assert devices[cam].paused_reason == "Lounge Tv is off duty"
    # The follower's rule held all the while: its wait is not counted again.
    assert devices[cam].held_since == held and devices[cam].waiting_until is None

    await _resume(hass)
    assert tv_entry.state is NOT_LOADED and cam_entry.state is NOT_LOADED


async def test_devices_one_rule_includes_come_back_with_it(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    printer = await add_fake_entry(hass, ["printer", "filament_unit"])
    od = await add_off_duty(hass, {device_id(hass, "printer"): {**PLUG_OFF, "whole_integration": True}})
    await evaluate(hass, od)
    assert printer.state is NOT_LOADED
    await _pause(hass)
    assert printer.state is LOADED
    await _resume(hass)
    assert printer.state is NOT_LOADED


async def test_the_wait_of_a_rule_counts_on_through_a_pause(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, {**PLUG_OFF, "wait": 5}, plug="on")
    await _pause(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert state.waiting_until is not None and not state.paused_off
    # The wait ends during the pause: nothing is unloaded.
    await _pass(hass, freezer, 5 * 60 + 1)
    assert state.paused_off and state.waiting_until is None and tv.state is LOADED
    await _resume(hass)
    assert state.off_duty and tv.state is NOT_LOADED, "at once: it has waited long enough"


async def test_a_wait_that_is_not_over_at_resume_goes_on(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**PLUG_OFF, "wait": 5}, plug="on")
    await _pause(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 4 * 60)
    await _resume(hass)
    assert tv.state is LOADED and state.waiting_until is not None
    await _pass(hass, freezer, 61)
    assert state.off_duty and tv.state is NOT_LOADED


async def test_the_end_of_a_timed_wake_during_a_pause_unloads_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [state.device_id], "minutes": 10}, blocking=True)
    await hass.async_block_till_done()
    assert tv.state is LOADED and state.woken
    await _pause(hass)
    # Awake: it would not be off duty now.
    assert od.runtime_data.paused_count == 0
    await _pass(hass, freezer, 10 * 60 + 1)
    assert not state.woken and tv.state is LOADED and not state.off_duty and state.paused_off
    await _resume(hass)
    assert state.off_duty and tv.state is NOT_LOADED, "the rule decides"


async def test_a_rule_on_trial_is_not_touched(hass: HomeAssistant) -> None:
    until = (datetime.now(UTC) + timedelta(days=7)).isoformat()
    tv, od, state = await _tv(hass, {**PLUG_OFF, "trial_until": until})
    assert tv.state is LOADED and state.trial.start is not None
    await _pause(hass)
    assert tv.state is LOADED and not state.paused_off and state.trial.start is not None
    assert od.runtime_data.paused_count == 0
    await _resume(hass)
    assert tv.state is LOADED and state.trial.start is not None


async def test_a_device_that_is_only_marked_stays_as_it_is(hass: HomeAssistant) -> None:
    install_fake(hass, "mqtt")
    hass.states.async_set("switch.plug", "off")
    hub = await add_fake_entry(hass, ["bulb"], domain="mqtt")
    dev = device_id(hass, "bulb", "mqtt")
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert state.off_duty and hub.state is LOADED
    await _pause(hass)
    # Nothing of it was unloaded, so there is nothing to pause.
    assert state.off_duty and not state.paused_off and hub.state is LOADED
    assert hass.states.get("binary_sensor.off_duty_bulb").state == "on"
    assert od.runtime_data.paused_count == 0
    assert _log(od)[-1] == ("paused", "Until you resume")


# ---------------------------------------------------------------------- starts that fail


async def test_a_start_that_fails_during_a_pause_raises_no_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, not_back_minutes=2)
    alerts = async_capture_events(hass, EVENT_NOT_BACK)
    # The plug is really off: the integration cannot start.
    hass.data[FAIL] = "error"
    await _pause(hass)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert _log(od)[-2:] == [("on_duty", "Off Duty is paused"), ("not_started", "Off Duty is paused")]
    # No tries of Off Duty's own, nothing expected back, nothing learned about the boot delay.
    assert (state.tries, state.try_at) == (0, None)
    assert state.expected_since is None and state.boot_from is None
    for _ in range(40):
        await _later(hass, freezer, od, 60)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert alerts == [] and not state.not_back and _issues(hass) == []
    assert state.starts == []
    assert "not_back" not in [action for action, _ in _log(od)]
    assert "set_up_failed" not in [action for action, _ in _log(od)]
    assert od.runtime_data.snapshot()["week"]["failed"] == 0

    await _resume(hass)
    assert state.off_duty and tv.state is NOT_LOADED
    await _later(hass, freezer, od, 600)
    assert alerts == [] and _issues(hass) == []


async def test_home_assistant_may_try_again_by_itself_without_an_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, not_back_minutes=2)
    hass.data[FAIL] = True
    await _pause(hass)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    for _ in range(10):
        await _later(hass, freezer, od, 60)
    assert state.tries == 0 and not state.not_back and _issues(hass) == []
    await _resume(hass)
    assert state.off_duty and tv.state is NOT_LOADED


async def test_a_rule_that_ends_during_a_pause_expects_the_device_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, not_back_minutes=2)
    hass.data[FAIL] = "error"
    await _pause(hass)
    # Somebody switches the plug on, and the device still does not answer.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not state.paused_off and state.expected_since is not None
    # Home Assistant leaves an integration that failed like this alone: Off Duty tries, as after any rule that ends.
    assert _log(od)[-1] == ("not_started", "Try 3 in 2 min")
    await _later(hass, freezer, od, 121)
    assert _log(od)[-1] == ("not_started", "Try 4 in 4 min")
    assert not state.not_back, "the alert waits for the last try"
    await _later(hass, freezer, od, 241)
    await _later(hass, freezer, od, 15)
    assert ("set_up_failed", "Gave up after 4 tries") in _log(od)
    assert state.not_back and _issues(hass) == [f"not_back_{state.device_id}"]


async def test_a_rule_that_ends_during_a_pause_starts_an_integration_that_was_stuck(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, not_back_minutes=2)
    hass.data[FAIL] = "error"
    await _pause(hass)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    # The plug goes on and the device answers: nobody has to reload its integration by hand.
    hass.data[FAIL] = False
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert tv.state is LOADED and (state.tries, state.try_at) == (0, None)
    assert _log(od)[-1] == ("set_up", "On try 2")
    await _later(hass, freezer, od, 600)
    assert not state.not_back and _issues(hass) == []
    assert state.starts == []


async def test_a_pause_in_the_middle_of_a_boot_delay_learns_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert tv.state is NOT_LOADED and state.boot_from is not None
    await _pause(hass)
    # Set up now, 60 s early. How long the device needs is not known from that.
    assert tv.state is LOADED and state.boot_from is None
    await _later(hass, freezer, od, 30)
    assert state.starts == []
    assert _log(od)[-1] == ("set_up", "Back on duty")


async def test_an_alert_that_it_did_not_come_back_ends_when_its_rule_holds_in_a_pause(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, {**PLUG_OFF, "tries": 1}, not_back_minutes=2)
    hass.data[FAIL] = "error"
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _later(hass, freezer, od, 61)
    await _later(hass, freezer, od, 200)
    assert state.not_back
    await _pause(hass)
    assert state.not_back, "its rule does not hold: it is still expected"
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert not state.not_back and _issues(hass) == []
    assert _log(od)[-1] == ("alert_ended", "Off Duty is paused")


# ---------------------------------------------------------------------- must stay on


async def test_must_stay_on_keeps_watching_and_alerts(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("switch.freezer_plug", "on")
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(hass, {dev: {"rule": "must_stay_on", "entity": "switch.freezer_plug"}})
    await evaluate(hass, od)
    await _pause(hass)
    hass.states.async_set("switch.freezer_plug", "off")
    await _later(hass, freezer, od, 1)
    await _later(hass, freezer, od, 5 * 60 + 1)
    state = od.runtime_data.devices[dev]
    assert state.switched_off and _issues(hass) == [f"switched_off_{dev}"]
    assert ("switched_off", "Off for 5 min (switch.freezer_plug)") in _log(od)
    assert not state.paused_off and od.runtime_data.paused_count == 0


# ---------------------------------------------------------------------- an end by itself


async def test_a_pause_for_some_minutes_ends_by_itself_on_the_second(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    mgr = od.runtime_data
    await _pause(hass, minutes=60)
    until = mgr.paused_until
    assert until is not None and timedelta(minutes=59, seconds=59) < until - datetime.now(UTC) <= timedelta(hours=1)
    assert tv.state is LOADED
    assert _log(od)[-3] == ("paused", f"Until {dt_util.as_local(until):%H:%M}")
    assert mgr.snapshot()["pause"]["until"] == until.isoformat()
    assert hass.states.get(PAUSED).attributes["until"] == until.isoformat()

    await _pass(hass, freezer, 60 * 60 - 2)
    assert mgr.paused and tv.state is LOADED
    # No tick of 15 s is needed: the timer of the pause does it.
    await _pass(hass, freezer, 2.5)
    assert not mgr.paused and mgr.paused_until is None
    assert state.off_duty and tv.state is NOT_LOADED
    assert _log(od)[-3:] == [
        ("resumed", "The time is up"),
        ("off_duty", "Its plug is off (switch.plug)"),
        ("unloaded", "Its plug is off (switch.plug)"),
    ]
    assert hass.states.get(PAUSED).state == "off" and hass.states.get(PAUSED).attributes["until"] is None


async def test_a_pause_until_a_time(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-06-01 12:00:00+00:00")
    tv, od, state = await _tv(hass)
    await _pause(hass, until_time="16:30")
    assert od.runtime_data.paused_until == datetime(2026, 6, 1, 14, 30, tzinfo=UTC)
    assert _log(od)[-3] == ("paused", "Until 16:30")
    await _pass(hass, freezer, 149 * 60)
    assert tv.state is LOADED
    await _pass(hass, freezer, 61)
    assert state.off_duty and tv.state is NOT_LOADED


async def test_pausing_again_moves_the_end(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _pause(hass, minutes=5)
    await _pause(hass)
    await _pass(hass, freezer, 6 * 60)
    assert od.runtime_data.paused and tv.state is LOADED
    await _pause(hass, minutes=1)
    await _pass(hass, freezer, 61)
    assert not od.runtime_data.paused and tv.state is NOT_LOADED


async def test_minutes_or_a_time_not_both(hass: HomeAssistant) -> None:
    await _tv(hass)
    with pytest.raises(ServiceValidationError):
        await _pause(hass, minutes=5, until_time="16:30")
    with pytest.raises(vol.Invalid):
        await _pause(hass, minutes=0)
    with pytest.raises(vol.Invalid):
        await _pause(hass, minutes=1441)
    with pytest.raises(vol.Invalid):
        await _pause(hass, device_id=["x"])


async def test_resume_without_a_pause_changes_nothing(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    lines = len(od.runtime_data.log)
    await _resume(hass)
    assert len(od.runtime_data.log) == lines and tv.state is NOT_LOADED


# ---------------------------------------------------------------------- the switch


async def test_the_switch_pauses_until_it_is_turned_off(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    await hass.services.async_call("switch", "turn_on", {"entity_id": PAUSED}, blocking=True)
    await hass.async_block_till_done()
    assert od.runtime_data.paused and od.runtime_data.paused_until is None
    assert hass.states.get(PAUSED).state == "on" and tv.state is LOADED
    await hass.services.async_call("switch", "turn_off", {"entity_id": PAUSED}, blocking=True)
    await hass.async_block_till_done()
    assert not od.runtime_data.paused
    assert hass.states.get(PAUSED).state == "off" and tv.state is NOT_LOADED


async def test_the_switch_is_on_the_off_duty_device_and_stays_through_a_reload(hass: HomeAssistant) -> None:
    from homeassistant.helpers import entity_registry as er

    tv, od, state = await _tv(hass)
    entity = er.async_get(hass).async_get(PAUSED)
    assert entity.unique_id == f"{od.entry_id}_paused" and entity.translation_key == "paused"
    device = dr.async_get(hass).async_get(entity.device_id)
    assert device.identifiers == {(DOMAIN, od.entry_id)}
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert er.async_get(hass).async_get(PAUSED) is not None


# ---------------------------------------------------------------------- the panel's commands


async def test_the_panel_pauses_and_resumes(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, od, state = await _tv(hass)
    client = await hass_ws_client(hass)
    assert (await _call(client, "pause", minutes=60))["success"]
    await hass.async_block_till_done()
    until = od.runtime_data.paused_until
    assert until is not None and tv.state is LOADED
    assert (await _call(client, "pause", until_time="16:30"))["success"]
    assert od.runtime_data.paused_until != until
    assert (await _call(client, "pause"))["success"]
    assert od.runtime_data.paused and od.runtime_data.paused_until is None
    assert not (await _call(client, "pause", minutes=5, until_time="16:30"))["success"]
    assert not (await _call(client, "pause", minutes=0))["success"]
    assert (await _call(client, "resume"))["success"]
    await hass.async_block_till_done()
    assert not od.runtime_data.paused and tv.state is NOT_LOADED


async def test_pausing_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "pause"))["error"]["code"] == "unauthorized"
    assert (await _call(client, "resume"))["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------- reload, restart, stored data


async def test_a_pause_goes_on_through_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _pause(hass, minutes=10)
    until = od.runtime_data.paused_until
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    mgr = od.runtime_data
    assert mgr.paused and mgr.paused_until == until
    assert tv.state is LOADED and mgr.devices[state.device_id].paused_off
    assert hass.states.get(PAUSED).state == "on"
    # The timer of the new manager ends it.
    await _pass(hass, freezer, 10 * 60 + 1)
    assert not mgr.paused and tv.state is NOT_LOADED


def test_the_pause_is_stored(hass: HomeAssistant) -> None:
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    entry = MockConfigEntry(domain=DOMAIN, options={"devices": {}})
    mgr = OffDutyManager(hass, entry)
    assert mgr._data()["pause"] is None
    mgr.paused = True
    assert mgr._data()["pause"] == {"until": None, "since": None}
    mgr.paused_until = datetime(2026, 6, 1, 14, 30, 0, 5, tzinfo=UTC)
    assert mgr._data()["pause"] == {"until": "2026-06-01T14:30:00.000005+00:00", "since": None}
    # What is only true during a pause is worked out again, never stored.
    assert "paused_off" not in DeviceState("d", "D", dict(PLUG_OFF)).saved()


def _stored(dev: str, **data: Any) -> dict[str, Any]:
    state = {
        "rule": PLUG_OFF,
        "off_duty": False,
        "reason": "",
        "since": None,
        "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
        "held_since": (datetime.now(UTC) - timedelta(hours=1)).isoformat(),
    }
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: state}, **data}}


async def _restart(hass: HomeAssistant, hass_storage: dict[str, Any], **data: Any):
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    hass_storage["off_duty"] = _stored(dev, **data)
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[dev]


async def test_a_restart_during_a_pause_unloads_nothing(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    until = datetime.now(UTC) + timedelta(minutes=10)
    tv, od, state = await _restart(hass, hass_storage, pause={"until": until.isoformat()})
    mgr = od.runtime_data
    assert mgr.paused and mgr.paused_until == until
    assert tv.state is LOADED and state.paused_off and not state.off_duty
    assert hass.states.get(PAUSED).state == "on"
    await _pass(hass, freezer, 10 * 60 + 1)
    assert not mgr.paused and state.off_duty and tv.state is NOT_LOADED


async def test_a_pause_without_an_end_is_still_on_after_a_restart(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    tv, od, state = await _restart(hass, hass_storage, pause={"until": None})
    assert od.runtime_data.paused and od.runtime_data.paused_until is None
    assert tv.state is LOADED and state.paused_off


async def test_an_end_that_passed_while_home_assistant_was_down_takes_effect_at_the_start(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    until = datetime.now(UTC) - timedelta(minutes=10)
    tv, od, state = await _restart(hass, hass_storage, pause={"until": until.isoformat()})
    assert not od.runtime_data.paused
    assert state.off_duty and tv.state is NOT_LOADED
    assert ("resumed", "The time is up") in _log(od)


@pytest.mark.parametrize("data", [{}, {"pause": None}])
async def test_a_store_from_before_the_pause_loads(
    hass: HomeAssistant, hass_storage: dict[str, Any], data: dict[str, Any]
) -> None:
    tv, od, state = await _restart(hass, hass_storage, **data)
    assert not od.runtime_data.paused and od.runtime_data.paused_until is None
    assert state.off_duty and tv.state is NOT_LOADED
    assert hass.states.get(PAUSED).state == "off"
