"""A wake can have an end: after some minutes, or at a time of the clock at home."""

from __future__ import annotations

from datetime import UTC, datetime, time, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import wake_end

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"


async def _tv(hass: HomeAssistant, rule: dict = PLUG_OFF, plug: str = "off"):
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


async def _wake(hass: HomeAssistant, dev: str, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [dev], **data}, blocking=True)
    await hass.async_block_till_done()


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


def _actions(od: Any) -> list[str]:
    return [line["action"] for line in od.runtime_data.log]


# ---------------------------------------------------------------------- when it ends


def test_minutes_count_from_now() -> None:
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)
    assert wake_end(now, 30, None) == now + timedelta(minutes=30)
    assert wake_end(now, None, None) is None


async def test_a_time_is_the_next_time_the_clock_at_home_shows_it(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    now = datetime(2026, 6, 1, 12, 0, tzinfo=UTC)  # 14:00 at home
    assert wake_end(now, None, time(18, 0)) == datetime(2026, 6, 1, 16, 0, tzinfo=UTC)
    assert wake_end(now, None, time(9, 30)) == datetime(2026, 6, 2, 7, 30, tzinfo=UTC)
    # This very minute has begun already: tomorrow.
    assert wake_end(now, None, time(14, 0)) == datetime(2026, 6, 2, 12, 0, tzinfo=UTC)


async def test_a_time_after_the_clocks_change_is_that_time_on_the_new_clock(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    # The evening before the clocks go forward (29 March 2026, 02:00 becomes 03:00).
    evening = datetime(2026, 3, 28, 21, 0, tzinfo=UTC)  # 22:00 at home
    assert wake_end(evening, None, time(7, 0)) == datetime(2026, 3, 29, 5, 0, tzinfo=UTC)
    # A time that does not exist that night still gives a moment in the future, within a day.
    gone = wake_end(evening, None, time(2, 30))
    assert evening < gone <= evening + timedelta(days=1)
    # The evening before they go back (25 October 2026).
    evening = datetime(2026, 10, 24, 20, 0, tzinfo=UTC)  # 22:00 at home
    assert wake_end(evening, None, time(7, 0)) == datetime(2026, 10, 25, 6, 0, tzinfo=UTC)


# ---------------------------------------------------------------------- waking for a while


async def test_a_wake_for_some_minutes_ends_by_itself_on_the_second(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, state.device_id, minutes=30)
    until = state.woken_until
    assert tv.state is ConfigEntryState.LOADED and not state.off_duty
    assert until is not None and timedelta(minutes=29, seconds=59) < until - datetime.now(UTC) <= timedelta(minutes=30)
    shown = _shown(od, state.device_id)
    assert shown["woken"] is True and shown["woken_until"] == until.isoformat()
    assert hass.states.get(OFF_DUTY).attributes["woken_until"] == until.isoformat()
    assert od.runtime_data.log[-2]["reason"] == f"Woken by hand until {dt_util.as_local(until):%H:%M}"

    await _pass(hass, freezer, 30 * 60 - 2)
    assert tv.state is ConfigEntryState.LOADED
    # No tick of 15 s is needed: the timer of the wake does it.
    await _pass(hass, freezer, 2.5)
    assert state.off_duty and not state.woken and state.woken_until is None
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert state.reason == "Its plug is off (switch.plug)"
    assert _actions(od)[-3:] == ["wake_ended", "off_duty", "unloaded"]
    assert _shown(od, state.device_id)["woken_until"] is None
    assert hass.states.get(OFF_DUTY).attributes["woken_until"] is None


async def test_a_wake_until_a_time(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to("2026-06-01 12:00:00+00:00")
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, until_time="14:10")
    assert state.woken_until == datetime(2026, 6, 1, 12, 10, tzinfo=UTC)
    assert od.runtime_data.log[-2]["reason"] == "Woken by hand until 14:10"
    await _pass(hass, freezer, 9 * 60)
    assert tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 61)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


async def test_the_rule_changing_ends_a_wake_for_a_while_as_any_wake(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, minutes=30)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not state.woken and state.woken_until is None
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    # The old end does nothing any more.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _pass(hass, freezer, 30 * 60 + 1)
    assert not state.off_duty and "wake_ended" not in _actions(od)


async def test_at_the_end_a_device_whose_rule_ended_stays_on_duty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, minutes=5)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _pass(hass, freezer, 5 * 60 + 1)
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED
    assert "wake_ended" not in _actions(od)


async def test_the_wait_of_the_rule_does_not_start_again_at_the_end(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The rule has been holding all along: the device does not stay on duty for another wait."""
    tv, od, state = await _tv(hass, {**PLUG_OFF, "wait": 10}, plug="on")
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _pass(hass, freezer, 10 * 60 + 1)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, state.device_id, minutes=2)
    assert tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 2 * 60 + 1)
    assert state.off_duty and state.waiting_until is None
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_longer_moves_the_end_and_says_so_in_the_log(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, minutes=5)
    await _pass(hass, freezer, 4 * 60)
    await _wake(hass, state.device_id, minutes=30)
    assert _actions(od)[-1] == "wake_changed"
    assert od.runtime_data.log[-1]["reason"].startswith("Woken by hand until ")
    await _pass(hass, freezer, 29 * 60)
    assert state.woken and tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 61)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    assert _actions(od).count("wake_ended") == 1


async def test_a_wake_without_an_end_takes_the_end_away(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, minutes=5)
    await _wake(hass, state.device_id)
    assert state.woken and state.woken_until is None
    assert od.runtime_data.log[-1]["reason"] == "Woken by hand"
    await _pass(hass, freezer, 6 * 60)
    assert state.woken and tv.state is ConfigEntryState.LOADED


async def test_setting_off_duty_or_clearing_drops_the_end(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, minutes=5)
    await hass.services.async_call(DOMAIN, "clear", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert state.off_duty and state.woken_until is None
    await _wake(hass, state.device_id, minutes=5)
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert state.off_duty and state.woken_until is None and state.reason == "Set by hand"
    await _pass(hass, freezer, 6 * 60)
    assert "wake_ended" not in _actions(od)


# ---------------------------------------------------------------------- the action


async def test_the_action_takes_minutes_or_a_time_not_both(hass: HomeAssistant) -> None:
    _tv_, od, state = await _tv(hass)
    with pytest.raises(ServiceValidationError) as err:
        await _wake(hass, state.device_id, minutes=5, until_time="18:00")
    assert err.value.translation_key == "minutes_or_until_time"
    for wrong in ({"minutes": 0}, {"minutes": 1441}, {"minutes": "soon"}, {"until_time": "25:00"}):
        with pytest.raises(vol.Invalid):
            await _wake(hass, state.device_id, **wrong)
    with pytest.raises(ServiceValidationError) as err:
        await _wake(hass, "no-such-device", minutes=5)
    assert err.value.translation_key == "not_watched"
    assert state.off_duty and not state.woken


async def test_a_device_that_must_stay_on_is_not_woken(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(hass, {dev: {"rule": "must_stay_on"}})
    await _wake(hass, dev, minutes=5)
    assert od.runtime_data.devices[dev].woken_until is None


# ---------------------------------------------------------------------- holiday and by hand


async def test_a_wake_for_a_while_pauses_a_holiday_and_gives_it_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, plug="on")
    await od.runtime_data.async_start_holiday([state.device_id], None)
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, state.device_id, minutes=10)
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED
    assert od.runtime_data.on_holiday == [state.device_id]
    shown = _shown(od, state.device_id)
    assert shown["woken"] is True and shown["woken_until"] and shown["by_hand"] is True
    # Its rule changing does not end the pause: the holiday would only take over at once.
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert state.woken and not state.off_duty
    await _pass(hass, freezer, 10 * 60 + 1)
    assert state.off_duty and state.reason == "On holiday"
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert _actions(od)[-3:] == ["wake_ended", "off_duty", "unloaded"]


async def test_a_wake_for_a_while_gives_back_what_was_set_by_hand(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, plug="on")
    await od.runtime_data.async_set([state.device_id], None, False)
    await hass.async_block_till_done()
    await _wake(hass, state.device_id, minutes=1)
    assert tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 61)
    assert state.off_duty and state.reason == "Set by hand" and tv.state is ConfigEntryState.NOT_LOADED


async def test_the_holiday_ending_during_the_wake_leaves_the_rule_in_charge(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, plug="on")
    await od.runtime_data.async_start_holiday([state.device_id], None)
    await _wake(hass, state.device_id, minutes=10)
    await od.runtime_data.async_end_holiday()
    await hass.async_block_till_done()
    assert not state.woken and state.woken_until is None and not state.off_duty
    await _pass(hass, freezer, 10 * 60 + 1)
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED


async def test_a_wake_without_an_end_still_clears_what_was_set_by_hand(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="on")
    await od.runtime_data.async_start_holiday([state.device_id], None)
    await _wake(hass, state.device_id)
    assert od.runtime_data.overrides == {} and not state.off_duty


# ---------------------------------------------------------------------- devices that share an integration


async def test_the_end_puts_a_whole_integration_back(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    printer = await add_fake_entry(hass, ["printer", "filament_unit"])
    dev = device_id(hass, "printer")
    od = await add_off_duty(hass, {dev: {**PLUG_OFF, "whole_integration": True}})
    await evaluate(hass, od)
    assert printer.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, dev, minutes=5)
    assert printer.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 5 * 60 + 1)
    assert printer.state is ConfigEntryState.NOT_LOADED


async def test_the_end_unloads_an_integration_two_watched_devices_share(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    shared = await add_fake_entry(hass, ["lounge_tv", "soundbar"])
    tv, bar = device_id(hass, "lounge_tv"), device_id(hass, "soundbar")
    od = await add_off_duty(hass, {tv: PLUG_OFF, bar: PLUG_OFF})
    await evaluate(hass, od)
    assert shared.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, tv, minutes=5)
    assert shared.state is ConfigEntryState.LOADED
    assert od.runtime_data.devices[bar].off_duty, "the other one is only marked"
    await _pass(hass, freezer, 5 * 60 + 1)
    assert shared.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- alerts


async def test_an_integration_that_cannot_start_raises_no_alert_during_or_after_the_wake(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    hass.data["fake_tv_fail"] = True
    await _wake(hass, state.device_id, minutes=30)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    for _ in range(31):
        await _pass(hass, freezer, 60)
    assert state.off_duty and not state.not_back and state.expected_since is None
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert "not_back" not in _actions(od)


# ---------------------------------------------------------------------- reload, restart, old data


async def test_the_end_survives_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _wake(hass, state.device_id, minutes=5)
    until = state.woken_until
    await _pass(hass, freezer, 60)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await evaluate(hass, od)
    assert state.woken and state.woken_until == until and tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 4 * 60 + 1)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


def _stored(dev: str, state: dict[str, Any]) -> dict[str, Any]:
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: state}}}


def _woken(until: datetime | None) -> dict[str, Any]:
    state = {
        "rule": PLUG_OFF,
        "off_duty": False,
        "reason": "",
        "since": (datetime.now(UTC) - timedelta(minutes=20)).isoformat(),
        "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
        "woken": True,
        "woken_base": True,
    }
    return state if until is None else {**state, "woken_until": until.isoformat()}


async def _restart(hass: HomeAssistant, hass_storage: dict[str, Any], until: datetime | None):
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    hass_storage["off_duty"] = _stored(dev, _woken(until))
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    hass.states.async_set("switch.plug", "off")
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await hass.async_block_till_done()
    # The plug showing up was evaluated a moment ago, so the pass after the start is held back for a second.
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[dev]


async def test_the_end_survives_a_restart(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    until = datetime.now(UTC) + timedelta(minutes=3)
    tv, od, state = await _restart(hass, hass_storage, until)
    assert state.woken and state.woken_until == until and tv.state is ConfigEntryState.LOADED
    await _pass(hass, freezer, 3 * 60 + 1)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED


async def test_an_end_that_passed_while_home_assistant_was_down_counts_at_the_start(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    tv, od, state = await _restart(hass, hass_storage, datetime.now(UTC) - timedelta(minutes=10))
    assert state.off_duty and not state.woken and state.woken_until is None
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert _actions(od)[:2] == ["wake_ended", "off_duty"]


async def test_a_store_from_before_wakes_had_an_end_loads(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    tv, od, state = await _restart(hass, hass_storage, None)
    assert state.woken and state.woken_until is None and not state.off_duty
    assert tv.state is ConfigEntryState.LOADED
    assert _shown(od, state.device_id)["woken"] is True
