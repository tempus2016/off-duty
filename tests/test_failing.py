"""Suggestions from integrations that cannot connect right now: Off Duty's own record, no recorder."""

from __future__ import annotations

from datetime import datetime
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, SIGNAL_UPDATE
from custom_components.off_duty.failing import KEEP_DAYS, KEEP_PERIODS, THRESHOLD, evidence, kept
from custom_components.off_duty.suggestions import DAY, Span

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake

HOUR = 3600
ZONE = ZoneInfo("Europe/Amsterdam")


def _at(day: int, hour: int, minute: int = 0) -> float:
    """A moment in December 2026. The 4th is a Friday."""
    return datetime(2026, 12, day, hour, minute, tzinfo=ZONE).timestamp()


def _nights(*days: int, start: tuple[int, int] = (23, 30), hours: float = 7.5) -> list[Span]:
    return [Span(_at(day, *start), _at(day, *start) + hours * HOUR) for day in days]


# ---------------------------------------------------------------- what the record says


def test_one_period_says_since_when() -> None:
    now = _at(7, 23, 45)
    found = evidence([Span(_at(7, 23, 31), None)], now, ZONE)
    assert found["since"] == "2026-12-07T22:31:00+00:00"
    assert found["found"] == found["since"]
    assert found["nights"] == 1
    assert found["periods"] == [[found["since"], None]]
    assert not {"about", "start", "end"} & set(found)


def test_three_nights_in_a_row_from_about_the_same_time() -> None:
    periods = [*_nights(5, start=(23, 24)), *_nights(6, start=(23, 38)), Span(_at(7, 23, 31), None)]
    found = evidence(periods, _at(7, 23, 45), ZONE)
    assert (found["nights"], found["about"]) == (3, "23:30")
    assert found["found"] == "2026-12-05T22:24:00+00:00"
    assert len(found["periods"]) == 3


def test_a_night_that_was_skipped_or_began_at_another_time_ends_the_row() -> None:
    going = Span(_at(7, 23, 31), None)
    assert evidence([*_nights(4, 5), going], _at(8, 1), ZONE)["nights"] == 1
    assert evidence([*_nights(5, 6, start=(21, 0)), going], _at(8, 1), ZONE)["nights"] == 1
    found = evidence([*_nights(4), *_nights(6), going], _at(8, 1), ZONE)
    assert (found["nights"], found["about"]) == (2, "23:30")


def test_a_row_around_midnight_and_a_second_period_on_one_day() -> None:
    periods = [
        Span(_at(5, 23, 55), _at(6, 7)),
        Span(_at(6, 14), _at(6, 15)),
        Span(_at(7, 0, 5), _at(7, 7)),
        Span(_at(7, 23, 58), None),
    ]
    found = evidence(periods, _at(8, 1), ZONE)
    assert (found["nights"], found["about"]) == (3, "00:00")


def test_three_nights_with_a_weekend_give_the_times_of_day() -> None:
    """Friday, Saturday and Sunday night: enough to fill in the times, as the history scan does from 4."""
    found = evidence([*_nights(4, 5, 6), Span(_at(7, 23, 31), None)], _at(7, 23, 45), ZONE)
    assert (found["start"], found["end"], found["weekdays"]) == ("23:30", "07:00", None)
    assert (found["matched"], found["total"]) == (3, 3)
    assert found["nights"] == 4


def test_no_times_of_day_from_two_nights_or_without_a_weekend() -> None:
    going = Span(_at(7, 23, 31), None)
    assert "start" not in evidence([*_nights(5, 6), going], _at(7, 23, 45), ZONE)
    # Monday to Wednesday night: nothing says whether the weekend is the same.
    week = evidence([*_nights(7, 8, 9), Span(_at(10, 23, 31), None)], _at(10, 23, 45), ZONE)
    assert (week["nights"], "start" in week) == (4, False)
    # Periods that end at different times are no times of day either.
    odd = [Span(_at(day, 23, 30), _at(day, 23, 30) + hours * HOUR) for day, hours in ((4, 3), (5, 7), (6, 11))]
    assert "start" not in evidence([*odd, going], _at(7, 23, 45), ZONE)


def test_what_is_not_a_period_is_dropped_from_the_store() -> None:
    now = _at(20, 12)
    good = [[now - 2 * DAY, now - 2 * DAY + HOUR], [now - HOUR, None]]
    stored = {
        "a": [
            "x",
            [1],
            [None, 5],
            [True, None],
            [now - 3 * DAY, now - 4 * DAY],
            [now + 60, None],
            [now - (KEEP_DAYS + 2) * DAY, now - (KEEP_DAYS + 1) * DAY],
            [now - 5 * DAY, None],  # never ended, and it is not the last
            *good,
        ],
        "b": "x",
        "c": [],
    }
    assert kept(stored, now) == {"a": good}
    for nothing in (None, "x", [], 5):
        assert kept(nothing, now) == {}
    many = [[now - DAY + i, now - DAY + i] for i in range(KEEP_PERIODS + 5)]
    assert kept({"a": many}, now)["a"] == many[5:]


# ---------------------------------------------------------------- with Home Assistant


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    """Let time pass in small steps, so that Home Assistant keeps retrying as it really does."""
    while seconds > 0:
        step = min(seconds, 90)
        freezer.tick(step)
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
        seconds -= step


def _fail(hass: HomeAssistant, how: Any, domain: str = FAKE) -> None:
    hass.data[f"{domain}_fail"] = how


def _items(od: MockConfigEntry) -> list[dict[str, Any]]:
    return od.runtime_data.scanner.snapshot()["items"]


def _now() -> float:
    return dt_util.utcnow().timestamp()


async def _failing(hass: HomeAssistant, devices: list[str] | None = None, domain: str = FAKE) -> MockConfigEntry:
    """An integration whose device is off: Home Assistant keeps retrying it."""
    install_fake(hass, domain)
    entry = await add_fake_entry(hass, devices or ["av_receiver"], domain)
    _fail(hass, True, domain)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    return entry


async def _back(hass: HomeAssistant, freezer: FrozenDateTimeFactory, entry: MockConfigEntry) -> None:
    """The device is switched on again, and Home Assistant's next try works."""
    await _until(hass, freezer, entry, False, ConfigEntryState.LOADED)


async def _until(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, entry: MockConfigEntry, fail: Any, state: ConfigEntryState
) -> None:
    """Home Assistant waits longer before each try, up to more than 5 minutes."""
    _fail(hass, fail, entry.domain)
    for _ in range(30):
        if entry.state is state:
            return
        await _later(hass, freezer, 30)
    raise AssertionError(entry.state)


async def test_suggested_after_ten_minutes_and_not_before(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    began = _now()
    entry = await _failing(hass)
    dev = device_id(hass, "av_receiver")
    updates: list[int] = []
    async_dispatcher_connect(hass, SIGNAL_UPDATE, lambda: updates.append(1))

    await _later(hass, freezer, THRESHOLD - 30)
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert _items(od) == []
    updates.clear()
    # The panel is told at the moment itself: nobody has to look through the history.
    await _later(hass, freezer, 31)
    assert updates
    [item] = _items(od)
    assert (item["id"], item["kind"], item["nights"], item["name"]) == (dev, "failing", 1, "Av Receiver")
    assert item["since"] == item["found"] == datetime.fromtimestamp(began, dt_util.UTC).isoformat()
    assert item["periods"] == [[item["since"], None]]
    assert od.runtime_data.scanner.at is None

    # Home Assistant tried again all the while, and that was one period.
    assert od.runtime_data.failing.periods == {entry.entry_id: [[began, None]]}
    await _back(hass, freezer, entry)
    assert _items(od) == []
    [[start, end]] = od.runtime_data.failing.periods[entry.entry_id]
    assert (start, end) == (began, pytest.approx(_now(), abs=31))


@pytest.mark.parametrize("seconds", [60, THRESHOLD - 60])
async def test_a_blip_or_a_slow_start_is_not_suggested_and_not_kept(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int
) -> None:
    """After a restart of Home Assistant an integration may need a minute: the network was not up yet."""
    entry = await _failing(hass)
    od = await add_off_duty(hass, {})
    assert od.runtime_data.failing.periods == {entry.entry_id: [[_now(), None]]}
    await _later(hass, freezer, seconds - 31)
    _fail(hass, False)
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data.failing.periods == {}
    await _later(hass, freezer, THRESHOLD)
    assert _items(od) == []


async def test_an_integration_that_failed_for_good_is_not_suggested(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A wrong configuration or a bug: Home Assistant does not retry it, and a rule would hide the fault."""
    od = await add_off_duty(hass, {})
    install_fake(hass)
    entry = await add_fake_entry(hass, ["av_receiver"])
    _fail(hass, "error")
    await hass.config_entries.async_reload(entry.entry_id)
    assert entry.state is ConfigEntryState.SETUP_ERROR
    await _later(hass, freezer, THRESHOLD + 60)
    assert _items(od) == []
    assert od.runtime_data.failing.periods == {}

    # Retrying that turns into an error ends the period.
    _fail(hass, True)
    await hass.config_entries.async_reload(entry.entry_id)
    await _later(hass, freezer, THRESHOLD + 60)
    assert [item["kind"] for item in _items(od)] == ["failing"]
    await _until(hass, freezer, entry, "error", ConfigEntryState.SETUP_ERROR)
    assert _items(od) == []
    assert od.runtime_data.failing.periods[entry.entry_id][-1][1] is not None


async def test_an_integration_that_asks_to_sign_in_is_not_suggested(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {})
    entry = await _failing(hass)
    await _later(hass, freezer, THRESHOLD + 60)
    assert len(_items(od)) == 1
    entry.async_start_reauth(hass)
    await hass.async_block_till_done()
    assert entry.state is ConfigEntryState.SETUP_RETRY
    assert _items(od) == []


async def test_a_hub_is_not_recorded(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    await _failing(hass, ["bridge"], "hue")
    await _later(hass, freezer, THRESHOLD + 60)
    assert _items(od) == []
    assert od.runtime_data.failing.periods == {}


async def test_only_devices_without_a_rule(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_ws_client: Any, hass_storage: dict[str, Any]
) -> None:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["av_receiver", "subwoofer"])
    install_fake(hass, "other")
    watched = await add_fake_entry(hass, ["lounge_tv"], "other")
    receiver, sub, tv = (
        device_id(hass, "av_receiver"),
        device_id(hass, "subwoofer"),
        device_id(hass, "lounge_tv", "other"),
    )
    od = await add_off_duty(hass, {tv: {"rule": "plug_off", "entity": "switch.unknown"}})
    for domain, failing in ((FAKE, entry), ("other", watched)):
        _fail(hass, True, domain)
        await hass.config_entries.async_reload(failing.entry_id)
    await _later(hass, freezer, THRESHOLD + 60)
    # Each device of the integration is suggested, as the history scan does. The watched one is not recorded.
    assert sorted(item["id"] for item in _items(od)) == sorted([receiver, sub])
    assert set(od.runtime_data.failing.periods) == {entry.entry_id}

    client = await hass_ws_client(hass)
    rule = {"rule": "plug_off", "entity": "switch.unknown"}
    await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": receiver, "rule": rule})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert [item["id"] for item in _items(od)] == [sub]
    # The last device without a rule gets one, here by following the first: the record is dropped.
    rule = {**rule, "whole_integration": True}
    await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": receiver, "rule": rule})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert _items(od) == []
    assert od.runtime_data.failing.periods == {}
    await _later(hass, freezer, 5)
    assert hass_storage[DOMAIN]["data"]["failing"] == {}


async def test_ignored_and_suggested_again(
    recorder: Any, hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, {})
    await _failing(hass)
    await _later(hass, freezer, THRESHOLD + 60)
    dev = device_id(hass, "av_receiver")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/suggestions/ignore", "device_id": dev})
    assert (await client.receive_json())["success"]
    snapshot = od.runtime_data.scanner.snapshot()
    assert (snapshot["items"], snapshot["ignored"]) == ([], 1)
    await client.send_json_auto_id({"type": "off_duty/suggestions/reset"})
    assert (await client.receive_json())["result"] == {"found": 1}
    assert [item["kind"] for item in _items(od)] == ["failing"]


async def test_turned_off_nothing_is_recorded(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    entry = await _failing(hass)
    await _later(hass, freezer, THRESHOLD + 60)
    assert len(_items(od)) == 1
    hass.config_entries.async_update_entry(od, options={**od.options, "suggestions": False})
    await hass.async_block_till_done()
    assert _items(od) == []
    # What was seen is kept, with an end: nobody watched from here.
    assert od.runtime_data.failing.periods[entry.entry_id][-1][1] == _now()
    await _later(hass, freezer, THRESHOLD + 60)
    assert od.runtime_data.failing.periods[entry.entry_id][-1][1] < _now()
    assert _items(od) == []


async def test_a_reload_by_hand_and_a_restart_keep_one_period(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    od = await add_off_duty(hass, {})
    began = _now()
    entry = await _failing(hass)
    await _later(hass, freezer, 300)
    # Somebody tries the integration again: not a new period, before the 10 minutes or after.
    await hass.config_entries.async_reload(entry.entry_id)
    await _later(hass, freezer, 400)
    assert len(_items(od)) == 1
    await hass.config_entries.async_reload(entry.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data.failing.periods == {entry.entry_id: [[began, None]]}

    # A restart of Home Assistant: Off Duty reads its store, and the integration is tried again.
    assert await hass.config_entries.async_unload(od.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["failing"] == {entry.entry_id: [[began, None]]}
    freezer.tick(240)
    await hass.config_entries.async_setup(od.entry_id)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data.failing.periods == {entry.entry_id: [[began, None]]}
    [item] = _items(od)
    assert item["since"] == datetime.fromtimestamp(began, dt_util.UTC).isoformat()

    # And one where the device is back when Home Assistant starts.
    assert await hass.config_entries.async_unload(od.entry_id)
    assert await hass.config_entries.async_unload(entry.entry_id)
    _fail(hass, False)
    await hass.config_entries.async_setup(entry.entry_id)
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data.failing.periods == {entry.entry_id: [[began, _now()]]}
    assert _items(od) == []


async def test_three_nights_fill_in_the_times_of_day(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime(2026, 12, 7, 23, 31, tzinfo=ZONE))
    od = await add_off_duty(hass, {})
    entry = await _failing(hass)
    tracker = od.runtime_data.failing
    tracker.periods[entry.entry_id][:0] = [[s.start, s.end] for s in _nights(4, 5, 6)]
    await _later(hass, freezer, THRESHOLD + 60)
    [item] = _items(od)
    assert (item["kind"], item["nights"], item["about"]) == ("failing", 4, "23:30")
    assert (item["start"], item["end"], item["weekdays"]) == ("23:30", "07:00", None)
    assert len(item["periods"]) == 4


async def test_one_suggestion_when_the_history_found_the_device_too(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {})
    await _failing(hass)
    await _later(hass, freezer, THRESHOLD + 60)
    dev = device_id(hass, "av_receiver")
    scanner = od.runtime_data.scanner
    # "Mostly offline" has no rule to offer: what is seen now says more.
    scanner.items = [{"device_id": dev, "kind": "offline", "percent": 60, "days": 7}]
    assert [item["kind"] for item in _items(od)] == ["failing"]
    # A plug, its power or the times of day from the history come with a rule that fits.
    for kind in ("plug", "power", "times"):
        scanner.items = [{"device_id": dev, "kind": kind}]
        assert [item["kind"] for item in _items(od)] == [kind]
    # The label alone says less than the integration that fails.
    scanner.items = []
    label = lr.async_get(hass).async_create("Off Duty")
    dr.async_get(hass).async_update_device(dev, labels={label.label_id})
    assert [item["kind"] for item in _items(od)] == ["failing"]


async def test_an_old_store_loads(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["av_receiver"])
    for failing in ("missing", None, "x", {entry.entry_id: "x", "gone": [[1, 2]]}):
        data: dict[str, Any] = {"log": [], "states": {}}
        if failing != "missing":
            data["failing"] = failing
        hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": data}
        od = MockConfigEntry(domain=DOMAIN, title="Off Duty", data={}, options={"devices": {}})
        od.add_to_hass(hass)
        assert await hass.config_entries.async_setup(od.entry_id)
        await hass.async_block_till_done()
        assert od.runtime_data.failing.periods == {}
        assert _items(od) == []
        assert await hass.config_entries.async_unload(od.entry_id)
        await hass.config_entries.async_remove(od.entry_id)
        await hass.async_block_till_done()


async def test_a_removed_integration_is_forgotten(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {})
    entry = await _failing(hass)
    await _later(hass, freezer, THRESHOLD + 60)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data.failing.periods == {}
    assert _items(od) == []
