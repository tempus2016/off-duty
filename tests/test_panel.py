"""The sidebar panel and its WebSocket commands."""

from __future__ import annotations

import asyncio
import re
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components import frontend
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.off_duty import panel
from custom_components.off_duty.const import PANEL_URL_PATH

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _subscribe(client: Any) -> dict[str, Any]:
    assert (await _call(client, "subscribe"))["success"]
    return (await client.receive_json())["event"]


async def test_panel_stays_through_a_reload_and_goes_when_disabled(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    assert frontend.async_panel_exists(hass, PANEL_URL_PATH)
    removed = []
    hass.bus.async_listen(frontend.EVENT_PANELS_UPDATED, lambda _e: removed.append(1))
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    assert frontend.async_panel_exists(hass, PANEL_URL_PATH)
    assert removed == []

    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert not frontend.async_panel_exists(hass, PANEL_URL_PATH)
    await hass.config_entries.async_set_disabled_by(od.entry_id, None)
    await hass.async_block_till_done()
    assert frontend.async_panel_exists(hass, PANEL_URL_PATH)
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert not frontend.async_panel_exists(hass, PANEL_URL_PATH)


async def test_subscription_follows_a_rule_saved_in_the_panel(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    dev = device_id(hass, "lounge_tv")
    panel, client = await hass_ws_client(hass), await hass_ws_client(hass)
    first = await _subscribe(panel)
    assert first["devices"] == []
    assert first["boot_delay"] == 60
    assert "mqtt" in first["never_unload"]

    assert (await _call(client, "rule/set", device_id=dev, rule=PLUG_OFF))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    while not (event := (await panel.receive_json())["event"])["devices"] or not event["devices"][0]["unloaded"]:
        pass
    device = event["devices"][0]
    assert device["name"] == "Lounge Tv"
    assert device["integration"] == "fake_tv"
    assert device["off_duty"] is True
    assert device["rule"] == PLUG_OFF
    assert event["week"]["unloaded"] == 1

    log = (await _call(client, "log"))["result"]
    assert [line["action"] for line in log] == ["unloaded", "off_duty"]

    assert (await _call(client, "rule/remove", device_id=dev))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    assert od.options["devices"] == {}


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "plug_off"},
        {"rule": "plug_off", "entity": "switch.plug", "watts": 3},
        {"rule": "plug_power", "entity": "sensor.plug", "watts": "lots", "minutes": 2},
        {"rule": "dates", "start": "02-30", "end": "03-31"},
        {"rule": "sun_down", "boot_delay": 9999},
        {"rule": "times", "start": "25:00", "end": "07:00"},
        {"rule": "times", "start": "23:00", "end": "07:00", "days": []},
        {"rule": "times", "start": "23:00", "end": "07:00", "days": ["friday"]},
        {"rule": "times", "start": "08:00", "end": "17:00", "on_duty": "sometimes"},
        {"rule": "dates", "start": "11-01", "end": "03-31", "on_duty": True},
        {"rule": "sun_down", "on_duty": True},
        {"rule": "whenever"},
        {"rule": "sun_down", "second": {"rule": "dates", "start": "11-01", "end": "03-31"}},
        {"rule": "sun_down", "join": "xor", "second": {"rule": "dates", "start": "11-01", "end": "03-31"}},
        {"rule": "sun_down", "join": "or", "second": {"rule": "manual"}},
        {"rule": "must_stay_on", "join": "or", "second": {"rule": "sun_down"}},
        {"rule": "entity", "entity": "input_boolean.guest"},
        {"rule": "entity", "entity": "input_boolean.guest", "state": " "},
        {"rule": "entity", "entity": "input_boolean.guest", "state": "Unavailable"},
    ],
)
async def test_bad_rules_are_refused(hass: HomeAssistant, hass_ws_client: Any, rule: dict) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    result = await _call(await hass_ws_client(hass), "rule/set", device_id=device_id(hass, "lounge_tv"), rule=rule)
    assert result["error"]["code"] == "invalid_format"
    assert od.options["devices"] == {}


async def test_on_duty_hours_are_saved(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    dev, client = device_id(hass, "lounge_tv"), await hass_ws_client(hass)
    hours = {"rule": "times", "start": "08:00", "end": "17:00", "days": ["mon", "fri"], "on_duty": True}
    assert (await _call(client, "rule/set", device_id=dev, rule=hours))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == hours

    both = {"rule": "plug_off", "entity": "switch.plug", "join": "or", "second": hours}
    assert (await _call(client, "rule/set", device_id=dev, rule=both))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == both


async def test_a_rule_cannot_depend_on_what_it_unloads(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    rule = {"rule": "plug_power", "entity": "sensor.lounge_tv", "watts": 3, "minutes": 2}
    result = await _call(await hass_ws_client(hass), "rule/set", device_id=device_id(hass, "lounge_tv"), rule=rule)
    assert result["error"]["code"] == "own_entity"
    assert od.options["devices"] == {}


async def test_by_hand_is_set_while_saving(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    # New rule: Off Duty reloads, and what was set by hand must survive that.
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "manual"}, set={"until": "2099-04-01"}))[
        "success"
    ]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert od.runtime_data.devices[dev].reason == "Set by hand until 2099-04-01"
    # Same rule again: nothing reloads, it is set straight away.
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "manual"}, set={}))["success"]
    assert od.runtime_data.devices[dev].reason == "Set by hand"
    # Another kind of rule ends what was set by hand.
    hass.states.async_set("switch.plug", "on")
    assert (await _call(client, "rule/set", device_id=dev, rule=PLUG_OFF))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].off_duty is False


async def test_one_rule_for_several_devices(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["trailer_cam"], domain="fake_cam")
    await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    tv, trailer, lake = (
        device_id(hass, "lounge_tv"),
        device_id(hass, "trailer_cam", "fake_cam"),
        device_id(hass, "lake_cam", "fake_cam"),
    )
    od = await add_off_duty(hass, {lake: {**PLUG_OFF, "boot_delay": 5, "whole_integration": True}})
    client = await hass_ws_client(hass)
    dates = {"rule": "dates", "start": "10-01", "end": "05-01"}
    rule = {**dates, "boot_delay": 300, "whole_integration": True}
    before = od.runtime_data
    assert (await _call(client, "rule/set", device_id=tv, rule=rule, also=[trailer, lake, tv]))["success"]
    await hass.async_block_till_done()
    # When it is off duty is copied. The boot delay and the whole integration are each device's own.
    assert od.options["devices"] == {
        tv: rule,
        trailer: dates,
        lake: {**dates, "boot_delay": 5, "whole_integration": True},
    }
    assert od.runtime_data is not before

    # By hand: all of them are set, the ones with a new rule and the ones that had it already.
    by_hand = {"rule": "manual"}
    assert (await _call(client, "rule/set", device_id=trailer, rule=by_hand))["success"]
    await hass.async_block_till_done()
    assert (await _call(client, "rule/set", device_id=tv, rule=by_hand, also=[trailer], set={}))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert [devices[d].reason for d in (tv, trailer)] == ["Set by hand"] * 2


async def test_several_devices_are_all_saved_or_none(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["trailer_cam"], domain="fake_cam")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    tv, cam = device_id(hass, "lounge_tv"), device_id(hass, "trailer_cam", "fake_cam")
    # Fine for the TV, but the camera would wait for its own sensor.
    rule = {"rule": "entity", "entity": "sensor.trailer_cam", "state": "0"}
    error = (await _call(client, "rule/set", device_id=tv, rule=rule, also=[cam]))["error"]
    assert (error["code"], error["translation_placeholders"]) == ("own_entity", {"name": "Trailer Cam"})
    error = (await _call(client, "rule/set", device_id=cam, rule=rule, also=[tv]))["error"]
    assert error["code"] == "own_entity"
    assert not error.get("translation_placeholders")
    error = (await _call(client, "rule/set", device_id=tv, rule={"rule": "manual"}, also=["gone"]))["error"]
    assert error["code"] == "not_found"
    error = (await _call(client, "rule/set", device_id=tv, rule={"rule": "must_stay_on"}, also=[cam]))["error"]
    assert error["code"] == "invalid_format"
    assert od.options["devices"] == {}


async def test_settings_and_device_info(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    install_fake(hass, "hue")
    await add_fake_entry(hass, ["lounge_tv", "kitchen_tv"])
    await add_fake_entry(hass, ["lamp"], domain="hue")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "settings", boot_delay=30, missing_minutes=10))["success"]
    await hass.async_block_till_done()
    assert (od.options["boot_delay"], od.options["missing_minutes"]) == (30, 10)
    assert not (await _call(client, "settings", boot_delay=-1, missing_minutes=10))["success"]

    info = (await _call(client, "device", device_id=device_id(hass, "lounge_tv")))["result"]
    assert (info["devices"], info["never_unloaded"], info["others"]) == (2, False, ["Kitchen Tv"])
    info = (await _call(client, "device", device_id=device_id(hass, "lamp", "hue")))["result"]
    assert (info["never_unloaded"], info["others"]) == (True, [])

    rule = {"rule": "manual", "whole_integration": True}
    tv = device_id(hass, "lounge_tv")
    assert (await _call(client, "rule/set", device_id=tv, rule=rule))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][tv] == rule
    refused = {"rule": "must_stay_on", "whole_integration": True}
    assert not (await _call(client, "rule/set", device_id=tv, rule=refused))["success"]


async def test_commands_are_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for command, data in {
        "subscribe": {},
        "log": {},
        "device": {"device_id": "x"},
        "rule/set": {"device_id": "x", "rule": {"rule": "manual"}},
        "rule/remove": {"device_id": "x"},
        "settings": {"boot_delay": 1, "missing_minutes": 1},
    }.items():
        assert (await _call(client, command, **data))["error"]["code"] == "unauthorized", command


async def test_power_in_kilowatts_is_converted(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("sensor.plug_power", "1.2", {"unit_of_measurement": "kW"})
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3, "minutes": 2}
    od = await add_off_duty(hass, {dev: rule})
    freezer.tick(timedelta(minutes=3))
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].off_duty is False


async def test_a_boot_delay_of_zero_is_kept(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {**PLUG_OFF, "boot_delay": 0}})
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    freezer.tick(timedelta(seconds=1))
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED


async def test_no_history_without_the_recorder(hass: HomeAssistant, hass_ws_client: Any) -> None:
    await add_off_duty(hass, {})
    result = await _call(await hass_ws_client(hass), "suggestions/scan")
    assert result["error"]["code"] == "no_recorder"


async def test_a_saved_rule_shows_straight_away(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """Not only at the next 15 s check."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_off_duty(hass, {})
    panel, client = await hass_ws_client(hass), await hass_ws_client(hass)
    await _subscribe(panel)
    assert (await _call(client, "rule/set", device_id=device_id(hass, "lounge_tv"), rule=PLUG_OFF))["success"]
    await hass.async_block_till_done()
    async with asyncio.timeout(1):
        assert len((await panel.receive_json())["event"]["devices"]) == 1


async def test_a_rule_cannot_wait_for_off_duty_itself(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: {"rule": "manual"}})
    rule = {"rule": "entity", "entity": "binary_sensor.off_duty_lounge_tv", "state": "on"}
    result = await _call(await hass_ws_client(hass), "rule/set", device_id=dev, rule=rule)
    assert result["error"]["code"] == "off_duty_entity"
    assert od.options["devices"] == {dev: {"rule": "manual"}}


async def test_the_second_condition_is_checked_too(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    client, dev = await hass_ws_client(hass), device_id(hass, "lounge_tv")
    own = {"rule": "entity", "entity": "sensor.lounge_tv", "state": "42"}
    result = await _call(client, "rule/set", device_id=dev, rule={"rule": "sun_down", "join": "or", "second": own})
    assert result["error"]["code"] == "own_entity"
    rule = {"rule": "sun_down", "join": "or", "second": {**own, "entity": "sensor.other"}}
    assert (await _call(client, "rule/set", device_id=dev, rule=rule))["success"]
    assert od.options["devices"] == {dev: rule}


def test_no_class_of_the_scripts_has_two_methods_of_one_name() -> None:
    """The second one would silently take the place of the first. A getter and a setter are a pair."""
    for script in sorted((Path(panel.__file__).parent / "www").glob("*.js")):
        found: list[str] = []
        for line in script.read_text().splitlines():
            if re.match(r"(?:export )?class |const \w+ = class", line):
                found = []
            elif method := re.match(r"  ((?:(?:static|async|get|set) )*[*#]?\w+)\(.*\) \{", line):
                name = method[1].replace("async ", "")
                assert name not in found, f"{script.name}: {name}"
                found.append(name)
