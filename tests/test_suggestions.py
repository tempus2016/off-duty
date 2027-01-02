"""Suggestions: matching plugs with outages, reading the recorder and the panel's commands."""

from __future__ import annotations

import time
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import StatisticsMeta, StatisticsShortTerm
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.recorder import session_scope
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.off_duty.pings import Answer
from custom_components.off_duty.scanner import SCAN_EVERY
from custom_components.off_duty.suggestions import (
    Candidate,
    Change,
    Slot,
    Source,
    Span,
    cold_name,
    counts_clients,
    match_plug,
    match_power,
    match_state,
    match_sun,
    match_times,
    off_spans,
    offline_share,
    outages,
    spans,
    suggest,
)
from custom_components.off_duty.sun import sun_events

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


@pytest.mark.parametrize(
    ("known", "gone", "expected"),
    [
        (3.2, 3.2, (100, 3)),  # restarted 3 days ago, and nothing older is on record
        (4, 2.4, (60, 4)),
        (4, 1.8, None),  # there for most of what is known
        (2.9, 2.9, None),  # too little to go on
        (7, 3.3, None),
    ],
)
def test_only_the_days_on_record_count(known: float, gone: float, expected: tuple[int, int] | None) -> None:
    day = 24 * HOUR
    now = 20 * day
    changes = [Change(now - gone * day, "unavailable", "on" if known > gone else None)]
    if known > gone:
        changes.insert(0, Change(now - known * day, "on", None))
    device = Candidate("dev", {"switch.tv": now - gone * day}, frozenset(), True)
    found = suggest([device], {"switch.tv": changes}, now, 14)
    assert [(i["percent"], i["days"]) for i in found] == ([expected] if expected else [])


def test_a_recorder_that_keeps_one_day_can_still_suggest() -> None:
    now = 20 * 24 * HOUR
    device = Candidate("dev", {"switch.tv": 1.0}, frozenset(), True)
    [item] = suggest([device], {"switch.tv": [Change(1, "unavailable", None)]}, now, 1)
    assert (item["percent"], item["days"]) == (100, 1)


def test_current_outage_counts_without_history() -> None:
    assert outages([], 50) == [Span(50, None)]
    assert outages([Change(20, "unavailable", "on")], 50) == [Span(20, None)]
    assert outages([Change(20, "on", None)], None) == []


def _power(down: list[Span], until: float, standby: float = 0.5, running: float = 80) -> list[Slot]:
    """5-minute readings of a plug that is always on."""
    slots = []
    for i in range(int(until // 300)):
        at = i * 300.0
        idle = any(d.start - 60 <= at and (d.end is None or at + 300 <= d.end - 60) for d in down)
        slots.append(Slot(at, standby if idle else running, standby + 0.2 if idle else running * 1.5))
    return slots


def test_power_that_drops_with_the_device_is_matched() -> None:
    _, down = _nights(4)
    meter = match_power("sensor.a", _power(down, NOW), down, NOW)
    assert meter
    assert (meter.matched, meter.total) == (4, 4)
    assert 0.7 < meter.watts <= 12
    # Still offline, and a few blips in between.
    down = [*down[:3], Span(down[3].start, None)]
    slots = _power(down, NOW)
    blips = [Span(d.start + 12 * HOUR, d.start + 12 * HOUR + 20) for d in down[:3]]
    assert match_power("sensor.a", slots, sorted(down + blips, key=lambda s: s.start), NOW)


@pytest.mark.parametrize(
    ("standby", "running"),
    [(80, 80), (0.5, 2), (15, 25), (150, 600), (0, 0)],
    ids=["same", "too close", "not double", "whole house", "nothing"],
)
def test_power_that_says_too_little_is_not_matched(standby: float, running: float) -> None:
    _, down = _nights(4)
    assert match_power("sensor.a", _power(down, NOW, standby, running), down, NOW) is None


def test_a_meter_that_counts_both_ways_is_not_matched() -> None:
    """A battery that gives power at night: its readings are below zero, and no rule can wait for that."""
    _, down = _nights(4)
    for standby, running in ((-400, 0), (-400, 300), (-5, -2)):
        assert match_power("sensor.a", _power(down, NOW, standby, running), down, NOW) is None
    # A plug that is a little off at zero is a plug.
    meter = match_power("sensor.a", _power(down, NOW, -0.4), down, NOW)
    assert meter and meter.watts >= 1 and meter.left == 0


def test_a_house_with_many_devices_that_come_and_go_is_matched_in_time() -> None:
    down = [Span(at * 1000.0, at * 1000.0 + 400) for at in range(400)]
    offs = [Span(d.start - 5, d.end) for d in down]
    began = time.perf_counter()
    for _ in range(500):
        assert match_plug("switch.a", offs, down, 400_000)
    assert time.perf_counter() - began < 5


def test_power_needs_enough_outages_that_agree() -> None:
    _, down = _nights(2)
    assert match_power("sensor.a", _power(down, NOW), down, NOW) is None
    _, down = _nights(4)
    # The device drops off while it is running as often as not.
    assert match_power("sensor.a", _power(down[:2], NOW), down, NOW) is None
    # The power is low while the device is there.
    assert match_power("sensor.a", _power([Span(0, NOW)], NOW), down, NOW) is None
    assert match_power("sensor.a", [], down, NOW) is None


def test_the_plug_with_the_least_left_is_chosen_and_a_switch_goes_first() -> None:
    offs, down = _nights(4)
    history = {
        "sensor.tv": [
            c for d in down for c in (Change(d.start, "unavailable", "on"), Change(d.end or 0, "on", "unavailable"))
        ]
    }
    power = {"sensor.good": _power(down, NOW), "sensor.other": _power(down, NOW, 9, 900)}
    power["sensor.fuse_box"] = _power(down, NOW, 100, 9000)
    device = Candidate("tv", {"sensor.tv": None}, frozenset(), True, frozenset(power))
    [item] = suggest([device], history, NOW, 5, power)
    assert (item["kind"], item["entity"], item["matched"], item["total"]) == ("power", "sensor.good", 4, 4)
    # Without a plug to measure, what is left is that it is off at the same time every day.
    [item] = suggest([Candidate("tv", {"sensor.tv": None}, frozenset(), True)], history, NOW, 5, power)
    assert item["kind"] == "times"

    history["switch.plug"] = [c for o in offs for c in (Change(o.start, "off", "on"), Change(o.end or 0, "on", "off"))]
    device = Candidate("tv", {"sensor.tv": None}, frozenset({"switch.plug"}), True, frozenset(power))
    [item] = suggest([device], history, NOW, 5, power)
    assert item["kind"] == "plug"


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
    assert (item["low"], item["others"]) == (18, 0)
    chart = item["chart"]
    assert (len(chart["down"]), len(chart["against"])) == (4, 4)
    # Each outage begins 18 s after the plug went off, as the suggestion says.
    assert [down[0] - off[0] for down, off in zip(chart["down"], chart["against"], strict=True)] == [18] * 4
    assert chart["end"] - chart["start"] <= 10 * 24 * HOUR
    assert item["name"] == "Lounge Tv"
    assert item["integration"] == FAKE


@pytest.mark.parametrize(
    ("domain", "registry", "attributes", "found"),
    [
        # A relay behind a wall switch.
        ("light", {}, {"supported_color_modes": ["onoff"]}, True),
        ("light", {}, {"supported_color_modes": ["brightness"]}, False),
        ("light", {}, {"supported_color_modes": ["onoff"], "entity_id": ["light.a", "light.b"]}, False),
        ("light", {}, {}, False),
        # The ports of a network switch, as UniFi and Omada make them.
        ("switch", {"category": "config", "translation_key": "poe_port_control"}, {}, True),
        ("switch", {"category": "config", "translation_key": "poe_control"}, {}, True),
        ("switch", {"category": "config", "original_name": "Port 3 PoE"}, {}, True),
        ("switch", {"category": "config", "original_name": "Port 3"}, {}, False),
        ("switch", {"category": "config", "original_name": "Poems at night"}, {}, False),
    ],
)
async def test_what_can_cut_the_power(
    hass: HomeAssistant,
    house: House,
    connect: Any,
    domain: str,
    registry: dict[str, Any],
    attributes: dict[str, Any],
    found: bool,
) -> None:
    await add_fake_entry(hass, ["camera"])
    category = EntityCategory(registry.pop("category")) if "category" in registry else None
    plug = (
        er.async_get(hass).async_get_or_create(domain, "other", "port3", entity_category=category, **registry).entity_id
    )
    camera = house.entity("camera")
    for _ in range(4):
        house.freezer.tick(16 * HOUR)
        hass.states.async_set(plug, "on", attributes)
        await house.set(camera, "42", 30)
        house.freezer.tick(7 * HOUR)
        hass.states.async_set(plug, "off", attributes)
        await house.set(camera, "unavailable", 10)
    await house.set("sensor.other", "1", HOUR)
    await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["success"]
    assert [i["entity"] for i in await _items(client) if i["kind"] == "plug"] == ([plug] if found else [])


async def test_power_rule_is_found_in_the_statistics(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    tv = house.entity("lounge_tv")
    attributes = {"device_class": "power", "unit_of_measurement": "kW"}
    hass.states.async_set("sensor.wall_plug_power", "0.08", attributes)
    began = dt_util.utcnow().timestamp()
    down = []
    for _ in range(4):
        await house.set(tv, "42", 8 * HOUR)
        await house.set(tv, "unavailable", 16 * HOUR)
        start = dt_util.utcnow().timestamp()
        down.append(Span(start, start + 8 * HOUR))
    await house.set(tv, "42", 8 * HOUR)
    await house.set("sensor.other", "1", HOUR)

    def store() -> None:
        with session_scope(hass=hass) as session:
            meta = StatisticsMeta(
                statistic_id="sensor.wall_plug_power",
                source="recorder",
                unit_of_measurement="kW",
                has_sum=False,
                mean_type=StatisticMeanType.ARITHMETIC,
            )
            session.add(meta)
            session.flush()
            for i in range(int((dt_util.utcnow().timestamp() - began) // 300)):
                at = began + i * 300
                idle = any(d.start <= at and at + 300 <= (d.end or 0) for d in down)
                low, high = (0.0004, 0.0006) if idle else (0.08, 0.12)
                session.add(StatisticsShortTerm(metadata_id=meta.id, start_ts=at, min=low, max=high))

    await get_instance(hass).async_add_executor_job(store)
    await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}
    [item] = await _items(client)
    assert (item["kind"], item["entity"]) == ("power", "sensor.wall_plug_power")
    assert (item["matched"], item["total"]) == (4, 4)
    assert 0.6 < item["watts"] <= 11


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


async def test_devices_that_follow_a_rule_are_not_suggested(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["lounge_tv", "spool"])
    await house.nights("input_boolean.plug", "spool", 4)
    await house.set("sensor.other", "1", HOUR)
    rule = {"rule": "manual"}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}
    rule = {**rule, "whole_integration": True}
    await _call(client, "rule/set", device_id=device_id(hass, "lounge_tv"), rule=rule)
    await hass.async_block_till_done()
    assert od.runtime_data.scanner.snapshot()["items"] == []


async def test_devices_with_the_rule_of_a_label_are_not_suggested(
    hass: HomeAssistant, house: House, connect: Any
) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    await house.nights("input_boolean.plug", "lounge_tv", 4)
    await house.set("sensor.other", "1", HOUR)
    label = lr.async_get(hass).async_create("Seasonal").label_id
    od = await add_off_duty(hass, {}, groups=[{"label": label, "rule": "plug_off", "entity": "switch.unknown"}])
    client, dev = await connect(), device_id(hass, "lounge_tv")
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}

    dr.async_get(hass).async_update_device(dev, labels={label})
    await hass.async_block_till_done()
    assert od.runtime_data.scanner.snapshot()["items"] == []
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 0}


async def test_device_that_is_mostly_offline_is_suggested(hass: HomeAssistant, house: House, connect: Any) -> None:
    await add_fake_entry(hass, ["printer"])
    hass.data[f"{FAKE}_fail"] = True
    retrying = await add_fake_entry(hass, ["old_printer"])
    hass.data.pop(f"{FAKE}_fail")
    assert retrying.state is ConfigEntryState.SETUP_RETRY
    # Home Assistant 2026.12 does not take this from the frozen clock.
    printer = dr.async_get(hass).async_get(device_id(hass, "printer"))
    object.__setattr__(printer, "created_at", dt_util.utcnow())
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


@pytest.mark.parametrize(("purged", "days"), [(False, 7), (True, 6)])
async def test_a_restart_does_not_shorten_an_outage(
    hass: HomeAssistant, house: House, recorder: Recorder, purged: bool, days: int
) -> None:
    """The recorder keeps 7 days here, and the first state in them was written by a restart."""
    await add_fake_entry(hass, ["printer"])
    sensor = house.entity("printer")
    await house.set(sensor, "unavailable", HOUR)
    hass.states.async_remove(sensor)
    await house.set(sensor, "unavailable", 48 * HOUR)
    house.freezer.tick(6 * 24 * HOUR)
    recorder.keep_days = 7
    if purged:
        await hass.services.async_call("recorder", "purge", {"keep_days": 7}, blocking=True)
        await async_wait_recording_done(hass)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    [item] = od.runtime_data.scanner.snapshot()["items"]
    assert (item["kind"], item["percent"], item["days"]) == ("offline", 100, days)


async def test_a_device_that_was_there_before_the_window_is_not_offline_all_of_it(
    hass: HomeAssistant, house: House, recorder: Recorder
) -> None:
    await add_fake_entry(hass, ["printer"])
    await house.set(house.entity("printer"), "unavailable", 48 * HOUR)
    house.freezer.tick(5 * 24 * HOUR)
    recorder.keep_days = 6
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    [item] = od.runtime_data.scanner.snapshot()["items"]
    assert (item["percent"], item["days"]) == (83, 6)


async def test_offline_device_stays_suggested_after_a_restart(hass: HomeAssistant, house: House) -> None:
    """A restart writes every state again, so the outage then looks new."""
    await add_fake_entry(hass, ["printer"])
    sensor = house.entity("printer")
    await house.set("sensor.other", "1", 8 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    kept = {"device_id": device_id(hass, "printer"), "kind": "offline", "percent": 100, "days": 7}
    scanner.items = [{**kept, "chart": {"start": 1, "end": 2, "down": [[1, None]]}}]
    await house.set(sensor, "unavailable", HOUR)
    await scanner.async_scan()
    # Without the chart of the old scan: it ended back then.
    assert scanner.items == [kept]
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
    lr.async_get(hass).async_create("Off Duty")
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


@pytest.mark.parametrize("by", ["0.0.1", None])
async def test_looks_again_after_an_update(hass: HomeAssistant, house: House, by: str | None) -> None:
    """What the version before found may be what this one put right. A store from before has no version at all."""
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    await scanner.async_scan()
    first = scanner.at
    assert scanner.by == scanner.saved()["by"]
    scanner.by = by

    async def later(seconds: float) -> None:
        house.freezer.tick(seconds)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)

    await hass.config_entries.async_reload(od.entry_id)
    await later(60)
    assert od.runtime_data.scanner.at == first
    await later(61)
    second = od.runtime_data.scanner.at
    assert second > first
    # Once: after that it is daily again.
    await hass.config_entries.async_reload(od.entry_id)
    await later(HOUR)
    assert od.runtime_data.scanner.at == second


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


async def test_a_plug_that_is_unknown_before_it_goes_off(hass: HomeAssistant, house: House) -> None:
    """On, unknown, off is still a switch-off."""
    await add_fake_entry(hass, ["lounge_tv"])
    plug, sensor = "input_boolean.plug", house.entity("lounge_tv")
    for _ in range(4):
        await house.set(plug, "on", 16 * HOUR)
        await house.set(sensor, "42", 30)
        await house.set(plug, "unknown", 7 * HOUR)
        await house.set(plug, "off", 120)
        await house.set(sensor, "unavailable", 18)
    house.freezer.tick(HOUR)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    assert [i["kind"] for i in od.runtime_data.scanner.snapshot()["items"]] == ["plug"]


async def test_a_button_nobody_presses_is_there(hass: HomeAssistant, house: House) -> None:
    """Such a button is unknown while the device is there, so that ends an outage. A car has three of them."""
    await add_fake_entry(hass, ["car"])
    buttons = [_add_entity(hass, "car", f"press_{i}", kind="button") for i in range(3)]
    for button in buttons:
        await house.set(button, "unknown")
    await house.set(house.entity("car"), "42", 4 * 24 * HOUR)
    # The integration was reloaded, and later Home Assistant restarted.
    for wait in (HOUR, 3 * 24 * HOUR):
        for i, button in enumerate(buttons):
            await house.set(button, "unavailable", 0 if i else wait)
        for i, button in enumerate(buttons):
            await house.set(button, "unknown", 0 if i else 60)
    house.freezer.tick(4 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    assert set(scanner.judged_by(device_id(hass, "car"))) == set(buttons)
    await scanner.async_scan()
    assert scanner.snapshot()["items"] == []


# ---------------------------------------------------------------- a whole integration that is gone


async def _days(hass: HomeAssistant, house: House, entities: list[str], gone: list[str], days: float = 6) -> None:
    """Everything is there for 5 days, and then these are gone."""
    for entity_id in entities:
        await house.set(entity_id, "home" if entity_id.startswith("device_tracker") else "42")
    for i, entity_id in enumerate(gone):
        await house.set(entity_id, "unavailable", 1 if i else 5 * 24 * HOUR)
    house.freezer.tick(days * 24 * HOUR)


def _clients(hass: HomeAssistant, house: House, keys: list[str]) -> list[str]:
    """Devices with nothing but a tracker, as a router has them."""
    found = []
    for key in keys:
        found.append(_add_entity(hass, key, "tracker", kind="device_tracker"))
        er.async_get(hass).async_remove(house.entity(key))
    return found


async def test_old_clients_of_a_router_are_not_suggested(hass: HomeAssistant, house: House) -> None:
    """A router keeps every phone it ever saw. They went away at one restart, and the router is there."""
    keys = [f"client_{i}" for i in range(8)]
    await add_fake_entry(hass, ["router", *keys])
    clients = _clients(hass, house, keys)
    await _days(hass, house, [house.entity("router"), *clients], clients)
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    await scanner.async_scan()
    assert scanner.items == [] and scanner.causes == {}
    # A look from before this was known has them still.
    scanner.items = [{"device_id": device_id(hass, k), "kind": "offline", "percent": 86, "days": 7} for k in keys]
    assert scanner.snapshot()["items"] == []


async def test_an_integration_that_is_gone_is_one_line(hass: HomeAssistant, house: House, connect: Any) -> None:
    keys = [f"client_{i}" for i in range(8)]
    entry = await add_fake_entry(hass, ["router", *keys])
    clients = _clients(hass, house, keys)
    everything = [house.entity("router"), *clients]
    await _days(hass, house, everything, everything)
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    await scanner.async_scan()
    shown = scanner.snapshot()
    assert shown["items"] == []
    (line,) = shown["causes"]
    assert (line["id"], line["devices"], line["rule"], line["domain"]) == (device_id(hass, "router"), 9, True, FAKE)
    since = datetime.fromisoformat(line["since"])
    assert abs((dt_util.utcnow() - since).total_seconds() - 6 * 24 * HOUR) < 60
    # It is kept, and also after the recorder lost what was before.
    saved = scanner.saved()
    scanner.causes = {}
    scanner.restore(saved)
    assert scanner.snapshot()["causes"] == [line]
    with patch("custom_components.off_duty.scanner.read_history", return_value={}):
        await scanner.async_scan()
    assert scanner.snapshot()["causes"][0]["since"] == line["since"]

    client = await connect()
    await client.send_json_auto_id({"type": "off_duty/suggestions/ignore", "device_id": line["id"], "about": "cause"})
    assert (await client.receive_json())["success"]
    shown = scanner.snapshot()
    assert (shown["causes"], shown["items"], shown["ignored"]) == ([], [], 1)
    await scanner.async_scan()
    assert scanner.ignored_causes == {entry.entry_id}
    scanner.async_forget_ignored()
    assert len(scanner.snapshot()["causes"]) == 1

    # Back: the line goes at once, and the next look does not name the devices one by one.
    scanner.async_ignore_cause(line["id"])
    for entity_id in everything:
        await house.set(entity_id, "home" if entity_id in clients else "42")
    scanner.ignored_causes.clear()
    assert scanner.snapshot()["causes"] == []
    scanner.async_ignore_cause(line["id"])
    house.freezer.tick(HOUR)
    await scanner.async_scan()
    assert (scanner.items, scanner.causes, scanner.ignored_causes) == ([], {}, set())


@pytest.mark.parametrize(("there", "gone", "lines"), [(0, 5, 1), (1, 5, 1), (4, 5, 0), (0, 4, 0)])
async def test_when_devices_count_as_a_whole_integration(
    hass: HomeAssistant, house: House, there: int, gone: int, lines: int
) -> None:
    """Most of them, and enough. Otherwise each device keeps its own suggestion."""
    keys = [f"thing_{i}" for i in range(there + gone)]
    await add_fake_entry(hass, keys)
    entities = [house.entity(key) for key in keys]
    await _days(hass, house, entities, entities[:gone])
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    shown = od.runtime_data.scanner.snapshot()
    assert (len(shown["causes"]), len(shown["items"])) == (lines, 0 if lines else gone)


async def test_devices_that_went_on_different_days_are_not_one_cause(hass: HomeAssistant, house: House) -> None:
    keys = [f"thing_{i}" for i in range(5)]
    await add_fake_entry(hass, keys)
    entities = [house.entity(key) for key in keys]
    for entity_id in entities:
        await house.set(entity_id, "42")
    house.freezer.tick(3 * 24 * HOUR)
    for entity_id in entities:
        await house.set(entity_id, "unavailable", HOUR)
    house.freezer.tick(6 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    shown = od.runtime_data.scanner.snapshot()
    assert (shown["causes"], len(shown["items"])) == ([], 5)


async def test_an_integration_that_cannot_connect_is_one_line(hass: HomeAssistant, house: House) -> None:
    """That needs no history."""
    keys = [f"thing_{i}" for i in range(6)]
    entry = await add_fake_entry(hass, keys)
    od = await add_off_duty(hass, {})
    hass.data[f"{FAKE}_fail"] = True
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    house.freezer.tick(HOUR)
    scanner = od.runtime_data.scanner
    shown = scanner.snapshot()
    assert shown["items"] == [] and [line["devices"] for line in shown["causes"]] == [6]
    scanner.async_ignore_cause(shown["causes"][0]["id"])
    assert (scanner.snapshot()["causes"], scanner.snapshot()["items"]) == ([], [])


async def test_the_router_stands_for_its_clients(hass: HomeAssistant, house: House) -> None:
    """Also when their trackers are disabled, as Home Assistant adds them. The clients come first by name."""
    keys = [f"client_{i}" for i in range(6)]
    entry = await add_fake_entry(hass, ["router", *keys])
    for client in _clients(hass, house, keys):
        er.async_get(hass).async_update_entity(client, disabled_by=er.RegistryEntryDisabler.INTEGRATION)
        hass.states.async_remove(client)
    od = await add_off_duty(hass, {})
    # The sensors that were left out above would come back with the integration.
    await hass.config_entries.async_unload(entry.entry_id)
    items = {
        i: {"device_id": i, "kind": "failing", "since": dt_util.utcnow().isoformat()}
        for i in (device_id(hass, key) for key in ("router", *keys))
    }
    left, (line,) = od.runtime_data.scanner._one_line_each(items)  # noqa: SLF001
    assert (left, line["id"], line["devices"], line["rule"]) == ({}, device_id(hass, "router"), 7, True)


async def test_outages_of_a_plug_are_counted_once(hass: HomeAssistant, house: House) -> None:
    """A switch is judged for its own device, and is a plug for the others."""
    await add_fake_entry(hass, ["plug"])
    await add_fake_entry(hass, ["lamp"])
    switch = _add_entity(hass, "plug", "outlet", kind="switch")
    er.async_get(hass).async_remove(house.entity("plug"))
    await house.set(switch, "on")
    # Away for a third of the last week.
    await house.set(switch, "unavailable", 6 * 24 * HOUR)
    await house.set(switch, "on", 56 * HOUR)
    house.freezer.tick(3 * 24 * HOUR)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    assert od.runtime_data.scanner.snapshot()["items"] == []


def _said(*states: tuple[float, str]) -> list[Change]:
    """Changes at these hours, as the recorder gives them."""
    changes: list[Change] = []
    for at, state in states:
        changes.append(Change(at * HOUR, state, changes[-1].state if changes else None))
    return changes


@pytest.mark.parametrize(
    ("states", "expected"),
    [
        # A button that was never pressed, in a house where the device is off at night.
        (((0, "unknown"), (1, "unavailable"), (2, "unknown"), (3, "unavailable"), (4, "unknown")), [(1, 2), (3, 4)]),
        # One that has said something: a moment of unknown between two outages is not coming back...
        (((0, "42"), (1, "unavailable"), (2, "unknown"), (3, "unavailable"), (4, "42")), [(1, 4)]),
        # ...but a day of it is, and so is one that is still going on.
        (((0, "42"), (1, "unavailable"), (2, "unknown"), (26, "unavailable"), (27, "42")), [(1, 2), (26, 27)]),
        (((0, "42"), (1, "unavailable"), (2, "unknown")), [(1, 2)]),
        # A restart while the device is away: unknown for a second, whatever kind of entity it is.
        (((0, "unknown"), (1, "unavailable"), (2, "unknown"), (2.001, "unavailable"), (4, "unknown")), [(1, 4)]),
    ],
)
def test_when_unknown_ends_an_outage(
    states: tuple[tuple[float, str], ...], expected: list[tuple[float, float]]
) -> None:
    found = outages(_said(*states), None)
    assert [(span.start / HOUR, span.end / HOUR) for span in found if span.end] == expected
    assert len(found) == len(expected)


# ---------------------------------------------------------------- the same time every day

ZONE = ZoneInfo("Europe/London")


def _habit(days: list[int], start: str = "23:00", hours: float = 8, late: tuple[int, ...] = (0,)) -> list[Span]:
    """Offline on these days of June 2026, a few minutes later as `late` says. 1 June is a Monday."""
    found = []
    for i, day in enumerate(days):
        at = datetime.fromisoformat(f"2026-06-{day:02}T{start}").replace(tzinfo=ZONE).timestamp()
        at += late[i % len(late)] * 60
        found.append(Span(at, at + hours * HOUR))
    return found


def _june(day: int, hour: int = 12) -> float:
    return datetime(2026, 6, day, hour, tzinfo=ZONE).timestamp()


def test_every_night_is_a_habit() -> None:
    habit = match_times(_habit(list(range(1, 11)), late=(0, 7, -6)), _june(11), ZONE)
    assert habit
    # Rounded up from 23:07 and 07:07, in local time.
    assert (habit.start, habit.end, habit.days) == ("23:10", "07:10", None)
    assert (habit.matched, habit.total) == (10, 10)


def test_missed_nights_are_counted() -> None:
    habit = match_times(_habit([1, 2, 4, 5, 6, 7, 8, 10]), _june(11), ZONE)
    assert habit
    assert (habit.matched, habit.total) == (8, 10)
    assert match_times(_habit([1, 3, 5, 7, 9]), _june(11), ZONE) is None


def test_a_habit_that_ended_is_not_suggested() -> None:
    assert match_times(_habit([1, 2, 3, 4, 5, 6, 7]), _june(13), ZONE) is None


def test_weekdays_and_weekends_are_told_apart() -> None:
    habit = match_times(_habit([1, 2, 3, 4, 5, 8, 9, 10, 11, 12]), _june(14), ZONE)
    assert habit
    assert (habit.days, habit.matched, habit.total) == (["mon", "tue", "wed", "thu", "fri"], 10, 10)
    habit = match_times(_habit([6, 7, 13, 14], "10:00"), _june(15), ZONE)
    assert habit
    assert (habit.days, habit.matched, habit.total) == (["sat", "sun"], 4, 4)


def test_without_a_weekend_it_is_too_early_to_tell() -> None:
    assert match_times(_habit([1, 2, 3, 4, 5]), _june(6, 9), ZONE) is None


def test_a_habit_around_midnight_belongs_to_the_day_it_starts() -> None:
    habit = match_times(_habit([1, 2, 3, 4, 5, 6, 7], "23:55", late=(0, 12)), _june(8), ZONE)
    assert habit
    # The latest start is 00:07, so every night belongs to the day after.
    assert (habit.start, habit.days, habit.matched, habit.total) == ("00:10", None, 7, 7)


def test_other_times_and_short_or_long_outages_are_no_habit() -> None:
    nights = list(range(1, 11))
    assert match_times(_habit(nights, late=(0, 90, 180, 270)), _june(11), ZONE) is None
    assert match_times(_habit(nights, hours=0.2), _june(11), ZONE) is None
    assert match_times(_habit(nights, hours=23), _june(12), ZONE) is None


def test_a_night_that_is_going_on_does_not_count_yet() -> None:
    down = [*_habit([1, 2, 3, 4, 5, 6, 7]), Span(_june(8, 23), None)]
    habit = match_times(down, _june(9, 2), ZONE)
    assert habit
    assert (habit.matched, habit.total) == (7, 7)


def test_times_are_suggested_only_when_the_whole_device_is_gone() -> None:
    changes = []
    for night in _habit([1, 2, 3, 4, 5, 6, 7]):
        changes += [Change(night.start, "unavailable", "on"), Change(night.end or 0, "on", "unavailable")]
    history = {"light.desk": changes}
    now = _june(8)
    desk = Candidate("desk", {"light.desk": None}, frozenset(), True)
    [item] = suggest([desk], history, now, 10, tz=ZONE)
    # The chart and what it says have their own tests (test_show_why.py).
    assert {k: v for k, v in item.items() if k not in ("chart", "others")} == {
        "device_id": "desk",
        "kind": "times",
        "start": "23:00",
        "end": "07:00",
        "weekdays": None,
        "matched": 7,
        "total": 7,
        "days": 10,
    }
    partly = Candidate("desk", {"light.desk": None, "sensor.desk": None}, frozenset(), True)
    assert suggest([partly], history, now, 10, tz=ZONE) == []


# ---------------------------------------------------------------- devices to watch

DAY = 24 * HOUR


def _watched(down: list[Span], known: float = 9, **more: Any) -> list[dict[str, Any]]:
    """What is suggested for a smoke alarm that is on record for `known` days, with these outages."""
    now = 30 * DAY
    changes = [Change(now - known * DAY, "off", None)]
    for span in down:
        changes += [
            Change(span.start, "unavailable", "off"),
            *([Change(span.end, "off", "unavailable")] if span.end else []),
        ]
    since = down[-1].start if down and down[-1].end is None else None
    device = Candidate("dev", {"binary_sensor.smoke": since}, frozenset(), True, **{"watch": "smoke", **more})
    return suggest([device], {"binary_sensor.smoke": changes}, now, 10)


def test_a_smoke_alarm_that_was_never_offline_is_one_to_watch() -> None:
    assert _watched([]) == [{"device_id": "dev", "kind": "watch", "signal": "smoke", "days": 9}]
    # Never more than the days that were read.
    assert [i["days"] for i in _watched([], known=40)] == [10]
    # A short outage is a restart or a reload.
    assert [i["kind"] for i in _watched([Span(25 * DAY, 25 * DAY + 590)])] == ["watch"]


def test_a_device_with_an_outage_is_not_one_to_watch() -> None:
    assert _watched([Span(25 * DAY, 25 * DAY + 600)]) == []
    assert _watched([Span(30 * DAY - 700, None)]) == []


def test_too_few_days_on_record_say_nothing() -> None:
    assert _watched([], known=6.9) == []
    assert [i["days"] for i in _watched([], known=7)] == [7]


def test_a_device_without_a_reason_is_not_one_to_watch() -> None:
    assert _watched([], watch=None) == []


def test_a_state_the_recorder_deleted_still_counts() -> None:
    """A smoke alarm says "clear" for months, and the recorder keeps 10 days."""
    now = 30 * DAY
    device = Candidate("dev", {"binary_sensor.smoke": None}, frozenset(), True, watch="smoke")
    assert suggest([device], {}, now, 10) == []
    since = (("binary_sensor.smoke", now - 8 * DAY),)
    seen = Candidate("dev", {"binary_sensor.smoke": None}, frozenset(), True, watch="smoke", seen=since)
    assert [(i["kind"], i["days"]) for i in suggest([seen], {}, now, 10)] == [("watch", 8)]


def test_one_entity_that_was_always_there_is_enough() -> None:
    """A device that must stay on is missing only when all of its entities are gone."""
    now = 30 * DAY
    history = {
        "binary_sensor.smoke": [Change(now - 9 * DAY, "off", None)],
        "sensor.signal": [
            Change(now - 9 * DAY, "5", None),
            Change(now - DAY, "unavailable", "5"),
            Change(now - DAY + HOUR, "5", "unavailable"),
        ],
    }
    device = Candidate("dev", {"binary_sensor.smoke": None, "sensor.signal": None}, frozenset(), True, watch="smoke")
    assert [i["kind"] for i in suggest([device], history, now, 10)] == ["watch"]


def test_an_entity_that_is_new_says_nothing_about_last_week() -> None:
    """The device was gone for an hour yesterday. An entity it got today was not there to see it."""
    now = 30 * DAY
    history = {
        "binary_sensor.smoke": [Change(now - HOUR, "off", None)],
        "sensor.signal": [
            Change(now - 9 * DAY, "5", None),
            Change(now - DAY, "unavailable", "5"),
            Change(now - DAY + HOUR, "5", "unavailable"),
        ],
    }
    entities = {"binary_sensor.smoke": None, "sensor.signal": None}
    assert suggest([Candidate("dev", entities, frozenset(), True, watch="smoke")], history, now, 10) == []


def test_a_device_that_is_off_at_night_gets_that_suggestion() -> None:
    now = _june(20)
    down = _habit(list(range(8, 20)))
    changes = [Change(_june(6), "off", None)]
    for span in down:
        changes += [Change(span.start, "unavailable", "off"), Change(span.end, "off", "unavailable")]
    device = Candidate("dev", {"binary_sensor.smoke": None}, frozenset(), True, watch="smoke")
    assert [i["kind"] for i in suggest([device], {"binary_sensor.smoke": changes}, now, 14, tz=ZONE)] == ["times"]
    # Of a hub, it gets no suggestion at all: Off Duty never unloads a hub, and it is not always there.
    hub = Candidate("dev", {"binary_sensor.smoke": None}, frozenset(), True, watch="smoke", only_watch=True)
    assert suggest([hub], {"binary_sensor.smoke": changes}, now, 14, tz=ZONE) == []


@pytest.mark.parametrize(
    ("names", "expected"),
    [
        (["Chest Freezer"], "freezer"),
        (["Fridge freezer", "Temperature"], "freezer"),
        (["Garage", "Kühlschrank Temperatur"], "fridge"),
        (["Gefrierschrank Keller"], "freezer"),
        (["Congélateur"], "freezer"),
        (["Frigorifero"], "fridge"),
        (["Морозильная камера"], "freezer"),
        (["厨房冰箱"], "fridge"),
        (["Frysen i källaren"], "freezer"),
        (["Kjøleskap"], "fridge"),
        (["Køleskab", "Temperatur"], "fridge"),
        (["Pakastin"], "freezer"),
        (["Lednička v kuchyni"], "fridge"),
        (["Mrazák"], "freezer"),
        (["Hűtőszekrény"], "fridge"),
        (["Морозильна камера"], "freezer"),
        (["冷凍冷蔵庫"], "freezer"),
        (["김치냉장고"], "fridge"),
        (["Arca congeladora"], "freezer"),
        (["Living room", "Temperature"], None),
        (["Free zone"], None),
        ([], None),
    ],
)
def test_only_a_name_tells_a_fridge_or_a_freezer(names: list[str], expected: str | None) -> None:
    assert cold_name(names) == expected


def _add_entity(
    hass: HomeAssistant, key: str, device_class: str, domain: str = FAKE, kind: str = "binary_sensor", **more: Any
) -> str:
    """One more entity on a fake device."""
    device = dr.async_get(hass).async_get(device_id(hass, key, domain))
    assert device
    return (
        er.async_get(hass)
        .async_get_or_create(
            kind,
            domain,
            f"{key}_{device_class}",
            config_entry=hass.config_entries.async_get_entry(device.config_entry_id),
            device_id=device.id,
            original_device_class=device_class,
            **more,
        )
        .entity_id
    )


async def _alarm(hass: HomeAssistant, house: House, key: str, device_class: str = "smoke", domain: str = FAKE) -> str:
    """A sensor that warns about something, and says all is well."""
    entity_id = _add_entity(hass, key, device_class, domain)
    await house.set(entity_id, "off")
    return entity_id


@pytest.mark.parametrize("device_class", ["smoke", "carbon_monoxide", "gas", "moisture"])
async def test_a_safety_sensor_is_suggested_as_must_stay_on(
    hass: HomeAssistant, house: House, connect: Any, device_class: str
) -> None:
    await add_fake_entry(hass, ["hall"])
    await _alarm(hass, house, "hall", device_class)
    await house.set("sensor.other", "1", 8 * DAY)
    await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}
    [item] = await _items(client)
    assert (item["kind"], item["signal"], item["days"], item["name"]) == ("watch", device_class, 8, "Hall")


@pytest.mark.parametrize(
    ("device_class", "more"),
    [
        ("door", {}),
        ("safety", {}),
        ("tamper", {}),
        ("problem", {}),
        # A dishwasher that can tell about a leak is not a leak sensor.
        ("moisture", {"entity_category": er.EntityCategory.DIAGNOSTIC}),
        ("smoke", {"disabled_by": er.RegistryEntryDisabler.USER}),
    ],
)
async def test_other_sensors_are_not_suggested_as_must_stay_on(
    hass: HomeAssistant, house: House, device_class: str, more: dict[str, Any]
) -> None:
    await add_fake_entry(hass, ["hall"])
    await house.set(_add_entity(hass, "hall", device_class, **more), "off")
    await house.set("sensor.other", "1", 8 * DAY)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    assert od.runtime_data.scanner.snapshot()["items"] == []


async def test_a_thermometer_named_freezer_is_suggested_and_says_why(hass: HomeAssistant, house: House) -> None:
    await add_fake_entry(hass, ["chest_freezer", "garage", "bedroom", "fridge_light"])
    for key in ("chest_freezer", "bedroom"):
        await house.set(_add_entity(hass, key, "temperature", kind="sensor"), "-18")
    # Here only the thermometer has the name.
    await house.set(_add_entity(hass, "garage", "temperature", kind="sensor", original_name="Kühlschrank"), "4")
    await house.set("sensor.other", "1", 8 * DAY)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    found = {i["name"]: (i["kind"], i["signal"]) for i in od.runtime_data.scanner.snapshot()["items"]}
    # Not the bedroom, and not the light: without a thermometer a name says too little.
    assert found == {"Chest Freezer": ("watch", "freezer"), "Garage": ("watch", "fridge")}


async def test_must_stay_on_is_not_suggested_after_an_outage_or_too_soon(hass: HomeAssistant, house: House) -> None:
    await add_fake_entry(hass, ["hall", "landing"])
    alarms = {key: await _alarm(hass, house, key) for key in ("hall", "landing")}
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    house.freezer.tick(6 * DAY)
    await scanner.async_scan()
    assert scanner.snapshot()["items"] == []
    # The landing was gone for a quarter of an hour: all of it, as a device that must stay on is judged.
    for entity_id in (alarms["landing"], house.entity("landing")):
        await house.set(entity_id, "unavailable")
    house.freezer.tick(900)
    await house.set(alarms["landing"], "off")
    await house.set(house.entity("landing"), "42")
    house.freezer.tick(2 * DAY)
    await scanner.async_scan()
    assert [(i["name"], i["days"]) for i in scanner.snapshot()["items"]] == [("Hall", 8)]


async def test_a_hubs_smoke_alarm_is_suggested_as_must_stay_on(hass: HomeAssistant, house: House) -> None:
    """Off Duty never unloads a hub, and watching a device unloads nothing."""
    install_fake(hass, "mqtt")
    await add_fake_entry(hass, ["smoke_hall", "bulb"], "mqtt")
    await _alarm(hass, house, "smoke_hall", domain="mqtt")
    await house.set("sensor.other", "1", 8 * DAY)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    [item] = od.runtime_data.scanner.snapshot()["items"]
    assert (item["id"], item["kind"], item["signal"]) == (device_id(hass, "smoke_hall", "mqtt"), "watch", "smoke")


async def test_a_hubs_device_that_is_often_offline_gets_no_suggestion(hass: HomeAssistant, house: House) -> None:
    install_fake(hass, "mqtt")
    await add_fake_entry(hass, ["smoke_hall"], "mqtt")
    alarm = await _alarm(hass, house, "smoke_hall", domain="mqtt")
    sensor = er.async_get(hass).async_get_entity_id("sensor", "mqtt", "smoke_hall_power")
    assert sensor
    for _ in range(5):
        house.freezer.tick(16 * HOUR)
        for entity_id in (alarm, sensor):
            await house.set(entity_id, "unavailable")
        house.freezer.tick(8 * HOUR)
        await house.set(alarm, "off")
        await house.set(sensor, "42")
    house.freezer.tick(3 * DAY)
    od = await add_off_duty(hass, {})
    await od.runtime_data.scanner.async_scan()
    assert od.runtime_data.scanner.snapshot()["items"] == []


async def test_watch_it_saves_must_stay_on_and_nothing_else(
    hass: HomeAssistant, house: House, connect: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_fake_entry(hass, ["hall", "landing", "cellar", "lounge_tv"])
    for key in ("hall", "landing", "cellar"):
        await _alarm(hass, house, key)
    await house.set("sensor.other", "1", 8 * DAY)
    tv = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {tv: {"rule": "manual"}})
    saves: list[dict[str, Any]] = []
    update = hass.config_entries.async_update_entry

    def saved(entry: Any, **changes: Any) -> bool:
        if "options" in changes:
            saves.append(dict(changes["options"]["devices"]))
        return update(entry, **changes)

    monkeypatch.setattr(hass.config_entries, "async_update_entry", saved)
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 3}
    hall, landing, cellar = (device_id(hass, key) for key in ("hall", "landing", "cellar"))

    # One that is not suggested is refused, and left out of a list.
    assert (await _call(client, "suggestions/watch", device_id=[tv, "nothing"]))["error"]["code"] == "not_found"
    assert not (await _call(client, "suggestions/watch", device_id=[]))["success"]
    assert (await _call(client, "suggestions/watch", device_id=[hall]))["result"] == {"watched": 1}
    await hass.async_block_till_done()
    assert saves == [{tv: {"rule": "manual"}, hall: {"rule": "must_stay_on"}}]
    assert [i["id"] for i in od.runtime_data.scanner.snapshot()["items"]] == [cellar, landing]

    # Watch both: one save, so Off Duty reloads once.
    assert (await _call(client, "suggestions/watch", device_id=[landing, cellar, tv, hall]))["result"] == {"watched": 2}
    await hass.async_block_till_done()
    assert len(saves) == 2
    plain = {"rule": "must_stay_on"}
    assert od.options["devices"] == {tv: {"rule": "manual"}, hall: plain, landing: plain, cellar: plain}
    assert od.runtime_data.scanner.snapshot()["items"] == []
    assert od.runtime_data.devices[cellar].rule == plain


async def test_must_stay_on_suggestions_can_be_ignored_and_turned_off(
    hass: HomeAssistant, house: House, connect: Any
) -> None:
    await add_fake_entry(hass, ["hall", "landing"])
    for key in ("hall", "landing"):
        await _alarm(hass, house, key)
    await house.set("sensor.other", "1", 8 * DAY)
    od = await add_off_duty(hass, {})
    client, hall = await connect(), device_id(hass, "hall")
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 2}
    assert (await _call(client, "suggestions/ignore", device_id=hall))["success"]
    assert [i["name"] for i in od.runtime_data.scanner.snapshot()["items"]] == ["Landing"]
    # An ignored one cannot be watched through a list either.
    assert (await _call(client, "suggestions/watch", device_id=[hall]))["error"]["code"] == "not_found"
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 1}
    assert (await _call(client, "suggestions/reset"))["result"] == {"found": 2}

    assert (await _call(client, "settings", boot_delay=60, missing_minutes=5, suggestions=False))["success"]
    await hass.async_block_till_done()
    assert od.runtime_data.scanner.snapshot()["items"] == []
    assert (await _call(client, "suggestions/watch", device_id=[hall]))["error"]["code"] == "not_found"
    assert od.options["devices"] == {}


async def test_devices_to_watch_come_last_and_the_strongest_reason_first(
    hass: HomeAssistant, house: House, connect: Any
) -> None:
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["b_leak", "a_leak", "gas", "co", "smoke", "freezer", "both"])
    await house.nights("input_boolean.plug", "lounge_tv", 4)
    classes = {"b_leak": "moisture", "a_leak": "moisture", "gas": "gas", "co": "carbon_monoxide", "smoke": "smoke"}
    for key, device_class in classes.items():
        await _alarm(hass, house, key, device_class)
    await house.set(_add_entity(hass, "freezer", "temperature", kind="sensor"), "-18")
    # A device that warns about two things is listed once, for the stronger one.
    await _alarm(hass, house, "both", "moisture")
    await _alarm(hass, house, "both", "smoke")
    await house.set("sensor.other", "1", 8 * DAY)
    await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["result"] == {"found": 8}
    assert [(i["name"], i["kind"], i.get("signal")) for i in await _items(client)] == [
        ("Lounge Tv", "plug", None),
        ("Both", "watch", "smoke"),
        ("Smoke", "watch", "smoke"),
        ("Co", "watch", "carbon_monoxide"),
        ("Gas", "watch", "gas"),
        ("A Leak", "watch", "moisture"),
        ("B Leak", "watch", "moisture"),
        ("Freezer", "watch", "freezer"),
    ]


async def test_another_reason_to_suggest_a_device_goes_before_must_stay_on(
    hass: HomeAssistant, house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    await add_fake_entry(hass, ["lounge_tv", "hall", "landing", "cellar"])
    for key in ("lounge_tv", "hall", "landing", "cellar"):
        await _alarm(hass, house, key)
    await house.nights("input_boolean.plug", "lounge_tv", 4)
    await house.set("sensor.other", "1", 8 * DAY)
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    await scanner.async_scan()
    kinds = lambda: {i["name"]: i["kind"] for i in scanner.snapshot()["items"]}  # noqa: E731
    # The TV goes offline with its plug: that is the rule for it, whatever else it can do.
    assert kinds() == {"Lounge Tv": "plug", "Hall": "watch", "Landing": "watch", "Cellar": "watch"}

    lr.async_get(hass).async_create("Off Duty")
    dr.async_get(hass).async_update_device(device_id(hass, "hall"), labels={"off_duty"})
    failing = {"device_id": device_id(hass, "landing"), "kind": "failing", "since": "x", "found": "x", "periods": []}
    monkeypatch.setattr(od.runtime_data.failing, "items", lambda: [failing])
    assert kinds() == {"Hall": "label", "Landing": "failing", "Lounge Tv": "plug", "Cellar": "watch"}


# ---------------------------------------------------------------- offline now and then: ask the device itself


def _now_and_then(days: list[float], lasts: float = HOUR) -> list[Span]:
    """An outage that many days ago, at another time each day."""
    return [Span(NOW_DAY - ago * DAY, NOW_DAY - ago * DAY + lasts) for ago in days]


DAY = 24 * HOUR
NOW_DAY = 100 * DAY
APART = [8.9, 6.4, 5.1, 2.7]


def _often_offline(down: list[Span], **more: Any) -> list[dict[str, Any]]:
    history = {"light.a": [Change(NOW_DAY - 9 * DAY, "on", None)]}
    for gone in down:
        history["light.a"].append(Change(gone.start, "unavailable", "on"))
        if gone.end is not None:
            history["light.a"].append(Change(gone.end, "on", "unavailable"))
    device = Candidate("a", {"light.a": None}, frozenset(), True, **{"has_host": True, **more})
    return suggest([device], history, NOW_DAY, 10)


def test_a_device_that_is_offline_now_and_then_can_be_asked() -> None:
    [item] = _often_offline(_now_and_then(APART))
    assert (item["kind"], item["times"], item["days"]) == ("network", 4, 10)
    assert len(item["chart"]["down"]) == 4


@pytest.mark.parametrize(
    ("days", "lasts", "more"),
    [
        (APART, HOUR, {"has_host": False}),
        (APART, HOUR, {"watch": "smoke"}),
        (APART, 300, {}),  # a reload, or a restart
        (APART[:2], HOUR, {}),
        ([5.5, 5.4, 5.3, 5.2], HOUR, {}),  # one bad day
        ([8.9, 8.2, 7.8, 7.3], HOUR, {}),  # it stopped
    ],
)
def test_what_does_not_make_a_device_one_to_ask(days: list[float], lasts: float, more: dict[str, Any]) -> None:
    assert not [i for i in _often_offline(_now_and_then(days, lasts), **more) if i["kind"] == "network"]


@pytest.mark.parametrize(
    ("answers", "gone", "suggested"),
    [(True, False, True), (False, True, True), (False, False, False), (True, True, False), (None, False, False)],
)
async def test_only_a_device_whose_ping_fits_is_suggested(
    hass: HomeAssistant, house: House, connect: Any, answers: bool | None, gone: bool, suggested: bool
) -> None:
    entry = await add_fake_entry(hass, ["ceiling_light"])
    hass.config_entries.async_update_entry(entry, data={**entry.data, "host": "192.168.1.50"})
    light = house.entity("ceiling_light")
    for hours in (17, 31, 22, 28):
        await house.set(light, "42", hours * HOUR)
        await house.set(light, "unavailable", 5 * HOUR)
    if not gone:
        await house.set(light, "42", 3 * HOUR)
    await house.set("sensor.other", "1", HOUR)
    od = await add_off_duty(hass, {})
    with patch.object(od.runtime_data.pings, "async_ask", return_value=Answer(answers)) as ask:
        client = await connect()
        assert (await _call(client, "suggestions/scan"))["success"]
    ask.assert_called_once_with("192.168.1.50")
    items = await _items(client)
    assert [i["kind"] for i in items] == (["network"] if suggested else [])
    # Taken over without a look: never. A ping cannot tell a fault from a device that is off.
    assert od.runtime_data.scanner.ready_rules() == {}
    assert "192.168.1.50" not in str(items)


# ---------------------------------------------------------------- with the sun

SPRING = datetime(2026, 3, 16, 12, tzinfo=ZONE)
# How much earlier or later than the evening before the light goes: clouds.
CLOUDS = [4, -9, 12, 0, -6, 15, 7, -3, 10, -12, 2, 8, -5, 1]


def _sun(drift: float = 2) -> tuple[list[datetime], list[datetime]]:
    """Two weeks of sunsets (18:00) and sunrises (06:15), some minutes later and earlier every day."""
    days = [SPRING + timedelta(days=i) for i in range(-14, 2)]
    sunsets = [d.replace(hour=18) + timedelta(minutes=drift * i) for i, d in enumerate(days)]
    sunrises = [d.replace(hour=6, minute=15) - timedelta(minutes=drift * i) for i, d in enumerate(days)]
    return sunsets, sunrises


def _dark(sun: tuple[list[datetime], list[datetime]], clouds: list[int], start: int = 0, end: int = 0) -> list[Span]:
    """Offline from sunset to sunrise, give or take the clouds."""
    return [
        Span(sunset.timestamp() + (start + cloud) * 60, sunrise.timestamp() + (end - cloud) * 60)
        for sunset, sunrise, cloud in zip(sun[0], sun[1][1:], clouds, strict=False)
    ]


def _clock_nights(start: tuple[int, int], end: tuple[int, int], days: set[int] | None = None) -> list[Span]:
    found = []
    for i in range(-13, 0):
        day = SPRING + timedelta(days=i)
        if days is None or day.weekday() in days:
            begin, stop = day.replace(hour=start[0], minute=start[1]), day.replace(hour=end[0], minute=end[1])
            found.append(Span(begin.timestamp(), (stop + timedelta(days=1)).timestamp()))
    return found


@pytest.mark.parametrize("drift", [2, 0])
def test_an_inverter_follows_the_sun(drift: float) -> None:
    sun = _sun(drift)
    found = match_sun(_dark(sun, CLOUDS), *sun, SPRING.timestamp(), ZONE)
    assert found
    # The latest of the nights, in steps of 5 minutes.
    assert (found.start, found.end, found.others) == (15, 15, 0)
    assert found.matched == found.total == len(CLOUDS)


def test_the_minutes_from_the_sun_are_kept() -> None:
    sun = _sun()
    found = match_sun(_dark(sun, [0] * 12, start=-30, end=40), *sun, SPRING.timestamp(), ZONE)
    assert found
    assert (found.start, found.end) == (-30, 40)


@pytest.mark.parametrize(
    ("down", "drift"),
    [
        (_clock_nights((23, 0), (7, 0)), 2),  # not near the sun
        (_clock_nights((18, 30), (6, 0)), 2),  # near it, but a clock
        (_clock_nights((18, 0), (6, 15)), 0),  # the same at midsummer: the clock is exact
        (_dark(_sun(), CLOUDS[:3]), 2),  # too few nights
        (_dark(_sun(), [70, -70] * 6), 2),  # all over the place
        ([], 2),
    ],
)
def test_what_does_not_follow_the_sun(down: list[Span], drift: float) -> None:
    assert match_sun(down, *_sun(drift), SPRING.timestamp(), ZONE) is None


def test_a_device_for_workdays_does_not_follow_the_sun() -> None:
    sun = _sun()
    dark = _dark(sun, CLOUDS)
    workdays = [d for d in dark if datetime.fromtimestamp(d.start, ZONE).weekday() < 5]
    assert len(workdays) >= 8
    assert match_sun(workdays, *sun, SPRING.timestamp(), ZONE) is None


def test_where_the_sun_does_not_set_nothing_is_suggested() -> None:
    assert match_sun(_dark(_sun(), CLOUDS), [], [], SPRING.timestamp(), ZONE) is None


@pytest.mark.parametrize("has_sun", [True, False])
async def test_the_sun_rule_is_suggested(hass: HomeAssistant, house: House, connect: Any, has_sun: bool) -> None:
    await add_fake_entry(hass, ["roof_inverter"])
    inverter = house.entity("roof_inverter")
    began = dt_util.utcnow()
    sunsets, sunrises = sun_events(hass, began, ahead=11)
    changes = []
    for sunset, cloud in zip([s for s in sunsets if s > began], CLOUDS[:9], strict=False):
        sunrise = next(s for s in sunrises if s > sunset)
        changes += [(sunset + timedelta(minutes=cloud), "unavailable"), (sunrise - timedelta(minutes=cloud), "42")]
    for at, state in changes:
        house.freezer.move_to(at)
        await house.set(inverter, state)
    await house.set("sensor.other", "1", 4 * HOUR)
    if has_sun:
        hass.states.async_set("sun.sun", "above_horizon")
    od = await add_off_duty(hass, {})
    client = await connect()
    assert (await _call(client, "suggestions/scan"))["success"]
    items = await _items(client)
    if not has_sun:
        assert "sun" not in [i["kind"] for i in items]
        return
    [item] = items
    assert (item["kind"], item["start_offset"], item["end_offset"]) == ("sun", 15, 10)
    assert item["matched"] == item["total"] == 9
    assert len(item["chart"]["against"]) >= 9
    # A fault that comes back every night must not get hidden without a look.
    assert od.runtime_data.scanner.ready_rules() == {}


# ---------------------------------------------------------------- something else that is off at the same times

TWIN = Source("media_player.other", "off", 120, same=True)
STRANGER = Source("media_player.other", "off", 120)
ROUTER = Source("device_tracker.tv", "not_home", 600, same=True)


def _together(count: int, start: float = 0, end: float = 0, every: float = DAY) -> tuple[list[Span], list[Span]]:
    """The other thing off for 5 hours, and the device that many seconds later (start, end)."""
    offs = [Span(NOW_DAY - (count - i) * every, NOW_DAY - (count - i) * every + 5 * HOUR) for i in range(count)]
    return offs, [Span(off.start + start, (off.end or 0) + end) for off in offs]


@pytest.mark.parametrize(
    ("source", "count", "start", "end", "found"),
    [
        (TWIN, 3, 30, 60, True),
        (TWIN, 2, 30, 60, False),
        (TWIN, 5, -90, -90, True),  # the device noticed it first
        (TWIN, 5, 200, 0, False),
        (ROUTER, 5, -400, -30, True),
        # The device is back an hour before the other: a rule would keep it unloaded while it is in use.
        (TWIN, 5, 0, -HOUR, False),
        # And an hour after it: something else keeps it off.
        (TWIN, 5, 0, HOUR, False),
        (STRANGER, 5, 30, 60, True),
        (STRANGER, 4, 30, 60, False),
    ],
)
def test_what_goes_off_together(source: Source, count: int, start: float, end: float, found: bool) -> None:
    offs, down = _together(count, start, end)
    assert bool(match_state(source, offs, down, NOW_DAY)) is found


def test_a_stranger_needs_different_days_and_hardly_a_miss() -> None:
    offs, down = _together(6, 10, 10, every=6 * HOUR)  # a day and a half
    assert match_state(STRANGER, offs, down, NOW_DAY) is None
    assert match_state(TWIN, offs, down, NOW_DAY)
    offs, down = _together(8, 10, 10)
    assert match_state(STRANGER, offs, down[1:], NOW_DAY) is None  # once off without the device
    assert match_state(STRANGER, offs[1:], down, NOW_DAY) is None  # once offline without the other
    assert match_state(TWIN, offs, down[1:], NOW_DAY)


def test_both_still_off_counts_and_one_that_is_back_does_not() -> None:
    offs, down = _together(4, 10, 10)
    running = Span(NOW_DAY - 3 * HOUR, None)
    pair = match_state(TWIN, [*offs, running], [*down, running], NOW_DAY)
    assert pair and (pair.matched, pair.total) == (5, 5)
    back = Span(running.start, NOW_DAY - 2 * HOUR)
    pair = match_state(TWIN, [*offs, running], [*down, back], NOW_DAY)
    assert pair and (pair.matched, pair.total) == (4, 5)


def test_a_restart_does_not_cut_a_state_in_two() -> None:
    changes = [
        Change(0, "off", None),
        Change(10, "on", "off"),
        Change(20, "off", "on"),
        Change(30, "unavailable", "off"),
        Change(31, "off", "unavailable"),
        Change(50, "on", "off"),
    ]
    # Nobody knows since when the first one was off.
    assert off_spans(changes, "off") == [Span(20, 50)]


@pytest.mark.parametrize(
    ("key", "counts"),
    [
        ("device_clients", True),
        ("connected_wifi_clients", True),
        ("wifi_clients_connected", True),
        ("clients_total", True),
        ("mesh_client_num", True),
        ("client_bandwidth_rx", False),
        ("wired_client_link_speed", False),
        ("vpn_client", False),
        ("temperature", False),
        ("", False),
        (None, False),
    ],
)
def test_a_sensor_that_counts_clients(key: str | None, counts: bool) -> None:
    assert counts_clients(key) is counts
