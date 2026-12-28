"""A must-stay-on device that answers, but has said exactly the same for days: a thermometer that hangs."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import EVENT_MISSING, EVENT_STUCK
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.health import fingerprint
from custom_components.off_duty.renames import WAIT
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_battery_quiet import HOUR, LEAK, MISSING, Leak, _call, _stored

TEMP = "sensor.leak_temperature"
MINUTE = 60
RULE = {"rule": "must_stay_on", "stuck_entity": TEMP, "stuck_hours": 48}
STUCK, MOVES = "Leak: a value is stuck", "Leak: the value changes again"
ABOUT = {"unit_of_measurement": "°C", "friendly_name": "Loft temperature"}


class Loft(Leak):
    """The same rig, with a thermometer."""

    def add_thermometer(self, said: str | None) -> None:
        self.add(TEMP, said, "temperature", unit_of_measurement="°C")
        if said is not None:
            self.hass.states.async_set(TEMP, said, ABOUT)

    async def begin(self, said: str | None = "21.3", options: dict[str, Any] | None = None, **rule: Any) -> None:
        await self.install()
        self.add_thermometer(said)
        self.od = await add_off_duty(
            self.hass, {self.dev: {**RULE, **rule}}, notify=["notify.mobile_app_pixel"], **(options or {})
        )
        await self.wait()

    async def say(self, state: str, hours: float = 0) -> None:
        self.hass.states.async_set(TEMP, state, ABOUT)
        await self.wait()
        if hours:
            await self.wait(hours * HOUR)

    async def hang(self) -> None:
        await self.wait(48 * HOUR)
        assert self.state.stuck


@pytest.fixture
def box(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Loft:
    return Loft(hass, freezer)


# ---------------------------------------------------------------------- the alert


async def test_the_same_for_so_many_hours_is_told(box: Loft) -> None:
    await box.begin()
    events, missing = async_capture_events(box.hass, EVENT_STUCK), async_capture_events(box.hass, EVENT_MISSING)
    since = box.hass.states.get(TEMP).last_changed.isoformat()
    await box.wait(48 * HOUR - MINUTE)
    assert box.sent == [] and box.issues == [] and not box.state.stuck
    assert box.shown["stuck"] is False and box.shown["stuck_since"] is None
    await box.wait(MINUTE)
    assert box.sent == [STUCK]
    assert box.messages == ["Loft temperature (21.3 °C) has said exactly the same for 48 hours."]
    assert box.tags == [f"off_duty_{box.dev}_stuck"] and box.issues == [f"stuck_{box.dev}"]
    assert box.log == [("stuck", f"{TEMP} has said the same for 48 h")]
    assert [e.data for e in events] == [
        {"device_id": box.dev, "name": "Leak", "stuck": True, "entity_id": TEMP, "since": since}
    ]
    # The device is there.
    assert box.hass.states.get(MISSING).state == "off" and missing == []
    assert (box.attributes["stuck"], box.attributes["stuck_since"]) == (True, since)
    assert (box.shown["stuck"], box.shown["stuck_since"]) == (True, since)
    await box.wait(48 * HOUR)
    assert box.sent == [STUCK]


async def test_another_value_ends_it(box: Loft) -> None:
    await box.begin()
    await box.hang()
    events = async_capture_events(box.hass, EVENT_STUCK)
    await box.say("21.4")
    assert box.sent == [STUCK, MOVES] and box.messages[-1] == "Loft temperature (21.4 °C) says something else again."
    assert box.issues == [] and not box.state.stuck and box.attributes["stuck_since"] is None
    assert box.log[-1] == ("stuck_ok", f"{TEMP} says something else again")
    assert [e.data["stuck"] for e in events] == [False]
    # And the count begins again.
    await box.wait(48 * HOUR - MINUTE)
    assert len(box.sent) == 2
    await box.wait(MINUTE)
    assert box.sent[2:] == [STUCK]


async def test_every_change_starts_the_count_again(box: Loft) -> None:
    await box.begin()
    for value in ("21.4", "21.3", "21.4", "21.3"):
        await box.say(value, 40)
    assert box.sent == []


async def test_a_change_and_back_between_two_passes_counts(box: Loft) -> None:
    """A binary sensor that is on for a moment: Off Duty looks a little later and sees "off" again."""
    await box.begin("off")
    await box.wait(47 * HOUR)
    for value in ("on", "off"):
        box.hass.states.async_set(TEMP, value, ABOUT)
    await box.wait(2 * HOUR)
    assert box.sent == []
    await box.wait(46 * HOUR)
    assert box.sent == [STUCK]
    # Also when the alert is open: it ends.
    for value in ("on", "off"):
        box.hass.states.async_set(TEMP, value, ABOUT)
    await box.wait()
    assert box.sent == [STUCK, MOVES] and not box.state.stuck


async def test_only_another_attribute_is_no_change(box: Loft) -> None:
    await box.begin()
    await box.wait(24 * HOUR)
    box.hass.states.async_set(TEMP, "21.3", {**ABOUT, "battery": 80})
    await box.wait(24 * HOUR)
    assert box.sent == [STUCK]


@pytest.mark.parametrize("nothing", ["unavailable", "unknown"])
async def test_the_same_after_it_said_nothing_is_still_the_same(box: Loft, nothing: str) -> None:
    await box.begin()
    await box.wait(24 * HOUR)
    await box.say(nothing, 30)
    # The hours are over, but an entity that says nothing is another problem.
    assert box.sent == []
    await box.say("21.3")
    assert box.sent == [STUCK]
    await box.say(nothing, 1)
    assert box.sent == [STUCK] and box.state.stuck
    await box.say("21.3")
    assert box.sent == [STUCK] and box.issues == [f"stuck_{box.dev}"]
    await box.say(nothing)
    await box.say("20")
    assert box.sent == [STUCK, MOVES]


async def test_nothing_is_counted_before_it_said_something(box: Loft) -> None:
    await box.begin("unavailable")
    await box.wait(100 * HOUR)
    assert box.sent == [] and box.state.stuck_since is None
    await box.say("21.3", 47)
    assert box.sent == []
    await box.wait(HOUR)
    assert box.sent == [STUCK]


async def test_what_home_assistant_knows_counts_when_the_rule_is_new(box: Loft) -> None:
    """It hangs already, and that is why somebody turns this on."""
    await box.install()
    box.add_thermometer("21.3")
    box.clock.tick(50 * HOUR)
    box.od = await add_off_duty(box.hass, {box.dev: RULE}, notify=["notify.mobile_app_pixel"])
    await box.wait()
    assert box.sent == [STUCK] and "for 50 hours" in box.messages[0]


@pytest.mark.parametrize(
    ("one", "other", "same"),
    [
        ("21", "21.0", True),
        ("-0.50", "-0.5", True),
        ("21.3", "21.30001", False),
        ("12345678901234567890", "12345678901234567891", False),
        ("on", "off", False),
        ("nan", "nan", True),
        ("1e999999999", "1e999999998", False),
        ("Idle", "idle", False),
    ],
)
def test_what_is_the_same(one: str, other: str, same: bool) -> None:
    assert (fingerprint(one) == fingerprint(other)) is same


def test_a_state_that_says_nothing_has_no_fingerprint() -> None:
    assert [fingerprint(said) for said in (None, "unavailable", "unknown", "Unknown")] == [""] * 4
    assert fingerprint("")


# ---------------------------------------------------------------------- long and private


async def test_a_long_state_is_cut_and_never_kept(box: Loft, hass_ws_client: Any) -> None:
    secret = "The code of the front door is 1234\n and it goes on and on and on " + "x" * 100
    await box.begin(secret)
    await box.hang()
    said = box.messages[0]
    assert "The code of the front door is 1234 and it goes on" in said and "…)" in said and "xx" not in said
    issue = box.hass.data["issue_registry"].async_get_issue("off_duty", f"stuck_{box.dev}")
    out = await async_get_config_entry_diagnostics(box.hass, box.od)
    manager = box.od.runtime_data
    for kept in (manager._data(), manager.snapshot(), box.attributes, dict(issue.translation_placeholders), out):
        assert "front door" not in json.dumps(kept, default=str)


# ---------------------------------------------------------------------- next to other alerts


async def test_missing_while_it_is_stuck(box: Loft) -> None:
    await box.begin()
    await box.hang()
    box.hass.states.async_set(LEAK, "unavailable")
    await box.say("unavailable")
    await box.wait(5 * MINUTE)
    assert box.sent == [STUCK, "Leak is missing"]
    # The row about the device says it: not also that the rule reads something that is away.
    await box.wait(25 * HOUR)
    assert box.state.health == []


async def test_wrong_and_stuck_are_two_alerts_about_one_entity(box: Loft) -> None:
    await box.begin(value_entity=TEMP, value_above=20.0, value_minutes=30)
    await box.wait(48 * HOUR)
    assert box.sent == ["Leak: a value is wrong", STUCK]
    assert box.issues == [f"stuck_{box.dev}", f"value_wrong_{box.dev}"]
    # Deleted: said once, not once for each alert.
    er.async_get(box.hass).async_remove(TEMP)
    box.hass.states.async_remove(TEMP)
    await box.wait()
    await box.wait(6 * MINUTE)
    assert [p.key for p in box.state.health] == ["entity_gone"] and box.state.stuck


async def test_it_is_repeated_as_the_other_alerts(box: Loft) -> None:
    await box.begin(options={"notify_repeat": 2})
    await box.hang()
    await box.wait(2 * HOUR)
    assert box.sent == [STUCK] * 2 and "for 50 hours" in box.messages[1]


async def test_work_silences_it_and_then_it_gets_its_hours_again(box: Loft) -> None:
    await box.begin()
    await box.hang()
    events = async_capture_events(box.hass, EVENT_STUCK)
    manager = box.od.runtime_data
    await manager.async_start_maintenance([box.dev])
    await box.hass.async_block_till_done()
    assert box.issues == [] and box.sent == [STUCK] and [e.data["stuck"] for e in events] == [False]
    await box.wait(3 * HOUR)
    await manager.async_end_maintenance([box.dev])
    # Not at once, although it said the same all the while. Also not after a reload.
    await box.wait(MINUTE)
    await box.hass.config_entries.async_reload(box.od.entry_id)
    await box.wait(48 * HOUR - 2 * MINUTE)
    assert box.sent == [STUCK]
    await box.wait(MINUTE)
    assert box.sent == [STUCK] * 2


async def test_a_holiday_and_a_pause_do_not_silence_it(box: Loft) -> None:
    install_fake(box.hass, "meter")
    await add_fake_entry(box.hass, ["tv"], "meter")
    await box.install()
    box.add_thermometer("21.3")
    tv = device_id(box.hass, "tv", "meter")
    notify = ["notify.mobile_app_pixel"]
    box.od = await add_off_duty(box.hass, {box.dev: RULE, tv: {"rule": "manual"}}, notify=notify)
    await box.hass.services.async_call("off_duty", "start_holiday", {"device_id": [tv]}, blocking=True)
    await box.wait()
    await box.od.runtime_data.async_pause(None)
    await box.hang()
    assert box.sent == [STUCK]


# ---------------------------------------------------------------------- reload, restart, changes


async def test_a_reload_keeps_the_count_and_the_alert(box: Loft) -> None:
    await box.begin()
    await box.wait(24 * HOUR)
    # Home Assistant forgets it when the entity was away for a moment. Off Duty does not.
    await box.say("unavailable")
    await box.say("21.3")
    since = box.state.stuck_since
    await box.hass.config_entries.async_reload(box.od.entry_id)
    await box.wait(24 * HOUR)
    assert box.sent == [STUCK] and box.state.stuck_since == since
    told = box.state.stuck_told_at
    await box.hass.config_entries.async_reload(box.od.entry_id)
    await box.wait(MINUTE)
    assert box.sent == [STUCK] and box.issues == [f"stuck_{box.dev}"]
    assert (box.state.stuck_since, box.state.stuck_told_at) == (since, told)
    await box.say("21")
    assert box.sent == [STUCK, MOVES]


async def _restart(box: Loft, storage: dict[str, Any], said: str | None, **state: Any) -> None:
    """Home Assistant starts with this in the store, and writes every state again."""
    await box.install()
    box.add_thermometer(said)
    storage["off_duty"] = _stored(box.dev, RULE, **state)
    box.hass.set_state(CoreState.starting)
    box.od = await add_off_duty(box.hass, {box.dev: RULE}, notify=["notify.mobile_app_pixel"])
    await box.wait(MINUTE)
    box.hass.set_state(CoreState.running)
    box.od.runtime_data._started_cb(box.hass)
    await box.hass.async_block_till_done(wait_background_tasks=True)
    await box.wait(1)


def _kept(hours: float, alert: bool, said: str = "21.3", looked: float = 0.05) -> dict[str, Any]:
    """The store: the same for so many hours, last looked at so many hours ago."""
    now = datetime.now(UTC)

    def ago(h: float) -> str:
        return (now - timedelta(hours=h)).isoformat()

    told = ago(1) if alert else None
    same = {"alert": alert, "mark": fingerprint(said), "since": ago(hours), "from": None, "told_at": told}
    return {"stuck": same, "uptime": {"at": ago(looked)}}


@pytest.mark.parametrize("said", ["21.3", "21.30", "unavailable", "unknown", None])
async def test_a_restart_does_not_end_the_alert_or_tell_it_again(
    box: Loft, hass_storage: dict[str, Any], said: str | None
) -> None:
    await _restart(box, hass_storage, said, **_kept(60, True))
    assert box.state.stuck and box.sent == [] and box.issues == [f"stuck_{box.dev}"]
    await box.say("21.3")
    assert box.sent == [] and box.issues == [f"stuck_{box.dev}"]
    await box.say("21.4")
    assert box.sent == [MOVES] and box.issues == []


async def test_a_restart_does_not_start_the_count_again(box: Loft, hass_storage: dict[str, Any]) -> None:
    await _restart(box, hass_storage, "unavailable", **_kept(40, False))
    await box.say("21.3", 7)
    assert box.sent == []
    await box.wait(HOUR)
    assert box.sent == [STUCK]


async def test_another_value_after_a_restart_starts_it_again(box: Loft, hass_storage: dict[str, Any]) -> None:
    await _restart(box, hass_storage, "21.4", **_kept(40, False))
    await box.wait(47 * HOUR)
    assert box.sent == []


async def test_days_that_home_assistant_was_off_are_not_counted(box: Loft, hass_storage: dict[str, Any]) -> None:
    await _restart(box, hass_storage, "21.3", **_kept(100, False, looked=70))
    await box.wait(17 * HOUR)
    assert box.sent == []
    await box.wait(HOUR)
    assert box.sent == [STUCK]


@pytest.mark.parametrize(
    "state",
    [
        {},
        {"stuck": None},
        {"stuck": 1},
        {"stuck": {}},
        {"stuck": {"alert": True}},
        {"stuck": {"alert": True, "mark": 5, "since": None}},
        {"stuck": {"alert": True, "mark": "abc", "since": "yesterday"}, "uptime": 3},
    ],
)
async def test_a_store_without_it_or_with_nonsense_loads(
    box: Loft, hass_storage: dict[str, Any], state: dict[str, Any]
) -> None:
    await _restart(box, hass_storage, "21.3", **state)
    assert not box.state.stuck and box.issues == [] and box.sent == []
    await box.hang()
    assert box.sent == [STUCK]


async def test_a_value_that_changes_all_the_time_is_not_written(box: Loft, freezer: FrozenDateTimeFactory) -> None:
    """A power sensor says something else every few seconds: that must not wear out an SD card."""
    # In the middle of a day: a new day is written down as well, and the clock here can be just before midnight.
    freezer.move_to("2026-03-10 19:00:00+00:00")
    await box.begin()
    saves: list[int] = []
    box.od.runtime_data._save = lambda: saves.append(1)
    for value in range(20):
        await box.say(str(value))
        await box.wait(10)
    assert saves == [] and "stuck" not in box.state.saved()
    await box.wait(11 * MINUTE)
    assert set(box.state.saved()["stuck"]) == {"alert", "mark", "since", "from", "told_at"}
    # Now the store may have it, so the end is written at once.
    await box.say("99")
    assert saves == [1]


async def _change(box: Loft, client: Any, rule: dict[str, Any]) -> None:
    said = await _call(client, "rule/set", device_id=box.dev, rule=rule)
    assert said["success"], said
    await box.hass.async_block_till_done()
    await box.wait()


async def test_other_hours_another_entity_and_no_alert(box: Loft, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    await box.hang()
    # More hours do not end an alert that is open: nothing changed.
    await _change(box, client, {**RULE, "stuck_hours": 100})
    assert box.state.stuck and box.sent == [STUCK]
    box.hass.states.async_set("binary_sensor.other", "on")
    await _change(box, client, {**RULE, "stuck_entity": "binary_sensor.other"})
    assert not box.state.stuck and box.issues == []
    await box.hang()
    assert box.sent == [STUCK] * 2
    await _change(box, client, {"rule": "must_stay_on"})
    assert box.issues == [] and "stuck" not in box.state.saved()


async def test_a_renamed_entity_is_followed(box: Loft) -> None:
    await box.begin()
    await box.wait(30 * HOUR)
    new = "sensor.attic"
    er.async_get(box.hass).async_update_entity(TEMP, new_entity_id=new)
    box.hass.states.async_remove(TEMP)
    box.hass.states.async_set(new, "21.3")
    box.clock.tick(WAIT + 1)
    async_fire_time_changed(box.hass)
    await box.hass.async_block_till_done()
    assert box.od.options["devices"][box.dev]["stuck_entity"] == new
    await box.wait(18 * HOUR)
    assert box.sent == [STUCK]


async def test_undo_brings_the_alert_back(box: Loft, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    await box.hang()
    said = await _call(client, "rule/remove", device_id=box.dev)
    await box.hass.async_block_till_done()
    assert box.issues == []
    assert (await _call(client, "undo", undo=said["result"]["undo"]))["success"]
    await box.hass.async_block_till_done()
    await box.wait()
    assert box.state.stuck and box.issues == [f"stuck_{box.dev}"] and box.sent == [STUCK]


async def test_the_integration_it_comes_from_stays_loaded(box: Loft) -> None:
    install_fake(box.hass, "meter")
    meter = await add_fake_entry(box.hass, ["thermometer"], "meter")
    await box.install()
    theirs = device_id(box.hass, "thermometer", "meter")
    entity = next(e for e in er.async_get(box.hass).entities.values() if e.device_id == theirs).entity_id
    box.hass.states.async_set("switch.plug", "off")
    must = {"rule": "must_stay_on", "stuck_entity": entity}
    box.od = await add_off_duty(box.hass, {box.dev: must, theirs: {"rule": "plug_off", "entity": "switch.plug"}})
    await box.wait()
    state = box.od.runtime_data.devices[theirs]
    assert state.off_duty and not state.unloaded and meter.state.value == "loaded"


# ---------------------------------------------------------------------- the rule


@pytest.mark.parametrize(
    "rule",
    [
        {"stuck_hours": 48},
        {"stuck_entity": "loft"},
        {"stuck_entity": ""},
        {"stuck_entity": TEMP, "stuck_hours": 0},
        {"stuck_entity": TEMP, "stuck_hours": 721},
        {"stuck_entity": TEMP, "stuck_hours": None},
    ],
)
def test_rules_that_are_refused(rule: dict[str, Any]) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "must_stay_on", **rule})


def test_rules_that_are_saved() -> None:
    for rule in ({"stuck_entity": TEMP}, {"stuck_entity": "binary_sensor.motion", "stuck_hours": 720}):
        rule = {"rule": "must_stay_on", **rule}
        assert RULE_SCHEMA(dict(rule)) == rule
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "manual", "stuck_entity": TEMP})


async def test_without_hours_it_is_two_days(box: Loft) -> None:
    await box.begin()
    box.state.rule.pop("stuck_hours")
    await box.wait(47 * HOUR)
    assert box.sent == []
    await box.wait(HOUR)
    assert box.sent == [STUCK]


async def test_an_entity_of_off_duty_itself_is_refused(box: Loft, hass_ws_client: Any) -> None:
    await box.begin()
    client = await hass_ws_client(box.hass)
    said = await _call(client, "rule/set", device_id=box.dev, rule={**RULE, "stuck_entity": MISSING})
    assert said["error"]["code"] == "off_duty_entity"


async def test_the_options_ask_for_it(box: Loft) -> None:
    await box.install()
    entry = await add_off_duty(box.hass, {})
    options = box.hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": box.dev, "rule": "must_stay_on"})
    base = {"turn_on": "never", "on_fail": "alert"}
    result = await options.async_configure(result["flow_id"], {**base, "stuck_hours": 5})
    assert result["type"] is FlowResultType.FORM and result["errors"] == {"stuck_entity": "value_entity"}
    result = await options.async_configure(result["flow_id"], {**base, "stuck_entity": TEMP})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await box.hass.async_block_till_done()
    assert entry.options["devices"][box.dev] == RULE
