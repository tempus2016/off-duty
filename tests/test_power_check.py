"""An alert suggested for what a must-stay-on plug feeds, learned from its longest rest. See power_check.py."""

from __future__ import annotations

from typing import Any
from unittest.mock import patch

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.components.recorder.common import (  # type: ignore[import-not-found]
    async_wait_recording_done,
)

from custom_components.off_duty import scanner as scanner_module
from custom_components.off_duty.power_check import LIMIT, Learned, learn, look, restored
from custom_components.off_duty.suggestions import Slot
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake

DAY = 86400


def _slots(days: float, rests: list[int], run: int = 6, idle: float = 0.4, running: float = 70) -> list[Slot]:
    """5-minute statistics: `run` slots on, then a rest of so many slots, over and over."""
    slots: list[Slot] = []
    turn = 0
    while len(slots) < days * 288:
        slots += [Slot(0, running - 5, running)] * run + [Slot(0, idle, idle)] * rests[turn % len(rests)]
        turn += 1
    slots = slots[: int(days * 288)]
    # It runs at the end: a rest that goes on is another test.
    slots[-1] = Slot(0, running - 5, running)
    return [Slot(n * 300, slot.low, slot.high) for n, slot in enumerate(slots)]


def test_a_freezer_that_rests() -> None:
    """Mostly for 20 minutes, once in a while for nearly 3 hours: the longest one counts, twice."""
    learned = learn(_slots(9, [4, 3, 4, 4, 34, 4]))
    assert learned == Learned(34 * 300 + 600, 9)
    assert learned.minutes == 360


def test_one_that_never_rests() -> None:
    assert learn(_slots(8, [0], running=12)) == Learned(0, 8)
    assert Learned(0, 8).minutes == 30


@pytest.mark.parametrize(
    ("rest", "minutes"), [(900, 30), (901, 60), (3600, 120), (12 * 3600, 1440), (12 * 3600 + 600, 1440)]
)
def test_minutes(rest: int, minutes: int) -> None:
    assert Learned(rest, 8).minutes == minutes


@pytest.mark.parametrize(
    "slots",
    [
        [],
        _slots(6.9, [4]),
        # A washing machine: days without a wash.
        _slots(10, [288]),
        # A draw that is as good as the limit.
        _slots(10, [4], idle=4.5),
        _slots(10, [0], running=5.5),
        # A charger that was never used.
        _slots(10, [4], running=0.5),
    ],
)
def test_nothing_is_learned(slots: list[Slot]) -> None:
    assert learn(slots) is None


def test_a_rest_that_goes_on_may_be_a_fault() -> None:
    slots = _slots(8, [4])
    end = slots[-1].at
    resting = [Slot(end + 300 * n, 0.4, 0.4) for n in range(1, 40)]
    assert learn([*slots, *resting[:4]]) == learn(slots)
    assert learn([*slots, *resting]) is None


def test_hours_nobody_knows_are_no_rest() -> None:
    """Home Assistant was off for a day, in the middle of a rest."""
    slots = _slots(8, [4])
    later = [Slot(slot.at + DAY, slot.low, slot.high) for slot in slots]
    split = 300 + 8
    assert slots[split].high < LIMIT
    learned = learn([*slots[:split], *later[split:]])
    assert learned is not None and learned.rest == 4 * 300 + 600


def test_a_double_socket() -> None:
    power = {"sensor.left": _slots(8, [4]), "sensor.right": _slots(8, [288]), "sensor.other": _slots(8, [2])}
    assert look({"plug": ["sensor.left", "sensor.right"]}, power)["plug"]["entity"] == "sensor.left"
    assert look({"plug": ["sensor.left", "sensor.other"]}, power) == {}
    assert look({"plug": ["sensor.none"]}, power) == {}


@pytest.mark.parametrize(
    "saved",
    [
        None,
        [],
        {"a": 1},
        {"a": {"entity": 1, "rest": 1, "days": 8}},
        {"a": {"entity": "sensor.a", "rest": True, "days": 8}},
        {"a": {"entity": "sensor.a", "rest": 1e9, "days": 8}},
    ],
)
def test_a_store_that_is_not_right(saved: Any) -> None:
    assert restored(saved) == {}


@pytest.fixture(autouse=True)
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be there before Home Assistant."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _snapshot(client: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]


async def test_it_is_suggested_saved_and_ignored(recorder: Any, hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["shed_freezer"])
    await add_fake_entry(hass, ["leak"])
    entities = er.async_get(hass)
    freezer_id, leak = device_id(hass, "shed_freezer"), device_id(hass, "leak")
    sensor = entities.async_get_entity_id("sensor", "fake_tv", "shed_freezer_power")
    assert sensor
    od = await add_off_duty(hass, {freezer_id: {"rule": "must_stay_on"}, leak: {"rule": "must_stay_on"}})
    await async_wait_recording_done(hass)
    asked: list[list[str]] = []

    def power(_hass: HomeAssistant, meters: list[str], start: float) -> dict[str, list[Slot]]:
        asked.append(meters)
        return {sensor: _slots(9, [4, 34])} if sensor in meters else {}

    scanner = od.runtime_data.scanner
    with (
        patch.object(scanner_module, "read_power", power),
        patch.object(scanner, "_feeds", return_value={freezer_id: [sensor]}),
    ):
        await scanner.async_scan()
    assert asked[-1] == [sensor]
    client = await hass_ws_client(hass)
    snapshot = await _snapshot(client)
    found = {device["id"]: device["power_check"] for device in snapshot["devices"]}
    assert found[leak] is None
    check = found[freezer_id]
    assert (check["rest"], check["days"], check["watts"], check["minutes"]) == (34 * 300 + 600, 9, 5, 360)
    assert RULE_SCHEMA(check["rule"]) == {
        "rule": "must_stay_on",
        "value_entity": sensor,
        "value_below": 5,
        "value_minutes": 360,
    }
    # It is kept over a restart.
    assert restored(scanner.saved()["checks"]) == scanner.checks
    client = await hass_ws_client(hass)
    assert (await _call(client, "suggestions/ignore", device_id=freezer_id, about="power"))["success"]
    assert (await _call(client, "suggestions/ignore", device_id=leak, about="power"))["success"]
    snapshot = await _snapshot(await hass_ws_client(hass))
    assert all(device["power_check"] is None for device in snapshot["devices"])
    assert snapshot["suggestions"]["ignored"] == 1
    assert scanner.saved()["ignored_checks"] == [freezer_id]
    scanner.async_forget_ignored()
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=freezer_id, rule=check["rule"]))["success"]
    await hass.async_block_till_done()
    snapshot = await _snapshot(client)
    # It has its alert.
    assert all(device["power_check"] is None for device in snapshot["devices"])


async def test_which_sensors_are_read(hass: HomeAssistant) -> None:
    """The power sensors of the device itself that have statistics, of a rule that looks at no value yet."""
    install_fake(hass)
    await add_fake_entry(hass, ["plug"])
    await add_fake_entry(hass, ["other"])
    plug, other = device_id(hass, "plug"), device_id(hass, "other")
    entities = er.async_get(hass)
    entry = hass.config_entries.async_entries("fake_tv")[0]

    def add(name: str, device_class: str, **more: Any) -> str:
        return entities.async_get_or_create(
            "sensor", "fake_tv", name, config_entry=entry, device_id=plug, original_device_class=device_class, **more
        ).entity_id

    power = add("watts", "power", capabilities={"state_class": "measurement"})
    add("no_statistics", "power")
    add("volts", "voltage", capabilities={"state_class": "measurement"})
    od = await add_off_duty(
        hass, {plug: {"rule": "must_stay_on"}, other: {"rule": "plug_off", "entity": "switch.plug"}}
    )
    scanner = od.runtime_data.scanner
    assert scanner._feeds() == {plug: [power]}
    rule = {"rule": "must_stay_on", "value_entity": power, "value_below": 1, "value_minutes": 30}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {plug: rule}})
    await hass.async_block_till_done()
    assert od.runtime_data.scanner._feeds() == {}
