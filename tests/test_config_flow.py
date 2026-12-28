"""Config and options flows."""

from __future__ import annotations

import pytest
from homeassistant.config_entries import SOURCE_USER
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.off_duty.const import DOMAIN

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake


async def test_user_flow_creates_one_entry(hass: HomeAssistant) -> None:
    result = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert result["type"] is FlowResultType.FORM
    result = await hass.config_entries.flow.async_configure(result["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert result["options"]["devices"] == {}
    assert result["options"]["boot_delay"] == 60

    again = await hass.config_entries.flow.async_init(DOMAIN, context={"source": SOURCE_USER})
    assert again["type"] is FlowResultType.ABORT
    assert again["reason"] == "single_instance_allowed"


async def test_add_plug_power_device(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "lounge_tv")

    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert result["type"] is FlowResultType.MENU
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"device": dev, "rule": "plug_power"})
    assert result["step_id"] == "rule"
    result = await hass.config_entries.options.async_configure(
        result["flow_id"], {"entity": "sensor.plug_power", "watts": 3, "minutes": 2, "boot_delay": 30}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["devices"][dev] == {
        "rule": "plug_power",
        "entity": "sensor.plug_power",
        "watts": 3.0,
        "minutes": 2.0,
        "boot_delay": 30,
    }
    assert hass.states.get("binary_sensor.off_duty_lounge_tv") is not None


async def test_whole_integration_is_asked_when_there_are_more_devices(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv", "spool"])
    await add_fake_entry(hass, ["lamp"])
    entry = await add_off_duty(hass, {})
    options = hass.config_entries.options
    for key, asked in (("lamp", False), ("lounge_tv", True)):
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": device_id(hass, key), "rule": "manual"})
        assert ("whole_integration" in result["data_schema"].schema) is asked
    result = await options.async_configure(result["flow_id"], {"whole_integration": True})
    await hass.async_block_till_done()
    assert entry.options["devices"][device_id(hass, "lounge_tv")] == {"rule": "manual", "whole_integration": True}


async def test_dates_are_checked(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["fountain"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "fountain")
    result = await hass.config_entries.options.async_init(entry.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"device": dev, "rule": "dates"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"start": "11-01", "end": "31-03"})
    assert result["type"] is FlowResultType.FORM
    assert result["errors"] == {"end": "month_day"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"start": "11-01", "end": "03-31"})
    assert result["type"] is FlowResultType.CREATE_ENTRY


async def test_times_and_days(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["desk"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "desk")
    configure = hass.config_entries.options.async_configure
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    await configure(flow, {"device": dev, "rule": "times"})
    times = {"start_time": "22:30:00", "end_time": "06:00:00"}
    result = await configure(flow, {**times, "days": []})
    assert result["errors"] == {"days": "no_days"}
    result = await configure(flow, {**times, "days": ["tue", "mon"]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["devices"][dev] == {"rule": "times", "start": "22:30", "end": "06:00", "days": ["mon", "tue"]}


@pytest.mark.parametrize(
    ("kind", "fields", "asked"),
    [
        ("times", {"start_time": "22:30:00", "end_time": "06:00:00", "days": ["mon"]}, True),
        ("dates", {"start": "11-01", "end": "03-31"}, True),
        ("plug_off", {"entity": "switch.plug"}, False),
    ],
)
async def test_start_early_only_for_a_rule_that_is_known_ahead(
    hass: HomeAssistant, kind: str, fields: dict, asked: bool
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["desk"])
    hass.states.async_set("switch.plug", "on")
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "desk")
    configure = hass.config_entries.options.async_configure
    flow = (await hass.config_entries.options.async_init(entry.entry_id))["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    result = await configure(flow, {"device": dev, "rule": kind})
    assert ("start_early" in result["data_schema"].schema) is asked
    result = await configure(flow, {**fields, **({"start_early": 5.0} if asked else {})})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["devices"][dev].get("start_early") == (5 if asked else None)


async def test_on_duty_hours(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["desk"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "desk")
    configure = hass.config_entries.options.async_configure
    result = await hass.config_entries.options.async_init(entry.entry_id)
    flow = result["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    await configure(flow, {"device": dev, "rule": "times"})
    week = ["mon", "tue", "wed", "thu", "fri"]
    hours = {"on_duty": True, "start_time": "08:00:00", "end_time": "17:00:00", "days": week}
    result = await configure(flow, hours)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["devices"][dev] == {
        "rule": "times",
        "start": "08:00",
        "end": "17:00",
        "days": week,
        "on_duty": True,
    }


async def test_remove_device(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    entry = await add_off_duty(hass, {dev: {"rule": "manual"}})
    result = await hass.config_entries.options.async_init(entry.entry_id)
    assert "remove_device" in result["menu_options"]
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "remove_device"})
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"devices": [dev]})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert entry.options["devices"] == {}
