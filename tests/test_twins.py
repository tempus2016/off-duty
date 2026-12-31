"""One device that Home Assistant has twice: the second one follows the first. See twins.py."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.suggestions import rule_for
from custom_components.off_duty.twins import twins_of, without_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

SERIAL = "G2A0XL07901234567"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _items(client: Any) -> list[dict[str, Any]]:
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]["suggestions"]["items"]


@pytest.fixture
async def twice(hass: HomeAssistant) -> tuple[str, str]:
    """A speaker in two integrations, with one serial number, and another speaker beside each."""
    install_fake(hass, "fake_a")
    install_fake(hass, "fake_b")
    await add_fake_entry(hass, [SERIAL], "fake_a")
    await add_fake_entry(hass, ["Speaker 2 in here"], "fake_a")
    await add_fake_entry(hass, [SERIAL.lower()], "fake_b")
    await add_fake_entry(hass, ["another speaker 3"], "fake_b")
    hass.states.async_set("switch.plug", "on")
    return device_id(hass, SERIAL, "fake_a"), device_id(hass, SERIAL.lower(), "fake_b")


async def test_the_second_one_is_suggested_and_follows(
    hass: HomeAssistant, hass_ws_client: Any, twice: tuple[str, str]
) -> None:
    one, two = twice
    od = await add_off_duty(hass, {one: PLUG_OFF})
    client = await hass_ws_client(hass)
    (item,) = await _items(client)
    assert (item["id"], item["kind"], item["device"]) == (two, "twin", one)
    client = await hass_ws_client(hass)
    assert (await _call(client, "suggestions/accept", device_id=[two]))["result"] == {"accepted": 1}
    await hass.async_block_till_done()
    assert od.options["devices"][two] == {"rule": "follows", "device": one}
    # Both are unloaded with one plug, and both come back with it.
    entries = [hass.config_entries.async_entries(domain)[0] for domain in ("fake_a", "fake_b")]
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert [entry.state for entry in entries] == [ConfigEntryState.NOT_LOADED] * 2
    assert await _items(await hass_ws_client(hass)) == []


async def test_the_editor_saves_both(hass: HomeAssistant, hass_ws_client: Any, twice: tuple[str, str]) -> None:
    one, two = twice
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    twins = (await _call(client, "device", device_id=one))["result"]["twins"]
    assert [(twin["id"], twin["ignored"]) for twin in twins] == [(two, False)]
    other = device_id(hass, "another speaker 3", "fake_b")
    # One that is no twin is left out.
    assert (await _call(client, "rule/set", device_id=one, rule=PLUG_OFF, twins=[two, other]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {one: PLUG_OFF, two: {"rule": "follows", "device": one}}
    # It has a rule now: there is nothing more to offer, and saving again leaves it alone.
    assert (await _call(client, "device", device_id=one))["result"]["twins"] == []
    assert (await _call(client, "rule/set", device_id=two, rule={"rule": "manual"}))["success"]
    await hass.async_block_till_done()
    assert (await _call(client, "rule/set", device_id=one, rule=PLUG_OFF, twins=[two]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][two] == {"rule": "manual"}


async def test_not_for_one_that_must_stay_on(hass: HomeAssistant, hass_ws_client: Any, twice: tuple[str, str]) -> None:
    one, two = twice
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=one, rule={"rule": "must_stay_on"}, twins=[two]))["success"]
    await hass.async_block_till_done()
    assert list(od.options["devices"]) == [one]
    assert without_rule(hass, od.runtime_data.rules) == {}


async def test_a_rule_that_reads_the_twin_keeps_it_loaded(
    hass: HomeAssistant, hass_ws_client: Any, twice: tuple[str, str]
) -> None:
    """Unloaded, nobody could tell when the first one is on again."""
    one, two = twice
    (sensor,) = er.async_entries_for_device(er.async_get(hass), two)
    rule = {"rule": "entity", "entity": sensor.entity_id, "state": "0"}
    od = await add_off_duty(hass, {one: rule})
    assert without_rule(hass, od.runtime_data.rules) == {}
    client = await hass_ws_client(hass)
    answer = await _call(client, "rule/set", device_id=one, rule=rule, twins=[two])
    assert answer["error"]["code"] == "own_entity"


async def test_an_ignored_one_stays_ignored(hass: HomeAssistant, hass_ws_client: Any, twice: tuple[str, str]) -> None:
    one, two = twice
    await add_off_duty(hass, {one: PLUG_OFF})
    client = await hass_ws_client(hass)
    assert (await _call(client, "suggestions/ignore", device_id=two))["success"]
    await hass.async_block_till_done()
    assert (await _call(client, "device", device_id=one))["result"]["twins"][0]["ignored"] is True
    assert await _items(client) == []


async def test_what_is_the_same_thing(hass: HomeAssistant, twice: tuple[str, str]) -> None:
    """By its address too. Not what a router says about it, not a service, not one of the same integration."""
    one, two = twice
    registry, entities = dr.async_get(hass), er.async_get(hass)
    assert [twin.id for twin in twins_of(hass, one)] == [two]
    assert [twin.id for twin in twins_of(hass, two)] == [one]
    a, b = (hass.config_entries.async_entries(domain)[1] for domain in ("fake_a", "fake_b"))
    mac = {(dr.CONNECTION_NETWORK_MAC, "02:00:00:aa:bb:cc")}
    tv, cast = device_id(hass, "Speaker 2 in here", "fake_a"), device_id(hass, "another speaker 3", "fake_b")
    assert twins_of(hass, tv) == []
    registry.async_update_device(tv, new_connections=mac)
    registry.async_update_device(cast, new_connections=mac)
    assert [twin.id for twin in twins_of(hass, tv)] == [cast]
    tracker = entities.async_get_or_create(
        "device_tracker",
        "fake_b",
        "cast_tracker",
        config_entry=b,
        device_id=cast,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    assert twins_of(hass, tv) == []
    entities.async_remove(tracker.entity_id)
    registry.async_update_device(cast, disabled_by=dr.DeviceEntryDisabler.USER)
    assert twins_of(hass, tv) == []
    registry.async_update_device(cast, disabled_by=None)
    assert [twin.id for twin in twins_of(hass, tv)] == [cast]
    # An address many devices have says nothing.
    for n in range(3):
        domain = f"fake_{n}"
        install_fake(hass, domain)
        entry = await add_fake_entry(hass, [f"thing {n}"], domain)
        registry.async_update_device(device_id(hass, f"thing {n}", domain), new_connections=mac)
        assert entry.state is ConfigEntryState.LOADED
    assert twins_of(hass, tv) == []
    assert a.state is ConfigEntryState.LOADED


def test_the_rule_it_comes_with() -> None:
    assert rule_for({"kind": "twin", "device": "tv"}) == {"rule": "follows", "device": "tv"}
