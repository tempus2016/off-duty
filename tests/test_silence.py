"""What is off on purpose, for alerts of others: the lists on the sensor that counts the devices off duty."""

from __future__ import annotations

import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.template import Template
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import parse_yaml
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.devices import device_entities

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

COUNT = "sensor.off_duty_devices_off_duty"
PLUG = "switch.plug"
PLUG_OFF = {"rule": "plug_off", "entity": PLUG, "boot_delay": 60}
TV, AMP = "sensor.lounge_tv", "sensor.lounge_amp"
PAGE = Path(__file__).parent.parent / "docs/automation-examples.md"


async def _house(hass: HomeAssistant, rule: dict | None = None, keys: tuple[str, ...] = ("lounge_tv",), **options: Any):
    install_fake(hass)
    hass.states.async_set(PLUG, "on")
    entry = await add_fake_entry(hass, list(keys))
    od = await add_off_duty(hass, {device_id(hass, keys[0]): rule or PLUG_OFF}, **options)
    await evaluate(hass, od)
    return entry, od


async def _plug(hass: HomeAssistant, od: Any, state: str) -> None:
    hass.states.async_set(PLUG, state)
    await evaluate(hass, od)


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await evaluate(hass, od)


def _lists(hass: HomeAssistant) -> tuple[list[str], list[str]]:
    about = hass.states.get(COUNT).attributes
    return about["entities"], about["device_ids"]


# ---------------------------------------------------------------------- which devices


async def test_a_device_is_listed_from_off_duty_until_its_integration_starts(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _, od = await _house(hass)
    dev = device_id(hass, "lounge_tv")
    assert _lists(hass) == ([], [])
    await _plug(hass, od, "off")
    assert _lists(hass) == ([TV], [dev])

    await _plug(hass, od, "on")
    # The boot delay: on duty, and still unavailable because of Off Duty.
    assert hass.states.get(COUNT).state == "0" and hass.states.get(TV).state == STATE_UNAVAILABLE
    assert _lists(hass) == ([TV], [dev])
    await _later(hass, freezer, od, 61)
    assert hass.states.get(TV).state == "42"
    assert _lists(hass) == ([], [])


@pytest.mark.parametrize("fail", [True, "error"])
async def test_a_device_whose_integration_does_not_start_is_not_hidden(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fail: bool | str
) -> None:
    _, od = await _house(hass)
    await _plug(hass, od, "off")
    hass.data["fake_tv_fail"] = fail
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert hass.states.get(TV).state == STATE_UNAVAILABLE
    assert _lists(hass) == ([], [])


async def test_a_device_that_should_be_back_is_never_listed(hass: HomeAssistant) -> None:
    _, od = await _house(hass)
    await _plug(hass, od, "off")
    await _plug(hass, od, "on")
    assert _lists(hass)[0] == [TV]
    # However it came to that: its integration is still unloaded here.
    state = od.runtime_data.devices[device_id(hass, "lounge_tv")]
    state.not_back, state.expected_since = True, state.since
    await evaluate(hass, od)
    assert state.not_back and _lists(hass) == ([], [])


async def test_a_reload_of_off_duty_during_the_boot_delay(hass: HomeAssistant) -> None:
    _, od = await _house(hass)
    await _plug(hass, od, "off")
    await _plug(hass, od, "on")
    seen: list[list[str]] = []

    @callback
    def note(event: Event) -> None:
        new = event.data["new_state"]
        if event.data["entity_id"] == COUNT and new and new.state != STATE_UNAVAILABLE:
            seen.append(new.attributes["entities"])

    hass.bus.async_listen("state_changed", note)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert seen and all(listed == [TV] for listed in seen)


async def test_only_marked_is_off_on_purpose_as_well(hass: HomeAssistant) -> None:
    _, od = await _house(hass, {**PLUG_OFF, "mark_only": True})
    await _plug(hass, od, "off")
    assert _lists(hass)[0] == [TV]
    await _plug(hass, od, "on")
    # Its integration ran all the time, so there is nothing to wait for.
    assert _lists(hass) == ([], [])


async def test_a_must_stay_on_device_is_never_listed(hass: HomeAssistant) -> None:
    entry, od = await _house(hass, {"rule": "must_stay_on", "entity": PLUG})
    dev = device_id(hass, "lounge_tv")
    await hass.config_entries.async_unload(entry.entry_id)
    await evaluate(hass, od)
    assert _lists(hass) == ([], [])
    await od.runtime_data.async_start_maintenance([dev])
    await evaluate(hass, od)
    assert hass.states.get("binary_sensor.off_duty_lounge_tv").state == "on"
    assert _lists(hass) == ([], [])


async def test_a_trial_and_a_pause_hide_nothing(hass: HomeAssistant) -> None:
    _, od = await _house(hass, {**PLUG_OFF, "trial_until": (dt_util.utcnow() + timedelta(days=7)).isoformat()})
    await _plug(hass, od, "off")
    assert _lists(hass) == ([], [])
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {device_id(hass, "lounge_tv"): PLUG_OFF}}
    )
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert _lists(hass)[0] == [TV]
    await od.runtime_data.async_pause()
    await evaluate(hass, od)
    assert _lists(hass) == ([], [])


async def test_devices_that_follow_are_listed(hass: HomeAssistant) -> None:
    _, od = await _house(hass, {**PLUG_OFF, "whole_integration": True}, ("lounge_tv", "lounge_amp"))
    await _plug(hass, od, "off")
    assert _lists(hass) == ([AMP, TV], sorted([device_id(hass, "lounge_tv"), device_id(hass, "lounge_amp")]))


async def test_a_device_that_follows_two_waits_for_both(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set("switch.other", "on")
    await add_fake_entry(hass, ["lounge_tv", "lounge_amp", "lounge_sub"])
    whole = {**PLUG_OFF, "whole_integration": True}
    rules = {
        device_id(hass, "lounge_tv"): whole,
        device_id(hass, "lounge_amp"): {**whole, "entity": "switch.other"},
    }
    od = await add_off_duty(hass, rules)
    await evaluate(hass, od)
    assert _lists(hass)[0] == [TV]
    hass.states.async_set("switch.other", "off")
    await evaluate(hass, od)
    assert _lists(hass)[0] == [AMP, "sensor.lounge_sub", TV]


async def test_a_sibling_that_must_stay_on_is_not_listed(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    await add_fake_entry(hass, ["lounge_tv", "lounge_amp"])
    rules = {
        device_id(hass, "lounge_tv"): {**PLUG_OFF, "whole_integration": True},
        device_id(hass, "lounge_amp"): {"rule": "must_stay_on"},
    }
    od = await add_off_duty(hass, rules)
    await evaluate(hass, od)
    assert _lists(hass)[0] == [TV]


# ---------------------------------------------------------------------- which entities, and when they change


async def test_hidden_is_listed_disabled_and_our_own_are_not(hass: HomeAssistant) -> None:
    _, od = await _house(hass)
    dev, ent_reg = device_id(hass, "lounge_tv"), er.async_get(hass)
    fake = dr.async_get(hass).async_get(dev).config_entry_id
    entry = hass.config_entries.async_get_entry(fake)

    def add(name: str, platform: str = "fake_tv", **more: Any) -> str:
        return ent_reg.async_get_or_create(
            "sensor", platform, name, device_id=dev, config_entry=entry, **more
        ).entity_id

    hidden = add("hidden", hidden_by=er.RegistryEntryHider.USER)
    add("disabled", disabled_by=er.RegistryEntryDisabler.USER)
    add("own", "off_duty")
    await _plug(hass, od, "off")
    assert _lists(hass)[0] == sorted([TV, hidden])


async def test_entities_that_are_renamed_added_and_removed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od = await _house(hass)
    dev, ent_reg = device_id(hass, "lounge_tv"), er.async_get(hass)
    await _plug(hass, od, "off")
    # No pass of Off Duty in between: its own next look can be 15 seconds away.
    ent_reg.async_update_entity(TV, new_entity_id="sensor.a_new_name")
    await hass.async_block_till_done()
    assert _lists(hass)[0] == ["sensor.a_new_name"]
    more = ent_reg.async_get_or_create("sensor", "fake_tv", "more", device_id=dev).entity_id
    await hass.async_block_till_done()
    assert _lists(hass)[0] == sorted(["sensor.a_new_name", more])
    ent_reg.async_update_entity(more, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _lists(hass)[0] == ["sensor.a_new_name"]
    ent_reg.async_remove("sensor.a_new_name")
    await hass.async_block_till_done()
    assert _lists(hass) == ([], [dev])
    # What follows a rename in the rules has nothing to do here, and is over.
    await _later(hass, freezer, od, 3)
    assert _lists(hass) == ([], [dev])


async def test_nothing_is_written_or_looked_up_while_nothing_changed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    _, od = await _house(hass)
    await _plug(hass, od, "off")
    looked: list[str] = []

    def counted(ent_reg: er.EntityRegistry, dev: str) -> list[er.RegistryEntry]:
        looked.append(dev)
        return device_entities(ent_reg, dev)

    monkeypatch.setattr("custom_components.off_duty.silence.device_entities", counted)
    events = async_capture_events(hass, "state_changed")
    for _ in range(10):
        await _later(hass, freezer, od, 15)
    # A change of the registry that says nothing about the lists.
    er.async_get(hass).async_update_entity(TV, name="Television")
    await hass.async_block_till_done()
    assert [e for e in events if e.data["entity_id"] == COUNT] == []
    assert looked == []


async def test_many_changes_at_once_are_one_state(hass: HomeAssistant) -> None:
    _, od = await _house(hass)
    dev, ent_reg = device_id(hass, "lounge_tv"), er.async_get(hass)
    for number in range(300):
        ent_reg.async_get_or_create("sensor", "fake_tv", f"more_{number}", device_id=dev)
    await _plug(hass, od, "off")
    assert len(_lists(hass)[0]) == 301
    events = async_capture_events(hass, "state_changed")
    for entity in device_entities(ent_reg, dev):
        ent_reg.async_remove(entity.entity_id)
    await hass.async_block_till_done()
    assert len([e for e in events if e.data["entity_id"] == COUNT]) == 1
    assert _lists(hass) == ([], [dev])


async def test_it_is_listed_before_it_is_unavailable(hass: HomeAssistant) -> None:
    """Or an alert without a delay sees an entity that is unavailable and not off on purpose."""
    _, od = await _house(hass)
    listed: list[bool] = []

    @callback
    def note(event: Event) -> None:
        if event.data["entity_id"] == TV and event.data["new_state"].state == STATE_UNAVAILABLE:
            listed.append(TV in _lists(hass)[0])

    hass.bus.async_listen("state_changed", note)
    await _plug(hass, od, "off")
    assert listed == [True]


async def test_the_lists_are_not_kept_in_the_history(hass: HomeAssistant) -> None:
    await _house(hass)
    assert {"entities", "device_ids"} <= hass.states.get(COUNT).state_info["unrecorded_attributes"]


# ---------------------------------------------------------------------- the examples in the documentation


def _examples() -> list[str]:
    """The code of the section, with the entity ids of this house."""
    text = PAGE.read_text().split("{ #silence-other-alerts }")[1].split("\n## ")[0]
    found = re.findall(r"```yaml\n(.*?)```", text, re.S)
    assert len(found) == 4
    return [
        code.replace("sensor.workshop_printer_nozzle", TV).replace("sensor.garage_door_battery", "sensor.garage")
        for code in found
    ]


SURPRISE = "sensor.unavailable_by_surprise"


async def _minutes(hass: HomeAssistant, freezer: FrozenDateTimeFactory, minutes: int) -> None:
    for _ in range(minutes):
        freezer.tick(timedelta(seconds=61))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


async def test_the_examples_work(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    _, od = await _house(hass)
    hass.states.async_set("sensor.garage", "80")
    sensor, tell, lost, ask = _examples()
    assert await async_setup_component(hass, "template", parse_yaml(sensor))
    assert await async_setup_component(hass, "persistent_notification", {})
    assert await async_setup_component(hass, "automation", {"automation": [parse_yaml(tell), parse_yaml(lost)]})
    await hass.async_block_till_done()
    said = async_capture_events(hass, "call_service")

    def told() -> list[str]:
        return sorted(e.data["service_data"]["message"] for e in said if e.data["domain"] == "persistent_notification")

    assert hass.states.get(SURPRISE).state == "0"
    assert Template(ask, hass).async_render() is False

    await _plug(hass, od, "off")
    await _minutes(hass, freezer, 7)
    assert hass.states.get(TV).state == STATE_UNAVAILABLE
    assert hass.states.get(SURPRISE).state == "0"
    assert Template(ask, hass).async_render() is True
    assert told() == []

    hass.states.async_set("sensor.garage", STATE_UNAVAILABLE)
    await _minutes(hass, freezer, 7)
    assert hass.states.get(SURPRISE).state == "1"
    assert hass.states.get(SURPRISE).attributes["entities"] == ["sensor.garage"]
    assert told() == ["sensor.garage", "sensor.garage is unavailable"]

    # Off Duty is turned off, and the TV does not come back: nothing is left out, and nothing ends in an error.
    hass.data["fake_tv_fail"] = True
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    await _minutes(hass, freezer, 2)
    assert TV in hass.states.get(SURPRISE).attributes["entities"]
    assert Template(ask, hass).async_render() is False
    assert "Template loop" not in caplog.text and "TemplateError" not in caplog.text
