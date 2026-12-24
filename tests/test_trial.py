"""A rule on trial (`trial_until`): nothing is unloaded, Off Duty notes what the rule would have done."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import (
    DOMAIN,
    EVENT_CHANGED,
    EVENT_MISSING,
    EVENT_NOT_BACK,
    EVENT_SWITCHED_OFF,
)
from custom_components.off_duty.rules import conditions, parts, stored
from custom_components.off_duty.trial import Trial, is_over, on_trial, until_of
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
REASON = "Its plug is off (switch.plug)"
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"
TV = "sensor.lounge_tv"


def _in(days: float = 7, **more: float) -> str:
    return (datetime.now(UTC) + timedelta(days=days, **more)).isoformat()


def _trial(days: float = 7, **rule: Any) -> dict[str, Any]:
    return {**PLUG_OFF, **rule, "trial_until": _in(days)}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _tv(hass: HomeAssistant, rule: dict | None = None, plug: str = "on", **options: Any):
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule or _trial()}, **options)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


async def _plug(hass: HomeAssistant, od: Any, value: str, tv: str | None = None) -> None:
    """Switch the plug, and say what the television does at that moment."""
    hass.states.async_set("switch.plug", value)
    if tv is not None:
        hass.states.async_set(TV, tv)
    await evaluate(hass, od)


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


def _actions(od: Any) -> list[str]:
    return [line["action"] for line in od.runtime_data.log]


# ---------------------------------------------------------------------- the setting


def test_which_rules_are_on_trial() -> None:
    assert on_trial(_trial()) and not on_trial(PLUG_OFF)
    # What somebody does on purpose, and must stay on, are never on trial, whatever is in edited storage.
    for kind in ("switch", "manual", "must_stay_on"):
        assert not on_trial({"rule": kind, "trial_until": _in()})
    # A moment that cannot be read is a trial that is over: nothing is unloaded, somebody has to decide.
    for broken in ("soon", None, 7, "2026-12-24T10:00:00"):
        rule = {**PLUG_OFF, "trial_until": broken}
        assert on_trial(rule) and until_of(rule) is None and is_over(rule, datetime.now(UTC))
    assert not is_over(_trial(), datetime.now(UTC)) and is_over(_trial(-1), datetime.now(UTC))


def test_the_trial_is_of_the_rule_not_of_a_condition() -> None:
    rule = _trial()
    both = {**rule, "join": "and", "second": {"rule": "sun_down"}}
    assert conditions(both) == [PLUG_OFF, {"rule": "sun_down"}]
    assert parts(rule) == parts(PLUG_OFF)
    combined = {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "away"}]}
    assert stored({**combined, "trial_until": rule["trial_until"]})["trial_until"] == rule["trial_until"]


def test_how_a_trial_is_asked_for(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-24 10:00:00.5+00:00")
    assert RULE_SCHEMA({**PLUG_OFF, "trial_days": "7"}) == {**PLUG_OFF, "trial_until": "2026-12-31T10:00:00+00:00"}
    # The end of a trial that is going on comes back as it was, in whatever time zone it was written.
    assert RULE_SCHEMA({**PLUG_OFF, "trial_until": "2026-12-26T11:00:00+01:00"})["trial_until"] == (
        "2026-12-26T10:00:00+00:00"
    )
    # One that is over stays over: saving its rule again does not make it real.
    assert RULE_SCHEMA({**PLUG_OFF, "trial_until": "2026-12-01T10:00:00+00:00"})["trial_until"].startswith("2026-12-01")
    # Asked for again: the days count from now.
    assert RULE_SCHEMA({**PLUG_OFF, "trial_until": "2026-12-01T10:00:00+00:00", "trial_days": 1})["trial_until"] == (
        "2026-12-25T10:00:00+00:00"
    )
    three = {"rule": "combined", "join": "and", "conditions": [PLUG_OFF, {"rule": "sun_down"}, {"rule": "away"}]}
    assert RULE_SCHEMA({**three, "trial_days": 30})["trial_until"] == "2027-01-23T10:00:00+00:00"
    assert GROUP_RULE_SCHEMA({**PLUG_OFF, "trial_days": 2, "wait": 3})["trial_until"] == "2026-12-26T10:00:00+00:00"
    assert "trial_days" not in GROUP_RULE_SCHEMA({**three, "trial_days": 2})
    for refused in (
        {**PLUG_OFF, "trial_days": 0},
        {**PLUG_OFF, "trial_days": 31},
        {**PLUG_OFF, "trial_days": "a week"},
        {**PLUG_OFF, "trial_until": "next week"},
        {**PLUG_OFF, "trial_until": "2026-12-26T10:00:00"},
        {**PLUG_OFF, "trial_until": "2027-02-01T10:00:00+00:00"},
        {"rule": "manual", "trial_days": 3},
        {"rule": "switch", "trial_days": 3},
        {"rule": "switch", "join": "or", "second": PLUG_OFF, "trial_days": 3},
        {"rule": "must_stay_on", "trial_days": 3},
        {"rule": "must_stay_on", "trial_until": "2026-12-26T10:00:00+00:00"},
    ):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(refused)


# ---------------------------------------------------------------------- the record alone


def test_the_share_of_a_period_the_device_was_gone() -> None:
    at = datetime(2026, 12, 24, 10, tzinfo=UTC)
    trial = Trial()
    trial.begin(at, REASON)
    trial.look(at, False)
    trial.look(at + timedelta(seconds=30), True)  # available for 30 s, then gone
    trial.look(at + timedelta(seconds=90), True)
    trial.look(at + timedelta(seconds=120), True)
    assert trial.end(at + timedelta(seconds=120))["off"] == 0.75
    # Nothing is known about the time in which nobody looked.
    trial.begin(at, REASON)
    trial.look(at, None)
    assert trial.end(at + timedelta(hours=1))["off"] is None
    assert trial.end(at) is None, "nothing is going on"


def test_what_is_not_a_record_gives_an_empty_one() -> None:
    for broken in (None, "yes", [], {"count": "many"}, {"seconds": []}):
        assert Trial.restored(broken, True) == Trial()
    kept = Trial.restored({"count": 2, "periods": ["x", {"start": "a"}], "start": "nonsense"}, True)
    assert (kept.count, kept.periods, kept.start) == (2, [{"start": "a"}], None)


# ---------------------------------------------------------------------- nothing real happens


async def test_nothing_is_unloaded_and_no_event_fires(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**_trial(), "boot_delay": 0}, show_reason=True)
    events = [async_capture_events(hass, e) for e in (EVENT_CHANGED, EVENT_NOT_BACK, EVENT_MISSING, EVENT_SWITCHED_OFF)]

    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 3600)
    assert (state.off_duty, state.unloaded, state.since) == (False, False, None)
    assert tv.state is ConfigEntryState.LOADED and tv.title == "lounge_tv"
    sensor = hass.states.get(OFF_DUTY)
    assert sensor.state == "off"
    assert sensor.attributes["trial"] is True and sensor.attributes["reason"] is None
    # What Shepherd reads is all there, and says "on duty".
    assert {"device_id", "rule", "since", "reason", "included_devices"} <= set(sensor.attributes)
    assert hass.states.get("sensor.off_duty_devices_off_duty").state == "0"
    shown = _shown(od, state.device_id)
    assert shown["off_duty"] is False and shown["unloaded"] is False
    assert shown["trial"]["since"] and shown["trial"]["count"] == 0 and shown["trial"]["over"] is False

    await _plug(hass, od, "on", "42")
    await _pass(hass, freezer, 3600)
    assert tv.state is ConfigEntryState.LOADED
    assert events == [[], [], [], []]
    assert [(line["action"], line["reason"]) for line in od.runtime_data.log] == [
        ("trial_off", REASON),
        ("trial_on", "It was unavailable 100% of that time"),
    ]
    # The week's summary counts what was done, and nothing was.
    week = od.runtime_data.snapshot()["week"]
    assert (week["unloaded"], week["set_up"], week["failed"]) == (0, 0, 0)
    assert not hass.states.get(OFF_DUTY).attributes["not_back"]


async def test_a_rule_that_is_real_is_not_changed(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, PLUG_OFF)
    await _plug(hass, od, "off")
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(OFF_DUTY).attributes["trial"] is False
    assert _shown(od, state.device_id)["trial"] is None
    assert "trial" not in od.runtime_data._data()["states"][state.device_id]


async def test_the_wait_of_the_rule_counts_on_trial_too(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass, _trial(wait=5))
    await _plug(hass, od, "off")
    await _pass(hass, freezer, 60)
    assert state.waiting_until and state.trial.start is None and od.runtime_data.log == []
    await _plug(hass, od, "on")
    await _plug(hass, od, "off")
    await _pass(hass, freezer, 301)
    assert state.trial.start and _actions(od) == ["trial_off"]


# ---------------------------------------------------------------------- what it would have done


async def test_a_device_that_was_really_off(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass)
    for _ in range(2):
        await _plug(hass, od, "off")
        # Its integration notices a little later that the device is gone.
        await _pass(hass, freezer, 30)
        hass.states.async_set(TV, "unavailable")
        await evaluate(hass, od)
        await _pass(hass, freezer, 3570)
        await _plug(hass, od, "on", "42")
        await _pass(hass, freezer, 600)
    trial = _shown(od, state.device_id)["trial"]
    assert (trial["count"], trial["real"], trial["unfit"], trial["seconds"]) == (2, 2, 0, 7200)
    assert trial["since"] is None
    assert [p["off"] for p in trial["periods"]] == [0.99, 0.99]
    assert trial["periods"][0]["reason"] == REASON
    start, end = (datetime.fromisoformat(trial["periods"][0][key]) for key in ("start", "end"))
    assert end - start == timedelta(hours=1)
    assert od.runtime_data.log[-1]["reason"] == "It was unavailable 99% of that time"


async def test_a_device_that_stayed_on(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The rule says off duty while the device goes on answering: the rule does not fit."""
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    await _pass(hass, freezer, 1800)
    hass.states.async_set(TV, "57")
    await evaluate(hass, od)
    await _pass(hass, freezer, 1800)
    await _plug(hass, od, "on")
    trial = _shown(od, state.device_id)["trial"]
    assert (trial["count"], trial["real"], trial["unfit"]) == (1, 0, 1)
    assert trial["periods"][0]["off"] == 0
    assert od.runtime_data.log[-1]["reason"] == "It was unavailable 0% of that time"
    assert tv.state is ConfigEntryState.LOADED


async def test_gone_for_less_than_half_of_the_time_is_not_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    await _pass(hass, freezer, 600)
    hass.states.async_set(TV, "unavailable")
    await evaluate(hass, od)
    await _pass(hass, freezer, 400)
    await _plug(hass, od, "on", "42")
    assert (state.trial.real, state.trial.unfit) == (0, 1)
    assert state.trial.periods[0]["off"] == 0.4


async def test_only_the_last_periods_are_kept_and_all_are_counted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _, od, state = await _tv(hass)
    for _ in range(7):
        await _plug(hass, od, "off", "unavailable")
        await _pass(hass, freezer, 60)
        await _plug(hass, od, "on", "42")
        await _pass(hass, freezer, 60)
    assert (state.trial.count, state.trial.real, len(state.trial.periods)) == (7, 7, 5)


async def test_a_device_without_entities_gets_no_verdict(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    from homeassistant.helpers import entity_registry as er

    _, od, state = await _tv(hass)
    er.async_get(hass).async_update_entity(TV, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    await _plug(hass, od, "off")
    await _pass(hass, freezer, 600)
    await _plug(hass, od, "on")
    assert (state.trial.count, state.trial.real, state.trial.unfit) == (1, 0, 0)
    assert od.runtime_data.log[-1]["reason"] == "Rule no longer applies"


# ---------------------------------------------------------------------- reload and restart


async def test_the_record_goes_on_through_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off", "unavailable")
    start = state.trial.start
    await _pass(hass, freezer, 600)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await evaluate(hass, od)
    assert state.trial.start == start and state.trial.count == 0
    await _pass(hass, freezer, 600)
    await _plug(hass, od, "on", "42")
    assert (state.trial.count, state.trial.real, state.trial.seconds) == (1, 1, 1200)
    assert state.trial.periods[0]["off"] == 1
    assert _actions(od) == ["trial_off", "trial_on"]
    assert tv.state is ConfigEntryState.LOADED


def _stored(dev: str, state: dict[str, Any]) -> dict[str, Any]:
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: state}}}


async def test_a_restart_in_the_middle_of_a_period(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = _trial()
    start = datetime.now(UTC) - timedelta(hours=2)
    hass_storage["off_duty"] = _stored(
        dev,
        {
            "rule": rule,
            "off_duty": False,
            "checks": [{"off": True, "reason": REASON, "below_since": None}],
            "held_since": start.isoformat(),
            "trial": {
                "count": 3,
                "seconds": 9000,
                "real": 3,
                "unfit": 0,
                "periods": [],
                "over": False,
                "start": start.isoformat(),
                "reason": REASON,
                # Seen for an hour, and gone all that time. Then Home Assistant was down for an hour.
                "looked": 3600.0,
                "gone": 3600.0,
                "last": (start + timedelta(hours=1)).isoformat(),
                "was_gone": True,
            },
        },
    )
    # While Home Assistant starts the plug is not there yet, and no entity says anything about the device.
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: rule})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    assert state.trial.start == start and state.trial.last is None
    hass.states.async_set("switch.plug", "off")
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await hass.async_block_till_done()
    # The same period goes on: nothing is logged twice, and the television is on now.
    assert state.trial.start == start and od.runtime_data.log == []
    await evaluate(hass, od)
    await _pass(hass, freezer, 1200)
    await _plug(hass, od, "on")
    trial = _shown(od, dev)["trial"]
    assert (trial["count"], trial["real"], trial["unfit"]) == (4, 4, 0)
    # An hour gone and 20 minutes there. The hour of the restart is not counted either way.
    assert trial["periods"][-1]["off"] == 0.75
    assert tv.state is ConfigEntryState.LOADED


async def test_a_rule_that_stopped_holding_during_a_restart_ends_the_period(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = _trial()
    start = datetime.now(UTC) - timedelta(hours=2)
    hass_storage["off_duty"] = _stored(
        dev,
        {
            "rule": rule,
            "checks": [{"off": True, "reason": REASON, "below_since": None}],
            "held_since": start.isoformat(),
            "trial": {"start": start.isoformat(), "reason": REASON, "looked": 60, "gone": 60},
        },
    )
    hass.states.async_set("switch.plug", "on")
    od = await add_off_duty(hass, {dev: rule})
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert (state.trial.count, state.trial.real, state.trial.start) == (1, 1, None)
    assert _actions(od) == ["trial_on"]


async def test_a_store_from_before_trials_loads(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Written by a version without trials: a device that is off duty, whose rule then gets a trial."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    hass_storage["off_duty"] = _stored(
        dev,
        {
            "rule": PLUG_OFF,
            "off_duty": True,
            "reason": REASON,
            "since": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
            "checks": [{"off": True, "reason": REASON, "below_since": None}],
            "held_since": (datetime.now(UTC) - timedelta(hours=3)).isoformat(),
        },
    )
    od = await add_off_duty(hass, {dev: _trial()})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    # On trial from here: back on duty, and what the rule says is only noted.
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED
    assert state.trial.start and state.trial.count == 0
    assert [(line["action"], line["reason"]) for line in od.runtime_data.log] == [
        ("trial_off", REASON),
        ("on_duty", "Its rule is on trial"),
    ]
    saved = od.runtime_data._data()["states"][dev]["trial"]
    assert saved["start"] and saved["count"] == 0

    # And the same store with a rule that is real loads as ever.
    other = hass_storage["off_duty"]["data"]["states"][dev]
    assert Trial.restored(other.get("trial"), False) == Trial()


async def test_another_rule_starts_the_record_again(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    _, od, state = await _tv(hass)
    dev = state.device_id
    client = await hass_ws_client(hass)
    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 60)
    await _plug(hass, od, "on", "42")
    until = od.options["devices"][dev]["trial_until"]

    # A wait is not another rule, and the end of the trial stays where it was.
    assert (await _call(client, "rule/set", device_id=dev, rule={**PLUG_OFF, "trial_until": until, "wait": 2}))[
        "success"
    ]
    await hass.async_block_till_done()
    assert od.options["devices"][dev]["trial_until"] == until
    assert od.runtime_data.devices[dev].trial.count == 1

    other = {"rule": "entity", "entity": "switch.plug", "state": "off", "trial_until": until}
    assert (await _call(client, "rule/set", device_id=dev, rule=other))["success"]
    await hass.async_block_till_done()
    assert od.runtime_data.devices[dev].trial == Trial()


# ---------------------------------------------------------------------- the end of the trial


async def test_the_end_of_the_trial_does_not_make_the_rule_real(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass, _trial(1))
    events = async_capture_events(hass, EVENT_CHANGED)
    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 86400 - 600)
    assert not _shown(od, state.device_id)["trial"]["over"]
    await _pass(hass, freezer, 1200)
    trial = _shown(od, state.device_id)["trial"]
    # The period that was going on ends with the trial.
    assert trial["over"] is True and (trial["count"], trial["real"], trial["since"]) == (1, 1, None)
    assert trial["seconds"] == 86400
    assert [(line["action"], line["reason"]) for line in od.runtime_data.log] == [
        ("trial_off", REASON),
        ("trial_over", "Nothing is unloaded until you decide"),
    ]
    # The rule still holds, for days: nothing is unloaded, nothing more is noted, and the log says it once.
    await _pass(hass, freezer, 3 * 86400)
    await _plug(hass, od, "on", "42")
    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 3600)
    assert tv.state is ConfigEntryState.LOADED and not state.off_duty and events == []
    assert hass.states.get(OFF_DUTY).state == "off"
    assert _shown(od, state.device_id)["trial"]["count"] == 1
    assert len(od.runtime_data.log) == 2

    # Also not after a reload or with a new manager.
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await _pass(hass, freezer, 3600)
    assert tv.state is ConfigEntryState.LOADED and len(od.runtime_data.log) == 2
    assert _shown(od, state.device_id)["trial"]["over"] is True


async def test_a_trial_that_is_made_longer_goes_on(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    _, od, state = await _tv(hass, _trial(1))
    dev = state.device_id
    client = await hass_ws_client(hass)
    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 86400 + 60)
    assert state.trial.over and state.trial.count == 1
    assert (await _call(client, "rule/set", device_id=dev, rule={**PLUG_OFF, "trial_days": 3}))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert not state.trial.over and state.trial.count == 1 and state.trial.start
    assert _actions(od) == ["trial_off", "trial_over", "trial_off"]


# ---------------------------------------------------------------------- make it real


async def test_make_it_real(hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**_trial(), "boot_delay": 5, "wait": 1})
    dev = state.device_id
    client = await hass_ws_client(hass)
    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 3600)
    await _plug(hass, od, "on", "42")
    assert tv.state is ConfigEntryState.LOADED

    assert (await _call(client, "trial/end", device_id=dev))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == {**PLUG_OFF, "boot_delay": 5, "wait": 1}
    state = od.runtime_data.devices[dev]
    assert _shown(od, dev)["trial"] is None and state.trial == Trial()
    assert od.runtime_data.log[-1]["action"] == "trial_real"
    assert "trial" not in od.runtime_data._data()["states"][dev]

    # The next time the rule holds, the integration is unloaded.
    events = async_capture_events(hass, EVENT_CHANGED)
    await _plug(hass, od, "off")
    await _pass(hass, freezer, 61)
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED and len(events) == 1
    assert hass.states.get(OFF_DUTY).state == "on"

    again = await _call(client, "trial/end", device_id=dev)
    assert not again["success"] and again["error"]["code"] == "not_found"
    assert not (await _call(client, "trial/end", device_id="nobody"))["success"]


async def test_made_real_while_the_rule_holds_unloads_at_once(hass: HomeAssistant, hass_ws_client: Any) -> None:
    tv, od, state = await _tv(hass)
    client = await hass_ws_client(hass)
    await _plug(hass, od, "off", "unavailable")
    assert (await _call(client, "trial/end", device_id=state.device_id))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert _actions(od) == ["trial_off", "trial_real", "off_duty", "unloaded"]


async def test_make_it_real_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    _, od, state = await _tv(hass)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    answer = await _call(client, "trial/end", device_id=state.device_id)
    assert not answer["success"] and answer["error"]["code"] == "unauthorized"
    assert "trial_until" in od.options["devices"][state.device_id]


# ---------------------------------------------------------------------- by hand, holiday, wake


async def test_by_hand_and_holiday_are_real_during_a_trial(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass, {**_trial(), "boot_delay": 5})
    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 600)
    assert state.trial.start

    events = async_capture_events(hass, EVENT_CHANGED)
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED and len(events) == 1
    assert hass.states.get(OFF_DUTY).state == "on"
    # The period the rule had ends there: an unloaded integration says nothing about the device.
    assert (state.trial.count, state.trial.start, state.trial.seconds) == (1, None, 600)
    await _pass(hass, freezer, 3600)
    assert state.trial.count == 1 and state.trial.start is None

    # Cleared while the rule holds: back on duty, set up again, and the rule is only noted as before.
    await hass.services.async_call(DOMAIN, "clear", {"device_id": [state.device_id]}, blocking=True)
    await _pass(hass, freezer, 10)
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED
    assert state.trial.start and state.expected_since is None
    assert [(line["action"], line["reason"]) for line in od.runtime_data.log] == [
        ("trial_off", REASON),
        ("off_duty", "Set by hand"),
        ("unloaded", "Set by hand"),
        ("trial_off", REASON),
        ("on_duty", "Its rule is on trial"),
        ("set_up", "Back on duty"),
    ]
    # No alert that it did not come back: its rule says it is off.
    hass.states.async_set(TV, "unavailable")
    await _pass(hass, freezer, 7200)
    assert not state.not_back

    await od.runtime_data.async_start_holiday([state.device_id], None)
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED
    await od.runtime_data.async_end_holiday()
    await _pass(hass, freezer, 10)
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED


async def test_the_time_its_integration_is_still_unloaded_says_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """After something set by hand every entity is gone, because Off Duty unloaded them: not because the device is off."""
    tv, od, state = await _tv(hass, {**_trial(), "boot_delay": 600})
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.NOT_LOADED
    await _plug(hass, od, "off")
    await hass.services.async_call(DOMAIN, "clear", {"device_id": [state.device_id]}, blocking=True)
    await hass.async_block_till_done()
    assert state.trial.start and state.unloaded
    # Ten minutes of boot delay, then the television answers for eight minutes while its rule says off duty.
    await _pass(hass, freezer, 601)
    assert tv.state is ConfigEntryState.LOADED and hass.states.get(TV).state == "42"
    await evaluate(hass, od)
    await _pass(hass, freezer, 480)
    await _plug(hass, od, "on")
    assert state.trial.periods[0]["off"] == 0
    assert (state.trial.real, state.trial.unfit) == (0, 1)


async def test_a_wake_changes_nothing_for_a_device_on_trial(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off", "unavailable")
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [state.device_id]}, blocking=True)
    await _pass(hass, freezer, 600)
    assert not state.off_duty and tv.state is ConfigEntryState.LOADED
    assert "off_duty" not in _actions(od) and "unloaded" not in _actions(od)


# ---------------------------------------------------------------------- several devices


async def test_one_device_on_trial_keeps_a_shared_integration_loaded(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    both = await add_fake_entry(hass, ["lounge_tv", "lounge_box"])
    tv, box = device_id(hass, "lounge_tv"), device_id(hass, "lounge_box")
    od = await add_off_duty(hass, {tv: _trial(), box: PLUG_OFF})
    await _plug(hass, od, "off")
    assert od.runtime_data.devices[box].off_duty and not od.runtime_data.devices[tv].off_duty
    assert both.state is ConfigEntryState.LOADED


async def test_a_rule_on_trial_that_includes_the_other_devices_unloads_nothing(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    both = await add_fake_entry(hass, ["lounge_tv", "lounge_box"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {**_trial(), "whole_integration": True}})
    await _plug(hass, od, "off")
    assert both.state is ConfigEntryState.LOADED


async def test_a_follower_does_not_follow_a_device_on_trial(hass: HomeAssistant) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    cam_entry = await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    od = await add_off_duty(hass, {tv: _trial(), cam: {"rule": "follows", "device": tv}})
    await _plug(hass, od, "off")
    assert not od.runtime_data.devices[cam].off_duty and cam_entry.state is ConfigEntryState.LOADED


async def test_a_label_rule_on_trial(hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    hass.states.async_set("switch.plug", "on")
    tv_entry = await add_fake_entry(hass, ["lounge_tv"])
    cam_entry = await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    for dev in (tv, cam):
        dr.async_get(hass).async_update_device(dev, labels={label})
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "group/set", label=label, rule={**PLUG_OFF, "trial_days": 7}))["success"]
    await hass.async_block_till_done()
    assert "trial_until" in od.options["groups"][0] and "trial_days" not in od.options["groups"][0]

    await _plug(hass, od, "off", "unavailable")
    await _pass(hass, freezer, 600)
    await _plug(hass, od, "on", "42")
    devices = od.runtime_data.devices
    assert tv_entry.state is cam_entry.state is ConfigEntryState.LOADED
    # Each device has its own record: the television was off, the camera went on answering.
    assert (devices[tv].trial.real, devices[tv].trial.unfit) == (1, 0)
    assert (devices[cam].trial.real, devices[cam].trial.unfit) == (0, 1)
    assert _shown(od, cam)["from"]["id"] == label

    # Made real from one of its devices: the rule of the label is real, for both.
    assert (await _call(client, "trial/end", device_id=cam))["success"]
    await hass.async_block_till_done()
    assert od.options["groups"] == [{"label": label, **PLUG_OFF}] and od.options["devices"] == {}
    assert _actions(od)[-2:] == ["trial_real", "trial_real"]
    await _plug(hass, od, "off")
    assert tv_entry.state is cam_entry.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- saving


async def test_other_devices_get_the_trial_too(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    od = await add_off_duty(hass, {cam: {**PLUG_OFF, "boot_delay": 5}})
    client = await hass_ws_client(hass)
    rule = {"rule": "dates", "start": "10-01", "end": "05-01", "trial_days": 7}
    assert (await _call(client, "rule/set", device_id=tv, rule=rule, also=[cam]))["success"]
    await hass.async_block_till_done()
    until = od.options["devices"][tv]["trial_until"]
    # On trial is the safe way to start: the copy is on trial too, until the same moment.
    assert od.options["devices"][cam] == {
        "rule": "dates",
        "start": "10-01",
        "end": "05-01",
        "trial_until": until,
        "boot_delay": 5,
    }
    assert all(d["trial"] for d in od.runtime_data.snapshot()["devices"])


async def test_the_options_flow_asks_for_a_trial(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-24 10:00:00+00:00")
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "lounge_tv")
    options = hass.config_entries.options

    for kind, asked in (("manual", False), ("switch", False), ("must_stay_on", False), ("plug_off", True)):
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": dev, "rule": kind})
        assert ("trial_days" in result["data_schema"].schema) is asked, kind
    result = await options.async_configure(result["flow_id"], {"entity": "switch.plug", "trial_days": 7})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == {**PLUG_OFF, "trial_until": "2026-12-31T10:00:00+00:00"}

    # Left empty: the rule is real, as before.
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": dev, "rule": "plug_off"})
    result = await options.async_configure(result["flow_id"], {"entity": "switch.plug"})
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == PLUG_OFF
