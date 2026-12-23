"""The away rule: a device is off duty while one person is away, or while nobody is home."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.names import why
from custom_components.off_duty.rules import PowerTrack, away_long, combine, is_away, rule_says_off

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
ALEX = {"rule": "away", "person": "person.alex", "minutes": 5}
EVERYBODY = {"rule": "away", "minutes": 5}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


def _person(hass: HomeAssistant, name: str, state: str, trackers: list[str] | None = None) -> None:
    trackers = [f"device_tracker.{name}_phone"] if trackers is None else trackers
    hass.states.async_set(f"person.{name}", state, {"friendly_name": name.title(), "device_trackers": trackers})


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# ---------------------------------------------------------------------- the pure checks


def test_who_counts_as_away() -> None:
    assert is_away(["not_home"]) is True
    # Another zone than home is away as well.
    assert is_away(["Work", "not_home"]) is True
    assert is_away(["home"]) is False
    # One person at home is enough, whatever is known about the others.
    assert is_away(["not_home", "home", "unknown"]) is False
    # Somebody who cannot be located could be at home.
    assert is_away(["not_home", "unknown"]) is None
    assert is_away(["unavailable"]) is None
    assert is_away([None]) is None
    assert is_away([]) is None


def test_away_counts_after_the_minutes_and_ends_at_once() -> None:
    track = PowerTrack()
    assert away_long(["not_home"], 5, track, NOW) is False
    assert away_long(["not_home"], 5, track, NOW + timedelta(minutes=4, seconds=59)) is False
    assert away_long(["not_home"], 5, track, NOW + timedelta(minutes=5)) is True
    assert away_long(["home"], 5, track, NOW + timedelta(minutes=6)) is False
    assert track.below_since is None
    # Away again starts the wait again.
    assert away_long(["not_home"], 5, track, NOW + timedelta(minutes=7)) is False
    assert away_long(["not_home"], 5, track, NOW + timedelta(minutes=12)) is True


def test_an_unknown_person_neither_starts_nor_ends_the_wait() -> None:
    track = PowerTrack()
    assert away_long(["unknown"], 5, track, NOW) is False
    assert away_long(["unknown"], 5, track, NOW + timedelta(hours=5)) is False
    assert track.below_since is None
    assert away_long(["not_home"], 5, track, NOW) is False
    # The phone drops out while its owner is away: the wait goes on, and so does the answer after it.
    assert away_long(["unavailable"], 5, track, NOW + timedelta(minutes=3)) is False
    assert away_long(["unavailable"], 5, track, NOW + timedelta(minutes=5)) is True
    assert away_long([None], 5, track, NOW + timedelta(hours=5)) is True


def test_the_reason_names_the_person_or_nobody() -> None:
    answer = {"entity_state": None, "sun_state": None, "switch_on": False, "local": NOW}
    later = NOW + timedelta(minutes=5)
    track = PowerTrack()
    assert rule_says_off(ALEX, **answer, now=NOW, track=track, people=["not_home"], person_name="Alex") == (False, "")
    assert rule_says_off(ALEX, **answer, now=later, track=track, people=["not_home"], person_name="Alex") == (
        True,
        "Alex is away",
    )
    track = PowerTrack(below_since=NOW)
    assert rule_says_off(EVERYBODY, **answer, now=later, track=track, people=["not_home", "Work"]) == (
        True,
        "Nobody is home",
    )
    # Without the minutes key: 5 minutes.
    track = PowerTrack(below_since=NOW)
    assert (
        rule_says_off({"rule": "away"}, **answer, now=NOW + timedelta(minutes=4), track=track, people=["x"])[0] is False
    )
    assert rule_says_off({"rule": "away"}, **answer, now=later, track=track, people=["x"])[0] is True
    # As a second reason the name keeps its capital; "Nobody" does not.
    both = {**PLUG_OFF, "join": "and", "second": ALEX}
    assert combine(both, [(True, "Its plug is off (switch.plug)"), (True, "Alex is away")])[1] == (
        "Its plug is off (switch.plug) and Alex is away"
    )
    both = {**PLUG_OFF, "join": "and", "second": EVERYBODY}
    assert combine(both, [(True, "Its plug is off (switch.plug)"), (True, "Nobody is home")])[1] == (
        "Its plug is off (switch.plug) and nobody is home"
    )


# ---------------------------------------------------------------------- with real entries


async def _printer(hass: HomeAssistant, rule: dict[str, Any], alex: str = "home", sam: str = "home"):
    install_fake(hass)
    _person(hass, "alex", alex)
    _person(hass, "sam", sam)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {dev: rule})
    return printer, od, od.runtime_data.devices[dev]


async def test_off_duty_while_one_person_is_away(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    printer, od, state = await _printer(hass, ALEX)
    await evaluate(hass, od)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED

    _person(hass, "alex", "not_home")
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert not state.off_duty
    freezer.tick(timedelta(minutes=4))
    await evaluate(hass, od)
    assert not state.off_duty
    freezer.tick(timedelta(minutes=1, seconds=1))
    await evaluate(hass, od)
    assert state.off_duty and state.reason == "Alex is away"
    assert printer.state is ConfigEntryState.NOT_LOADED
    # Sam, who is home, does not matter for this rule.

    _person(hass, "alex", "home")
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert not state.off_duty
    assert od.runtime_data.log[-1]["reason"] == "Rule no longer applies"


async def test_a_short_time_away_does_not_count(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    printer, od, state = await _printer(hass, ALEX)
    _person(hass, "alex", "not_home")
    freezer.tick(timedelta(minutes=4))
    await evaluate(hass, od)
    _person(hass, "alex", "home")
    await evaluate(hass, od)
    _person(hass, "alex", "not_home")
    freezer.tick(timedelta(minutes=4))
    await evaluate(hass, od)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED


async def test_off_duty_while_nobody_is_home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    printer, od, state = await _printer(hass, EVERYBODY, alex="not_home")
    # Somebody without a device tracker is unknown for ever, and is left out.
    _person(hass, "kid", "unknown", trackers=[])
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert not state.off_duty, "Sam is home"

    _person(hass, "sam", "Work")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    assert state.off_duty and state.reason == "Nobody is home"
    assert printer.state is ConfigEntryState.NOT_LOADED

    _person(hass, "sam", "home")
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert not state.off_duty


@pytest.mark.parametrize("gone", ["unknown", "unavailable"])
async def test_an_unknown_person_keeps_the_last_answer(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, gone: str
) -> None:
    printer, od, state = await _printer(hass, EVERYBODY)
    _person(hass, "alex", "not_home")
    _person(hass, "sam", gone)
    await evaluate(hass, od)
    freezer.tick(timedelta(hours=2))
    await evaluate(hass, od)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED, "Sam could be at home"

    _person(hass, "sam", "not_home")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    assert state.off_duty
    _person(hass, "sam", gone)
    freezer.tick(timedelta(hours=2))
    await evaluate(hass, od)
    assert state.off_duty and state.reason == "Nobody is home"
    assert not state.problem


async def test_the_rule_listens_to_its_people(hass: HomeAssistant) -> None:
    _printer_entry, od, _state = await _printer(hass, ALEX)
    assert "person.alex" in od.runtime_data._tracked_entities()
    assert "person.sam" not in od.runtime_data._tracked_entities()
    # Also a person who is not there yet.
    dev = next(iter(od.options["devices"]))
    gone = {"rule": "away", "person": "person.later"}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: gone}})
    await hass.async_block_till_done()
    assert "person.later" in od.runtime_data._tracked_entities()
    _person(hass, "kid", "unknown", trackers=[])
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {next(iter(od.options["devices"])): EVERYBODY}}
    )
    await hass.async_block_till_done()
    tracked = od.runtime_data._tracked_entities()
    assert {"person.alex", "person.sam"} <= set(tracked) and "person.kid" not in tracked


async def test_the_wait_survives_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    printer, od, state = await _printer(hass, ALEX, alex="not_home")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=3))
    await evaluate(hass, od)
    assert not state.off_duty
    # Any change of the options reloads Off Duty.
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    assert state.checks[0].track.below_since is not None
    freezer.tick(timedelta(minutes=2, seconds=1))
    await evaluate(hass, od)
    assert state.off_duty, "3 minutes before the reload and 2 after it"
    assert printer.state is ConfigEntryState.NOT_LOADED

    # And off duty stays off duty, without a new line in the log.
    lines = len(od.runtime_data.log)
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 60})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices[state.device_id].off_duty
    assert len(od.runtime_data.log) == lines


async def test_a_restart_does_not_count_as_away(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """After a restart the persons are unknown until their trackers are back: nothing may change in that time."""
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    saved = {
        "rule": EVERYBODY,
        "off_duty": False,
        "reason": "",
        "since": None,
        "checks": [{"off": False, "reason": "", "below_since": None}],
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    _person(hass, "alex", "unknown")
    _person(hass, "sam", "unknown")
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: EVERYBODY})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    freezer.tick(timedelta(hours=1))
    await evaluate(hass, od)
    assert not state.off_duty and not state.problem and state.checks[0].track.below_since is None


async def test_the_wait_and_the_answer_survive_a_restart(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    since = (datetime.now(UTC) - timedelta(minutes=4)).isoformat()
    saved = {
        "rule": ALEX,
        "off_duty": False,
        "reason": "",
        "since": None,
        "checks": [{"off": False, "reason": "", "below_since": since}],
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    # The person entity is not there yet while Home Assistant starts.
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: ALEX})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    assert not state.problem and state.checks[0].track.below_since is not None
    _person(hass, "alex", "unknown")
    await evaluate(hass, od)
    _person(hass, "alex", "not_home")
    freezer.tick(timedelta(minutes=1, seconds=1))
    await evaluate(hass, od)
    assert state.off_duty, "4 minutes before the restart and 1 after it"
    assert printer.state is ConfigEntryState.LOADED, "nothing is unloaded before Home Assistant has started"


async def test_a_person_who_is_gone_leaves_the_device_on_duty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    printer, od, state = await _printer(hass, ALEX, alex="not_home")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED

    hass.states.async_remove("person.alex")
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == "away_gone"
    assert od.runtime_data.log[-1]["reason"] == "Its rule no longer works"
    assert od.runtime_data.snapshot()["devices"][0]["problem"] == "away_gone"

    # Back, and still away: the wait starts again.
    _person(hass, "alex", "not_home")
    await evaluate(hass, od)
    assert not state.off_duty and not state.problem
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    assert state.off_duty


async def test_a_rule_that_cannot_work_says_why(hass: HomeAssistant) -> None:
    _printer_entry, od, state = await _printer(hass, EVERYBODY)
    _person(hass, "alex", "unknown", trackers=[])
    _person(hass, "sam", "unknown", trackers=[])
    await evaluate(hass, od)
    assert state.problem == "away_nobody" and not state.off_duty

    dev = state.device_id
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: ALEX}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].problem == "away_untracked"
    # With a second condition joined by "or", that one still works.
    hass.states.async_set("switch.plug", "off")
    both = {**ALEX, "join": "or", "second": PLUG_OFF}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: both}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert state.problem == "away_untracked" and state.off_duty


async def test_saving_refuses_a_rule_that_cannot_work(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)

    async def refused(rule: dict[str, Any]) -> str:
        answer = await _call(client, "rule/set", device_id=dev, rule=rule)
        assert not answer["success"]
        return answer["error"]["code"]

    assert await refused({"rule": "away"}) == "away_nobody"
    assert await refused(ALEX) == "away_gone"
    _person(hass, "alex", "unknown", trackers=[])
    assert await refused(ALEX) == "away_untracked"
    assert await refused({"rule": "away"}) == "away_nobody"
    assert await refused({**PLUG_OFF, "join": "or", "second": ALEX}) == "away_untracked"
    # A tracker of the integration that would be unloaded could never say that somebody is home again.
    own = er.async_get(hass).async_get_entity_id("sensor", FAKE, "office_printer_power")
    _person(hass, "alex", "home", trackers=[own])
    assert await refused(ALEX) == "away_own_tracker"
    assert await refused({"rule": "away"}) == "away_own_tracker"
    assert await refused({"rule": "away", "person": "switch.plug"}) == "invalid_format"
    assert await refused({"rule": "away", "minutes": 0}) == "invalid_format"
    assert await refused({"rule": "away", "minutes": 1441}) == "invalid_format"
    assert od.options["devices"] == {}

    _person(hass, "alex", "home")
    assert (await _call(client, "rule/set", device_id=dev, rule=ALEX))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == ALEX
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "away"}))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == {"rule": "away"}
    second = {**PLUG_OFF, "join": "and", "second": {"rule": "away", "person": "person.alex"}}
    assert (await _call(client, "rule/set", device_id=dev, rule=second))["success"]


async def test_a_copy_for_another_device_is_checked_for_that_device(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    await add_fake_entry(hass, ["router"])
    printer, router = device_id(hass, "office_printer"), device_id(hass, "router")
    od = await add_off_duty(hass, {})
    own = er.async_get(hass).async_get_entity_id("sensor", FAKE, "router_power")
    _person(hass, "alex", "home", trackers=[own])
    client = await hass_ws_client(hass)
    answer = await _call(client, "rule/set", device_id=printer, rule=ALEX, also=[router])
    assert answer["error"]["code"] == "away_own_tracker"
    assert answer["error"]["translation_placeholders"] == {"name": "Router"}
    assert od.options["devices"] == {}


async def test_the_options_flow_saves_an_away_rule(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {})

    async def rule_step() -> str:
        flow = await hass.config_entries.options.async_init(od.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"device": dev, "rule": "away"})
        assert flow["step_id"] == "rule"
        return flow["flow_id"]

    result = await hass.config_entries.options.async_configure(await rule_step(), {"minutes": 5})
    assert result["errors"] == {"person": "away_nobody"}
    _person(hass, "alex", "home")
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"minutes": 10})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {"rule": "away", "minutes": 10.0}
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_configure(
        await rule_step(), {"person": "person.alex", "minutes": 5}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {"rule": "away", "person": "person.alex", "minutes": 5.0}


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    _person(hass, "alex", "not_home")
    assert await why(hass, [ALEX], None) == "Alex is away"
    assert await why(hass, [EVERYBODY], None) == "nobody is home"
    assert await why(hass, [{"rule": "away", "person": "person.gone"}], None) == "person.gone is away"
