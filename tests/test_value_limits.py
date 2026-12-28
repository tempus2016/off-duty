"""A must-stay-on device that answers, but reports a value that is not right: a freezer at -9 °C."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import EVENT_MISSING, EVENT_VALUE
from custom_components.off_duty.health import limit_passed
from custom_components.off_duty.renames import WAIT
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_battery_quiet import HOUR, LEAK, MISSING, Leak, _call, _stored

TEMP = "sensor.leak_temperature"
MINUTE = 60
RULE = {"rule": "must_stay_on", "value_entity": TEMP, "value_above": -15.0, "value_minutes": 30}
WRONG, FINE = "Leak: a value is wrong", "Leak: the value is fine again"


class Freezer(Leak):
    """The same rig, with a thermometer: every entity of it is told apart by name."""

    async def begin(self, temp: str = "-18", options: dict[str, Any] | None = None, **rule: Any) -> None:
        await self.install()
        self.add(TEMP, temp, "temperature", unit_of_measurement="°C")
        self.rule = {**RULE, **rule}
        self.od = await add_off_duty(
            self.hass, {self.dev: self.rule}, notify=["notify.mobile_app_pixel"], **(options or {})
        )
        await self.wait()

    async def temp(self, state: str, minutes: float = 0) -> None:
        self.hass.states.async_set(TEMP, state, {"unit_of_measurement": "°C", "friendly_name": "Freezer temperature"})
        await self.wait()
        if minutes:
            await self.wait(minutes * MINUTE)

    async def too_warm(self) -> None:
        await self.temp("-9", 30)
        assert self.state.value_wrong


@pytest.fixture
def box(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


# ---------------------------------------------------------------------- the alert


async def test_a_value_past_its_limit_is_told_after_the_minutes(box: Freezer) -> None:
    await box.begin()
    events = async_capture_events(box.hass, EVENT_VALUE)
    missing = async_capture_events(box.hass, EVENT_MISSING)
    await box.temp("-9", 29)
    assert box.sent == [] and box.issues == [] and not box.state.value_wrong
    # Nothing is shown before the alert.
    assert box.shown["value_wrong"] is False and box.shown["value"] is None and box.shown["value_since"] is None
    await box.wait(MINUTE)
    assert box.sent == [WRONG]
    assert box.messages == ["Freezer temperature: -9 °C. The limit is -15 °C, and it has been past it for 30 min."]
    assert box.tags == [f"off_duty_{box.dev}_value_wrong"]
    assert box.issues == [f"value_wrong_{box.dev}"]
    assert box.log == [("value_wrong", f"{TEMP}: -9 °C (limit -15 °C)")]
    assert [e.data for e in events] == [
        {"device_id": box.dev, "name": "Leak", "value_wrong": True, "entity_id": TEMP, "value": -9.0}
    ]
    # The device is there: it does not count as missing, and not as down.
    assert box.hass.states.get(MISSING).state == "off" and missing == []
    assert (box.attributes["value_wrong"], box.attributes["value"]) == (True, -9.0)
    assert box.attributes["value_since"] == box.shown["value_since"] == box.state.value_since.isoformat()
    assert box.shown["value"] == -9.0
    # Once, without repeats.
    await box.wait(48 * HOUR)
    assert box.sent == [WRONG]


async def test_back_inside_ends_it(box: Freezer) -> None:
    await box.begin()
    await box.too_warm()
    events = async_capture_events(box.hass, EVENT_VALUE)
    await box.temp("-16.5")
    assert box.sent == [WRONG, FINE] and box.messages[-1] == "Freezer temperature: -16.5 °C."
    assert box.issues == [] and not box.state.value_wrong
    assert box.log[-1] == ("value_ok", "Back within the limit: -16.5 °C")
    assert [(e.data["value_wrong"], e.data["value"]) for e in events] == [(False, -16.5)]
    assert box.attributes["value"] is None
    # The next time it gets its minutes again.
    await box.temp("-9", 29)
    assert len(box.sent) == 2
    await box.wait(MINUTE)
    assert box.sent[2:] == [WRONG]


async def test_a_value_on_the_limit_is_fine(box: Freezer) -> None:
    await box.begin()
    await box.temp("-15", 600)
    assert box.sent == [] and box.state.value_since is None
    # A hair past it is not.
    await box.temp("-14.99", 30)
    assert box.sent == [WRONG]
    # And back on it is the end.
    await box.temp("-15.0")
    assert box.sent == [WRONG, FINE]


async def test_a_moment_past_the_limit_is_no_alert(box: Freezer) -> None:
    """Somebody has the door open, or it defrosts: each time the count starts again."""
    await box.begin()
    for _ in range(5):
        await box.temp("-9", 25)
        await box.temp("-16", 5)
    assert box.sent == []


@pytest.mark.parametrize(
    ("limits", "value", "limit"),
    [
        ({"value_above": 8.0}, 8.0, None),
        ({"value_above": 8.0}, 8.1, 8.0),
        ({"value_above": 8.0}, -40.0, None),
        ({"value_below": 2.0}, 2.0, None),
        ({"value_below": 2.0}, 1.9, 2.0),
        ({"value_above": 8.0, "value_below": 2.0}, 5.0, None),
        ({"value_above": 8.0, "value_below": 2.0}, 9.0, 8.0),
        ({"value_above": 8.0, "value_below": 2.0}, 1.0, 2.0),
        ({"value_above": 0.0}, 0.1, 0.0),
        ({"value_below": 0.0}, -0.1, 0.0),
        ({"value_below": 0.0}, 0.0, None),
    ],
)
def test_which_limit_is_past(limits: dict[str, float], value: float, limit: float | None) -> None:
    assert limit_passed(limits, value) == limit


async def test_from_one_limit_past_the_other_goes_on(box: Freezer) -> None:
    """From too warm to too cold is not a moment of being fine."""
    await box.begin("5", value_above=8.0, value_below=2.0)
    await box.temp("9", 20)
    await box.temp("1", 10)
    assert box.sent == [WRONG]
    assert "1 °C. The limit is 2 °C" in box.messages[0]


# ---------------------------------------------------------------------- a value that says nothing


@pytest.mark.parametrize("nothing", ["unavailable", "unknown", "", "nan", "inf", "Error"])
async def test_nothing_starts_and_nothing_ends_by_a_value_that_says_nothing(box: Freezer, nothing: str) -> None:
    await box.begin()
    await box.temp(nothing, 600)
    assert box.sent == [] and box.state.value_since is None
    await box.too_warm()
    since = box.state.value_since
    await box.temp(nothing, 600)
    assert box.state.value_wrong and box.issues == [f"value_wrong_{box.dev}"] and box.sent == [WRONG]
    assert box.shown["value"] == -9.0
    # Still wrong when it answers again: the same alert.
    await box.temp("-8")
    assert box.sent == [WRONG] and box.state.value_since == since
    await box.temp("-18")
    assert box.sent == [WRONG, FINE]


async def test_a_break_does_not_start_the_count_again(box: Freezer) -> None:
    await box.begin()
    await box.temp("-9", 20)
    await box.temp("unavailable", 60)
    assert box.sent == []
    # Past the limit before and after, and nothing said otherwise in between.
    await box.temp("-9")
    assert box.sent == [WRONG]


async def test_a_value_that_is_deleted_keeps_the_alert_and_is_pointed_out(box: Freezer) -> None:
    await box.begin()
    await box.too_warm()
    er.async_get(box.hass).async_remove(TEMP)
    box.hass.states.async_remove(TEMP)
    await box.wait()
    await box.wait(6 * MINUTE)
    assert box.state.value_wrong and box.sent == [WRONG]
    assert [p.key for p in box.state.health] == ["entity_gone"]
    assert box.issues == [f"rule_{box.dev}", f"value_wrong_{box.dev}"]


async def test_a_value_that_is_away_for_a_day_is_pointed_out(box: Freezer) -> None:
    await box.begin()
    await box.temp("unavailable", 25 * 60)
    assert [(p.key, p.entity) for p in box.state.health] == [("entity_unavailable", TEMP)]
    # Not when the device itself is gone: that alert says more.
    box.hass.states.async_set(LEAK, "unavailable")
    await box.wait()
    await box.wait(5 * MINUTE)
    assert box.state.missing and box.state.health == []


async def test_missing_while_the_value_is_wrong(box: Freezer) -> None:
    await box.begin()
    await box.too_warm()
    box.hass.states.async_set(LEAK, "unavailable")
    await box.temp("unavailable")
    await box.wait(5 * MINUTE)
    assert box.sent == [WRONG, "Leak is missing"]
    assert box.issues == [f"missing_{box.dev}", f"value_wrong_{box.dev}"]
    assert box.hass.states.get(MISSING).state == "on"
    # It is back, and still too warm: the one alert ends, the other does not.
    box.hass.states.async_set(LEAK, "dry")
    await box.temp("-7")
    assert box.sent == [WRONG, "Leak is missing", "Leak is back online"]
    assert box.issues == [f"value_wrong_{box.dev}"] and box.shown["value"] == -7.0
    await box.temp("-18")
    assert box.sent[3:] == [FINE] and box.issues == []


# ---------------------------------------------------------------------- repeats and work


async def test_it_is_repeated_as_the_other_alerts(box: Freezer) -> None:
    """Not once a day at most, as a low battery."""
    await box.begin(options={"notify_repeat": 2})
    await box.too_warm()
    await box.wait(2 * HOUR - 1)
    assert box.sent == [WRONG]
    await box.wait(1)
    assert box.sent == [WRONG] * 2 and "for 2 hours" in box.messages[1]
    # Also while the value says nothing: nobody said that it is right again.
    await box.temp("unavailable")
    await box.wait(2 * HOUR)
    assert box.sent == [WRONG] * 3


async def test_work_silences_it_and_then_it_gets_its_minutes_again(box: Freezer) -> None:
    await box.begin()
    await box.too_warm()
    events = async_capture_events(box.hass, EVENT_VALUE)
    manager = box.od.runtime_data
    await manager.async_start_maintenance([box.dev])
    await box.hass.async_block_till_done()
    assert box.issues == [] and box.sent == [WRONG] and [e.data["value_wrong"] for e in events] == [False]
    await box.wait(3 * HOUR)
    assert box.sent == [WRONG]
    await manager.async_end_maintenance([box.dev])
    await box.wait(29 * MINUTE)
    assert box.sent == [WRONG]
    await box.wait(MINUTE)
    assert box.sent == [WRONG] * 2


async def test_work_that_starts_while_it_counts(box: Freezer) -> None:
    await box.begin()
    await box.temp("-9", 25)
    await box.od.runtime_data.async_start_maintenance([box.dev])
    await box.wait(HOUR)
    await box.od.runtime_data.async_end_maintenance([box.dev])
    await box.wait(29 * MINUTE)
    assert box.sent == []
    await box.wait(MINUTE)
    assert box.sent == [WRONG]


async def test_a_holiday_does_not_silence_it(box: Freezer) -> None:
    install_fake(box.hass, "meter")
    await add_fake_entry(box.hass, ["tv"], "meter")
    await box.install()
    box.add(TEMP, "-18", "temperature", unit_of_measurement="°C")
    tv = device_id(box.hass, "tv", "meter")
    notify = ["notify.mobile_app_pixel"]
    box.od = await add_off_duty(box.hass, {box.dev: RULE, tv: {"rule": "manual"}}, notify=notify)
    await box.hass.services.async_call("off_duty", "start_holiday", {"device_id": [tv]}, blocking=True)
    await box.wait()
    assert box.od.runtime_data.devices[tv].off_duty
    await box.too_warm()
    assert box.sent == [WRONG]


async def test_a_pause_does_not_silence_it(box: Freezer) -> None:
    await box.begin()
    await box.od.runtime_data.async_pause(None)
    await box.too_warm()
    assert box.sent == [WRONG]


# ---------------------------------------------------------------------- reload, restart, changes


async def test_a_reload_keeps_the_count_and_the_alert(box: Freezer) -> None:
    await box.begin()
    await box.temp("-9", 20)
    await box.hass.config_entries.async_reload(box.od.entry_id)
    await box.wait(10 * MINUTE)
    assert box.sent == [WRONG]
    since, told = box.state.value_since, box.state.value_wrong_told_at
    await box.hass.config_entries.async_reload(box.od.entry_id)
    await box.wait(MINUTE)
    assert box.sent == [WRONG] and box.issues == [f"value_wrong_{box.dev}"]
    assert (box.state.value_since, box.state.value_wrong_told_at) == (since, told)
    await box.temp("-18")
    assert box.sent == [WRONG, FINE]


async def _restart(box: Freezer, storage: dict[str, Any], temp: str | None, **state: Any) -> None:
    """Home Assistant starts with this in the store. The thermometer says `temp`, or is not there yet."""
    await box.install()
    box.add(TEMP, temp, "temperature", unit_of_measurement="°C")
    storage["off_duty"] = _stored(box.dev, RULE, **state)
    box.hass.set_state(CoreState.starting)
    box.od = await add_off_duty(box.hass, {box.dev: RULE}, notify=["notify.mobile_app_pixel"])
    await box.wait(MINUTE)
    box.hass.set_state(CoreState.running)
    box.od.runtime_data._started_cb(box.hass)
    await box.hass.async_block_till_done(wait_background_tasks=True)
    await box.wait(1)


def _past(minutes: float, wrong: bool) -> dict[str, Any]:
    now = datetime.now(UTC)
    told = (now - timedelta(minutes=5)).isoformat() if wrong else None
    return {"wrong": wrong, "last": -9.0, "since": (now - timedelta(minutes=minutes)).isoformat(), "told_at": told}


@pytest.mark.parametrize("temp", ["-9", "unavailable", "unknown", None])
async def test_a_restart_does_not_end_the_alert_or_tell_it_again(
    box: Freezer, hass_storage: dict[str, Any], temp: str | None
) -> None:
    await _restart(box, hass_storage, temp, value=_past(60, True))
    assert box.state.value_wrong and box.sent == [] and box.issues == [f"value_wrong_{box.dev}"]
    await box.temp("-9")
    assert box.sent == [] and box.issues == [f"value_wrong_{box.dev}"]
    await box.temp("-18")
    assert box.sent == [FINE] and box.issues == []


async def test_a_restart_does_not_start_the_count_again(box: Freezer, hass_storage: dict[str, Any]) -> None:
    await _restart(box, hass_storage, "unavailable", value=_past(20, False))
    await box.wait(20 * MINUTE)
    assert box.sent == []
    await box.temp("-9")
    assert box.sent == [WRONG]


@pytest.mark.parametrize(
    "state",
    [
        {},
        {"value": None},
        {"value": 1},
        {"value": {}},
        {"value": {"wrong": True}},
        {"value": {"wrong": True, "last": "warm", "since": "yesterday"}},
        {"value": {"wrong": True, "last": -9.0, "since": None}},
    ],
)
async def test_a_store_without_it_or_with_nonsense_loads(
    box: Freezer, hass_storage: dict[str, Any], state: dict[str, Any]
) -> None:
    await _restart(box, hass_storage, "-18", **state)
    assert not box.state.value_wrong and box.issues == [] and box.sent == []
    await box.too_warm()
    assert box.sent == [WRONG]


async def test_it_is_only_stored_while_it_is_past_the_limit(box: Freezer) -> None:
    await box.begin()
    assert "value" not in box.state.saved()
    await box.temp("-9")
    assert box.state.saved()["value"] == {
        "wrong": False,
        "last": -9.0,
        "since": box.state.value_since.isoformat(),
        "told_at": None,
    }
    await box.temp("-18")
    assert "value" not in box.state.saved()


async def _change(box: Freezer, client: Any, **rule: Any) -> None:
    said = await _call(client, "rule/set", device_id=box.dev, rule={**RULE, **rule})
    assert said["success"], said
    await box.hass.async_block_till_done()
    await box.wait()


async def test_other_limits_while_the_alert_is_open(box: Freezer, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    await box.too_warm()
    # Still past it: the alert stays, also with more minutes.
    await _change(box, client, value_above=-12, value_minutes=600)
    assert box.state.value_wrong and box.sent == [WRONG]
    # Fine by the new limit.
    await _change(box, client, value_above=-5)
    assert not box.state.value_wrong and box.issues == [] and box.sent == [WRONG, FINE]


async def test_another_value_or_none_drops_the_alert(box: Freezer, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    await box.too_warm()
    box.hass.states.async_set("sensor.other", "-9")
    await _change(box, client, value_entity="sensor.other")
    assert not box.state.value_wrong and box.issues == []
    await box.wait(30 * MINUTE)
    assert box.sent == [WRONG] * 2
    assert (await _call(client, "rule/set", device_id=box.dev, rule={"rule": "must_stay_on"}))["success"]
    await box.hass.async_block_till_done()
    await box.wait(HOUR)
    assert box.issues == [] and len(box.sent) == 2


async def test_a_renamed_value_is_followed(box: Freezer) -> None:
    await box.begin()
    await box.temp("-9", 20)
    new = "sensor.freezer_inside"
    er.async_get(box.hass).async_update_entity(TEMP, new_entity_id=new)
    box.hass.states.async_remove(TEMP)
    box.hass.states.async_set(new, "-9")
    box.clock.tick(WAIT + 1)
    async_fire_time_changed(box.hass)
    await box.hass.async_block_till_done()
    assert box.od.options["devices"][box.dev]["value_entity"] == new
    await box.wait(10 * MINUTE)
    assert box.sent == [WRONG]


async def test_undo_brings_the_alert_back(box: Freezer, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    await box.too_warm()
    said = await _call(client, "rule/remove", device_id=box.dev)
    await box.hass.async_block_till_done()
    assert box.issues == []
    assert (await _call(client, "undo", undo=said["result"]["undo"]))["success"]
    await box.hass.async_block_till_done()
    await box.wait()
    assert box.state.value_wrong and box.issues == [f"value_wrong_{box.dev}"] and box.sent == [WRONG]


async def test_the_integration_the_value_comes_from_stays_loaded(box: Freezer) -> None:
    """A thermometer that is off duty itself: unloaded, no alert could ever start."""
    install_fake(box.hass, "meter")
    meter = await add_fake_entry(box.hass, ["thermometer"], "meter")
    await box.install()
    theirs = device_id(box.hass, "thermometer", "meter")
    value = next(e for e in er.async_get(box.hass).entities.values() if e.device_id == theirs).entity_id
    box.hass.states.async_set("switch.plug", "off")
    must = {"rule": "must_stay_on", "value_entity": value, "value_above": 50.0}
    box.od = await add_off_duty(box.hass, {box.dev: must, theirs: {"rule": "plug_off", "entity": "switch.plug"}})
    await box.wait()
    state = box.od.runtime_data.devices[theirs]
    assert state.off_duty and not state.unloaded and meter.state.value == "loaded"
    assert state.note == "Kept loaded because a rule reads it: marked only"


# ---------------------------------------------------------------------- the rule


@pytest.mark.parametrize(
    "rule",
    [
        {"value_entity": TEMP},
        {"value_entity": TEMP, "value_minutes": 30},
        {"value_above": 5},
        {"value_minutes": 5},
        {"value_entity": TEMP, "value_above": 5, "value_below": 5},
        {"value_entity": TEMP, "value_above": 5, "value_below": 6},
        {"value_entity": TEMP, "value_above": "nan"},
        {"value_entity": TEMP, "value_above": "inf"},
        {"value_entity": TEMP, "value_above": float("inf")},
        {"value_entity": TEMP, "value_above": True},
        {"value_entity": TEMP, "value_above": None},
        {"value_entity": TEMP, "value_above": 5, "value_minutes": 0},
        {"value_entity": TEMP, "value_above": 5, "value_minutes": 1441},
        {"value_entity": "switch.plug", "value_above": 5},
    ],
)
def test_rules_that_are_refused(rule: dict[str, Any]) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "must_stay_on", **rule})


def test_rules_that_are_saved() -> None:
    for rule in ({"value_above": 0}, {"value_below": 0}, {"value_above": 8, "value_below": 2.5, "value_minutes": 1}):
        rule = {"rule": "must_stay_on", "value_entity": TEMP, **rule}
        assert RULE_SCHEMA(dict(rule)) == rule
    # Only for a device that must stay on.
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "manual", "value_entity": TEMP, "value_above": 5})


async def test_without_minutes_it_is_half_an_hour(box: Freezer) -> None:
    await box.begin()
    box.state.rule.pop("value_minutes")
    await box.temp("-9", 29)
    assert box.sent == []
    await box.wait(MINUTE)
    assert box.sent == [WRONG]


async def test_an_entity_of_off_duty_itself_is_refused(box: Freezer, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    rule = {**RULE, "value_entity": "sensor.off_duty_leak_uptime"}
    said = await _call(client, "rule/set", device_id=box.dev, rule=rule)
    assert said["error"]["code"] == "off_duty_entity"


async def test_the_options_ask_for_it(box: Freezer) -> None:
    await box.install()
    entry = await add_off_duty(box.hass, {})
    options = box.hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": box.dev, "rule": "must_stay_on"})
    base = {"turn_on": "never", "on_fail": "alert"}
    for wrong, errors in (
        ({"value_above": 0}, {"value_entity": "value_entity"}),
        ({"value_entity": TEMP}, {"value_above": "value_limits"}),
        ({"value_entity": TEMP, "value_above": 2, "value_below": 2}, {"value_above": "value_limits"}),
    ):
        result = await options.async_configure(result["flow_id"], {**base, **wrong})
        assert result["type"] is FlowResultType.FORM and result["errors"] == errors
    result = await options.async_configure(result["flow_id"], {**base, "value_entity": TEMP, "value_above": 0})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await box.hass.async_block_till_done()
    rule = {"rule": "must_stay_on", "value_entity": TEMP, "value_above": 0.0, "value_minutes": 30}
    assert entry.options["devices"][box.dev] == rule
    assert RULE_SCHEMA(dict(rule)) == rule
