"""The what-if clock: which devices would be off duty at another time (what_if.py)."""

from __future__ import annotations

import asyncio
import json
import time as clock
from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_ADMIN
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.off_duty import what_if
from custom_components.off_duty.coming import NEVER, NOBODY_KNOWS, Device, Hours
from custom_components.off_duty.past import BUSY, TOO_SLOW, Deadline, PastError, async_alone
from custom_components.off_duty.planned_off import PlannedOff
from custom_components.off_duty.rules import CalendarEvent, both_ways, hangs_on
from custom_components.off_duty.what_if import FIRST, SECOND, SKIPPED, WHY, Question, answer, moment

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_calendar import ROTA, _rota, remove_the_calendars  # noqa: F401 - a fixture for every test here
from .test_coming import LONDON, MINUTE, NIGHT, NOON, PLUG, House, at, utc
from .test_readers import _call, _connect, _user

TV = "lounge_tv"
MANUAL = {"rule": "manual"}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}


def combined(*conditions: dict, join: str = "and", **more: Any) -> dict:
    return {"rule": "combined", "join": join, "conditions": list(conditions), **more}


def unless(rule: dict, *exceptions: dict) -> dict:
    return {"rule": "unless", "condition": rule, "unless": list(exceptions)}


def ask(then: datetime, *devices: Device, now: datetime = NOON, zone: Any = LONDON, **known: Any) -> dict[str, tuple]:
    """(off, why, hangs on) of each device."""
    found = answer(Question(now, then, zone, devices, **known), Deadline(30))
    assert [one["id"] for one in found] == [device.device_id for device in devices]
    assert all(set(one) == {"id", "off", "why", "hangs_on"} and one["why"] in WHY for one in found)
    return {one["id"]: (one["off"], one["why"], one["hangs_on"]) for one in found}


def said(rule: dict, then: datetime, now: datetime = NOON, known: dict | None = None, **device: Any) -> tuple:
    return ask(then, Device("tv", rule, **device), now=now, **(known or {}))["tv"]


OFF, ON = (True, "rule", []), (False, "rule", [])


# ---------------------------------------------------------------------- what a rule says


def test_what_is_certain() -> None:
    assert said(NIGHT, utc("23:30")) == OFF and said(NIGHT, utc("22:59")) == ON
    # The end is not in it, the start is.
    assert said(NIGHT, utc("23:00")) == OFF and said(NIGHT, utc("07:00", 13)) == ON
    # Up to a year ahead, also when it is off duty now.
    assert said(WINTER, utc("12:00", 31, 3)) == OFF and said(WINTER, utc("12:00", 1, 4)) == ON
    assert said(WINTER, utc("12:00", 1, 11), off=True, held_since=NOON) == OFF


def test_only_what_decides_is_named() -> None:
    both = combined(NIGHT, PLUG)
    assert said(PLUG, utc("23:30")) == (None, "rule", [0])
    # At noon its plug changes nothing.
    assert said(both, utc("23:30")) == (None, "rule", [1]) and said(both, utc("12:00", 13)) == ON
    either = combined(PLUG, NIGHT, join="or")
    assert said(either, utc("23:30")) == OFF and said(either, utc("12:00", 13)) == (None, "rule", [0])
    # An exception, and one that decides nothing because the rule does not hold.
    assert said(unless(NIGHT, PLUG), utc("23:30")) == (None, "rule", [1])
    assert said(unless(NIGHT, PLUG), utc("12:00", 13)) == ON
    assert said(unless(NIGHT, {"rule": "times", "start": "23:00", "end": "01:00"}), utc("23:30")) == ON
    # Two that nobody knows, and one of them behind a condition that is not met.
    group = combined(PLUG, {"join": "and", "conditions": [NIGHT, {**PLUG, "entity": "switch.b"}]}, join="or")
    assert said(group, utc("23:30")) == (None, "rule", [0, 2])
    assert said(group, utc("12:00", 13)) == (None, "rule", [0])


@pytest.mark.parametrize("negate", [False, True])
def test_a_kind_it_never_heard_of_is_not_known(negate: bool) -> None:
    room = {"rule": "a_kind_of_later", "area": "study", **({"negate": True} if negate else {})}
    assert said(room, utc("23:30")) == (None, "rule", [0])
    assert said(combined(NIGHT, room), utc("23:30")) == (None, "rule", [1])
    assert said(combined(NIGHT, room), utc("12:00", 13)) == ON
    assert said(unless(NIGHT, room), utc("23:30")) == (None, "rule", [1])


def test_a_room_depends_on_who_is_in_it() -> None:
    room = {"rule": "room", "room": "study", "minutes": 30}
    assert said(room, utc("23:30")) == (None, "rule", [0])
    # Also when it is empty now: nobody knows who comes in until then.
    assert said(room, utc("12:01"), off=True, held_since=NOON) == (None, "rule", [0])
    # Only while the room decides.
    assert said(combined(NIGHT, room), utc("23:30")) == (None, "rule", [1])
    assert said(combined(NIGHT, room), utc("12:00", 13)) == ON
    assert said(combined(NIGHT, room, join="or"), utc("23:30")) == OFF


def test_an_access_point_depends_on_whether_it_is_there() -> None:
    gone = {"rule": "gone", "device": "ap", "minutes": 10}
    assert said(gone, utc("23:30"), off=True, held_since=NOON) == (None, "rule", [0])
    assert said(combined(NIGHT, gone), utc("23:30")) == (None, "rule", [1])
    assert said(combined(NIGHT, gone), utc("12:00", 13)) == ON


def test_the_wait_of_a_rule() -> None:
    waits = {**NIGHT, "wait": 45}
    assert said(waits, utc("23:30")) == (False, "wait", [])
    assert said(waits, utc("23:45")) == OFF
    # One that is going on keeps the minutes it began with.
    going = {"held_since": utc("23:00"), "wait": 10 * MINUTE}
    assert said(waits, utc("23:09"), utc("23:05"), **going) == (False, "wait", [])
    assert said(waits, utc("23:10"), utc("23:05"), **going) == OFF


def test_days_nobody_can_tell_of() -> None:
    rule = {**NIGHT, "rule": "weeks", "public_holidays": "skip"}
    assert said(rule, utc("23:30"), known={"public": lambda day: False}) == OFF
    assert said(rule, utc("23:30"), known={"public": lambda day: True}) == ON
    assert said(rule, utc("23:30"), known={"public": lambda day: None}) == (None, "rule", [0])


def test_a_calendar() -> None:
    shifts = {"rule": "calendar", "entity": ROTA, "word": "nights"}
    events = [CalendarEvent(utc("18:00"), utc("20:00"), "Nights", False)]
    assert said(shifts, utc("19:00"), known={"planned": {ROTA: events}}) == OFF
    assert said(shifts, utc("21:00"), known={"planned": {ROTA: events}}) == ON
    assert said(shifts, utc("19:00"), known={"planned": {}}) == (None, "rule", [0])


def test_a_rule_that_cannot_be_read_or_does_not_work() -> None:
    assert said({"rule": "times", "start": "soon", "end": "07:00"}, utc("23:30")) == (None, "problem", [])
    assert said(NIGHT, utc("23:30"), hours=NOBODY_KNOWS) == (None, "problem", [])
    # A switch is turned by somebody.
    assert said({"rule": "switch"}, utc("23:30"), hours=NOBODY_KNOWS) == (None, "rule", [0])
    # What somebody planned is certain, whatever its rule is.
    later = PlannedOff(utc("23:00"), utc("23:59"))
    assert said(NIGHT, utc("23:30"), hours=NOBODY_KNOWS, planned=(later,)) == (True, "planned", [])


# ---------------------------------------------------------------------- what somebody did


def test_set_by_hand() -> None:
    hand = {"off": True, "by_hand": True}
    until = {"hand_until": utc("00:00", 14)}
    assert said(PLUG, utc("23:30"), **hand) == (True, "hand", [])
    assert said(PLUG, utc("23:30"), **hand, **until) == (True, "hand", [])
    # From the end on its rule decides.
    assert said(PLUG, utc("00:00", 14), **hand, **until) == (None, "rule", [0])
    assert said(NIGHT, utc("12:00", 14), **hand, **until) == ON
    assert said(MANUAL, utc("12:00", 14), hours=NEVER, **hand, **until) == ON
    assert said(MANUAL, utc("12:00", 14), hours=NEVER) == ON
    # Somebody can see it before that. In the hours of its rule that changes nothing.
    assert said(NIGHT, utc("12:00", 13), **hand, until_seen=True) == (None, "seen", [])
    assert said(NIGHT, utc("23:30"), **hand, until_seen=True) == OFF
    planned = (PlannedOff(utc("14:00"), utc("16:00")),)
    assert said(PLUG, utc("15:00"), **hand, until_seen=True, planned=planned) == (True, "planned", [])


def test_a_holiday() -> None:
    away = {"off": True, "by_hand": True, "holiday": True}
    until = {"hand_until": utc("00:00", 20)}
    assert said(NIGHT, utc("12:00", 19), **away, **until) == (True, "holiday", [])
    assert said(NIGHT, utc("12:00", 20), **away, **until) == ON
    # One that began by itself ends when somebody is home.
    assert said(NIGHT, utc("12:00", 19), **away, until_seen=True) == (None, "holiday", [])


def test_planned_once() -> None:
    planned = {"planned": (PlannedOff(utc("14:00"), utc("16:00")),)}
    assert said(PLUG, utc("15:00"), **planned) == (True, "planned", [])
    assert said(PLUG, utc("16:00"), **planned) == (None, "rule", [0])
    assert said(NIGHT, utc("16:00"), **planned) == ON


def test_a_wake() -> None:
    night = utc("02:00", 13)
    awake = {"woken": True, "woken_base": True, "held_since": utc("23:00")}
    for_a_while = {**awake, "woken_until": utc("04:00", 13)}
    assert said(NIGHT, utc("03:00", 13), night, **for_a_while) == (False, "woken", [])
    assert said(NIGHT, utc("04:00", 13), night, **for_a_while) == OFF
    # Until its rule changes: this night is over for it, the next one is not.
    assert said(NIGHT, utc("05:00", 13), night, **awake) == (False, "woken", [])
    assert said(NIGHT, utc("05:00", 14), night, **awake) == OFF
    # Nobody knows when its plug is on again.
    assert said(PLUG, utc("05:00", 13), night, **awake)[0] is None


def test_paused_and_on_trial() -> None:
    assert said(NIGHT, utc("23:30"), paused=True) == (False, "paused", [])
    # What is on duty without the pause as well is not there because of it.
    assert said(NIGHT, utc("12:00", 13), paused=True) == ON
    until = {"paused": True, "paused_until": utc("00:00", 13)}
    assert said(NIGHT, utc("23:30"), **until) == (False, "paused", [])
    assert said(NIGHT, utc("01:00", 13), **until) == OFF
    assert said(PLUG, utc("23:30"), paused=True) == (False, "paused", [])
    trial = {**NIGHT, "trial_until": utc("12:00", 15).isoformat()}
    assert said(trial, utc("23:30"), hours=NEVER) == (False, "trial", [])


# ---------------------------------------------------------------------- devices that follow another one


def follows(device: str, **more: Any) -> dict:
    return {"rule": "follows", "device": device, **more}


def test_a_device_does_what_the_one_it_follows_does() -> None:
    devices = [
        # Before the ones they follow, on purpose.
        Device("third", follows("second", negate=True)),
        Device("second", follows("first")),
        Device("first", NIGHT),
    ]
    assert ask(utc("23:30"), *devices) == {"third": ON, "second": OFF, "first": OFF}
    assert ask(utc("12:00", 13), *devices) == {"third": OFF, "second": ON, "first": ON}


def test_following_what_nobody_knows() -> None:
    second = Device("second", follows("first"))
    unknown = (None, "rule", [0])
    assert ask(utc("23:30"), second, Device("first", PLUG)) == {"second": unknown, "first": unknown}
    # A device without a rule, or one that must stay on, is not among them.
    assert ask(utc("23:30"), second) == {"second": unknown}
    found = ask(utc("23:30"), Device("second", combined(NIGHT, follows("first"))), Device("first", PLUG))
    assert found["second"] == (None, "rule", [1])
    # What somebody did to the first counts, and a pause does not.
    by_hand = Device("first", PLUG, off=True, by_hand=True)
    assert ask(utc("23:30"), second, by_hand)["second"] == OFF
    assert ask(utc("23:30"), second, Device("first", NIGHT, paused=True))["second"] == OFF


def test_what_it_waits_for_counts_for_its_follower() -> None:
    first = Device("first", {**NIGHT, "wait": 30})
    second = Device("second", {**follows("first"), "wait": 15})
    assert ask(utc("23:31"), first, second) == {"first": OFF, "second": (False, "wait", [])}
    assert ask(utc("23:45"), first, second)["second"] == OFF


def test_devices_that_follow_each_other() -> None:
    """Refused when a rule is saved. Edited storage can have it, and it must not go round for ever."""
    found = ask(utc("23:30"), Device("a", follows("b")), Device("b", follows("a")))
    assert [one[0] for one in found.values()] == [None, None]


def test_the_functions_it_uses() -> None:
    hours = Hours([(utc("13:00"), utc("14:00"))], [(utc("13:00"), utc("15:00")), (utc("18:00"), None)])
    told = {hour: hours.at(utc(f"{hour}:00")) for hour in (12, 13, 14, 15, 18, 20)}
    assert told == {12: False, 13: True, 14: None, 15: False, 18: None, 20: None}
    assert hours.edges() == {utc("13:00"), utc("14:00"), utc("15:00"), utc("18:00")}
    end = NOON + timedelta(days=1)
    ways = both_ways(follows("x"), NOON, end, LONDON, others={"x": hours})
    assert ways == (hours.sure, hours.could)
    other_way = Hours(*both_ways(follows("x", negate=True), NOON, end, LONDON, others={"x": hours}))
    assert [other_way.at(utc(f"{hour}:00")) for hour in told] == [True, False, None, True, None, None]
    assert hangs_on(follows("x"), utc("14:00"), LONDON, others={"x": hours}) == [0]
    assert hangs_on(follows("x"), utc("13:00"), LONDON, others={"x": hours}) == []


# ---------------------------------------------------------------------- the clocks


def test_a_time_that_is_not_there_or_comes_twice() -> None:
    assert moment("2026-01-12T12:00", False, LONDON) == (NOON, None)
    assert moment("2026-07-01T12:00", True, LONDON) == (datetime(2026, 7, 1, 11, tzinfo=UTC), None)
    # From 01:00 to 02:00 on 29 March. Every time between those is the moment of the change.
    change = datetime(2026, 3, 29, 1, 0, tzinfo=UTC)
    assert {moment(f"2026-03-29T01:{minute}", False, LONDON) for minute in ("00", "30", "59")} == {(change, SKIPPED)}
    assert moment("2026-03-29T02:00", False, LONDON) == (change, None)
    # And from 02:00 back to 01:00 on 25 October.
    first, second = (datetime(2026, 10, 25, hour, 30, tzinfo=UTC) for hour in (0, 1))
    assert moment("2026-10-25T01:30", False, LONDON) == (first, FIRST)
    assert moment("2026-10-25T01:30", True, LONDON) == (second, SECOND)
    assert moment("2026-10-25T02:00", True, LONDON) == (datetime(2026, 10, 25, 2, tzinfo=UTC), None)
    # Half an hour, and a whole day that was skipped.
    howe = ZoneInfo("Australia/Lord_Howe")
    assert moment("2026-10-04T02:15", False, howe) == (datetime(2026, 10, 3, 15, 30, tzinfo=UTC), SKIPPED)


def test_a_rule_in_the_hour_that_comes_twice() -> None:
    rule = {"rule": "times", "start": "00:30", "end": "01:45"}
    now = utc("12:00", 24, 10)
    first, second = (moment("2026-10-25T01:50", twice, LONDON)[0] for twice in (False, True))
    judged = {moment_: both_ways(rule, now, moment_ + MINUTE, LONDON)[0] for moment_ in (first, second)}
    for then, spans in judged.items():
        assert said(rule, then, now)[0] is any(low <= then and (high is None or then < high) for low, high in spans)
    skipped = moment("2026-03-29T01:30", False, LONDON)[0]
    assert said({"rule": "times", "start": "01:30", "end": "03:00"}, skipped, utc("12:00", 28, 3)) == OFF


# ---------------------------------------------------------------------- in time


def test_a_big_house_a_year_ahead() -> None:
    devices = [
        Device(f"d{n}", {**NIGHT, "start": f"{n % 24:02}:{n % 60:02}", "wait": n % 7, "days": ["mon", "fri"]})
        for n in range(200)
    ]
    began = clock.monotonic()
    found = answer(Question(NOON, NOON + timedelta(days=366), LONDON, tuple(devices)), Deadline(60))
    assert len(found) == 200 and all(one["off"] is not None for one in found)
    # In a thread. The limit is wide, for a busy machine.
    assert clock.monotonic() - began < what_if.LIMIT


def test_it_gives_up_when_it_takes_too_long() -> None:
    with pytest.raises(PastError) as err:
        answer(Question(NOON, utc("23:30"), LONDON, (Device("tv", NIGHT),)), Deadline(0))
    assert err.value.code == TOO_SLOW


async def test_one_at_a_time(hass: HomeAssistant) -> None:
    hold = asyncio.Event()

    async def prepare() -> Any:
        await hold.wait()
        return lambda: "done"

    job = hass.async_create_task(async_alone(hass, "sim", prepare))
    await asyncio.sleep(0)
    with pytest.raises(PastError) as err:
        await async_alone(hass, "sim", prepare)
    assert err.value.code == BUSY
    hold.set()
    # Another name does not wait for it.
    assert await async_alone(hass, "other", prepare) == "done"
    assert await job == "done" and await async_alone(hass, "sim", prepare) == "done"

    async def fails() -> Any:
        raise OSError

    # Whatever goes wrong, the next one can ask.
    for bad in (fails, lambda: prepare_that_breaks()):
        with pytest.raises(OSError):
            await async_alone(hass, "sim", bad)
    assert await async_alone(hass, "sim", prepare) == "done"


async def prepare_that_breaks() -> Any:
    def breaks() -> None:
        raise OSError

    return breaks


# ---------------------------------------------------------------------- the whole of it


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


async def look(house: House, text: str, key: str = TV) -> tuple:
    found = await what_if.async_answer(house.hass, house.od.runtime_data, text, False)
    one = next(one for one in found["devices"] if one["id"] == device_id(house.hass, key))
    return one["off"], one["why"]


@pytest.mark.parametrize(
    ("rule", "now", "times"),
    [
        ({**NIGHT, "wait": 15}, at("22:30"), ["12T22:59", "12T23:10", "12T23:20", "13T06:55", "13T07:05"]),
        (unless(NIGHT, {"rule": "times", "start": "01:00", "end": "02:00"}), at("22:30"), ["13T00:30", "13T01:30"]),
        (combined(NIGHT, {"rule": "times", "start": "06:00", "end": "23:30"}), at("22:30"), ["12T23:15", "13T03:00"]),
    ],
)
async def test_the_device_does_what_was_said(
    house: House, rule: dict[str, Any], now: datetime, times: list[str]
) -> None:
    """Not worked out twice in the same way: here Off Duty itself runs through the night."""
    await house.start({TV: rule}, now=now)
    answers = [await look(house, f"2026-01-{text}") for text in times]
    assert None not in [off for off, _ in answers]
    for text, (off, _) in zip(times, answers, strict=True):
        await house.to(datetime.fromisoformat(f"2026-01-{text}").replace(tzinfo=LONDON) + timedelta(seconds=20))
        assert house.state().off_duty is off, text


async def test_what_somebody_does_is_in_it(house: House) -> None:
    rules = {TV: NIGHT, "freezer": {"rule": "must_stay_on"}}
    await house.start(rules, now=at("12:00"))
    manager = house.od.runtime_data
    dev = device_id(house.hass, TV)
    found = await what_if.async_answer(house.hass, manager, "2026-01-13T23:30", False)
    # One that must stay on is never off duty, so it is not in the answer.
    assert found["devices"] == [{"id": dev, "off": True, "why": "rule", "hangs_on": []}]
    assert (found["at"], found["days"], found["clocks"]) == ("2026-01-13T23:30:00+00:00", 1, None)

    await manager.async_plan([dev], utc("14:00"), utc("16:00"))
    assert await look(house, "2026-01-12T15:00") == (True, "planned")
    await manager.async_cancel_plan([dev])

    await manager.async_start_holiday([dev], date(2026, 1, 14))
    assert await look(house, "2026-01-14T12:00") == (True, "holiday")
    assert await look(house, "2026-01-15T12:00") == (False, "rule")
    # The same holiday, begun by itself: it ends when somebody is home.
    await manager.async_end_holiday()
    await manager.async_start_holiday([dev], None)
    assert await look(house, "2026-01-14T12:00") == (True, "holiday")
    with patch.object(manager.holiday, "by", "persons"):
        assert await look(house, "2026-01-14T12:00") == (None, "holiday")
    await manager.async_end_holiday()

    await manager.async_pause()
    assert await look(house, "2026-01-12T23:30") == (False, "paused")
    await manager.async_resume()

    await manager.async_lend([dev], "Quillonzz", date(2026, 1, 16))
    lent = await what_if.async_answer(house.hass, manager, "2026-01-14T12:00", False)
    assert lent["devices"][0]["why"] == "hand" and "Quillonzz" not in json.dumps(lent)


async def test_the_sun(house: House) -> None:
    await house.hass.config.async_update(latitude=51.5, longitude=0)
    await house.start({TV: {"rule": "sun_down"}}, now=at("12:00"))
    assert await look(house, "2026-01-12T20:00") == (True, "rule")
    assert await look(house, "2026-06-21T20:00") == (False, "rule")
    # Where the sun does not set every day, nothing is said of it.
    await house.hass.config.async_update(latitude=78.2, longitude=15.6)
    assert await look(house, "2026-06-21T20:00") == (None, "rule")


async def test_which_times_can_be_asked(house: House, hass_ws_client: Any) -> None:
    await house.start({TV: NIGHT}, now=at("12:00"))
    admin = await _user(house.hass, "Sim Admin", GROUP_ID_ADMIN)
    client = await _connect(house.hass, hass_ws_client, admin)

    async def code(text: str) -> str | None:
        got = await _call(client, "what_if", at=text)
        return None if got["success"] else got["error"]["code"]

    assert await code("2026-01-12T11:58") == "what_if_past" and await code("2025-06-01T12:00") == "what_if_past"
    # This minute is now.
    house.freezer.move_to(at("12:00").replace(second=40))
    assert await code("2026-01-12T12:00") is None
    assert await code("2027-01-13T12:00") is None and await code("2027-01-13T12:01") == "what_if_far"
    for bad in ("", "soon", "2026-02-30T12:00", "2026-01-12", "0001-01-01T00:00", "9999-12-31T23:59"):
        assert await code(bad) in ("what_if_time", "what_if_past", "what_if_far"), bad
    assert await code("2026-01-12T12:00:00.0000") == "invalid_format"
    # One that comes twice, and one that went wrong without saying what is in a rule.
    twice = await _call(client, "what_if", at="2026-10-25T01:30", second=True)
    assert (twice["result"]["at"], twice["result"]["clocks"]) == ("2026-10-25T01:30:00+00:00", "second")
    with patch.object(what_if, "answer", side_effect=RuntimeError("SECRET")):
        got = await _call(client, "what_if", at="2026-01-13T12:00")
    assert got["error"]["code"] == "what_if_failed" and "SECRET" not in json.dumps(got)
    with patch.object(what_if, "LIMIT", 0):
        assert await code("2026-01-13T12:00") == "too_slow"
    assert await code("2026-01-13T12:00") is None


async def test_nothing_is_changed(house: House) -> None:
    await house.start({TV: PLUG, "freezer": {**NIGHT, "wait": 5}}, now=at("12:00"))
    before = json.dumps(house.od.runtime_data.snapshot(), sort_keys=True, default=str)
    moves, states = list(house.moves), len(house.hass.states.async_all())
    assert await look(house, "2026-01-12T23:30") == (None, "rule")
    assert json.dumps(house.od.runtime_data.snapshot(), sort_keys=True, default=str) == before
    assert (house.moves, len(house.hass.states.async_all())) == (moves, states)


async def test_a_reader_learns_nothing_private(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    """Every kind of private word there is in a rule, and what comes back is ids and words from a list."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(NOON)
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    rota = await _rota(hass)
    rota.add("Nights at Quillonzz", utc("18:00"), utc("20:00"))
    install_fake(hass)
    await add_fake_entry(hass, [TV, "office_printer", "freezer"])
    dev, printer = device_id(hass, TV), device_id(hass, "office_printer")
    shift = {"rule": "calendar", "entity": ROTA, "word": "quillonzz"}
    template = {"rule": "template", "template": "{{ 'Quillonzz' == 'x' }}"}
    od = await add_off_duty(
        hass,
        {dev: {**shift, "note": "Quillonzz"}, printer: combined(template, shift, join="or")},
        readers=[reader.id],
    )
    await evaluate(hass, od)
    client = await _connect(hass, hass_ws_client, reader)
    got = await _call(client, "what_if", at="2026-01-12T19:00")
    assert got["success"] and "quillonzz" not in json.dumps(got).lower()
    assert set(got["result"]) == {"at", "days", "clocks", "devices"}
    assert got["result"]["devices"] == [
        {"id": dev, "off": True, "why": "rule", "hangs_on": []},
        {"id": printer, "off": True, "why": "rule", "hangs_on": []},
    ]
    later = (await _call(client, "what_if", at="2026-01-12T21:00"))["result"]["devices"]
    assert [(one["off"], one["hangs_on"]) for one in later] == [(False, []), (None, [0])]
    # Nobody knows what a calendar says that cannot be read.
    rota.fail = True
    unread = (await _call(client, "what_if", at="2026-01-12T19:00"))["result"]["devices"]
    assert [(one["off"], one["hangs_on"]) for one in unread] == [(None, [0]), (None, [0, 1])]
    refused = await _call(await _connect(hass, hass_ws_client, other), "what_if", at="2026-01-12T19:00")
    assert refused["error"]["code"] == "unauthorized"
    assert dt_util.utcnow() == NOON
