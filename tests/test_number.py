"""The number rule: a device is off duty once a number has been under or over a limit for some minutes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.rules import PowerTrack, ahead, rule_says_off, with_unit

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
OUTSIDE = "sensor.outside_temperature"
COLD = {"rule": "number", "entity": OUTSIDE, "below": 5, "minutes": 10}
WARM = {"rule": "number", "entity": OUTSIDE, "above": 5, "minutes": 10}
CELSIUS = {"unit_of_measurement": "°C", "friendly_name": "Outside temperature"}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


def _says(rule: dict, state: str | None, track: PowerTrack, after: float = 0, unit: str = "°C") -> tuple[bool, str]:
    now = NOW + timedelta(minutes=after)
    return rule_says_off(
        rule, entity_state=state, sun_state=None, switch_on=False, local=now, now=now, track=track, unit=unit
    )


def test_under_a_limit_for_long_enough() -> None:
    track = PowerTrack()
    assert _says(COLD, "4.9", track) == (False, "")
    assert _says(COLD, "-3", track, 9.9) == (False, "")
    assert _says(COLD, "4", track, 10) == (True, f"{OUTSIDE} is under 5 °C for 10 min")
    # The limit itself is not under it, and the count starts again after that.
    assert _says(COLD, "5", track, 11) == (False, "")
    assert _says(COLD, "4", track, 12) == (False, "")
    assert _says(COLD, "4", track, 22)[0]


def test_over_a_limit() -> None:
    track = PowerTrack()
    assert not _says(WARM, "5", track)[0]
    assert track.below_since is None
    assert not _says(WARM, "5.1", track)[0]
    assert _says(WARM, "30", track, 10) == (True, f"{OUTSIDE} is over 5 °C for 10 min")
    assert not _says(WARM, "4", track, 11)[0]


def test_a_price_that_moves_around_the_limit() -> None:
    """The way to a price in the panel makes this rule: the minutes are for the price that is over the limit for a moment."""
    dear = {"rule": "number", "entity": "sensor.price", "above": 0.24, "minutes": 20}
    track = PowerTrack()
    quarters = ["0.23", "0.25", "0.22", "-0.01", "0.31", "0.33", "0.34", "0.24"]
    said = [_says(dear, price, track, 15 * i, "GBP/kWh") for i, price in enumerate(quarters)]
    assert [off for off, _ in said] == [False, False, False, False, False, False, True, False]
    assert said[6][1] == "sensor.price is over 0.24 GBP/kWh for 20 min"


def test_no_minutes_count_at_once_and_five_is_the_default() -> None:
    assert _says({**COLD, "minutes": 0}, "4", PowerTrack())[0]
    short = {"rule": "number", "entity": OUTSIDE, "below": 5}
    track = PowerTrack()
    assert not _says(short, "4", track)[0]
    assert not _says(short, "4", track, 4.9)[0]
    assert _says(short, "4", track, 5)[0]


@pytest.mark.parametrize("rule", [{"rule": "number", "entity": OUTSIDE, "minutes": 0}, COLD])
@pytest.mark.parametrize("state", ["unavailable", "unknown", "nan", "inf", "cloudy", None])
def test_what_is_not_a_number_is_never_off_duty(rule: dict, state: str | None) -> None:
    assert _says(rule, state, PowerTrack()) == (False, "")


def test_a_number_with_its_unit() -> None:
    assert with_unit(5.0, "°C") == "5 °C"
    assert with_unit(-6.5, "°") == "-6.5°"
    assert with_unit(40, "%") == "40%"
    assert with_unit(0.0005) == "0.0005"
    # A meter reading keeps its digits.
    assert with_unit(1234567.5, "kWh") == "1234567.5 kWh"


def test_it_is_not_known_ahead() -> None:
    assert ahead(COLD, NOW, UTC) is None
    night = {"rule": "times", "start": "23:00", "end": "07:00", "join": "and", "second": COLD}
    assert ahead(night, NOW, UTC)["unknown"] == ["number"]


async def _fountain(hass: HomeAssistant, rule: dict, state: str = "8.4") -> tuple[Any, Any, Any]:
    install_fake(hass)
    hass.states.async_set(OUTSIDE, state, CELSIUS)
    entry = await add_fake_entry(hass, ["garden_fountain"])
    dev = device_id(hass, "garden_fountain")
    od = await add_off_duty(hass, {dev: rule})
    return entry, od, od.runtime_data.devices[dev]


async def test_a_cold_day_from_begin_to_end(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    entry, od, state = await _fountain(hass, {**COLD, "boot_delay": 0})
    assert OUTSIDE in od.runtime_data._tracked_entities()
    hass.states.async_set(OUTSIDE, "4", CELSIUS)
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.LOADED
    freezer.tick(timedelta(minutes=10, seconds=1))
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert state.reason == f"{OUTSIDE} is under 5 °C for 10 min"

    # Unavailable, unknown or a text: the last answer stands, however long it takes.
    for text in ("unavailable", "unknown", "cloudy"):
        hass.states.async_set(OUTSIDE, text, CELSIUS)
        freezer.tick(timedelta(hours=1))
        await evaluate(hass, od)
        assert state.off_duty, text

    hass.states.async_set(OUTSIDE, "5", CELSIUS)
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert not state.off_duty
    assert entry.state is ConfigEntryState.LOADED


async def test_an_outage_of_the_sensor_never_takes_a_device_off_duty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The wait has begun, and then nobody knows the number: the device stays as it is, on duty."""
    entry, od, state = await _fountain(hass, COLD, "4")
    await evaluate(hass, od)
    hass.states.async_set(OUTSIDE, "unavailable", CELSIUS)
    freezer.tick(timedelta(hours=3))
    await evaluate(hass, od)
    assert not state.off_duty and entry.state is ConfigEntryState.LOADED


async def test_the_wait_goes_on_through_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _fountain(hass, COLD, "4")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    assert od.runtime_data.devices[state.device_id].off_duty


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_saving_one(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _, od, state = await _fountain(hass, PLUG_OFF)
    dev = state.device_id
    client = await hass_ws_client(hass)

    async def error(rule: dict) -> str | None:
        answer = await _call(client, "rule/set", device_id=dev, rule=rule)
        await hass.async_block_till_done()
        return None if answer["success"] else answer["error"]["code"]

    bare = {"rule": "number", "entity": OUTSIDE}
    for wrong in (
        bare,
        {**bare, "above": 1, "below": 5},
        {**bare, "above": "warm"},
        {**bare, "above": True},
        {**bare, "above": None},
        {**bare, "above": "nan"},
        {**bare, "below": "-inf"},
        {**COLD, "minutes": -1},
        {**COLD, "minutes": 1441},
        {**COLD, "entity": "switch.plug"},
        {"rule": "number", "below": 5},
        # Nor as the second condition, or in a group.
        {**PLUG_OFF, "join": "or", "second": bare},
        {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"join": "and", "conditions": [PLUG_OFF, bare]}]},
    ):
        assert await error(wrong) == "invalid_format", wrong
    # One of the integration that would be unloaded could never say that it is warm again.
    assert await error({**COLD, "entity": "sensor.garden_fountain"}) == "own_entity"

    assert await error({**bare, "below": "-0.5"}) is None
    assert od.options["devices"][dev] == {**bare, "below": -0.5}
    assert await error({**PLUG_OFF, "join": "and", "second": {**bare, "entity": "input_number.x", "above": 0}}) is None
    assert od.options["devices"][dev]["second"] == {**bare, "entity": "input_number.x", "above": 0.0}
    # The sun rule has a "below" of its own.
    assert await error({"rule": "sun_down", "below": -6}) is None
    assert (await _call(client, "preview", rule=COLD))["result"] is None
    assert not (await _call(client, "preview", rule=bare))["success"]


async def test_the_rule_of_a_label_checks_the_limit_too(hass: HomeAssistant, hass_ws_client: Any) -> None:
    from homeassistant.helpers import label_registry as lr

    await _fountain(hass, PLUG_OFF)
    label = lr.async_get(hass).async_create("Sim Seasonal").label_id
    client = await hass_ws_client(hass)
    wrong = await _call(client, "group/set", label=label, rule={"rule": "number", "entity": OUTSIDE})
    assert wrong["error"]["code"] == "invalid_format"
    assert (await _call(client, "group/set", label=label, rule=COLD))["success"]


@pytest.mark.parametrize(("side", "key"), [("under", "below"), ("over", "above")])
async def test_the_options_flow_saves_a_number_rule(hass: HomeAssistant, side: str, key: str) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["garden_fountain"])
    dev = device_id(hass, "garden_fountain")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options
    flow = await options.async_init(od.entry_id)
    flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
    flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "number"})
    assert flow["step_id"] == "rule"
    filled = {"entity": OUTSIDE, "number_is": side, "limit": -2.5, "minutes": 10}
    own = await options.async_configure(flow["flow_id"], {**filled, "entity": "sensor.garden_fountain"})
    assert own["errors"] == {"entity": "own_entity"}
    result = await options.async_configure(flow["flow_id"], filled)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {"rule": "number", "entity": OUTSIDE, key: -2.5, "minutes": 10.0}


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    assert await why(hass, [COLD], None) == f"{OUTSIDE} is under 5"
    hass.states.async_set(OUTSIDE, "4", CELSIUS)
    assert await why(hass, [COLD], None) == "Outside temperature is under 5 °C"
    assert await why(hass, [WARM], None, "de") == "Outside temperature liegt über 5 °C"


async def test_the_download_has_the_limit_and_not_the_entity(hass: HomeAssistant) -> None:
    for rule in (COLD, WARM):
        shown = redacted_rule(rule, Aliases(hass))
        assert shown == {**rule, "entity": "entity_1"}


async def test_a_unit_that_is_no_unit_is_cut_off(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set(OUTSIDE, "4", {"unit_of_measurement": "x" * 5000})
    await add_fake_entry(hass, ["garden_fountain"])
    dev = device_id(hass, "garden_fountain")
    od = await add_off_duty(hass, {dev: {**COLD, "minutes": 0}})
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].reason == f"{OUTSIDE} is under 5 {'x' * 20} for 0 min"


async def test_a_sensor_that_is_disabled_puts_the_device_back_on_duty(hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create("sensor", "weather", "1", suggested_object_id="outside_temperature")
    _, od, state = await _fountain(hass, {**COLD, "minutes": 0}, "4")
    await evaluate(hass, od)
    assert state.off_duty
    registry.async_update_entity(OUTSIDE, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_remove(OUTSIDE)
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == "entity_disabled"
