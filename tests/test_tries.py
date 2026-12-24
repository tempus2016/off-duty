"""An integration that does not start after the boot delay is set up again, with longer and longer waits (`tries`)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, EVENT_NOT_BACK
from custom_components.off_duty.manager import DeviceState
from custom_components.off_duty.rules import conditions, parts, stored, tries_of, try_wait
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
FAIL = f"{FAKE}_fail"


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _asleep(hass: HomeAssistant, rule: dict = PLUG_OFF, devices: tuple[str, ...] = ("lounge_tv",), **options):
    """A TV whose integration Off Duty has unloaded, because its plug is off."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, list(devices))
    od = await add_off_duty(hass, {device_id(hass, key): rule for key in devices}, **options)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    return tv, od, od.runtime_data.devices[device_id(hass, devices[0])]


async def _wake(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, fail: Any) -> None:
    """The plug goes on, the boot delay runs out, and the first try to start the integration is made."""
    if fail:
        hass.data[FAIL] = fail
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _later(hass, freezer, od, 61)


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    await evaluate(hass, od)


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Let time go by. Nothing is evaluated by hand: Off Duty's own timers have to do it."""
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    # Setting an integration up takes more than one step, and the evaluation runs in the background.
    await hass.async_block_till_done(wait_background_tasks=True)


def _log(od: Any) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in od.runtime_data.log]


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


def _issue(hass: HomeAssistant, dev: str) -> Any:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"not_back_{dev}")


# ---------------------------------------------------------------------- the setting


@pytest.mark.parametrize(
    ("rule", "tries"),
    [
        (PLUG_OFF, 4),
        ({**PLUG_OFF, "tries": 1}, 1),
        ({**PLUG_OFF, "tries": 6}, 6),
        # Whatever is in edited storage.
        ({**PLUG_OFF, "tries": 0}, 1),
        ({**PLUG_OFF, "tries": 99}, 6),
        ({**PLUG_OFF, "tries": "many"}, 4),
        ({**PLUG_OFF, "tries": None}, 4),
    ],
)
def test_how_many_tries_a_rule_gets(rule: dict, tries: int) -> None:
    assert tries_of(rule) == tries


def test_each_wait_is_twice_as_long_as_the_one_before() -> None:
    assert [try_wait(done).total_seconds() / 60 for done in (1, 2, 3, 4, 5)] == [1, 2, 4, 8, 16]


def test_the_tries_are_of_the_rule_not_of_a_condition() -> None:
    rule = {**PLUG_OFF, "tries": 2}
    assert conditions(rule) == [PLUG_OFF]
    assert parts(rule) == parts(PLUG_OFF)
    three = {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "away"}]}
    assert stored({**three, "tries": 2})["tries"] == 2
    assert stored({**three, "conditions": three["conditions"][:2], "tries": 2})["tries"] == 2


def test_which_rules_can_say_how_many_tries() -> None:
    assert RULE_SCHEMA({**PLUG_OFF, "tries": "3"}) == {**PLUG_OFF, "tries": 3}
    assert RULE_SCHEMA({"rule": "manual", "tries": 1})["tries"] == 1
    assert RULE_SCHEMA({"rule": "switch", "tries": 6})["tries"] == 6
    assert GROUP_RULE_SCHEMA({**PLUG_OFF, "tries": 2})["tries"] == 2
    for refused in ({**PLUG_OFF, "tries": 0}, {**PLUG_OFF, "tries": 7}, {**PLUG_OFF, "tries": "many"}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(refused)


# ---------------------------------------------------------------------- trying again


async def test_it_starts_on_the_third_try(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, not_back_minutes=2)
    alerts = async_capture_events(hass, EVENT_NOT_BACK)
    await _wake(hass, freezer, od, "error")
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert (state.tries, state.unloaded, state.off_duty) == (1, False, False)
    shown = _shown(od, state.device_id)
    assert (shown["tries"], shown["tries_of"]) == (1, 4)
    assert datetime.fromisoformat(shown["try_at"]) - datetime.now().astimezone() == timedelta(minutes=1)

    await _later(hass, freezer, od, 59)
    assert state.tries == 1
    await _later(hass, freezer, od, 2)
    assert (tv.state, state.tries) == (ConfigEntryState.SETUP_ERROR, 2)
    await _later(hass, freezer, od, 119)
    assert state.tries == 2
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 2)
    assert tv.state is ConfigEntryState.LOADED
    assert (state.tries, state.try_at) == (0, None)
    shown = _shown(od, state.device_id)
    assert (shown["tries"], shown["tries_of"], shown["try_at"]) == (0, None, None)
    assert _log(od)[-4:] == [
        ("on_duty", "Rule no longer applies"),
        ("not_started", "Try 2 in 1 min"),
        ("not_started", "Try 3 in 2 min"),
        ("set_up", "On try 3"),
    ]
    # It took longer than the 2 minutes after which the alert comes, and nobody was told.
    await _later(hass, freezer, od, 3600)
    assert alerts == [] and not _issue(hass, state.device_id)
    assert od.runtime_data.snapshot()["week"]["failed"] == 0
    assert not od.runtime_data._try_timers


async def test_the_timer_makes_the_next_try_on_the_second(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    hass.data[FAIL] = "error"
    await _pass(hass, freezer, 7)
    hass.states.async_set("switch.plug", "on")
    # Off Duty looks at most once a second.
    await _pass(hass, freezer, 2)
    assert state.unloaded and not state.off_duty
    await _pass(hass, freezer, 61)
    assert (tv.state, state.tries) == (ConfigEntryState.SETUP_ERROR, 1)
    hass.data.pop(FAIL)
    # A tick takes 15 s: without a timer of its own the try would come up to 15 s late.
    await _pass(hass, freezer, 58)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    await _pass(hass, freezer, 3)
    assert tv.state is ConfigEntryState.LOADED
    assert _log(od)[-1] == ("set_up", "On try 2")


async def test_one_alert_after_the_last_try(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, not_back_minutes=2)
    alerts = async_capture_events(hass, EVENT_NOT_BACK)
    await _wake(hass, freezer, od, "error")
    # Tries 2 and 3, each 15 s late as with the tick.
    for seconds in (75, 135):
        await _later(hass, freezer, od, seconds)
    assert state.tries == 3
    # Well past the 2 minutes: the alert waits for the last try.
    await _later(hass, freezer, od, 200)
    assert alerts == [] and not state.not_back and state.expected_since is not None
    await _later(hass, freezer, od, 45)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert (state.tries, state.try_at) == (0, None)
    assert _log(od)[-1] == ("set_up_failed", "Gave up after 4 tries")
    await _later(hass, freezer, od, 15)
    assert state.not_back and _issue(hass, state.device_id)
    assert _log(od)[-1] == ("not_back", "Still unavailable 2 min after it should be back")
    for _ in range(8):
        await _later(hass, freezer, od, 900)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert [event.data["not_back"] for event in alerts] == [True]
    assert [action for action, _ in _log(od)].count("not_back") == 1
    assert [action for action, _ in _log(od)].count("not_started") == 3
    assert od.runtime_data.snapshot()["week"]["failed"] == 1


async def test_a_long_alert_time_still_counts_after_the_last_try(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass, {**PLUG_OFF, "tries": 2}, not_back_minutes=10)
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 61)
    assert _log(od)[-1] == ("set_up_failed", "Gave up after 2 tries")
    await _later(hass, freezer, od, 8 * 60)
    assert not state.not_back
    await _later(hass, freezer, od, 60)
    assert state.not_back


async def test_no_alert_time_means_no_alert_but_the_tries_go_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass, not_back_minutes=0)
    await _wake(hass, freezer, od, "error")
    for seconds in (61, 121, 241, 3600):
        await _later(hass, freezer, od, seconds)
    assert [action for action, _ in _log(od)].count("not_started") == 3
    assert not state.not_back and not _issue(hass, state.device_id)


async def test_off_duty_again_ends_the_tries_without_an_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass, not_back_minutes=2)
    alerts = async_capture_events(hass, EVENT_NOT_BACK)
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 61)
    assert state.tries == 2

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert (state.off_duty, state.unloaded, state.tries, state.try_at) == (True, True, 0, None)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert not od.runtime_data._try_timers
    assert _log(od)[-2:] == [
        ("off_duty", "Its plug is off (switch.plug)"),
        ("unloaded", "Its plug is off (switch.plug)"),
    ]
    await _pass(hass, freezer, 3600)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert alerts == [] and not _issue(hass, state.device_id)
    assert [action for action, _ in _log(od)].count("not_started") == 2

    # The next time it wakes, it starts at try 1 again.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await _later(hass, freezer, od, 61)
    assert _log(od)[-1] == ("not_started", "Try 2 in 1 min")


async def test_one_try_is_as_it_always_was(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, {**PLUG_OFF, "tries": 1})
    await _wake(hass, freezer, od, "error")
    assert (tv.state, state.tries, state.try_at) == (ConfigEntryState.SETUP_ERROR, 0, None)
    assert _log(od)[-1] == ("set_up_failed", "Back on duty")
    hass.data.pop(FAIL)
    await _pass(hass, freezer, 3600)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert state.not_back


async def test_a_start_that_works_is_logged_as_ever(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, None)
    assert (tv.state, state.tries) == (ConfigEntryState.LOADED, 0)
    assert _log(od)[-1] == ("set_up", "Back on duty")


# ---------------------------------------------------------------------- what Off Duty leaves alone


async def test_what_home_assistant_tries_again_itself_is_left_alone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, True)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    assert (state.tries, state.try_at) == (1, None)
    assert _log(od)[-1] == ("not_started", "Home Assistant tries again by itself")
    shown = _shown(od, state.device_id)
    assert (shown["tries"], shown["tries_of"], shown["try_at"]) == (1, 4, None)
    assert not od.runtime_data._try_timers

    # Off Duty sets nothing up: the entry stays as Home Assistant has it, and the alert comes when it always did.
    hass.data[FAIL] = "error"
    await _later(hass, freezer, od, 9 * 60)
    assert not state.not_back
    await _later(hass, freezer, od, 61)
    assert state.not_back and (state.tries, state.try_at) == (1, None)
    assert [action for action, _ in _log(od)].count("not_started") == 1

    hass.data.pop(FAIL)
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    assert state.tries == 0 and not state.not_back
    assert _log(od)[-2:] == [("found", "Back online"), ("set_up", "Home Assistant tried again")]


async def test_when_home_assistant_stops_trying_off_duty_takes_over(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, True)
    hass.data[FAIL] = "error"
    # As when one of Home Assistant's own tries ends in an error that it does not try again.
    await hass.config_entries.async_reload(tv.entry_id)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    await evaluate(hass, od)
    assert state.tries == 1 and state.try_at is not None
    assert _log(od)[-1] == ("not_started", "Try 2 in 1 min")
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert _log(od)[-1] == ("set_up", "On try 2")


async def test_somebody_who_reloads_it_ends_the_tries(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, "error")
    hass.data.pop(FAIL)
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert (state.tries, state.try_at) == (0, None)
    assert _log(od)[-1] == ("set_up", "It started without another try")


async def test_an_integration_that_asks_to_sign_in_is_not_tried_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, "auth")
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert any(tv.async_get_active_flows(hass, {"reauth"}))
    await _later(hass, freezer, od, 61)
    await _pass(hass, freezer, 3600)
    assert (state.tries, state.try_at) == (0, None)
    assert [line for line in _log(od) if line[0] in ("not_started", "set_up_failed")][-1] == (
        "set_up_failed",
        "It asks to sign in again",
    )
    # Not one more login with the wrong password.
    assert [action for action, _ in _log(od)].count("not_started") <= 1


async def test_a_disabled_entry_is_left_alone(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    from homeassistant.config_entries import ConfigEntryDisabler

    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, "error")
    await hass.config_entries.async_set_disabled_by(tv.entry_id, ConfigEntryDisabler.USER)
    await _later(hass, freezer, od, 61)
    assert (state.tries, state.try_at) == (0, None)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert [action for action, _ in _log(od)].count("not_started") == 1


# ---------------------------------------------------------------------- one integration, one row of tries


async def test_devices_of_one_integration_share_the_tries(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    both = await add_fake_entry(hass, ["printer", "spool"])
    printer, spool = device_id(hass, "printer"), device_id(hass, "spool")
    od = await add_off_duty(hass, {printer: {**PLUG_OFF, "tries": 2}, spool: {**PLUG_OFF, "tries": 3}})
    await evaluate(hass, od)
    assert both.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, freezer, od, "error")
    states = od.runtime_data.devices
    assert states[printer].tries == states[spool].tries == 1
    assert states[printer].try_at == states[spool].try_at
    # The most that one of them asks for.
    assert _shown(od, printer)["tries_of"] == _shown(od, spool)["tries_of"] == 3
    await _later(hass, freezer, od, 61)
    await _later(hass, freezer, od, 121)
    assert _log(od)[-6:] == [
        ("not_started", "Try 2 in 1 min"),
        ("not_started", "Try 2 in 1 min"),
        ("not_started", "Try 3 in 2 min"),
        ("not_started", "Try 3 in 2 min"),
        ("set_up_failed", "Gave up after 3 tries"),
        ("set_up_failed", "Gave up after 3 tries"),
    ]


async def test_a_rule_for_the_whole_integration_tries_once_for_all(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass, {**PLUG_OFF, "whole_integration": True, "tries": 2}, ("printer", "spool"))
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {state.device_id: od.options["devices"][state.device_id]}}
    )
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED and len(od.runtime_data.devices) == 1
    await _wake(hass, freezer, od, "error")
    assert state.tries == 1
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert _log(od)[-2:] == [("not_started", "Try 2 in 1 min"), ("set_up", "On try 2")]


# ---------------------------------------------------------------------- Now, reload, restart


async def test_now_makes_the_next_try_at_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_ws_client: Any
) -> None:
    tv, od, state = await _asleep(hass)
    client = await hass_ws_client(hass)
    # Nothing to try: nothing happens.
    assert (await _call(client, "try/now", device_id=state.device_id))["success"]
    assert tv.state is ConfigEntryState.NOT_LOADED
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 5)
    assert (await _call(client, "try/now", device_id=state.device_id))["success"]
    assert state.tries == 2
    assert _log(od)[-1] == ("not_started", "Try 3 in 2 min")
    hass.data.pop(FAIL)
    assert (await _call(client, "try/now", device_id=state.device_id))["success"]
    assert tv.state is ConfigEntryState.LOADED
    assert _log(od)[-1] == ("set_up", "On try 3")
    assert (await _call(client, "try/now", device_id="gone"))["success"]


async def test_the_tries_go_on_after_a_reload_of_off_duty(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 61)
    try_at = state.try_at
    assert state.tries == 2 and try_at is not None

    # Another number of tries is another rule: the tries so far still count.
    rule = {**PLUG_OFF, "tries": 3}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: rule}})
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    assert (state.tries, state.try_at) == (2, try_at)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert _shown(od, state.device_id)["tries_of"] == 3
    await _pass(hass, freezer, 121)
    assert _log(od)[-1] == ("set_up_failed", "Gave up after 3 tries")


def test_the_tries_are_stored_and_an_old_store_loads() -> None:
    at = datetime.fromisoformat("2026-12-24T07:03:00.000123+00:00")
    state = DeviceState("tv", "TV", dict(PLUG_OFF), tries=2, try_at=at)
    saved = state.saved()
    assert (saved["tries"], saved["try_at"]) == (2, at.isoformat())
    for reloading in (True, False):
        again = DeviceState("tv", "TV", dict(PLUG_OFF))
        again.restore(saved, reloading)
        assert (again.tries, again.try_at) == (2, at)
    # Written before there were tries, or edited by hand.
    old = {k: v for k, v in saved.items() if k not in ("tries", "try_at")}
    for stored_tries in (
        old,
        {**old, "tries": None},
        {**old, "tries": "x", "try_at": "soon"},
        {**old, "try_at": at.isoformat()},
    ):
        again = DeviceState("tv", "TV", dict(PLUG_OFF))
        again.restore(stored_tries, False)
        assert (again.tries, again.try_at) == (0, None)
    # A device that must stay on has no tries.
    must = DeviceState("tv", "TV", {"rule": "must_stay_on"})
    must.restore(saved, True)
    assert (must.tries, must.try_at) == (0, None)


async def test_after_a_restart_the_tries_carry_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    tv, od, state = await _asleep(hass)
    await _wake(hass, freezer, od, "error")
    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    kept = hass_storage[DOMAIN]["data"]["states"][state.device_id]
    assert kept["tries"] == 1 and kept["try_at"]
    # A restart: Home Assistant set the integration up itself, and it failed again.
    hass.data[DOMAIN].pop("unloaded", None)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    assert state.tries == 1
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert _log(od)[-1] == ("set_up", "On try 2")


# ---------------------------------------------------------------------- setting it


async def test_the_panel_saves_the_tries_and_copies_them(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["trailer"])
    tv, trailer = device_id(hass, "lounge_tv"), device_id(hass, "trailer")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    rule = {**PLUG_OFF, "tries": 2, "boot_delay": 5}
    assert (await _call(client, "rule/set", device_id=tv, rule=rule, also=[trailer]))["success"]
    await hass.async_block_till_done()
    # The boot delay is the device's own. How often to try again unloads nothing, so it goes along.
    assert od.options["devices"] == {tv: rule, trailer: {**PLUG_OFF, "tries": 2}}
    assert not (await _call(client, "rule/set", device_id=tv, rule={**PLUG_OFF, "tries": 7}))["success"]


async def test_the_options_flow_asks_for_the_tries(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {})
    result = await hass.config_entries.options.async_init(od.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"device": tv, "rule": "plug_off"})
    assert "tries" in {str(key) for key in result["data_schema"].schema}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entity": "switch.plug", "tries": 2})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == {**PLUG_OFF, "tries": 2}
