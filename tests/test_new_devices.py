"""New devices (new_devices.py): asked about once in the suggestions, one line for many of one integration."""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    async_capture_events,
    async_fire_time_changed,
    mock_integration,
)

from custom_components.off_duty import new_devices, scanner
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake

PLUG = {"rule": "plug_off", "entity": "switch.plug"}
MUST = {"rule": "must_stay_on"}
Ask = Callable[..., Awaitable[dict[str, Any]]]


@pytest.fixture(autouse=True)
async def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """A home with a TV that was there before Off Duty."""
    freezer.move_to("2026-03-02 12:00:00+00:00")
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["old_tv"])
    freezer.tick(60)


@pytest.fixture
async def ask(hass: HomeAssistant, hass_ws_client: Any) -> Ask:
    async def call(command: str, **data: Any) -> dict[str, Any]:
        client = await hass_ws_client(hass)
        await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return answer

    return call


def _lines(od: Any) -> list[dict[str, Any]]:
    return od.runtime_data.snapshot()["suggestions"]["new"]


def _names(od: Any) -> list[Any]:
    return [line.get("name") or len(line["devices"]) for line in _lines(od)]


def _rules(hass: HomeAssistant, od: Any, rules: dict[str, dict], **options: Any) -> None:
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": rules, **options})


def _made(hass: HomeAssistant, domain: str, key: str, entity: str = "sensor", **kwargs: Any) -> str:
    """A device of an integration that is only there in the registries."""
    entry = next(iter(hass.config_entries.async_entries(domain)), None)
    if entry is None:
        entry = MockConfigEntry(domain=domain, title=domain)
        entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={(domain, key)}, name=key, **kwargs
    )
    if entity:
        platform, _, device_class = entity.partition("/")
        er.async_get(hass).async_get_or_create(
            platform, domain, key, config_entry=entry, device_id=device.id, original_device_class=device_class or None
        )
    return device.id


async def _type(hass: HomeAssistant, domain: str, kind: str) -> None:
    mock_integration(hass, MockModule(domain, partial_manifest={"integration_type": kind}), built_in=False)
    hass.config.components.add(domain)


# ---------------------------------------------------------------------- what is new


async def test_only_what_came_after_off_duty(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    assert _lines(od) == []
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    (line,) = _lines(od)
    assert line == {
        "id": device_id(hass, "kitchen_tv"),
        "name": "Kitchen Tv",
        "integration": line["integration"],
        "signal": None,
    }
    # It is no suggestion that the weekly summary counts, or the guide offers.
    assert od.runtime_data.snapshot()["suggestions"]["items"] == []


async def test_the_update_that_brings_this_asks_about_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    manager = od.runtime_data
    await manager._save_now()
    key = manager._store.key
    # As the version before this one left it: `async_stop` writes, so take the key out of what is read next.
    assert await hass.config_entries.async_unload(od.entry_id)
    del hass_storage[key]["data"]["new_devices"]
    freezer.tick(60)
    assert await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert _lines(od) == []
    freezer.tick(60)
    await add_fake_entry(hass, ["bedroom_tv"])
    assert _names(od) == ["Bedroom Tv"]


async def test_it_outlives_a_reload_and_is_gone_after_30_days(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _names(od) == ["Kitchen Tv"]
    freezer.tick(timedelta(days=29))
    assert _names(od) == ["Kitchen Tv"]
    freezer.tick(timedelta(days=1, minutes=1))
    assert _lines(od) == []


async def test_a_device_that_is_added_again_is_not_new(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    old = device_id(hass, "old_tv")
    entry = hass.config_entries.async_entries(FAKE)[0]
    await hass.config_entries.async_remove(entry.entry_id)
    freezer.tick(60)
    await add_fake_entry(hass, ["old_tv"])
    assert device_id(hass, "old_tv") == old
    assert _lines(od) == []


async def test_a_clock_that_was_wrong(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    new = od.runtime_data.new_devices
    for wrong in ("2099-01-01T00:00:00+00:00", "yesterday", 5, None, "2026-03-02T00:00:00"):
        new.restore({"since": wrong, "answered": {"a": wrong}})
        assert new.since == dt_util.utcnow()
    for wrong in (None, [], "x", {"answered": ["a"]}):
        new.restore(wrong)
        assert new.answered == {}


# ---------------------------------------------------------------------- who is asked about


async def test_the_kinds_that_are_left_out(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await _type(hass, "boxes", "hub")
    await _type(hass, "weather_site", "service")
    await _type(hass, "tricks", "helper")
    bridge = _made(hass, "boxes", "Bridge")
    _made(hass, "boxes", "Behind it", via_device_id=bridge)
    _made(hass, "boxes", "Leak behind it", "binary_sensor/moisture", via_device_id=bridge)
    _made(hass, "boxes", "Account", entry_type=dr.DeviceEntryType.SERVICE)
    _made(hass, "boxes", "Disabled", disabled_by=dr.DeviceEntryDisabler.USER)
    _made(hass, "boxes", "Phone on the router", "device_tracker")
    _made(hass, "boxes", "Without entities", "")
    _made(hass, "weather_site", "Forecast")
    _made(hass, "tricks", "Average")
    # Of a hub that is never unloaded: only what should always be on.
    _made(hass, "mqtt", "Lamp")
    _made(hass, "mqtt", "Smoke alarm", "binary_sensor/smoke")
    assert {line["name"]: line["signal"] for line in _lines(od)} == {
        "Bridge": None,
        "Leak behind it": "moisture",
        "Smoke alarm": "smoke",
    }


def _unit(hass: HomeAssistant, name: str, domain: str = "boxes", key: str = "mesh_client_num", mac: bool = True) -> str:
    """A unit of a mesh network, as a router integration makes it: a tracker, and how many clients it has."""
    connections = {(dr.CONNECTION_NETWORK_MAC, f"02:{name.encode().ljust(5)[:5].hex(':')}")} if mac else set()
    dev = _made(hass, domain, name, "device_tracker", connections=connections)
    er.async_get(hass).async_get_or_create(
        "sensor",
        domain,
        f"{name}_clients",
        config_entry=hass.config_entries.async_entries(domain)[0],
        device_id=dev,
        translation_key=key,
    )
    return dev


async def test_what_other_devices_connect_through_must_always_be_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, ask: Ask
) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await _type(hass, "boxes", "hub")
    await _type(hass, "programs", "hub")
    units = [_unit(hass, "Loft"), _unit(hass, "Garage")]
    # A media server counts clients too, and a client of the router has figures about itself.
    _unit(hass, "Server", "programs", "clients", mac=False)
    _unit(hass, "Laptop", key="client_bandwidth_rx")
    assert {line["name"]: line["signal"] for line in _lines(od)} == {
        "Loft": "network",
        "Garage": "network",
        "Server": None,
        "Laptop": None,
    }
    # From five on they are one line. With the laptop in it, it asks both.
    laptop = next(line["id"] for line in _lines(od) if line["name"] == "Laptop")
    units += [_unit(hass, name) for name in ("Attic", "Cellar")]
    line = next(line for line in _lines(od) if "devices" in line)
    assert set(line["devices"]) == {laptop, *units}
    assert "signal" not in line
    # Without it, it asks for all of them what one of them is asked.
    await ask("suggestions/ignore", device_id=laptop)
    line = next(line for line in _lines(od) if "devices" in line)
    assert (set(line["devices"]), line["signal"]) == (set(units), "network")


async def test_a_mesh_network_is_one_question(hass: HomeAssistant, freezer: FrozenDateTimeFactory, ask: Ask) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await _type(hass, "boxes", "hub")
    units = {_unit(hass, name) for name in ("A", "AB", "ABC", "ABCD", "ABCDE")}
    (line,) = _lines(od)
    assert (set(line["devices"]), line["signal"]) == (units, "network")
    assert (await ask("suggestions/watch", device_id=line["devices"]))["result"] == {"watched": 5}
    assert {od.options["devices"][unit]["rule"] for unit in units} == {"must_stay_on"}
    assert _lines(od) == []


async def test_a_device_that_gets_its_rule_by_itself(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    ar.async_get(hass).async_create("Studio")
    od = await add_off_duty(hass, {}, groups=[{**PLUG, "area": "studio"}])
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv", "sound_bar"])
    dev_reg = dr.async_get(hass)
    dev_reg.async_update_device(device_id(hass, "kitchen_tv"), area_id="studio")
    await hass.async_block_till_done()
    assert _names(od) == ["Sound Bar"]
    # Out of the room again: it had a rule, so nobody asks.
    dev_reg.async_update_device(device_id(hass, "kitchen_tv"), area_id=None)
    await hass.async_block_till_done()
    assert _names(od) == ["Sound Bar"]
    # One that follows the rule of another device of its integration.
    _rules(hass, od, {device_id(hass, "kitchen_tv"): {**PLUG, "whole_integration": True}})
    await hass.async_block_till_done()
    assert _lines(od) == []


async def test_a_suggestion_of_its_own_goes_first(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    tv = device_id(hass, "kitchen_tv")
    od.runtime_data.scanner.items = [{"device_id": tv, "kind": "offline", "days": 1, "percent": 90}]
    found = od.runtime_data.snapshot()["suggestions"]
    assert ([item["id"] for item in found["items"]], found["new"]) == ([tv], [])


async def test_suggestions_turned_off(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {}, suggestions=False)
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    assert _lines(od) == []


# ---------------------------------------------------------------------- one line for many


@pytest.mark.parametrize(("count", "shown"), [(4, 4), (5, 1), (19, 1), (40, 1)])
async def test_many_of_one_integration(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, count: int, shown: int
) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, [f"box_{n}" for n in range(count)])
    lines = _lines(od)
    assert len(lines) == shown
    if shown == 1:
        assert len(lines[0]["devices"]) == count
        assert lines[0]["integration"]


async def test_the_rest_stays_one_line(hass: HomeAssistant, freezer: FrozenDateTimeFactory, ask: Ask) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, [f"box_{n}" for n in range(6)])
    ids = _lines(od)[0]["devices"]
    _rules(hass, od, dict.fromkeys(ids[:3], PLUG))
    await hass.async_block_till_done()
    assert _names(od) == [3]
    _rules(hass, od, dict.fromkeys(ids[:5], PLUG))
    await hass.async_block_till_done()
    assert _names(od) == [dr.async_get(hass).async_get(ids[5]).name]


async def test_a_whole_house_at_once_is_one_line(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    for n in range(19):
        await add_fake_entry(hass, [f"box_{n}"])
    assert len(_lines(od)) == 19
    await add_fake_entry(hass, ["box_19"])
    await add_fake_entry(hass, [f"lamp_{n}" for n in range(5)])
    assert sorted((len(line["devices"]), line["integration"] is None) for line in _lines(od)) == [
        (5, False),
        (20, True),
    ]


# ---------------------------------------------------------------------- answers


async def test_no_is_remembered_and_settings_can_ask_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, ask: Ask
) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    assert (await ask("suggestions/ignore", device_id=device_id(hass, "kitchen_tv")))["success"]
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    found = od.runtime_data.snapshot()["suggestions"]
    assert (found["new"], found["ignored"]) == ([], 1)
    od.runtime_data.scanner.async_forget_ignored()
    found = od.runtime_data.snapshot()["suggestions"]
    assert (len(found["new"]), found["ignored"]) == (1, 0)


async def test_a_rule_that_is_deleted_does_not_bring_it_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    _rules(hass, od, {device_id(hass, "kitchen_tv"): PLUG})
    await hass.async_block_till_done()
    _rules(hass, od, {})
    await hass.async_block_till_done()
    assert _lines(od) == []


async def test_none_of_a_line(hass: HomeAssistant, freezer: FrozenDateTimeFactory, ask: Ask) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await _type(hass, "boxes", "hub")
    boxes = [_made(hass, "boxes", f"Box {n}") for n in range(5)]
    leak = _made(hass, "boxes", "Leak", "binary_sensor/moisture")
    old = device_id(hass, "old_tv")
    assert (await ask("suggestions/none", device_id=[*boxes, leak, old, "nobody"]))["success"]
    manager = od.runtime_data
    assert _lines(od) == []
    # The history may still say something about the boxes. About the leak sensor it would ask the same.
    assert (manager.scanner.ignored, set(manager.new_devices.answered)) == ({leak}, set(boxes))
    assert manager.snapshot()["suggestions"]["ignored"] == 6
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _lines(od) == []
    # One more of them later is a question of its own.
    freezer.tick(60)
    _made(hass, "boxes", "Box 9")
    assert _names(od) == ["Box 9"]


async def test_several_that_must_stay_on(hass: HomeAssistant, freezer: FrozenDateTimeFactory, ask: Ask) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, [f"box_{n}" for n in range(6)])
    ids = _lines(od)[0]["devices"]
    old = device_id(hass, "old_tv")
    assert (await ask("suggestions/watch", device_id=[*ids[:2], old]))["result"] == {"watched": 2}
    assert od.options["devices"] == {ids[0]: MUST, ids[1]: MUST}
    assert _names(od) == [4]


@pytest.mark.parametrize("wrong", [[], ["x"] * (new_devices.MOST + 1), "x", [5]])
async def test_a_list_that_is_refused(hass: HomeAssistant, ask: Ask, wrong: Any) -> None:
    await add_off_duty(hass, {})
    assert (await ask("suggestions/none", device_id=wrong))["error"]["code"] == "invalid_format"


# ---------------------------------------------------------------------- the store, and who is told


async def test_the_store_forgets(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(new_devices, "MOST", 3)
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, [f"box_{n}" for n in range(6)])
    manager = od.runtime_data
    ids = [device_id(hass, f"box_{n}") for n in range(6)]
    manager.scanner.ignored = {ids[0], "removed"}
    _rules(hass, od, dict.fromkeys(ids, PLUG))
    await hass.async_block_till_done()
    manager = od.runtime_data
    assert len(manager.new_devices.answered) == 3
    freezer.tick(timedelta(days=31))
    manager.new_devices._note()
    assert manager.new_devices.answered == {}
    assert "answered" not in manager.new_devices.saved()

    manager.scanner._forget_gone()
    assert manager.scanner.ignored == {ids[0], "removed"}
    manager.scanner.restore(manager.scanner.saved())
    freezer.tick(scanner.KEEP_IGNORED + timedelta(minutes=1))
    manager.scanner._forget_gone()
    assert manager.scanner.ignored == {ids[0]}
    assert "ignored_gone" not in manager.scanner.saved()


async def test_the_panel_is_told_once_it_is_quiet(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    told: list[int] = []
    new = od.runtime_data.new_devices
    new._changed = lambda: told.append(1)
    notified = async_capture_events(hass, "call_service")
    # Off Duty's own device was made as well: that look is over first.
    freezer.tick(60)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    await add_fake_entry(hass, ["kitchen_tv"])
    await add_fake_entry(hass, ["bedroom_tv"])
    assert told == []
    freezer.tick(11)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert (told, notified) == ([1], [])
    # Something else in the registry changed nothing here.
    dr.async_get(hass).async_update_device(device_id(hass, "old_tv"), name_by_user="TV")
    assert new._cancel_timer is None
    dr.async_get(hass).async_remove_device(device_id(hass, "kitchen_tv"))
    freezer.tick(11)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert told == [1, 1]


async def test_the_diagnostics_have_only_counts(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    freezer.tick(60)
    await add_fake_entry(hass, ["kitchen_tv"])
    data = await async_get_config_entry_diagnostics(hass, od)
    assert (data["suggestions"]["new"], data["suggestions"]["new_answered"]) == (1, 0)
    assert "Kitchen" not in str(data)
