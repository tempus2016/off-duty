"""Suggestions: matching plugs with outages, reading the recorder and the panel's commands."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.off_duty.scanner import SCAN_EVERY
from custom_components.off_duty.suggestions import (
    Candidate,
    Change,
    Span,
    match_plug,
    offline_share,
    outages,
    spans,
    suggest,
)

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake

HOUR = 3600
NOW = 100 * HOUR


# ---------------------------------------------------------------- matching


def _nights(count: int, delay: float = 10, lasts: float = 8 * HOUR) -> tuple[list[Span], list[Span]]:
    """A plug that is off every night, and a device that follows it."""
    offs = [Span(i * 24 * HOUR, i * 24 * HOUR + lasts) for i in range(count)]
    return offs, [Span(o.start + delay, o.end + 30) for o in offs]


def test_device_that_follows_its_plug_is_matched() -> None:
    offs, down = _nights(4)
    pair = match_plug("switch.a", offs, down, NOW)
    assert pair
    assert (pair.matched, pair.total, pair.seconds) == (4, 4, 10)


def test_one_miss_is_allowed_and_two_are_not() -> None:
    offs, down = _nights(4)
    pair = match_plug("switch.a", offs, down[:3], NOW)
    assert pair
    assert (pair.matched, pair.total) == (3, 4)
    offs, down = _nights(5)
    assert match_plug("switch.a", offs, down[:3], NOW + 24 * HOUR) is None


def test_two_matches_are_not_enough() -> None:
    assert match_plug("switch.a", *_nights(2), NOW) is None


def test_device_that_drops_too_late_is_not_matched() -> None:
    assert match_plug("switch.a", *_nights(4, delay=300), NOW) is None


def test_device_that_returns_while_the_plug_is_off_has_other_power() -> None:
    offs, down = _nights(4)
    assert match_plug("switch.a", offs, [Span(d.start, d.start + HOUR) for d in down], NOW) is None


def test_plug_that_explains_few_of_the_outages_is_not_matched() -> None:
    offs, down = _nights(4)
    others = [Span(i * HOUR, i * HOUR + 600) for i in (10, 12, 14, 16, 18)]
    assert match_plug("switch.a", offs, sorted(down + others, key=lambda s: s.start), NOW) is None
    # Blips, such as the integration being reloaded, say nothing.
    blips = [Span(s.start, s.start + 5) for s in others]
    assert match_plug("switch.a", offs, sorted(down + blips, key=lambda s: s.start), NOW)


def test_times_that_say_nothing_are_not_counted() -> None:
    offs, down = _nights(3)
    flick = Span(12 * HOUR, 12 * HOUR + 3)
    already_down = Span(60 * HOUR, 61 * HOUR)
    just_now = Span(NOW - 20, None)
    pair = match_plug(
        "switch.a",
        [offs[0], flick, offs[1], offs[2], already_down, just_now],
        [*down, Span(59 * HOUR, 62 * HOUR)],
        NOW,
    )
    assert pair
    assert (pair.matched, pair.total) == (3, 3)


def test_short_outages_that_match_count_as_explained() -> None:
    """A plug that is off for 2 minutes takes a slow device down for less than that."""
    offs = [Span(i * HOUR, i * HOUR + 120) for i in range(3)]
    pair = match_plug("switch.a", offs, [Span(o.start + 60, o.end + 30) for o in offs], NOW)
    assert pair
    assert (pair.matched, pair.total) == (3, 3)


def test_an_entity_that_never_changed_still_shows_the_device_is_there() -> None:
    device = Candidate("dev", {"switch.works": None, "sensor.dead": 1.0}, frozenset(), True)
    assert suggest([device], {}, NOW * 10, 14) == []
    gone = Candidate("dev", {"sensor.dead": 1.0}, frozenset(), True)
    assert [i["kind"] for i in suggest([gone], {}, NOW * 10, 14)] == ["offline"]


def test_plug_going_unavailable_is_not_a_switch_off() -> None:
    changes = [Change(1, "on", None), Change(2, "unavailable", "on"), Change(3, "off", "unavailable")]
    assert spans(changes, "off", after="on") == []


def test_offline_share() -> None:
    day = 24 * HOUR
    now = 20 * day
    assert offline_share([], now, 7) == 0
    assert offline_share([Span(0, None)], now, 7) == 1
    assert offline_share([Span(0, now - 6 * day), Span(now - day, None)], now, 7) == pytest.approx(2 / 7)


def test_current_outage_counts_without_history() -> None:
    assert outages([], 50) == [Span(50, None)]
    assert outages([Change(20, "unavailable", "on")], 50) == [Span(20, None)]
    assert outages([Change(20, "on", None)], None) == []


# ---------------------------------------------------------------- with a recorder


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


class House:
    """Plays days of history: devices that follow plugs."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass = hass
        self.freezer = freezer

    async def set(self, entity_id: str, state: str, after: float = 0) -> None:
        self.freezer.tick(after)
        self.hass.states.async_set(entity_id, state)
        await async_wait_recording_done(self.hass)

    def entity(self, key: str) -> str:
        entity_id = er.async_get(self.hass).async_get_entity_id("sensor", FAKE, f"{key}_power")
        assert entity_id
        return entity_id

    async def nights(self, plug: str, key: str, count: int, delay: float = 18) -> None:
        sensor = self.entity(key)
        for _ in range(count):
            await self.set(plug, "on", 16 * HOUR)
            await self.set(sensor, "42", 30)
            await self.set(plug, "off", 7 * HOUR)
            await self.set(sensor, "unavailable", delay)


@pytest.fixture
async def house(recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    freezer.move_to(dt_util.utcnow() - timedelta(days=12))
    install_fake(hass)
    return House(hass, freezer)


@pytest.fixture
def connect(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> Any:
    """Open a connection with a fresh token: the usual one expires while days go by."""

    async def connect() -> Any:
        refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    return connect


async def _items(client: Any) -> list[dict[str, Any]]:
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await client.receive_json())["success"]
    return (await client.receive_json())["event"]["suggestions"]["items"]


async def test_plug_is_found_in_the_history(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    await house.set("switch.lamp", "off")
    await house.set("input_boolean.plug", "off")
    # The lamp goes off about as often, at other times.
    for _ in range(4):
        await house.set("switch.lamp", "on", HOUR)
        await house.nights("input_boolean.plug", "lounge_tv", 1)
        await house.set("switch.lamp", "off", HOUR)
    await house.set("switch.lamp", "on", HOUR)
    await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}
    [item] = await _items(client)
    assert item["kind"] == "plug"
    assert item["entity"] == "input_boolean.plug"
    assert (item["matched"], item["total"], item["seconds"], item["days"]) == (4, 4, 18, 10)
    assert item["name"] == "Lounge Tv"
    assert item["integration"] == FAKE


async def test_watched_and_ignored_devices_are_not_suggested(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    await house.nights("input_boolean.plug", "lounge_tv", 4)
    await house.set("sensor.other", "1", HOUR)
    od = await add_off_duty(hass, {})
    client, dev = await connect(), device_id(hass, "lounge_tv")
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}

    assert (await _call(client, "suggestions/ignore", device_id=dev))["success"]
    snapshot = od.runtime_data.scanner.snapshot()
    assert (snapshot["items"], snapshot["ignored"]) == ([], 1)
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 0}
    # Both survive a reload.
    await hass.config_entries.async_reload(od.entry_id)
    assert od.runtime_data.scanner.snapshot()["ignored"] == 1
    assert od.runtime_data.scanner.at == dt_util.utcnow()

    assert (await _call(client, "suggestions/reset"))["result"] == {"found": 1}
    await _call(client, "rule/set", device_id=dev, rule={"rule": "plug_off", "entity": "input_boolean.plug"})
    await hass.async_block_till_done()
    assert od.runtime_data.scanner.snapshot()["items"] == []


async def test_device_that_is_mostly_offline_is_suggested(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["printer"])
    hass.data[f"{FAKE}_fail"] = True
    retrying = await add_fake_entry(hass, ["old_printer"])
    hass.data.pop(f"{FAKE}_fail")
    assert retrying.state is ConfigEntryState.SETUP_RETRY
    await house.set(house.entity("printer"), "unavailable", 24 * HOUR)
    await house.set("sensor.other", "1", 4 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    client = await connect()
    # Too new to judge.
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 0}
    house.freezer.tick(3 * 24 * HOUR)
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}
    [item] = od.runtime_data.scanner.snapshot()["items"]
    assert (item["kind"], item["percent"], item["days"], item["retrying"]) == ("offline", 100, 7, False)


async def test_offline_device_stays_suggested_after_a_restart(hass: HomeAssistant, house: House) -> None:
    """A restart writes every state again, so the outage then looks new."""
    await add_fake_entry(hass, ["printer"])
    sensor = house.entity("printer")
    await house.set("sensor.other", "1", 8 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    scanner.items = [{"device_id": device_id(hass, "printer"), "kind": "offline", "percent": 100, "days": 7}]
    await house.set(sensor, "unavailable", HOUR)
    await scanner.async_scan()
    assert [i["percent"] for i in scanner.items] == [100]
    await house.set(sensor, "42", HOUR)
    await scanner.async_scan()
    assert scanner.items == []


async def test_a_hubs_devices_are_not_judged_but_their_label_counts(
    hass: HomeAssistant, house: House, connect: Any
) -> None:
    install_fake(hass, "hue")
    await add_fake_entry(hass, ["bulb"], "hue")
    sensor = er.async_get(hass).async_get_entity_id("sensor", "hue", "bulb_power")
    assert sensor
    await house.set(sensor, "unavailable")
    house.freezer.tick(9 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    client, dev = await connect(), device_id(hass, "bulb", "hue")
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 0}
    dr.async_get(hass).async_update_device(dev, labels={"off_duty"})
    [item] = od.runtime_data.scanner.snapshot()["items"]
    assert (item["id"], item["kind"]) == (dev, "label")


async def test_turned_off_nothing_is_suggested(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    await house.nights("input_boolean.plug", "lounge_tv", 4)
    house.freezer.tick(HOUR)
    od = await add_off_duty(hass, {})
    client = await connect()
    await _call(client, "suggestions/scan")
    assert (await _call(client, "settings", boot_delay=60, missing_minutes=5, suggestions=False))["success"]
    await hass.async_block_till_done()
    snapshot = od.runtime_data.scanner.snapshot()
    assert (snapshot["enabled"], snapshot["items"]) == (False, [])


async def test_looks_after_starting_and_then_daily(hass: HomeAssistant, house: House) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})

    async def later(seconds: float) -> None:
        house.freezer.tick(seconds)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    await later(60)
    assert od.runtime_data.scanner.at is None
    await later(61)
    first = od.runtime_data.scanner.at
    assert first
    # A reload does not start over.
    await hass.config_entries.async_reload(od.entry_id)
    await later(HOUR)
    assert od.runtime_data.scanner.at == first
    await later(SCAN_EVERY.total_seconds())
    assert od.runtime_data.scanner.at > first


async def test_reload_during_a_look_keeps_the_new_state(hass: HomeAssistant, house: House) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    old = od.runtime_data.scanner
    old.async_stop()
    await old.async_scan()
    assert old.at is None


async def test_unknown_states_are_left_out(hass: HomeAssistant, house: House) -> None:
    """Going to unknown and back is not coming back online."""
    await add_fake_entry(hass, ["lounge_tv"])
    sensor = house.entity("lounge_tv")
    for _ in range(3):
        await house.nights("input_boolean.plug", "lounge_tv", 1)
        await house.set(sensor, "unknown", HOUR)
        await house.set(sensor, "unavailable", HOUR)
    house.freezer.tick(HOUR)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    assert [i["kind"] for i in od.runtime_data.scanner.snapshot()["items"]] == ["plug"]
