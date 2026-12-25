"""Where the address of a device is found, for the no_answer rule."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.hosts import find_host, find_tracker, host_in

from .conftest import FAKE, add_off_duty, install_fake

IP = "192.168.1.40"
MAC = "aa:bb:cc:00:11:22"


@pytest.mark.parametrize(
    ("value", "host"),
    [
        (IP, IP),
        (f" {IP}:8080 ", IP),
        (f"http://{IP}:80/setup", IP),
        ("https://user:secret@printer.local/", "printer.local"),
        ("Printer.local", "printer.local"),
        ("fe80::1", "fe80::1"),
        ("http://[fd12::1]:80", "fd12::1"),
        ("8.8.8.8", None),
        ("https://api.example.com", None),
        ("homeassistant://config/apps", None),
        ("localhost", None),
        ("http://127.0.0.1", None),
        ("http://[broken", None),
        ("", None),
        (None, None),
        (1234, None),
        ([IP], None),
    ],
)
def test_host_in_a_setting(value: Any, host: str | None) -> None:
    assert host_in(value) == host


def _device(hass: HomeAssistant, data: dict[str, Any], key: str = "a", domain: str = FAKE, **more: Any) -> str:
    entry = MockConfigEntry(domain=domain, data=data)
    entry.add_to_hass(hass)
    return _another(hass, entry, key, **more)


def _another(hass: HomeAssistant, entry: MockConfigEntry, key: str, **more: Any) -> str:
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(FAKE, key)}, name=key, **more
    )
    return device.id


async def test_the_settings_go_before_the_web_page(hass: HomeAssistant) -> None:
    dev = _device(hass, {"host": IP}, configuration_url="http://192.168.1.99")
    assert find_host(hass, dev) == IP
    assert find_host(hass, "gone") is None


async def test_the_web_page_when_the_settings_say_nothing(hass: HomeAssistant) -> None:
    assert find_host(hass, _device(hass, {}, configuration_url="http://192.168.1.99")) == "192.168.1.99"
    assert find_host(hass, _device(hass, {}, "b", configuration_url="homeassistant://config")) is None
    assert find_host(hass, _device(hass, {"host": "api.example.com"}, "c")) is None


async def test_the_router_knows_it_by_its_mac(hass: HomeAssistant) -> None:
    dev = _device(hass, {}, connections={(dr.CONNECTION_NETWORK_MAC, MAC)})
    assert find_host(hass, dev) is None
    hass.states.async_set("device_tracker.other", "home", {"mac": "AA:BB:CC:00:11:23", "ip": "192.168.1.41"})
    hass.states.async_set("device_tracker.light", "home", {"mac": "AA-BB-CC-00-11-22", "ip": IP})
    assert find_host(hass, dev) == IP


async def test_the_address_of_a_hub_is_not_that_of_its_devices(hass: HomeAssistant) -> None:
    entry = MockConfigEntry(domain=FAKE, data={"host": IP})
    entry.add_to_hass(hass)
    hub = _another(hass, entry, "hub")
    lamp = _another(hass, entry, "lamp", configuration_url=f"http://{IP}")
    # Nothing says which of the two it is.
    assert (find_host(hass, hub), find_host(hass, lamp)) == (None, None)
    dr.async_get(hass).async_update_device(lamp, via_device_id=hub)
    assert (find_host(hass, hub), find_host(hass, lamp)) == (IP, None)
    # An integration that is never unloaded, with one device so far.
    assert find_host(hass, _device(hass, {"host": IP}, "bulb", "hue")) is None


async def test_a_tracker_of_its_own_integration_says_nothing(hass: HomeAssistant) -> None:
    dev = _device(hass, {}, connections={(dr.CONNECTION_NETWORK_MAC, MAC)})
    assert (find_tracker(hass, dev), find_tracker(hass, "gone")) == (None, None)
    own = er.async_get(hass).async_get_or_create(
        "device_tracker",
        FAKE,
        "own",
        config_entry=hass.config_entries.async_get_entry(dr.async_get(hass).async_get(dev).config_entry_id),
    )
    hass.states.async_set(own.entity_id, "home", {"mac": MAC, "ip": IP})
    assert find_tracker(hass, dev) is None
    # A tracker without an address is still one that says whether it is there.
    hass.states.async_set("device_tracker.router_light", "not_home", {"mac": MAC})
    assert find_tracker(hass, dev) == "device_tracker.router_light"


async def test_the_editor_gets_the_address(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    dev = _device(hass, {"devices": [], "host": IP})
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/device", "device_id": dev})
    result = (await client.receive_json())["result"]
    assert (result["host"], result["tracker"]) == (IP, None)
