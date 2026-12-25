"""What else could tell that a device is off: which entities are looked at, and the suggestions they make."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.companions import Companions

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_suggestions import (  # noqa: F401
    HOUR,
    House,
    _call,
    _items,
    connect,
    house,
    mock_recorder_before_hass,
    recorder,
)

MAC = "aa:bb:cc:00:11:22"


def _other(
    hass: HomeAssistant,
    entity: str,
    name: str = "Receiver",
    platform: str = "other",
    state: str = "on",
    attributes: dict[str, Any] | None = None,
    **device: Any,
) -> str:
    """An entity of another integration, with a device."""
    entry = MockConfigEntry(domain=platform)
    entry.add_to_hass(hass)
    owner = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(platform, name)}, name=name, **device
    )
    domain, key = entity.split(".")
    found = er.async_get(hass).async_get_or_create(
        domain, platform, key, suggested_object_id=key, config_entry=entry, device_id=owner.id
    )
    hass.states.async_set(found.entity_id, state, attributes or {})
    return found.entity_id


async def _tv(hass: HomeAssistant) -> str:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    dr.async_get(hass).async_update_device(dev, new_connections={(dr.CONNECTION_NETWORK_MAC, MAC)})
    return dev


async def test_only_what_can_tell_is_looked_at(hass: HomeAssistant) -> None:
    dev = await _tv(hass)
    receiver = _other(hass, "media_player.receiver")
    _other(hass, "binary_sensor.reachable", attributes={"device_class": "connectivity"})
    _other(hass, "binary_sensor.door", attributes={"device_class": "door"})
    _other(hass, "sensor.watts")
    # Worked out from the TV itself: "off" for ever once the TV is unloaded.
    _other(hass, "binary_sensor.tv_on", platform="template", attributes={"device_class": "power"})
    _other(hass, "media_player.everywhere", attributes={"entity_id": ["media_player.receiver"]})
    hass.states.async_set("media_player.from_yaml", "on")
    own = er.async_get(hass).async_get_or_create(
        "media_player",
        "fake_tv",
        "own",
        config_entry=hass.config_entries.async_get_entry(dr.async_get(hass).async_get(dev).config_entry_id),
        device_id=dev,
    )
    hass.states.async_set(own.entity_id, "on")
    found = Companions(hass, {}).of(dev)
    assert {(s.entity, s.state) for s in found} == {
        (receiver, "off"),
        (receiver, "standby"),
        ("binary_sensor.reachable", "off"),
    }
    assert not any(s.same for s in found)


@pytest.mark.parametrize(
    ("name", "device", "same"),
    [
        ("lounge TV", {}, True),
        ("Cast 123", {"connections": {(dr.CONNECTION_NETWORK_MAC, MAC)}}, True),
        ("Cast 123", {}, False),
    ],
)
async def test_the_same_device_in_two_integrations(
    hass: HomeAssistant, name: str, device: dict[str, Any], same: bool
) -> None:
    dev = await _tv(hass)
    _other(hass, "remote.tv", name, **device)
    [source] = Companions(hass, {}).of(dev)
    assert source.same is same


async def test_a_router_that_tracks_it(hass: HomeAssistant) -> None:
    dev = await _tv(hass)
    hass.states.async_set("device_tracker.tv", "home", {"mac": MAC})
    hass.states.async_set("device_tracker.phone", "home", {"mac": "aa:bb:cc:00:11:23"})
    [source] = Companions(hass, {}).of(dev)
    assert (source.entity, source.state, source.same) == ("device_tracker.tv", "not_home", True)


async def test_watched_devices_can_be_followed(hass: HomeAssistant) -> None:
    dev = await _tv(hass)
    await add_fake_entry(hass, ["pc"])
    await add_fake_entry(hass, ["freezer"])
    pc, freezer = device_id(hass, "pc"), device_id(hass, "freezer")
    rules = {pc: {"rule": "switch"}, freezer: {"rule": "must_stay_on"}}
    await add_off_duty(hass, rules)
    # What a watched device says itself is not looked at: it is unloaded while it is off duty.
    entity = er.async_get(hass).async_get_or_create("media_player", "other", "pc", device_id=pc)
    hass.states.async_set(entity.entity_id, "on")
    [source] = Companions(hass, rules).of(dev)
    assert (source.follows, source.state, source.same) == (pc, "on", False)


async def test_a_receiver_is_suggested(hass: HomeAssistant, house: House, connect: Any) -> None:  # noqa: F811
    await add_fake_entry(hass, ["console"])
    # Judged itself as well: another device without a rule, whose own outages are read apart.
    receiver = _other(hass, "media_player.receiver")
    console = house.entity("console")
    for hours in (17, 20, 15, 23, 18, 16):
        await house.set(receiver, "on", 5 * HOUR)
        await house.set(console, "42", 40)
        await house.set(receiver, "standby", hours * HOUR)
        await house.set(console, "unavailable", 30)
    await house.set("sensor.other", "1", HOUR)
    od = await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["success"]
    [item] = [i for i in await _items(client) if i["name"] == "Console"]
    assert (item["kind"], item["entity"], item["state"]) == ("state", receiver, "standby")
    assert (item["matched"], item["total"], item["others"]) == (6, 6, 0)
    assert len(item["chart"]["against"]) == 6
    # Things that go off together at bedtime match too: somebody has to look at it.
    assert od.runtime_data.scanner.ready_rules() == {}


async def test_a_device_to_follow_goes_when_it_is_not_watched_any_more(hass: HomeAssistant) -> None:
    dev = await _tv(hass)
    await add_fake_entry(hass, ["pc"])
    pc = device_id(hass, "pc")
    od = await add_off_duty(hass, {pc: {"rule": "switch"}})
    scanner = od.runtime_data.scanner
    item = {"device_id": dev, "kind": "follows", "device": pc, "matched": 6, "total": 6, "days": 10, "others": 0}
    scanner.items = [item]
    assert [i["device"] for i in scanner.snapshot()["items"]] == [pc]
    scanner.items = [{**item, "device": "gone"}]
    assert scanner.snapshot()["items"] == []
