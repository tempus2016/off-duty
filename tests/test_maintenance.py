"""Somebody works on a must-stay-on device: no alerts and no turning on, then watching starts again."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, EVENT_MISSING, EVENT_SWITCHED_OFF

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_stay_on import PLUG, SENSOR, Freezer

MISSING = "binary_sensor.off_duty_freezer_missing"
WORKED_ON = "binary_sensor.off_duty_freezer"
DAY = 24 * 3600


@pytest.fixture
def cold(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


async def _start(cold: Freezer, **data: Any) -> None:
    await cold.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": cold.dev, **data}, blocking=True)
    await cold.hass.async_block_till_done()


async def _done(cold: Freezer) -> None:
    await cold.hass.services.async_call(DOMAIN, "end_maintenance", {"device_id": cold.dev}, blocking=True)
    await cold.hass.async_block_till_done()


def _state(cold: Freezer):
    return cold.od.runtime_data.devices[cold.dev]


def _shown(cold: Freezer) -> dict[str, Any]:
    return cold.od.runtime_data.snapshot()["devices"][0]


def _issues(hass: HomeAssistant) -> list[str]:
    return [issue_id for (domain, issue_id) in ir.async_get(hass).issues if domain == DOMAIN]


def _log(cold: Freezer) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in cold.od.runtime_data.log]


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# ---------------------------------------------------------------------- while somebody works on it


async def test_nothing_is_said_and_nothing_is_turned_on(cold: Freezer) -> None:
    await cold.start("always")
    entry = cold.hass.config_entries.async_entries("fake_tv")[0]
    events = async_capture_events(cold.hass, EVENT_SWITCHED_OFF) + async_capture_events(cold.hass, EVENT_MISSING)
    await _start(cold)
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.plug("off", 1)
    for _ in range(40):
        await cold.wait(30)
    assert cold.calls == 0
    assert cold.sent == []
    assert _issues(cold.hass) == []
    assert events == []
    assert cold.hass.states.get(MISSING).state == "off"
    assert cold.hass.states.get(MISSING).attributes["maintenance"] is True
    assert cold.hass.states.get(MISSING).attributes["maintenance_until"] is None
    assert cold.hass.states.get("sensor.off_duty_devices_missing").state == "0"
    # How it is, is still known: the overview says so.
    shown = _shown(cold)
    assert shown["maintenance"]["until"] is None and shown["maintenance"]["reminded"] is False
    assert shown["off_since"] and shown["unavailable_since"]
    assert not shown["missing"] and not shown["switched_off"]
    # Its integration is never unloaded, whatever the sensor says.
    assert entry.state is ConfigEntryState.LOADED
    assert not _state(cold).off_duty and not _state(cold).unloaded
    assert _log(cold) == [("maintenance_started", "Until you say it is done")]


async def test_the_off_duty_sensor_says_it_is_off_on_purpose(cold: Freezer) -> None:
    await cold.start()
    sensor = cold.hass.states.get(WORKED_ON)
    assert sensor.state == "off"
    assert sensor.attributes["device_id"] == cold.dev
    assert sensor.attributes["reason"] is None and sensor.attributes["since"] is None
    # The sensor that says the device is missing keeps the rule name others look for.
    assert cold.hass.states.get(MISSING).attributes["rule"] == "must_stay_on"
    assert cold.hass.states.get(MISSING).attributes["maintenance"] is False

    await _start(cold, minutes=30)
    sensor = cold.hass.states.get(WORKED_ON)
    assert sensor.state == "on"
    assert sensor.attributes["rule"] == "maintenance"
    assert sensor.attributes["reason"] == "Being worked on"
    assert sensor.attributes["since"] == _state(cold).maintenance_since.isoformat()
    assert sensor.attributes["maintenance_until"] == _state(cold).maintenance_until.isoformat()
    assert sensor.attributes["included_devices"] == [] and sensor.attributes["unloaded"] is False
    assert cold.hass.states.get(MISSING).attributes["maintenance_until"] == sensor.attributes["maintenance_until"]
    # It is not counted as a device that is off duty.
    assert cold.hass.states.get("sensor.off_duty_devices_off_duty").state == "0"

    await _done(cold)
    assert cold.hass.states.get(WORKED_ON).state == "off"
    assert cold.hass.states.get(WORKED_ON).attributes["reason"] is None


async def test_both_sensors_stay_through_a_reload(cold: Freezer) -> None:
    await cold.start()
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.hass.async_block_till_done()
    assert cold.hass.states.get(WORKED_ON) is not None and cold.hass.states.get(MISSING) is not None


async def test_an_alert_that_is_open_is_cleared_at_the_start(cold: Freezer) -> None:
    await cold.start()
    await cold.plug("off", 1)
    await cold.wait(301)
    assert cold.sent == ["Freezer is switched off"] and cold.issue
    events = async_capture_events(cold.hass, EVENT_SWITCHED_OFF)
    await _start(cold)
    assert not cold.issue
    assert cold.missing == "off"
    assert [e.data["switched_off"] for e in events] == [False]
    # No message that it is on again: it is not.
    assert cold.sent == ["Freezer is switched off"]
    assert not _state(cold).switched_off and _state(cold).notified_at is None


async def test_a_missing_alert_is_cleared_at_the_start(cold: Freezer) -> None:
    await cold.start()
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.wait(1)
    await cold.wait(301)
    assert cold.sent == ["Freezer is missing"]
    events = async_capture_events(cold.hass, EVENT_MISSING)
    await _start(cold)
    assert _issues(cold.hass) == []
    assert [e.data["missing"] for e in events] == [False]
    assert cold.sent == ["Freezer is missing"]
    await cold.wait(3600)
    assert cold.sent == ["Freezer is missing"]


# ---------------------------------------------------------------------- when it ends


async def test_the_timers_start_fresh_when_the_work_is_done(cold: Freezer) -> None:
    await cold.start()
    await _start(cold)
    await cold.plug("off", 1)
    await cold.wait(1000)
    await _done(cold)
    assert _shown(cold)["maintenance"] is None
    # The usual five minutes, counted from the end of the work.
    assert _state(cold).off_since == datetime.now(UTC)
    await cold.wait(290)
    assert cold.sent == [] and not cold.issue
    await cold.wait(20)
    assert cold.sent == ["Freezer is switched off"]
    assert cold.messages == ["It must stay on, but has been off for 5 min."]
    assert cold.issue and cold.missing == "on"
    assert _log(cold)[:2] == [("maintenance_started", "Until you say it is done"), ("maintenance_ended", "By hand")]


async def test_a_device_that_is_unavailable_at_the_end_gets_the_usual_time(cold: Freezer) -> None:
    await cold.start()
    await _start(cold)
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.wait(1000)
    await _done(cold)
    await cold.wait(290)
    assert cold.sent == []
    await cold.wait(20)
    assert cold.sent == ["Freezer is missing"]


async def test_it_is_turned_on_at_the_end_when_the_rule_says_so(cold: Freezer) -> None:
    await cold.start("always")
    await _start(cold)
    await cold.plug("off", 1)
    await cold.wait(1000)
    assert cold.calls == 0
    await _done(cold)
    # A usual try: after the usual ten seconds, and it counts for the three an hour.
    assert cold.calls == 0
    await cold.wait(11)
    assert cold.calls == 1
    assert cold.sent == ["Freezer is on again"]
    assert len(_state(cold).turn_ons) == 1
    assert cold.hass.states.get(PLUG).state == "on"


async def test_what_somebody_switched_off_stays_off_after_an_outage_only(cold: Freezer) -> None:
    await cold.start("after_outage")
    await _start(cold)
    await cold.plug("off", 1)
    await cold.wait(600)
    await _done(cold)
    await cold.wait(11)
    await cold.wait(60)
    # Switched off by hand during the work: "after an outage" leaves that alone, and tells.
    assert cold.calls == 0
    await cold.wait(240)
    assert cold.sent == ["Freezer is switched off"]


async def test_a_plug_that_came_back_off_during_the_work_is_turned_on_at_the_end(cold: Freezer) -> None:
    await cold.start("after_outage")
    await _start(cold)
    await cold.plug("unavailable", 60)
    await cold.plug("off", 60)
    await cold.wait(600)
    assert cold.calls == 0
    await _done(cold)
    await cold.wait(11)
    assert cold.calls == 1


async def test_work_for_some_minutes_ends_by_itself_on_the_second(cold: Freezer) -> None:
    await cold.start()
    await _start(cold, minutes=30)
    until = _state(cold).maintenance_until
    assert until == datetime.now(UTC) + timedelta(minutes=30)
    assert _shown(cold)["maintenance"]["until"] == until.isoformat()
    cold.hass.states.async_set(PLUG, "off")
    cold.clock.tick(timedelta(minutes=30) - timedelta(seconds=2))
    await cold.od.runtime_data.async_evaluate()
    assert _state(cold).maintenance
    # Off Duty's own timer, not the next tick.
    cold.clock.tick(timedelta(seconds=2.2))
    async_fire_time_changed(cold.hass)
    await cold.hass.async_block_till_done(wait_background_tasks=True)
    assert not _state(cold).maintenance
    assert cold.hass.states.get(WORKED_ON).state == "off"
    assert _log(cold)[1] == ("maintenance_ended", "The time is up")
    assert _log(cold)[0][1].startswith("Until ")
    await cold.wait(290)
    assert cold.sent == []
    await cold.wait(20)
    assert cold.sent == ["Freezer is switched off"]


async def test_starting_again_moves_the_end(cold: Freezer) -> None:
    await cold.start()
    await _start(cold, minutes=30)
    since = _state(cold).maintenance_since
    await cold.wait(600)
    await _start(cold, minutes=120)
    assert _state(cold).maintenance_since == since
    assert _state(cold).maintenance_until == datetime.now(UTC) + timedelta(minutes=120)
    await _start(cold)
    assert _state(cold).maintenance and _state(cold).maintenance_until is None


# ---------------------------------------------------------------------- work without an end


async def test_work_without_an_end_is_reminded_of_every_day(cold: Freezer) -> None:
    await cold.start()
    await _start(cold)
    await cold.plug("off", 1)
    await cold.wait(DAY - 60)
    assert cold.sent == [] and _issues(cold.hass) == []
    await cold.wait(60)
    assert cold.sent == ["Freezer is still marked as being worked on"]
    assert cold.messages == [
        "Off Duty has not watched it for 24 hours. Press Done in Off Duty when the work is finished."
    ]
    assert _issues(cold.hass) == [f"worked_on_{cold.dev}"]
    assert _shown(cold)["maintenance"]["reminded"] is True
    assert _log(cold)[-1] == ("maintenance_reminder", "Still marked as being worked on")
    # Once a day, not on every pass.
    await cold.wait(3600)
    assert len(cold.sent) == 1
    await cold.wait(DAY - 3600)
    assert len(cold.sent) == 2
    assert cold.messages[1].startswith("Off Duty has not watched it for 48 hours.")
    # Still nothing about the device itself, and nothing is turned on.
    assert cold.calls == 0 and cold.missing == "off"
    # The issue is there again after a reload.
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.hass.async_block_till_done()
    assert _issues(cold.hass) == [f"worked_on_{cold.dev}"]
    assert _state(cold).maintenance and _state(cold).maintenance_reminded
    await _done(cold)
    assert _issues(cold.hass) == []


async def test_work_with_an_end_needs_no_reminder(cold: Freezer) -> None:
    await cold.start()
    await _start(cold, minutes=1440)
    await cold.wait(DAY - 60)
    assert cold.sent == [] and _state(cold).maintenance
    await cold.wait(61)
    assert cold.sent == [] and not _state(cold).maintenance and _issues(cold.hass) == []


# ---------------------------------------------------------------------- actions and the panel


async def test_minutes_or_a_time_not_both(cold: Freezer) -> None:
    await cold.start()
    with pytest.raises(ServiceValidationError) as err:
        await _start(cold, minutes=30, until_time="18:00")
    assert err.value.translation_key == "minutes_or_until_time"
    assert not _state(cold).maintenance
    with pytest.raises(Exception, match="1440"):
        await _start(cold, minutes=1441)


async def test_until_a_time(cold: Freezer) -> None:
    cold.clock.move_to("2026-06-01 10:00:00+00:00")
    await cold.start()
    await _start(cold, until_time="12:30")
    left = _state(cold).maintenance_until - datetime.now(UTC)
    assert timedelta(0) < left <= timedelta(hours=24)
    assert _state(cold).maintenance_until.second == 0


async def test_only_for_devices_that_must_stay_on(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: {"rule": "plug_off", "entity": "switch.plug"}})
    for action in ("start_maintenance", "end_maintenance"):
        with pytest.raises(ServiceValidationError) as err:
            await hass.services.async_call(DOMAIN, action, {"device_id": dev}, blocking=True)
        assert err.value.translation_key == "not_must_stay_on"
        with pytest.raises(ServiceValidationError) as err:
            await hass.services.async_call(DOMAIN, action, {"device_id": "nothing"}, blocking=True)
        assert err.value.translation_key == "not_watched"
    client = await hass_ws_client(hass)
    assert (await _call(client, "maintenance/start", device_id=dev))["error"]["code"] == "not_found"
    assert not od.runtime_data.devices[dev].maintenance
    # A device with another rule has the sensor it always had, and only that one.
    assert hass.states.get("binary_sensor.off_duty_lounge_tv").attributes["rule"] == "plug_off"


async def test_the_panel_starts_and_ends_it(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    client = await hass_ws_client(cold.hass)
    assert (await _call(client, "maintenance/start", device_id=cold.dev, minutes=120))["success"]
    assert _state(cold).maintenance_until == datetime.now(UTC) + timedelta(minutes=120)
    assert not (await _call(client, "maintenance/start", device_id=cold.dev, minutes=1441))["success"]
    assert not (await _call(client, "maintenance/start", device_id=cold.dev, minutes=5, until_time="10:00"))["success"]
    assert (await _call(client, "maintenance/start", device_id=cold.dev))["success"]
    assert _state(cold).maintenance and _state(cold).maintenance_until is None
    assert (await _call(client, "maintenance/end", device_id=cold.dev))["success"]
    assert not _state(cold).maintenance
    # Done twice changes nothing.
    assert (await _call(client, "maintenance/end", device_id=cold.dev))["success"]
    assert [action for action, _ in _log(cold)].count("maintenance_ended") == 1


async def test_it_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "maintenance/start", device_id="x"))["error"]["code"] == "unauthorized"
    assert (await _call(client, "maintenance/end", device_id="x"))["error"]["code"] == "unauthorized"


async def test_a_pause_and_a_holiday_leave_it_alone(cold: Freezer) -> None:
    await cold.start()
    await _start(cold, minutes=60)
    await cold.hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await cold.hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    assert _state(cold).maintenance
    with pytest.raises(ServiceValidationError):
        await cold.hass.services.async_call(DOMAIN, "start_holiday", {"device_id": cold.dev}, blocking=True)
    assert _state(cold).maintenance and not _state(cold).off_duty


# ---------------------------------------------------------------------- reload, restart, stored data


async def test_it_goes_on_through_a_reload(cold: Freezer) -> None:
    await cold.start("always")
    await _start(cold, minutes=60)
    until = _state(cold).maintenance_until
    await cold.plug("off", 1)
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.hass.async_block_till_done()
    assert _state(cold).maintenance_until == until
    await cold.wait(600)
    assert cold.calls == 0 and cold.sent == []
    assert cold.hass.states.get(WORKED_ON).state == "on"
    # And its end still comes on the second.
    cold.clock.tick(timedelta(minutes=50))
    async_fire_time_changed(cold.hass)
    await cold.hass.async_block_till_done(wait_background_tasks=True)
    assert not _state(cold).maintenance


def _stored(dev: str, **state: Any) -> dict[str, Any]:
    rule = {"rule": "must_stay_on", "entity": PLUG, "turn_on": "always"}
    saved = {"rule": rule, "missing": False, "switched_off": False, "was_on": True, **state}
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}


async def _restart(cold: Freezer, hass_storage: dict[str, Any], **state: Any) -> None:
    """Home Assistant starts with this in the store, and the freezer's plug off."""
    hass = cold.hass
    install_fake(hass)

    async def turn(call: Any) -> None:
        cold.calls += 1

    await add_fake_entry(hass, ["freezer"])
    cold.dev = device_id(hass, "freezer")
    hass_storage["off_duty"] = _stored(cold.dev, **state)
    hass.states.async_set(PLUG, "off")
    hass.set_state(CoreState.starting)
    rule = {"rule": "must_stay_on", "entity": PLUG, "turn_on": "always"}
    cold.od = await add_off_duty(hass, {cold.dev: rule})
    hass.services.async_register("switch", "turn_on", turn)
    hass.set_state(CoreState.running)
    cold.od.runtime_data._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await cold.wait(1)


async def test_a_restart_during_the_work_turns_nothing_on(cold: Freezer, hass_storage: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    work = {"since": (now - timedelta(minutes=5)).isoformat(), "until": (now + timedelta(minutes=10)).isoformat()}
    await _restart(cold, hass_storage, maintenance={**work, "reminded": None})
    assert _state(cold).maintenance and _state(cold).maintenance_until == now + timedelta(minutes=10)
    assert cold.hass.states.get(WORKED_ON).state == "on"
    await cold.wait(60)
    await cold.wait(300)
    assert cold.calls == 0 and _issues(cold.hass) == []
    # At its end the plug is turned on, as the rule says.
    await cold.wait(240)
    assert not _state(cold).maintenance
    await cold.wait(11)
    assert cold.calls == 1


async def test_work_without_an_end_is_still_on_after_a_restart(cold: Freezer, hass_storage: dict[str, Any]) -> None:
    since = datetime.now(UTC) - timedelta(hours=30)
    reminded = datetime.now(UTC) - timedelta(hours=6)
    work = {"since": since.isoformat(), "until": None, "reminded": reminded.isoformat()}
    await _restart(cold, hass_storage, maintenance=work)
    assert _state(cold).maintenance and _state(cold).maintenance_until is None
    assert _state(cold).maintenance_reminded == reminded
    # The reminder that was there before the restart is shown again.
    assert _issues(cold.hass) == [f"worked_on_{cold.dev}"]
    await cold.wait(600)
    assert cold.calls == 0


async def test_an_end_that_passed_while_home_assistant_was_down_takes_effect_at_the_start(
    cold: Freezer, hass_storage: dict[str, Any]
) -> None:
    now = datetime.now(UTC)
    work = {"since": (now - timedelta(hours=3)).isoformat(), "until": (now - timedelta(hours=1)).isoformat()}
    await _restart(cold, hass_storage, maintenance={**work, "reminded": None})
    assert not _state(cold).maintenance
    assert ("maintenance_ended", "The time is up") in _log(cold)
    assert cold.hass.states.get(WORKED_ON).state == "off"
    await cold.wait(11)
    assert cold.calls == 1


@pytest.mark.parametrize("state", [{}, {"maintenance": None}, {"maintenance": {"since": None}}, {"maintenance": 1}])
async def test_a_store_from_before_loads(cold: Freezer, hass_storage: dict[str, Any], state: dict[str, Any]) -> None:
    await _restart(cold, hass_storage, **state)
    assert not _state(cold).maintenance and _shown(cold)["maintenance"] is None
    assert cold.hass.states.get(WORKED_ON).state == "off"
    # Watched as always.
    await cold.wait(11)
    assert cold.calls == 1


async def test_it_is_only_stored_while_it_lasts(cold: Freezer) -> None:
    await cold.start()
    assert "maintenance" not in _state(cold).saved()
    await _start(cold, minutes=30)
    saved = _state(cold).saved()["maintenance"]
    assert saved["until"] == _state(cold).maintenance_until.isoformat() and saved["reminded"] is None
    await _done(cold)
    assert "maintenance" not in _state(cold).saved()


async def test_a_device_that_gets_another_rule_is_no_longer_worked_on(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    await _start(cold)
    client = await hass_ws_client(cold.hass)
    rule = {"rule": "plug_off", "entity": PLUG}
    assert (await _call(client, "rule/set", device_id=cold.dev, rule=rule))["success"]
    await cold.hass.async_block_till_done()
    state = cold.od.runtime_data.devices[cold.dev]
    assert not state.maintenance and "maintenance" not in state.saved()
    # The same sensor, now the one of its off-duty rule.
    assert cold.hass.states.get(WORKED_ON).attributes["rule"] == "plug_off"
    assert cold.hass.states.get(WORKED_ON).state == "off"
    assert cold.hass.states.get(MISSING) is None
