"""The timeline: the last 7 days of each device as a bar, from what the recorder kept."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.rules import windows
from custom_components.off_duty.suggestions import Change
from custom_components.off_duty.timeline import (
    BAD,
    CLOSE_SECONDS,
    MAX_SEGMENTS,
    OFF,
    ON,
    UNKNOWN,
    bar,
    build,
    fold,
    hours,
    midnights,
    segments,
    steps,
    totals,
)

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake

HOUR = 3600
DAY = 24 * HOUR
ZONE = ZoneInfo("Europe/Amsterdam")
START = 1000 * DAY
NOW = START + 6 * DAY + 12 * HOUR


def _changes(*some: tuple[float, str]) -> list[Change]:
    return [Change(START + at, state, None) for at, state in some]


def _steps(changes: list[Change], current: tuple[float, str] | None, runs: Any = None) -> list[tuple[float, Any]]:
    return [(at - START, value) for at, value in steps(changes, current, runs, START, NOW)]


# ---------------------------------------------------------------- what one sensor said


def test_the_state_from_before_the_window_begins_the_bar() -> None:
    changes = _changes((-DAY, "off"), (HOUR, "on"), (9 * HOUR, "off"))
    assert _steps(changes, (START + 9 * HOUR, "off")) == [(0, False), (HOUR, True), (9 * HOUR, False)]


def test_history_that_begins_in_the_window_is_not_known_before_it() -> None:
    changes = _changes((2 * DAY, "off"), (3 * DAY, "on"))
    assert _steps(changes, (START + 3 * DAY, "on")) == [(0, None), (2 * DAY, False), (3 * DAY, True)]


def test_a_sensor_that_is_not_there_is_not_known_at_all() -> None:
    assert _steps(_changes((HOUR, "on")), None) == [(0, None)]


def test_without_history_the_state_now_says_since_when() -> None:
    """The recorder dropped it long ago, or never kept it: Home Assistant still knows since when it is off."""
    assert _steps([], (START - 30 * DAY, "off")) == [(0, False)]
    assert _steps([], (START + DAY, "on")) == [(0, None), (DAY, True)]


def test_the_state_now_wins_from_a_database_that_is_behind() -> None:
    changes = _changes((-DAY, "off"), (HOUR, "on"))
    assert _steps(changes, (START + 5 * HOUR, "off")) == [(0, False), (HOUR, True), (5 * HOUR, False)]


def test_a_restart_that_writes_every_state_again_makes_no_new_period() -> None:
    changes = _changes((-DAY, "on"), (HOUR, "on"), (2 * HOUR, "on"), (3 * HOUR, "off"), (4 * HOUR, "off"))
    assert _steps(changes, (START + 4 * HOUR, "off")) == [(0, True), (3 * HOUR, False)]


def test_unavailable_is_not_known_and_unknown_states_too() -> None:
    changes = _changes((-DAY, "off"), (HOUR, "unavailable"), (2 * HOUR, "on"), (3 * HOUR, "unknown"), (4 * HOUR, "on"))
    assert _steps(changes, (START + 4 * HOUR, "on")) == [
        (0, False),
        (HOUR, None),
        (2 * HOUR, True),
        (3 * HOUR, None),
        (4 * HOUR, True),
    ]


def test_a_reload_of_a_second_is_closed_and_a_longer_gap_is_not() -> None:
    changes = _changes(
        (-DAY, "on"),
        (HOUR, "unavailable"),
        (HOUR + 2, "on"),
        (2 * HOUR, "unavailable"),
        (2 * HOUR + CLOSE_SECONDS, "on"),
        # Not the same before and after: the change happened somewhere in it.
        (3 * HOUR, "unavailable"),
        (3 * HOUR + 2, "off"),
    )
    assert _steps(changes, (START + 3 * HOUR + 2, "off")) == [
        (0, True),
        (2 * HOUR, None),
        (2 * HOUR + CLOSE_SECONDS, True),
        (3 * HOUR, None),
        (3 * HOUR + 2, False),
    ]


def test_the_time_home_assistant_was_off_is_not_known() -> None:
    changes = _changes((-DAY, "on"), (DAY + HOUR + 30, "unavailable"), (DAY + HOUR + 40, "on"))
    runs = [(START - 9 * DAY, START + DAY), (START + DAY + HOUR, None)]
    assert _steps(changes, (START + DAY + HOUR + 40, "on"), runs) == [(0, True), (DAY, None), (DAY + HOUR, True)]
    # A sensor that says the same after the restart has no new line in the database: only changes are read.
    assert _steps(_changes((-DAY, "on")), (START - DAY, "on"), runs) == [(0, True), (DAY, None), (DAY + HOUR, True)]
    # A restart of half a minute: the same before and after, so nothing to see.
    runs = [(START - 9 * DAY, START + DAY + HOUR), (START + DAY + HOUR + 20, None)]
    assert _steps(changes, (START + DAY + HOUR + 40, "on"), runs) == [(0, True)]


# ---------------------------------------------------------------- the bar


def test_a_bar_of_a_device_with_a_rule() -> None:
    sensor = steps(
        _changes((DAY, "off"), (2 * DAY, "on"), (3 * DAY, "off")), (START + 3 * DAY, "off"), None, START, NOW
    )
    found = bar(sensor, None, START, NOW)
    assert found == {
        "segs": [[0, UNKNOWN], [DAY, ON], [2 * DAY, OFF], [3 * DAY, ON]],
        "known": 5 * DAY + 12 * HOUR,
        "off": DAY,
        "bad": 0,
        "periods": 1,
        "faults": 0,
    }


def test_a_must_stay_on_device_shows_its_alerts_and_the_work_on_it() -> None:
    missing = steps(
        _changes((-DAY, "off"), (DAY, "on"), (DAY + HOUR, "off"), (4 * DAY, "unavailable"), (5 * DAY, "off")),
        (START + 5 * DAY, "off"),
        None,
        START,
        NOW,
    )
    work = steps(
        _changes((-DAY, "off"), (2 * DAY, "on"), (2 * DAY + HOUR, "off")),
        (START + 2 * DAY + HOUR, "off"),
        None,
        START,
        NOW,
    )
    found = [(at - START, kind) for at, kind in segments(work, missing)]
    assert found == [
        (0, ON),
        (DAY, BAD),
        (DAY + HOUR, ON),
        (2 * DAY, OFF),
        (2 * DAY + HOUR, ON),
        (4 * DAY, UNKNOWN),
        (5 * DAY, ON),
    ]
    assert totals(segments(work, missing), NOW) == {
        "known": 5 * DAY + 12 * HOUR,
        "off": HOUR,
        "bad": HOUR,
        "periods": 1,
        "faults": 1,
    }


def test_an_alert_during_the_work_shows_as_work() -> None:
    missing = steps(_changes((-DAY, "off"), (DAY, "on")), (START + DAY, "on"), None, START, NOW)
    work = steps(_changes((-DAY, "on")), (START - DAY, "on"), None, START, NOW)
    assert segments(work, missing) == [(START, OFF)]


def test_too_many_periods_fold_the_shortest_ones() -> None:
    # 300 short periods of a minute, and three long ones.
    some = []
    for index in range(300):
        some += [(index * 600, "on"), (index * 600 + 60, "off")]
    some += [(3 * DAY, "on"), (4 * DAY, "off"), (5 * DAY, "on"), (5 * DAY + 6 * HOUR, "off")]
    sensor = steps(_changes((-DAY, "off"), *some), (START + 5 * DAY + 6 * HOUR, "off"), None, START, NOW)
    found = bar(sensor, None, START, NOW, most=10)
    assert 5 < len(found["segs"]) <= 10
    assert found["folded"] >= 295
    # The long ones are still there, and the numbers are those of before the folding.
    assert [3 * DAY, OFF] in found["segs"]
    assert [5 * DAY, OFF] in found["segs"]
    assert found["periods"] == 302
    assert found["off"] == 300 * 60 + DAY + 6 * HOUR
    # Nothing is folded in a bar that fits.
    assert "folded" not in bar(sensor, None, START, NOW, most=1000)


def test_folding_never_makes_the_unknown_time_shorter() -> None:
    found = [(0.0, ON), (100.0, UNKNOWN), (5000.0, OFF), (5010.0, ON), (9000.0, OFF), (9005.0, UNKNOWN), (20000.0, ON)]
    kept, folded = fold(found, 30000.0, most=4)
    assert folded == 3
    assert len(kept) <= 4
    # The 10 seconds off duty next to the gap, and the 5 seconds before the other one, are not known now.
    assert kept[0] == (0.0, UNKNOWN) or kept[1] == (100.0, UNKNOWN)
    unknown = sum(
        (kept[index + 1][0] if index + 1 < len(kept) else 30000.0) - at
        for index, (at, kind) in enumerate(kept)
        if kind == UNKNOWN
    )
    assert unknown >= (5000 - 100) + (20000 - 9005)


def test_the_cap_holds_for_the_worst_bar() -> None:
    some = [(index * 30, "on" if index % 2 else "off") for index in range(18000)]
    sensor = steps(_changes(*some), (START + some[-1][0], some[-1][1]), None, START, NOW)
    found = bar(sensor, None, START, NOW)
    assert MAX_SEGMENTS // 2 < len(found["segs"]) <= MAX_SEGMENTS
    assert all(isinstance(at, int) and kind in (UNKNOWN, ON, OFF, BAD) for at, kind in found["segs"])


# ---------------------------------------------------------------- the days


def test_the_days_are_those_of_home_assistant() -> None:
    now = datetime(2026, 12, 24, 15, 30, tzinfo=ZONE)
    days = midnights(now, ZONE)
    assert len(days) == 8
    assert days[0] == datetime(2026, 12, 18, tzinfo=ZONE).timestamp()
    assert days[-1] == datetime(2026, 12, 25, tzinfo=ZONE).timestamp()
    assert {b - a for a, b in zip(days, days[1:], strict=False)} == {DAY}
    # Late in the evening in UTC it is tomorrow already in Amsterdam.
    assert (
        midnights(datetime(2026, 12, 24, 23, 30, tzinfo=UTC), ZONE)[-1]
        == datetime(2026, 12, 26, tzinfo=ZONE).timestamp()
    )


@pytest.mark.parametrize(("day", "length"), [((2026, 3, 29), 23), ((2026, 10, 25), 25)])
def test_a_week_with_a_clock_change_has_a_shorter_or_a_longer_day(day: tuple[int, int, int], length: int) -> None:
    now = datetime(*day, 12, tzinfo=ZONE) + timedelta(days=2)
    days = midnights(now, ZONE)
    lengths = [round((b - a) / HOUR) for a, b in zip(days, days[1:], strict=False)]
    assert sorted(lengths) == sorted([length, *[24] * 6])
    assert lengths[4] == length


def test_the_hours_of_a_night_rule_in_a_week_with_a_clock_change() -> None:
    """23:00 to 07:00 is 7 hours long in the night the clocks go forward, and 9 when they go back."""
    rule = {"rule": "times", "start": "23:00", "end": "07:00"}
    for day, short in (((2026, 3, 29), 7), ((2026, 10, 25), 9)):
        days = midnights(datetime(*day, 12, tzinfo=ZONE) + timedelta(days=2), ZONE)
        found = hours(rule, days[0], days[-1], ZONE, ([], []))
        assert "may" not in found
        nights = [(high - low) / HOUR for low, high in found["hours"]]
        # The first and the last are cut by the ends of the axis: the morning of one night, the evening of another.
        assert nights[0] == 7
        assert nights[-1] == 1
        assert sorted(nights[1:-1]) == sorted([short, *[8] * 5])
        assert found["hours"][0][0] == 0


def test_the_hours_of_rules_with_more_than_the_clock() -> None:
    days = midnights(datetime(2026, 12, 24, 12, tzinfo=ZONE), ZONE)
    night = {"rule": "times", "start": "23:00", "end": "07:00"}
    plug = {"rule": "plug_off", "entity": "switch.plug"}

    def of(rule: dict) -> dict:
        return hours(rule, days[0], days[-1], ZONE, ([], []))

    # A plug alone: nobody knows its hours.
    assert of(plug) == {}
    assert of({"rule": "manual"}) == {}
    # At night, and only with the plug off: the nights, if the plug is off too.
    both = of({**night, "join": "and", "second": plug})
    assert both["may"] is True
    assert both["hours"] == of(night)["hours"]
    # At night, or with the plug off: the nights for sure.
    either = of({**night, "join": "or", "second": plug})
    assert "may" not in either
    assert either["hours"] == of(night)["hours"]
    # On duty in the day only: the rest is the rule's hours.
    assert len(of({"rule": "times", "start": "08:00", "end": "18:00", "on_duty": True})["hours"]) == 8
    # Weekends only: Saturday and Sunday of that week.
    weekend = of({"rule": "times", "start": "00:00", "end": "00:00", "days": ["sat", "sun"]})["hours"]
    assert weekend == [[DAY, 3 * DAY]]


def test_windows_look_back_the_way_the_manager_judged() -> None:
    start, end = datetime(2026, 12, 18, tzinfo=ZONE), datetime(2026, 12, 20, tzinfo=ZONE)
    found = windows({"rule": "times", "start": "22:00", "end": "23:30"}, start, end, ZONE)
    assert found == (
        [
            (datetime(2026, 12, 18, 22, tzinfo=ZONE), datetime(2026, 12, 18, 23, 30, tzinfo=ZONE)),
            (datetime(2026, 12, 19, 22, tzinfo=ZONE), datetime(2026, 12, 19, 23, 30, tzinfo=ZONE)),
        ],
        False,
    )
    # Dates out of season: a rule that is known, and holds at no time.
    assert windows({"rule": "dates", "start": "06-01", "end": "08-31"}, start, end, ZONE) == ([], False)
    assert windows({"rule": "plug_off", "entity": "switch.plug"}, start, end, ZONE) is None


def test_a_rule_with_very_many_hours_keeps_the_longest(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setattr("custom_components.off_duty.timeline.MAX_HOURS", 36)
    rule = {
        "rule": "combined",
        "join": "or",
        "conditions": [
            {"rule": "times", "start": f"{hour:02}:00", "end": f"{hour:02}:{10 + hour:02}"}
            for hour in (1, 4, 7, 10, 13, 16)
        ],
    }
    days = midnights(datetime(2026, 12, 24, 12, tzinfo=ZONE), ZONE)
    found = hours(rule, days[0], days[-1], ZONE, ([], []))["hours"]
    assert len(found) == 36 < 7 * 6
    assert found == sorted(found)
    # The 11 minutes at 01:00 are the shortest: the first ones to go. Six of the seven went.
    assert [high - low for low, high in found].count(11 * 60) == 1


def test_build_answers_in_whole_seconds_from_the_first_midnight() -> None:
    now = datetime(2026, 12, 24, 12, tzinfo=ZONE)
    start = datetime(2026, 12, 18, tzinfo=ZONE).timestamp()
    devices = [
        {
            "id": "tv",
            "rule": {"rule": "times", "start": "23:00", "end": "07:00"},
            "must": False,
            "sensors": [("binary_sensor.tv", (start + 2.6, "on"))],
        },
        {
            "id": "freezer",
            "rule": {"rule": "must_stay_on"},
            "must": True,
            "sensors": [("binary_sensor.w", (start - 5, "off")), ("binary_sensor.m", (start - 5, "off"))],
        },
        {"id": "new", "rule": {"rule": "manual"}, "must": False, "sensors": [(None, None)]},
    ]
    history = {"binary_sensor.tv": [Change(start - 100.5, "off", None)]}
    answer = build(devices, history, None, now, ZONE, ([], []))
    assert json.loads(json.dumps(answer)) == answer
    assert (answer["start"], answer["now"], answer["most"]) == (int(start), 6 * DAY + 12 * HOUR, MAX_SEGMENTS)
    assert answer["days"] == [index * DAY for index in range(8)]
    tv, freezer, new = answer["devices"]
    assert tv["segs"] == [[0, ON], [2, OFF]]
    assert len(tv["hours"]) == 8
    assert (freezer["segs"], "hours" in freezer) == ([[0, ON]], False)
    assert (new["segs"], new["known"], "hours" in new) == ([[0, UNKNOWN]], 0, False)


def test_200_devices_at_their_worst_stay_small() -> None:
    now = datetime(2026, 12, 24, 23, 59, tzinfo=ZONE)
    start = midnights(now, ZONE)[0]
    rule = {"rule": "times", "start": "23:00", "end": "07:00"}
    devices, history = [], {}
    for index in range(200):
        entity = f"binary_sensor.off_duty_{index}"
        history[entity] = [Change(start + at * 60, "on" if at % 2 else "off", None) for at in range(10000)]
        devices.append(
            {"id": f"{index:032x}", "rule": rule, "must": False, "sensors": [(entity, (start + 9999 * 60, "on"))]}
        )
    answer = build(devices, history, None, now, ZONE, ([], []))
    assert len(answer["devices"]) == 200
    assert max(len(device["segs"]) for device in answer["devices"]) <= MAX_SEGMENTS
    assert len(json.dumps(answer, separators=(",", ":"))) < 400_000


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


async def _by_hand(hass: HomeAssistant, freezer: FrozenDateTimeFactory, action: str, dev: str, after: float) -> None:
    freezer.tick(after)
    await hass.services.async_call(DOMAIN, action, {"device_id": [dev]}, blocking=True)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


@pytest.fixture
def connect(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> Any:
    """Open a connection with a fresh token: the usual one expires while days go by."""

    async def connect() -> Any:
        refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    return connect


async def test_the_bars_come_from_the_recorder(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any
) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime(2026, 12, 14, 12, tzinfo=ZONE))
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["freezer"])
    await add_fake_entry(hass, ["other"])
    tv, freezer_id = device_id(hass, "lounge_tv"), device_id(hass, "freezer")
    od = await add_off_duty(hass, {tv: {"rule": "manual"}, freezer_id: {"rule": "must_stay_on"}})
    await async_wait_recording_done(hass)
    began = dt_util.utcnow().timestamp()
    # Off duty from the 19th at 12:00 for 6 hours, and from the 21st at 12:00 for a day.
    await _by_hand(hass, freezer, "set", tv, 5 * DAY)
    await _by_hand(hass, freezer, "clear", tv, 6 * HOUR)
    await _by_hand(hass, freezer, "set", tv, 2 * DAY - 6 * HOUR)
    await _by_hand(hass, freezer, "clear", tv, DAY)
    freezer.tick(2 * DAY + 3 * HOUR)
    client = await connect()
    answer = (await _call(client, "timeline"))["result"]
    start = datetime(2026, 12, 18, tzinfo=ZONE).timestamp()
    assert (answer["start"], answer["now"], answer["recorder"], answer["keep_days"]) == (
        start,
        6 * DAY + 15 * HOUR,
        True,
        10,
    )
    assert answer["days"] == [index * DAY for index in range(8)]
    # Only the watched devices.
    assert [device["id"] for device in answer["devices"]] == [tv, freezer_id]
    bar_tv, bar_freezer = answer["devices"]
    assert began < start
    assert bar_tv["segs"] == [
        [0, ON],
        [DAY + 12 * HOUR, OFF],
        [DAY + 18 * HOUR, ON],
        [3 * DAY + 12 * HOUR, OFF],
        [4 * DAY + 12 * HOUR, ON],
    ]
    assert (bar_tv["off"], bar_tv["periods"], bar_tv["known"]) == (30 * HOUR, 2, 6 * DAY + 15 * HOUR)
    assert "hours" not in bar_tv
    assert bar_freezer["segs"] == [[0, ON]]
    # Asked again: the database is not read again.
    assert od.runtime_data.timeline.reads == 1
    assert (await _call(client, "timeline"))["result"]["devices"] == answer["devices"]
    assert od.runtime_data.timeline.reads == 1
    # A change of this moment is there, before the recorder has written it.
    await hass.services.async_call(DOMAIN, "set", {"device_id": [tv]}, blocking=True)
    await hass.async_block_till_done()
    freezer.tick(1)
    answer = (await _call(client, "timeline"))["result"]
    assert answer["devices"][0]["segs"][-1] == [6 * DAY + 15 * HOUR, OFF]
    assert answer["devices"][0]["periods"] == 3
    # And a change makes the next answer read the database again: the change before it is only in there.
    assert od.runtime_data.timeline.reads == 2
    await _by_hand(hass, freezer, "clear", tv, 5)
    await _by_hand(hass, freezer, "set", tv, 5)
    freezer.tick(60)
    answer = (await _call(client, "timeline"))["result"]
    assert od.runtime_data.timeline.reads == 3
    assert [kind for _, kind in answer["devices"][0]["segs"][-3:]] == [OFF, ON, OFF]
    await _call(client, "timeline")
    assert od.runtime_data.timeline.reads == 3


async def test_a_recorder_that_began_in_the_week_leaves_the_days_before_open(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any
) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime(2026, 12, 22, 12, tzinfo=ZONE))
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    await add_off_duty(hass, {tv: {"rule": "times", "start": "23:00", "end": "07:00"}})
    await async_wait_recording_done(hass)
    freezer.tick(2 * HOUR)
    [found] = (await _call(await connect(), "timeline"))["result"]["devices"]
    # Not known before Off Duty had its sensor, on the 22nd at noon.
    assert found["segs"] == [[0, UNKNOWN], [6 * DAY + 12 * HOUR, ON]]
    assert found["known"] == 2 * HOUR
    assert len(found["hours"]) == 8


async def test_a_disabled_sensor_gives_a_bar_that_says_nothing(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    await add_off_duty(hass, {tv: {"rule": "manual"}})
    registry = er.async_get(hass)
    sensor = registry.async_get_entity_id("binary_sensor", DOMAIN, f"{tv}_off_duty")
    assert sensor
    registry.async_update_entity(sensor, disabled_by=er.RegistryEntryDisabler.USER)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)
    freezer.tick(HOUR)
    [found] = (await _call(await connect(), "timeline"))["result"]["devices"]
    assert (found["segs"], found["known"]) == ([[0, UNKNOWN]], 0)


async def test_without_a_recorder_the_bars_begin_at_the_last_change(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {tv: {"rule": "manual"}})
    answer = (await _call(await hass_ws_client(hass), "timeline"))["result"]
    assert (answer["recorder"], answer["keep_days"]) == (False, None)
    assert od.runtime_data.timeline.reads == 0
    [found] = answer["devices"]
    assert found["segs"][-1][1] == ON


async def test_a_database_that_cannot_be_read_is_an_error_with_words(
    recorder: Recorder, hass: HomeAssistant, connect: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "manual"}})

    def broken(*_: Any) -> None:
        raise RuntimeError("database is locked")

    monkeypatch.setattr("custom_components.off_duty.timeline.read_history", broken)
    answer = await _call(await connect(), "timeline")
    assert answer["success"] is False
    assert answer["error"]["code"] == "history_failed"
    assert answer["error"]["message"].startswith("The history could not be read.")


async def test_the_timeline_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any
) -> None:
    await add_off_duty(hass, {})
    hass_admin_user.groups = []
    answer = await _call(await hass_ws_client(hass), "timeline")
    assert answer["error"]["code"] == "unauthorized"
