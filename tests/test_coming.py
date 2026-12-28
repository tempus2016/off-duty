"""Coming up: the next changes Off Duty is certain of (coming.py)."""

from __future__ import annotations

import json
import time as clock
from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.off_duty import coming
from custom_components.off_duty.access import COMING_FOR_READERS
from custom_components.off_duty.coming import (
    CALENDAR_SECONDS,
    KINDS,
    LATEST,
    MAX_LINES,
    NEVER,
    NOBODY_KNOWS,
    SOONEST,
    Change,
    Device,
    Hours,
    build,
    changes,
)
from custom_components.off_duty.planned_off import PlannedOff
from custom_components.off_duty.rules import CalendarEvent, both_ways

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_calendar import ROTA, _rota, remove_the_calendars  # noqa: F401 - a fixture for every test here
from .test_readers import _call, _connect, _user
from .test_start_early import LONDON, NIGHT, PLUG, House, at

TV = "lounge_tv"
MINUTE = timedelta(minutes=1)
WEEK = timedelta(days=7)
NOON = at("12:00").astimezone(UTC)  # Monday 12 January


def utc(clock_time: str, day: int = 12, month: int = 1) -> datetime:
    return at(clock_time, day, month).astimezone(UTC)


def told(rule: dict[str, Any], now: datetime = NOON, planned: Any = None, public: Any = None, **known: Any) -> list:
    """The changes of one device as (kind, "day hh:mm" where Home Assistant is)."""
    hours = known.pop("hours", None) or Hours(*both_ways(rule, now, now + WEEK, LONDON, ([], []), planned, public))
    device = Device("tv", rule, hours, **known)
    return [
        (change.kind, f"{change.at.astimezone(LONDON):%d %H:%M}") for change in changes(device, now, now + WEEK, LONDON)
    ]


# ---------------------------------------------------------------------- what a rule says


def test_only_the_next_time_of_each_is_told() -> None:
    assert told(NIGHT) == [("off", "12 23:00"), ("on", "13 07:00")]
    # Off duty now: the first thing is that it is back.
    assert told(NIGHT, utc("02:00"), off=True, held_since=utc("23:00", 11)) == [("on", "12 07:00"), ("off", "12 23:00")]


def test_what_nobody_knows_ahead_is_not_told() -> None:
    both = {"join": "and", "second": PLUG}
    assert told(PLUG) == []
    # Only if its plug is off as well: at the earliest.
    assert told({**NIGHT, **both}) == told({**NIGHT, **both}, utc("02:00"), off=True) == []
    # Off duty at 23:00 for sure, but maybe already, and back at 07:00 only if its plug is on.
    assert told({**NIGHT, "join": "or", "second": PLUG}) == []
    assert told({"rule": "unless", "condition": NIGHT, "unless": [PLUG]}) == []
    # An exception that is known ahead is counted in.
    excepted = {"rule": "unless", "condition": NIGHT, "unless": [{"rule": "times", "start": "23:00", "end": "01:00"}]}
    assert told(excepted) == [("off", "13 01:00"), ("on", "13 07:00")]


def test_a_rule_that_goes_on_or_never_holds_says_nothing() -> None:
    assert told({"rule": "dates", "start": "01-01", "end": "02-28"}, off=True) == []
    assert told({"rule": "dates", "start": "06-01", "end": "08-31"}) == []
    assert told({"rule": "dates", "start": "01-10", "end": "01-14"}, off=True) == [("on", "15 00:00")]
    # Beyond the 7 days.
    assert told({"rule": "dates", "start": "01-19", "end": "01-25"}) == [("off", "19 00:00")]
    assert told({"rule": "dates", "start": "01-20", "end": "01-25"}) == []


def test_the_wait_is_counted() -> None:
    assert told({**NIGHT, "wait": 10}) == [("off", "12 23:10"), ("on", "13 07:00")]
    # One that is going on: from when it began, with the wait it began with.
    waiting = {"held_since": utc("23:00"), "wait": 10 * MINUTE}
    assert told({**NIGHT, "wait": 30}, utc("23:04"), **waiting) == [("off", "12 23:10"), ("on", "13 07:00")]
    # A stretch that is over before the wait is, never has the device off duty.
    assert told({**NIGHT, "wait": 600}) == []
    hours = {"wait": 30, "waits": [{"from": "22:00", "to": "00:00", "minutes": 0}], "wait_else": 30}
    assert told({**NIGHT, **hours}) == [("off", "12 23:00"), ("on", "13 07:00")]


def test_a_wait_that_can_have_begun_earlier_is_not_told() -> None:
    """Between 22:00 and 07:00 with its plug off, or between 23:00 and 07:00 whatever that says."""
    rule = {
        "rule": "combined",
        "join": "or",
        "conditions": [NIGHT, {"join": "and", "conditions": [{**NIGHT, "start": "22:00"}, PLUG]}],
        "wait": 20,
    }
    assert told(rule) == [("on", "13 07:00")]


def test_a_day_nobody_can_tell_of_is_not_told() -> None:
    rule = {**NIGHT, "rule": "weeks", "public_holidays": "skip"}
    assert told(rule, public=lambda day: False) == [("off", "12 23:00"), ("on", "13 07:00")]
    assert told(rule, public=lambda day: day == date(2026, 1, 12)) == [("off", "13 23:00"), ("on", "14 07:00")]
    unknown = told(rule, public=lambda day: False if day > date(2026, 1, 13) else None)
    assert unknown == [("off", "14 23:00"), ("on", "15 07:00")]


def test_an_event_of_a_calendar() -> None:
    shifts = {"rule": "calendar", "entity": ROTA, "word": "nights"}
    events = [
        CalendarEvent(utc("15:00"), utc("16:00"), "Dentist", False),
        CalendarEvent(utc("18:00"), utc("20:00"), "Nights", False),
    ]
    assert told(shifts, planned={ROTA: events}) == [("off", "12 18:00"), ("on", "12 20:00")]
    # Not read: nobody knows.
    assert told(shifts, planned={}) == []


@pytest.mark.parametrize(
    ("now", "first", "last"),
    [
        # The clock goes from 01:00 to 02:00 on 29 March: 01:30 is not there, so it begins at the change.
        (utc("12:00", 28, 3), datetime(2026, 3, 29, 1, 0, tzinfo=UTC), datetime(2026, 3, 29, 2, 0, tzinfo=UTC)),
        # And from 02:00 back to 01:00 on 25 October: 01:30 comes twice, and the first one counts.
        (utc("12:00", 24, 10), datetime(2026, 10, 25, 0, 30, tzinfo=UTC), datetime(2026, 10, 25, 1, 0, tzinfo=UTC)),
    ],
)
def test_when_the_clocks_change(now: datetime, first: datetime, last: datetime) -> None:
    rule = {"rule": "times", "start": "01:30", "end": "03:00"}
    hours = Hours(*both_ways(rule, now, now + WEEK, LONDON))
    found = changes(Device("tv", rule, hours), now, now + WEEK, LONDON)
    assert [(change.kind, change.at) for change in found] == [("off", first), ("on", last)]


# ---------------------------------------------------------------------- what somebody did by hand


def test_set_by_hand() -> None:
    hand = {"off": True, "by_hand": True}
    manual = {"rule": "manual"}
    until = {"hand_until": utc("00:00", 14)}
    assert told(manual, hours=NEVER, **hand) == []
    assert told(manual, hours=NEVER, **hand, **until) == [("on", "14 00:00")]
    # The end is in the hours of its rule: it stays off duty until those are over.
    assert told(NIGHT, **hand, **until) == [("on", "14 07:00"), ("off", "14 23:00")]
    # What its plug says then, nobody knows.
    assert told(PLUG, **hand, **until) == [("decides", "14 00:00")]
    # It can be seen before that.
    assert told(PLUG, **hand, **until, until_seen=True) == []
    # Without an end, its rule says nothing.
    assert told(NIGHT, **hand) == []


def test_a_wake() -> None:
    night = utc("02:00", 13)
    awake = {"woken": True, "woken_base": True, "held_since": utc("23:00")}
    # For a while: off duty again at the end, without a wait, or when its rule is over before that not at all.
    assert told({**NIGHT, "wait": 5}, night, **awake, woken_until=utc("03:00", 13), wait=5 * MINUTE) == [
        ("off", "13 03:00"),
        ("on", "13 07:00"),
    ]
    assert told(NIGHT, night, **awake, woken_until=utc("08:00", 13)) == [("off", "13 23:00"), ("on", "14 07:00")]
    # Until its rule changes: this night is over for it.
    assert told(NIGHT, night, **awake) == [("off", "13 23:00"), ("on", "14 07:00")]
    # A wake for a while only pauses what was set by hand.
    hand = {"by_hand": True, "woken": True, "woken_base": False, "woken_until": utc("13:00")}
    assert told({"rule": "manual"}, hours=NEVER, **hand) == told(PLUG, **hand) == [("off", "12 13:00")]
    # Its plug may go on and off again in that hour.
    assert told(PLUG, **{**hand, "by_hand": False, "woken_base": True}) == []


def test_planned_once() -> None:
    one = PlannedOff(utc("14:00"), utc("16:00"))
    after = PlannedOff(utc("16:00"), utc("18:00"))
    day = PlannedOff(utc("10:00", 14), utc("12:00", 15))
    # Its end is on the line of its start. Whatever the rule says, the device is off duty in it.
    assert _planned(PLUG, one, day) == [("planned", "12 14:00", "12 16:00"), ("planned", "14 10:00", "15 12:00")]
    assert _planned(PLUG, one, after) == [("planned", "12 14:00", "12 16:00"), ("planned", "12 16:00", "12 18:00")]
    # In the hours of its rule it changes nothing at the start, and its rule is over in it.
    night = PlannedOff(utc("23:30"), utc("09:00", 13))
    assert _planned(NIGHT, night) == [("off", "12 23:00", None), ("on", "13 09:00", None)]
    # One that is going on.
    going = PlannedOff(utc("11:00"), utc("13:00"), True)
    assert _planned(PLUG, going, off=True) == [("decides", "12 13:00", None)]
    assert _planned({"rule": "manual"}, going, off=True, hours=NEVER) == [("on", "12 13:00", None)]


def _planned(rule: dict[str, Any], *planned: PlannedOff, hours: Hours | None = None, **known: Any) -> list:
    hours = hours or Hours(*both_ways(rule, NOON, NOON + WEEK, LONDON))
    device = Device("tv", rule, hours, planned=planned, **known)
    return [
        (c.kind, f"{c.at.astimezone(LONDON):%d %H:%M}", f"{c.until.astimezone(LONDON):%d %H:%M}" if c.until else None)
        for c in changes(device, NOON, NOON + WEEK, LONDON)
    ]


def test_a_pause() -> None:
    held = {"held_since": utc("23:00"), "paused": True}
    night = utc("23:30")
    assert told(NIGHT, night, **held) == []
    until = {"paused_until": utc("01:00", 13)}
    assert told(NIGHT, night, **held, **until) == [("off", "13 01:00"), ("on", "13 07:00")]


# ---------------------------------------------------------------------- the list


def test_one_line_for_the_same_moment_and_never_more_than_fit() -> None:
    def device(key: str, start: str, end: str = "07:00") -> Device:
        return Device(key, {**NIGHT, "start": start, "end": end})

    def listed(devices: list[Device], others: list = (), kinds: Any = KINDS) -> list[dict[str, Any]]:
        return build(devices, others, NOON, NOON + WEEK, LONDON, ([], []), {}, None, kinds)

    found = listed([device("a", "23:00"), device("b", "22:00"), device("c", "23:00")])
    assert [(line["kind"], line["days"], line["devices"]) for line in found] == [
        ("off", 0, ["b"]),
        ("off", 0, ["a", "c"]),
        ("on", 1, ["a", "b", "c"]),
    ]
    many = [device(f"d{n}", f"{13 + n}:00", f"0{n}:30") for n in range(9)]
    loan = [("x", Change(utc("12:30"), "loan"))]
    found = listed(many, loan)
    assert len(found) == MAX_LINES and found[0]["kind"] == "loan"
    # Cut after what somebody may not see is taken out.
    found = listed(many, loan, COMING_FOR_READERS)
    assert len(found) == MAX_LINES and {line["kind"] for line in found} == {"off"}


def test_a_rule_that_cannot_be_read_spoils_nothing() -> None:
    bad = Device(
        "bad", {"rule": "times", "start": "soon", "end": "07:00"}, planned=(PlannedOff(NOON, NOON + 2 * MINUTE),)
    )
    found = build([bad, Device("tv", NIGHT)], [], NOON, NOON + WEEK, LONDON, ([], []), {}, None)
    assert [line["devices"] for line in found] == [["bad"], ["tv"], ["tv"]]


def test_a_big_house_is_quick() -> None:
    devices = [
        Device(f"d{n}", {**NIGHT, "start": f"{n % 24:02}:{n % 60:02}", "wait": n % 7, "days": ["mon", "fri"]})
        for n in range(200)
    ]
    with patch.object(coming, "both_ways", wraps=both_ways) as worked_out:
        began = clock.perf_counter()
        assert len(build(devices, [], NOON, NOON + WEEK, LONDON, ([], []), {}, None)) == MAX_LINES
        # In the executor, and some tenths of a second at most. The limit is wide, for a busy machine.
        assert clock.perf_counter() - began < 5
    assert worked_out.call_count == 120


# ---------------------------------------------------------------------- the whole of it


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


async def _read(house: House, kinds: Any = KINDS) -> list[tuple]:
    answer = await house.od.runtime_data.coming.async_read(kinds)
    return [
        (line["kind"], f"{datetime.fromisoformat(line['at']).astimezone(LONDON):%d %H:%M}") for line in answer["lines"]
    ]


@pytest.mark.parametrize(
    ("rule", "now"),
    [
        (NIGHT, at("20:00")),
        ({**NIGHT, "wait": 15}, at("20:00")),
        ({**NIGHT, "wait": 15}, at("23:05")),
        # Both nights in which the clocks change.
        ({"rule": "times", "start": "01:30", "end": "03:00"}, at("22:00", 28, 3)),
        ({"rule": "times", "start": "01:30", "end": "03:00"}, at("22:00", 24, 10)),
        ({"rule": "times", "start": "00:30", "end": "01:15"}, at("22:00", 24, 10)),
    ],
)
async def test_the_device_does_what_the_list_says(house: House, rule: dict[str, Any], now: datetime) -> None:
    """Not worked out twice in the same way: here Off Duty itself runs through the night."""
    await house.start({TV: rule}, now=now)
    lines = (await house.od.runtime_data.coming.async_read(KINDS))["lines"]
    assert [line["kind"] for line in lines] == ["off", "on"]
    for line in lines:
        moment = datetime.fromisoformat(line["at"])
        await house.to(moment - timedelta(seconds=20))
        assert house.state().off_duty is (line["kind"] == "on")
        await house.to(moment + timedelta(seconds=20))
        assert house.state().off_duty is (line["kind"] == "off")


async def test_what_somebody_does_is_in_it(house: House) -> None:
    manager_of = lambda: house.od.runtime_data  # noqa: E731
    await house.start({TV: NIGHT}, now=at("12:00"))
    dev = device_id(house.hass, TV)
    assert await _read(house) == [("off", "12 23:00"), ("on", "13 07:00")]

    await manager_of().async_plan([dev], utc("14:00"), utc("16:00"))
    assert await _read(house) == [("planned", "12 14:00"), ("off", "12 23:00"), ("on", "13 07:00")]
    await manager_of().async_cancel_plan([dev])

    # A holiday is one line, and not a line for each device as well.
    await manager_of().async_start_holiday([dev], date(2026, 1, 14))
    assert await _read(house) == [("holiday", "15 00:00"), ("on", "15 07:00"), ("off", "15 23:00")]
    await manager_of().async_end_holiday()

    await manager_of().async_pause()
    assert await _read(house) == []
    await manager_of().async_resume()

    await manager_of().async_lend([dev], "Quillonzz", date(2026, 1, 16))
    answer = await manager_of().coming.async_read(KINDS)
    assert [(line["kind"], line["days"]) for line in answer["lines"]] == [("loan", 4)]
    assert "Quillonzz" not in json.dumps(answer)
    assert await _read(house, COMING_FOR_READERS) == []


async def test_a_trial_and_work_on_a_device(house: House) -> None:
    trial = {**NIGHT, "trial_until": at("12:00", 15).isoformat()}
    await house.start({TV: trial, "freezer": {"rule": "must_stay_on"}}, now=at("12:00"))
    # Its rule does nothing, so it does not go off duty at 23:00.
    assert await _read(house) == [("trial", "15 12:00")]
    freezer = [device_id(house.hass, "freezer")]
    await house.od.runtime_data.async_start_maintenance(freezer, utc("14:00"))
    assert await _read(house) == [("watched", "12 14:00"), ("trial", "15 12:00")]
    # It can be back before that, or nobody said when.
    await house.od.runtime_data.async_start_maintenance(freezer, utc("14:00"), until_back=True)
    assert await _read(house) == [("trial", "15 12:00")]


async def test_nothing_for_a_switch_or_a_rule_that_does_not_work(house: House) -> None:
    await house.start({TV: {"rule": "follows", "device": "gone", "join": "or", "second": NIGHT}}, now=at("12:00"))
    assert house.state().problem
    assert await _read(house) == []
    house.state().problem = ""
    house.state().rule = {"rule": "switch"}
    assert await _read(house) == []


async def test_when_to_ask_again(house: House) -> None:
    await house.start({TV: NIGHT}, now=at("12:00"))
    look = house.od.runtime_data.coming.async_read
    assert (await look(KINDS))["again"] == LATEST
    house.freezer.move_to(at("22:50"))
    assert (await look(KINDS))["again"] == 620
    house.freezer.move_to(at("22:59").replace(second=50))
    assert (await look(KINDS))["again"] == SOONEST
    # Tomorrow becomes today.
    house.freezer.move_to(at("23:30"))
    assert (await look(KINDS))["again"] == 1801


async def test_calendars_are_not_asked_for_every_change(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(NOON)
    rota = await _rota(hass)
    rota.add("Nights at Quillonzz", utc("18:00"), utc("20:00"))
    install_fake(hass)
    await add_fake_entry(hass, [TV])
    rule = {"rule": "calendar", "entity": ROTA, "word": "nights"}
    od = await add_off_duty(hass, {device_id(hass, TV): rule})
    await evaluate(hass, od)
    look = od.runtime_data.coming.async_read
    with patch.object(coming, "async_fetch", wraps=coming.async_fetch) as fetch:
        first = await look(KINDS)
        assert [line["kind"] for line in first["lines"]] == ["off", "on"] and first["again"] == LATEST
        assert "Quillonzz" not in json.dumps(first)
        assert await look(KINDS) == first and fetch.call_count == 1
        freezer.tick(CALENDAR_SECONDS + 1)
        rota.fail = True
        # Now nobody knows, so nothing is said, and it is asked again sooner.
        assert await look(KINDS) == {"lines": [], "again": CALENDAR_SECONDS}
        assert await look(KINDS) == {"lines": [], "again": CALENDAR_SECONDS} and fetch.call_count == 2
        rota.fail = False
        freezer.tick(SOONEST + 1)
        assert len((await look(KINDS))["lines"]) == 2 and fetch.call_count == 3
        # One that is unavailable has no events for Home Assistant. That is not the same as a free week.
        hass.states.async_set(ROTA, "unavailable")
        freezer.tick(CALENDAR_SECONDS + 1)
        assert (await look(KINDS))["lines"] == [] and fetch.call_count == 3


async def test_who_may_ask(hass: HomeAssistant, hass_ws_client: Any, hass_owner_user: Any) -> None:
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    install_fake(hass)
    await add_fake_entry(hass, [TV])
    dev = device_id(hass, TV)
    od = await add_off_duty(hass, {dev: PLUG}, readers=[reader.id])
    await evaluate(hass, od)
    back = dt_util.now().date() + timedelta(days=3)
    await od.runtime_data.async_lend([dev], "Quillonzz", back)
    admin = await hass_ws_client(hass)
    answer = await _call(admin, "coming")
    assert [(line["kind"], line["devices"]) for line in answer["result"]["lines"]] == [("loan", [dev])]
    assert set(answer["result"]["lines"][0]) == {"at", "days", "kind", "devices"}
    assert (await _call(await _connect(hass, hass_ws_client, reader), "coming"))["result"]["lines"] == []
    assert (await _call(await _connect(hass, hass_ws_client, other), "coming"))["error"]["code"] == "unauthorized"


def test_every_kind_was_decided_for_readers() -> None:
    """A new kind of line is for administrators until it is added to the list for readers."""
    assert KINDS - COMING_FOR_READERS == {"loan"} and COMING_FOR_READERS < KINDS
    assert NOBODY_KNOWS.at(NOON) is None and NEVER.at(NOON) is False
