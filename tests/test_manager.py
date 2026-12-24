"""Unloading and setting up integrations for real, with a fake TV integration."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, EVENT_CHANGED, EVENT_MISSING

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

SENSOR = "sensor.lounge_tv"
OFF_DUTY = "binary_sensor.off_duty_lounge_tv"


async def _tv_on_plug(hass: HomeAssistant, plug: str = "on"):
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "plug_off", "entity": "switch.plug"}})
    return tv, od


async def test_plug_off_unloads_and_plug_on_sets_up_after_boot_delay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od = await _tv_on_plug(hass)
    events = async_capture_events(hass, EVENT_CHANGED)
    assert tv.state is ConfigEntryState.LOADED
    assert hass.states.get(SENSOR).state == "42"
    assert hass.states.get(OFF_DUTY).state == "off"

    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    sensor = hass.states.get(SENSOR)
    assert sensor.state == "unavailable"
    assert sensor.attributes.get("restored") is True
    off_duty = hass.states.get(OFF_DUTY)
    assert off_duty.state == "on"
    assert off_duty.attributes["unloaded"] is True
    assert off_duty.attributes["reason"] == "Its plug is off (switch.plug)"
    assert [e.data["off_duty"] for e in events] == [True]

    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"
    assert tv.state is ConfigEntryState.NOT_LOADED  # boot delay

    # No explicit evaluate: the boot-delay timer itself must set the entry up.
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.LOADED
    assert hass.states.get(SENSOR).state == "42"
    actions = [line["action"] for line in od.runtime_data.log]
    assert actions == ["off_duty", "unloaded", "on_duty", "set_up"]


async def test_plug_back_on_within_boot_delay_cancels_nothing_twice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od = await _tv_on_plug(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    freezer.tick(timedelta(seconds=120))
    async_fire_time_changed(hass)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_unload_stops_a_retry_loop(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.data[f"{FAKE}_fail"] = True
    hass.states.async_set("switch.plug", "off")
    from pytest_homeassistant_custom_component.common import MockConfigEntry

    tv = MockConfigEntry(domain=FAKE, data={"devices": ["lounge_tv"]}, title="Lounge TV")
    tv.add_to_hass(hass)
    await hass.config_entries.async_setup(tv.entry_id)
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.SETUP_RETRY
    # A device that has never loaded has no device entry yet: create one as the integration would.
    from homeassistant.helpers import device_registry as dr

    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=tv.entry_id, identifiers={(FAKE, "lounge_tv")}, name="Lounge TV"
    )
    od = await add_off_duty(hass, {device.id: {"rule": "plug_off", "entity": "switch.plug"}})
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_entry_with_other_devices_is_only_marked(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hub = await add_fake_entry(hass, ["lounge_tv", "kitchen_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "plug_off", "entity": "switch.plug"}})
    await evaluate(hass, od)
    assert hub.state is ConfigEntryState.LOADED
    state = hass.states.get(OFF_DUTY)
    assert state.state == "on"
    assert state.attributes["unloaded"] is False
    assert "marked only" in state.attributes["note"]


async def test_a_rule_can_include_the_whole_integration(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    printer = await add_fake_entry(hass, ["lounge_tv", "filament_unit", "spool"])
    tv, spool = device_id(hass, "lounge_tv"), device_id(hass, "spool")
    rule = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 0, "whole_integration": True}
    od = await add_off_duty(hass, {tv: rule})
    await evaluate(hass, od)
    assert printer.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("sensor.spool").state == "unavailable"
    included = sorted([spool, device_id(hass, "filament_unit")])
    assert hass.states.get(OFF_DUTY).attributes["included_devices"] == included

    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert printer.state is ConfigEntryState.LOADED
    assert hass.states.get(OFF_DUTY).attributes["note"] is None

    # A device with a rule of its own keeps it, and one that must stay on keeps the integration loaded.
    hass.states.async_set("switch.plug", "off")
    for own in ({"rule": "manual"}, {"rule": "must_stay_on"}):
        hass.config_entries.async_update_entry(od, options={**od.options, "devices": {tv: rule, spool: own}})
        await hass.async_block_till_done()
        await evaluate(hass, od)
        await evaluate(hass, od)
        assert printer.state is ConfigEntryState.LOADED
        assert "marked only" in hass.states.get(OFF_DUTY).attributes["note"]
        assert hass.states.get(OFF_DUTY).attributes["included_devices"] == [device_id(hass, "filament_unit")]


async def test_leaving_the_integration_out_again_sets_it_up(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    printer = await add_fake_entry(hass, ["lounge_tv", "spool"])
    tv = device_id(hass, "lounge_tv")
    rule = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 0}
    od = await add_off_duty(hass, {tv: {**rule, "whole_integration": True}})
    await evaluate(hass, od)
    assert printer.state is ConfigEntryState.NOT_LOADED
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {tv: rule}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert printer.state is ConfigEntryState.LOADED
    assert hass.states.get(OFF_DUTY).attributes["included_devices"] == []


async def test_plug_power_waits_for_low_power(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("sensor.plug_power", "80")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3, "minutes": 2}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    assert tv.state is ConfigEntryState.LOADED

    hass.states.async_set("sensor.plug_power", "0.4")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED

    freezer.tick(timedelta(minutes=2, seconds=1))
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert "under 3 W" in hass.states.get(OFF_DUTY).attributes["reason"]


async def test_never_unload_domains(hass: HomeAssistant) -> None:
    install_fake(hass, "hue")
    hass.states.async_set("switch.plug", "off")
    hue = await add_fake_entry(hass, ["lounge_tv"], domain="hue")
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv", "hue"): {"rule": "plug_off", "entity": "switch.plug"}})
    await evaluate(hass, od)
    assert hue.state is ConfigEntryState.LOADED
    assert "never unloaded" in hass.states.get(OFF_DUTY).attributes["note"]


async def test_disabling_off_duty_sets_everything_up_again(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.LOADED


async def test_removing_off_duty_sets_everything_up_again(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.LOADED


async def test_reload_after_options_change_keeps_entries_unloaded(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 10})
    await hass.async_block_till_done()
    assert od.state is ConfigEntryState.LOADED
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(OFF_DUTY).attributes["unloaded"] is True


async def test_unwatched_device_is_set_up_again(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED


async def test_set_until_seen_keeps_the_integration_loaded(hass: HomeAssistant) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: {"rule": "manual"}})
    await hass.services.async_call(DOMAIN, "set", {"device_id": dev, "until_seen": True}, blocking=True)
    await hass.async_block_till_done()
    # The TV reports a real state, so it is seen straight away and the override ends.
    assert tv.state is ConfigEntryState.LOADED
    assert hass.states.get(OFF_DUTY).state == "off"
    assert [line["action"] for line in od.runtime_data.log][-1] == "seen_again"


async def test_set_and_clear_by_hand(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: {"rule": "manual"}})
    await hass.services.async_call(DOMAIN, "set", {"device_id": [dev]}, blocking=True)
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(OFF_DUTY).attributes["reason"] == "Set by hand"
    await hass.services.async_call(DOMAIN, "clear", {"device_id": [dev]}, blocking=True)
    freezer.tick(timedelta(seconds=61))
    async_fire_time_changed(hass)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED


async def test_wake_sets_up_now_until_the_rule_changes(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    dev = device_id(hass, "lounge_tv")
    await hass.services.async_call(DOMAIN, "wake", {"device_id": dev}, blocking=True)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    assert [line["reason"] for line in od.runtime_data.log if line["action"] == "on_duty"] == ["Woken by hand"]
    assert od.runtime_data.snapshot()["devices"][0]["woken"] is True
    # Plug goes on and off again: the rule changed, so it is back in charge.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_switch_rule(hass: HomeAssistant) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "switch"}})
    await hass.services.async_call("switch", "turn_on", {"entity_id": "switch.off_duty_lounge_tv"}, blocking=True)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get("switch.off_duty_lounge_tv").state == "on"


async def test_service_rejects_unwatched_device(hass: HomeAssistant) -> None:
    import pytest
    from homeassistant.exceptions import ServiceValidationError

    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_off_duty(hass, {})
    with pytest.raises(ServiceValidationError):
        await hass.services.async_call(DOMAIN, "set", {"device_id": device_id(hass, "lounge_tv")}, blocking=True)


async def test_must_stay_on_raises_and_clears_a_repair(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    freezer_plug = await add_fake_entry(hass, ["freezer_plug"])
    dev = device_id(hass, "freezer_plug")
    od = await add_off_duty(hass, {dev: {"rule": "must_stay_on"}})
    events = async_capture_events(hass, EVENT_MISSING)
    missing = "binary_sensor.off_duty_freezer_plug_missing"
    assert hass.states.get(missing).state == "off"

    # The device drops off: its entities go unavailable.
    await hass.config_entries.async_unload(freezer_plug.entry_id)
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=4))
    await evaluate(hass, od)
    assert hass.states.get(missing).state == "off"
    freezer.tick(timedelta(minutes=2))
    await evaluate(hass, od)
    assert hass.states.get(missing).state == "on"
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_{dev}") is not None
    assert hass.states.get("sensor.off_duty_devices_missing").state == "1"

    await hass.config_entries.async_setup(freezer_plug.entry_id)
    await evaluate(hass, od)
    assert hass.states.get(missing).state == "off"
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_{dev}") is None
    assert [e.data["missing"] for e in events] == [True, False]
    # Off Duty never unloads a must-stay-on device's integration.
    assert freezer_plug.state is ConfigEntryState.LOADED


async def test_count_sensor(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    count = hass.states.get("sensor.off_duty_devices_off_duty")
    assert count.state == "1"
    assert count.attributes["devices"] == ["Lounge Tv"]


async def _reload(hass: HomeAssistant, od, **options) -> None:
    hass.config_entries.async_update_entry(od, options={**od.options, **options})
    await hass.async_block_till_done()
    await evaluate(hass, od)


async def test_reload_keeps_since_and_adds_nothing_to_the_log(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    events = async_capture_events(hass, EVENT_CHANGED)
    since = hass.states.get(OFF_DUTY).attributes["since"]
    log = list(od.runtime_data.log)
    freezer.tick(timedelta(minutes=30))
    await _reload(hass, od, missing_minutes=10)
    assert hass.states.get(OFF_DUTY).attributes["since"] == since
    assert od.runtime_data.log == log
    assert events == []


async def test_reload_does_not_wake_a_low_power_device(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("sensor.plug_power", "0.4")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3, "minutes": 5}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    freezer.tick(timedelta(minutes=5, seconds=1))
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    await _reload(hass, od, missing_minutes=10)
    assert hass.states.get(OFF_DUTY).state == "on"
    freezer.tick(timedelta(seconds=90))
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_plug_that_goes_unavailable_changes_nothing(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "unavailable")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "on"
    assert tv.state is ConfigEntryState.NOT_LOADED
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"


async def test_missing_survives_a_reload_and_ends_when_unwatched(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    plug = await add_fake_entry(hass, ["freezer_plug"])
    dev = device_id(hass, "freezer_plug")
    od = await add_off_duty(hass, {dev: {"rule": "must_stay_on"}})
    await hass.config_entries.async_unload(plug.entry_id)
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    events = async_capture_events(hass, EVENT_MISSING)
    await _reload(hass, od, boot_delay=30)
    assert hass.states.get("binary_sensor.off_duty_freezer_plug_missing").state == "on"
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_{dev}") is not None
    assert events == []

    await _reload(hass, od, devices={})
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"missing_{dev}") is None


async def test_changing_the_rule_removes_the_old_entities(hass: HomeAssistant) -> None:
    from homeassistant.helpers import entity_registry as er

    _tv, od = await _tv_on_plug(hass)
    dev = device_id(hass, "lounge_tv")
    registry = er.async_get(hass)
    await _reload(hass, od, devices={dev: {"rule": "must_stay_on"}})
    ids = {e.unique_id for e in er.async_entries_for_config_entry(registry, od.entry_id)}
    # Its off-duty sensor stays: for a must-stay-on device it says that somebody is working on it.
    assert {f"{dev}_missing", f"{dev}_off_duty"} <= ids
    assert hass.states.get("binary_sensor.off_duty_lounge_tv").attributes["rule"] == "maintenance"
    await _reload(hass, od, devices={dev: {"rule": "manual"}})
    ids = {e.unique_id for e in er.async_entries_for_config_entry(registry, od.entry_id)}
    assert f"{dev}_missing" not in ids and f"{dev}_off_duty" in ids
    await _reload(hass, od, devices={})
    left = er.async_entries_for_config_entry(registry, od.entry_id)
    # The two counts, the switch that pauses Off Duty, and the calendar of what is planned.
    assert {e.domain for e in left} == {"calendar", "sensor", "switch"}


async def test_entity_rule_follows_a_state_and_ignores_an_outage(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("person.guest", "not_home")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "entity", "entity": "person.guest", "state": "Not_Home", "boot_delay": 0}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    state = next(iter(od.runtime_data.devices.values()))
    assert state.reason == "person.guest is Not_Home"

    hass.states.async_set("person.guest", "unavailable")
    await evaluate(hass, od)
    assert state.off_duty

    hass.states.async_set("person.guest", "home")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert not state.off_duty
    assert tv.state is ConfigEntryState.LOADED


async def test_both_conditions_keep_their_own_last_answer(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The plug is unavailable while the other condition changes, and Off Duty reloads in between."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("sensor.watts", "1", {"unit_of_measurement": "W"})
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    power = {"rule": "plug_power", "entity": "sensor.watts", "watts": 3, "minutes": 2}
    od = await add_off_duty(hass, {dev: {"rule": "plug_off", "entity": "switch.plug", "join": "and", "second": power}})
    await evaluate(hass, od)
    assert not od.runtime_data.devices[dev].off_duty
    freezer.tick(90)
    hass.states.async_set("switch.plug", "unavailable")
    await hass.config_entries.async_reload(od.entry_id)
    freezer.tick(40)
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].off_duty
    hass.states.async_set("sensor.watts", "80", {"unit_of_measurement": "W"})
    await evaluate(hass, od)
    assert not od.runtime_data.devices[dev].off_duty


async def test_a_change_of_the_second_condition_is_noticed_at_once(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("person.guest", "home")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    second = {"rule": "entity", "entity": "person.guest", "state": "not_home"}
    od = await add_off_duty(hass, {dev: {"rule": "plug_off", "entity": "switch.plug", "join": "or", "second": second}})
    assert "person.guest" in od.runtime_data._tracked_entities()
    hass.states.async_set("person.guest", "not_home")
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].reason == "person.guest is not_home"


async def test_holiday(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    keys = ["lounge_tv", "printer", "radio", "freezer"]
    for key in keys:
        await add_fake_entry(hass, [key])
    tv, printer, radio, cold = (device_id(hass, key) for key in keys)
    manual = {"rule": "manual"}
    od = await add_off_duty(hass, {tv: manual, printer: manual, radio: manual, cold: {"rule": "must_stay_on"}})
    freezer.move_to("2026-12-22 12:00:00+00:00")

    def off() -> set[str]:
        return {d.device_id for d in od.runtime_data.devices.values() if d.off_duty}

    async def call(name: str, **data: Any) -> None:
        await hass.services.async_call("off_duty", name, data, blocking=True)
        await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError):
        await call("start_holiday")
    with pytest.raises(ServiceValidationError):
        await call("start_holiday", device_id=[cold])
    await call("set", device_id=[printer])
    await call("start_holiday", device_id=[tv, printer, cold], until="2026-12-24")
    assert off() == {tv, printer}
    assert od.runtime_data.devices[tv].reason == "On holiday until 2026-12-24"
    assert od.runtime_data.devices[printer].reason == "Set by hand"

    # Changed while it runs: the TV is no longer part of it.
    await call("start_holiday", device_id=[radio], until="2026-12-25")
    assert off() == {printer, radio}
    await hass.config_entries.async_reload(od.entry_id)
    assert od.runtime_data.snapshot()["holiday"] == {"devices": [radio], "until": "2026-12-25", "chosen": [radio]}

    freezer.move_to("2026-12-25 12:00:00+00:00")
    await evaluate(hass, od)
    assert off() == {printer, radio}
    freezer.move_to("2026-12-26 12:00:00+00:00")
    await evaluate(hass, od)
    assert off() == {printer}

    # The last choice is used again, without an end this time.
    await call("start_holiday")
    assert od.runtime_data.devices[radio].reason == "On holiday"
    await call("end_holiday")
    assert off() == {printer}


async def test_time_rule_follows_the_local_clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-06-05T21:59:00+00:00")  # Friday 22:59 in London
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "times", "start": "23:00", "end": "07:00", "days": ["fri"]}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    assert tv.state is ConfigEntryState.LOADED

    freezer.move_to("2026-06-05T22:00:00+00:00")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(OFF_DUTY).attributes["reason"] == "Between 23:00 and 07:00"

    freezer.move_to("2026-06-06T06:00:00+00:00")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"


async def test_on_duty_hours_follow_the_local_clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-06-05T15:59:00+00:00")  # Friday 16:59 in London
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "times", "start": "08:00", "end": "17:00", "days": ["mon", "tue", "wed", "thu", "fri"]}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {**rule, "on_duty": True}})
    assert tv.state is ConfigEntryState.LOADED
    assert hass.states.get(OFF_DUTY).state == "off"

    freezer.move_to("2026-06-05T16:00:00+00:00")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert hass.states.get(OFF_DUTY).attributes["reason"] == "Outside 08:00 to 17:00"

    # Still off duty all weekend, and on Monday until 08:00 in London.
    for at in ("2026-06-06T11:00:00+00:00", "2026-06-07T11:00:00+00:00", "2026-06-08T06:59:00+00:00"):
        freezer.move_to(at)
        await evaluate(hass, od)
        assert hass.states.get(OFF_DUTY).state == "on"

    freezer.move_to("2026-06-08T07:00:00+00:00")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"


async def test_on_duty_hours_on_the_night_the_clocks_change(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """01:00 to 02:00 does not exist in London on 29 March 2026: the hours just end at the next real minute."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-03-29T00:30:00+00:00")  # 00:30 GMT, on duty
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "times", "start": "00:00", "end": "01:30", "on_duty": True}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    assert hass.states.get(OFF_DUTY).state == "off"

    freezer.move_to("2026-03-29T01:00:00+00:00")  # 02:00 BST
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "on"


async def _names_shown(hass: HomeAssistant, **rule: Any):
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "plug_off", "entity": "switch.plug", **rule}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, show_reason=True)
    await evaluate(hass, od)
    return tv, od


async def test_the_reason_is_not_in_the_name_unless_asked_for(hass: HomeAssistant) -> None:
    tv, od = await _tv_on_plug(hass, plug="off")
    await evaluate(hass, od)
    assert (tv.state, tv.title) == (ConfigEntryState.NOT_LOADED, "lounge_tv")


async def test_the_reason_is_in_the_name_until_the_device_is_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od = await _names_shown(hass)
    assert tv.title == "lounge_tv (off duty: its plug is off)"
    assert od.runtime_data.device_info(device_id(hass, "lounge_tv"))["title"] == "lounge_tv"
    await hass.services.async_call(DOMAIN, "set", {"device_id": device_id(hass, "lounge_tv")}, blocking=True)
    assert tv.title == "lounge_tv (off duty: set by hand)"
    # Whatever somebody makes of the name is kept, with or without the reason still behind it.
    hass.config_entries.async_update_entry(tv, title="TV (off duty: set by hand)")
    await evaluate(hass, od)
    hass.config_entries.async_update_entry(tv, title="Big TV")
    await evaluate(hass, od)
    assert tv.title == "Big TV (off duty: set by hand)"
    await hass.services.async_call(DOMAIN, "clear", {"device_id": device_id(hass, "lounge_tv")}, blocking=True)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert (tv.state, tv.title) == (ConfigEntryState.NOT_LOADED, "Big TV")  # boot delay
    freezer.tick(timedelta(seconds=61))
    await evaluate(hass, od)
    assert (tv.state, tv.title) == (ConfigEntryState.LOADED, "Big TV")


async def test_turning_the_reason_off_or_reloading(hass: HomeAssistant) -> None:
    tv, od = await _names_shown(hass)
    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 10})
    await hass.async_block_till_done()
    assert tv.title == "lounge_tv (off duty: its plug is off)"
    hass.config_entries.async_update_entry(od, options={**od.options, "show_reason": False})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert (tv.state, tv.title) == (ConfigEntryState.NOT_LOADED, "lounge_tv")


@pytest.mark.parametrize("how", ["disable", "remove", "unwatch", "stop"])
async def test_the_name_is_put_back(hass: HomeAssistant, how: str) -> None:
    tv, od = await _names_shown(hass)
    assert tv.title != "lounge_tv"
    if how == "disable":
        await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    elif how == "remove":
        await hass.config_entries.async_remove(od.entry_id)
    elif how == "unwatch":
        hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}})
        await hass.async_block_till_done()
        await evaluate(hass, od)
    else:
        hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
        await hass.async_block_till_done()
        await evaluate(hass, od)
        assert tv.state is ConfigEntryState.NOT_LOADED
    await hass.async_block_till_done()
    assert tv.title == "lounge_tv"


async def test_a_name_left_by_a_crash_is_put_back(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    hass.config_entries.async_update_entry(tv, title="lounge_tv (off duty)")
    names = {tv.entry_id: " (off duty)", "gone": " (off duty)"}
    hass_storage[DOMAIN] = {"version": 1, "key": DOMAIN, "data": {"names": names}}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "manual"}}, show_reason=True)
    assert tv.title == "lounge_tv"
    assert od.runtime_data.names.added == {}


async def test_an_integration_that_still_listens_is_not_renamed(hass: HomeAssistant) -> None:
    """It could load itself again when its name changes."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    calls = []

    async def listener(*_: Any) -> None:
        calls.append(1)

    tv.add_update_listener(listener)
    rule = {"rule": "plug_off", "entity": "switch.plug"}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, show_reason=True)
    await evaluate(hass, od)
    assert (tv.state, tv.title, calls) == (ConfigEntryState.NOT_LOADED, "lounge_tv", [])


async def test_the_name_says_outside_for_on_duty_hours(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-06-06T12:00:00+00:00")  # a Saturday
    hours = {"rule": "times", "start": "08:00", "end": "17:00", "days": ["mon"], "on_duty": True}
    tv, _od = await _names_shown(hass, join="and", second=hours)
    assert tv.title == "lounge_tv (off duty: its plug is off, outside 08:00 to 17:00)"


async def test_the_name_uses_the_language_and_every_condition(hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.mode", "away", {"friendly_name": "House"})
    second = {"rule": "entity", "entity": "sensor.mode", "state": "away"}
    tv, od = await _names_shown(hass, join="and", second=second)
    assert tv.title == "lounge_tv (off duty: its plug is off, House: away)"
    await hass.config.async_update(language="de")
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.title == "lounge_tv (außer Dienst: die Steckdose ist aus, House: away)"


async def test_devices_with_different_reasons_only_say_off_duty(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("sun.sun", "below_horizon")
    tv = await add_fake_entry(hass, ["lounge_tv", "kitchen_tv"])
    rules = {
        device_id(hass, "lounge_tv"): {"rule": "plug_off", "entity": "switch.plug"},
        device_id(hass, "kitchen_tv"): {"rule": "sun_down"},
    }
    od = await add_off_duty(hass, rules, show_reason=True)
    await evaluate(hass, od)
    assert tv.title == "lounge_tv (off duty)"
