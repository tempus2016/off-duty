"""Times that do not count every week: in the odd or the even weeks, or so many days on and so many days off."""

from __future__ import annotations

import math
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.past import OFF
from custom_components.off_duty.planned import Device, describe, stretches
from custom_components.off_duty.rules import (
    PowerTrack,
    ahead,
    closed,
    combine,
    conditions,
    day_counts,
    ends_at,
    everything,
    exceptions,
    rule_says_off,
    stored,
    windows,
)
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version
from .test_past import ask, connect, nights, run, times  # noqa: F401 - a fixture
from .test_start_early import House, house  # noqa: F401 - a fixture

LONDON = ZoneInfo("Europe/London")
DAYTIME = {"rule": "weeks", "start": "09:00", "end": "17:00"}
ODD = {**DAYTIME, "weeks": "odd"}
EVEN = {**DAYTIME, "weeks": "even"}
NIGHT = {"rule": "weeks", "start": "22:00", "end": "06:00", "weeks": "odd"}
SHIFT = {**DAYTIME, "cycle": {"on": 14, "off": 14, "from": "2026-12-23"}}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
BROKEN = [
    DAYTIME,
    {**ODD, "cycle": SHIFT["cycle"]},
    {**DAYTIME, "weeks": "third"},
    {**DAYTIME, "weeks": None},
    {**DAYTIME, "weeks": ["odd"]},
    {**DAYTIME, "cycle": None},
    {**DAYTIME, "cycle": 14},
    {**DAYTIME, "cycle": {}},
    {**DAYTIME, "cycle": {"on": 14, "off": 14}},
    *(
        {**DAYTIME, "cycle": {**SHIFT["cycle"], **wrong}}
        for wrong in (
            {"on": 0},
            {"off": 0},
            {"on": -1},
            {"on": 181},
            {"off": 181},
            {"on": 1.5},
            {"on": True},
            {"on": "14"},
            {"on": math.nan},
            {"on": math.inf},
            {"on": None},
            {"from": "2026-02-30"},
            {"from": "2026-12-23T00:00"},
            {"from": "20261223"},
            {"from": "2026-W52-3"},
            {"from": "1999-12-31"},
            {"from": "2100-01-01"},
            {"from": "2026-12-23\n"},
            {"from": 20261223},
            {"from": None},
            {"more": 1},
        )
    ),
]


def at(text: str, zone: ZoneInfo = LONDON, fold: int = 0) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=zone, fold=fold)


def off(rule: dict, text: str, zone: ZoneInfo = LONDON) -> bool:
    """What a rule with only times says on this moment of the clock."""
    now = at(text, zone)
    says = {"entity_state": None, "sun_state": None, "switch_on": False, "local": now, "now": now}
    return combine(rule, [rule_says_off(one, **says, track=PowerTrack()) for one in everything(rule)])[0]


def spans(rule: dict, start: str, end: str, zone: ZoneInfo = LONDON) -> list[tuple[str, str]]:
    found = windows(rule, at(start, zone).astimezone(UTC), at(end, zone).astimezone(UTC), zone)
    assert found is not None and found[1] is False
    return [tuple(moment.astimezone(zone).isoformat()[:16] for moment in span) for span in found[0]]


# ---------------------------------------------------------------------- which days count


def test_odd_and_even_weeks_over_a_year_of_53() -> None:
    """2026 has 53 weeks: the last one ends on 3 January 2027, and week 1 follows. Both are odd."""
    odd = day_counts(conditions(ODD)[0])
    even = day_counts(conditions(EVEN)[0])
    weeks = {
        date(2026, 12, 14): False,  # 51 is odd, but this is asked of the even ones first
        date(2026, 12, 21): True,  # 52
        date(2026, 12, 28): False,  # 53
        date(2027, 1, 4): False,  # 1
        date(2027, 1, 11): True,  # 2
        date(2027, 12, 27): True,  # 52, and week 1 of 2028 after it
        date(2028, 1, 3): False,
        # 2020 and 2032 have 53 weeks as well, 2024 has 52 and is a leap year.
        date(2020, 12, 28): False,
        date(2024, 12, 23): True,
        date(2024, 12, 30): False,
        date(2032, 12, 27): False,
        date(2033, 1, 3): False,
    }
    for monday, is_even in weeks.items():
        for day in range(7):
            assert even(monday + timedelta(days=day)) is is_even, monday
            assert odd(monday + timedelta(days=day)) is not is_even, monday


def test_a_pattern_goes_on_for_ever_and_also_back() -> None:
    counts = day_counts(conditions({**DAYTIME, "cycle": {"on": 2, "off": 3, "from": "2026-12-23"}})[0])
    said = "".join("x" if counts(date(2026, 12, 13) + timedelta(days=day)) else "." for day in range(25))
    # From 13 December: ten days before the first one. 23 December is the eleventh.
    assert said == "xx..." * 5
    assert counts(date(2026, 12, 23)) and counts(date(2026, 12, 24)) and not counts(date(2026, 12, 25))
    # Over the clock changes and 29 February too: days are counted, not hours.
    first = date(2026, 12, 23)
    assert all(counts(first + timedelta(days=5 * n)) for n in range(-400, 800))
    assert not any(counts(first + timedelta(days=5 * n - 1)) for n in range(-400, 800))


def test_the_first_day_is_in_the_future() -> None:
    rule = {**DAYTIME, "cycle": {"on": 7, "off": 14, "from": "2027-02-01"}}
    assert off(rule, "2027-02-01T12:00") and not off(rule, "2027-01-31T12:00")
    # Three weeks before it: a pattern that began long ago.
    assert off(rule, "2027-01-11T12:00") and not off(rule, "2027-01-10T12:00")


# ---------------------------------------------------------------------- the times


def test_only_in_its_own_weeks() -> None:
    assert off(ODD, "2026-12-28T09:00") and not off(ODD, "2026-12-28T17:00")
    assert not off(ODD, "2026-12-21T12:00") and not off(ODD, "2027-01-11T12:00")
    assert off(EVEN, "2026-12-21T12:00") and not off(EVEN, "2026-12-28T12:00")
    assert off(SHIFT, "2026-12-23T12:00") and off(SHIFT, "2027-01-05T12:00")
    assert not off(SHIFT, "2027-01-06T12:00") and not off(SHIFT, "2026-12-22T12:00")
    mondays = {**ODD, "days": ["mon"]}
    assert off(mondays, "2027-01-04T12:00") and not off(mondays, "2027-01-05T12:00")


def test_a_window_over_midnight_has_the_week_of_the_day_it_begins_on() -> None:
    # Sunday night of week 1 runs into Monday of week 2, and still belongs to week 1.
    assert off(NIGHT, "2027-01-10T23:00") and off(NIGHT, "2027-01-11T05:59")
    assert not off(NIGHT, "2027-01-11T06:00") and not off(NIGHT, "2027-01-11T23:00")
    # Sunday night of week 52 runs into week 53, and belongs to week 52.
    assert not off(NIGHT, "2026-12-27T23:00") and not off(NIGHT, "2026-12-28T05:59")
    assert off(NIGHT, "2026-12-28T22:00")
    assert spans(NIGHT, "2026-12-27T12:00", "2026-12-30T12:00") == [
        ("2026-12-28T22:00", "2026-12-29T06:00"),
        ("2026-12-29T22:00", "2026-12-30T06:00"),
    ]
    shift = {**NIGHT, "cycle": {"on": 1, "off": 1, "from": "2026-12-28"}}
    del shift["weeks"]
    assert spans(shift, "2026-12-28T12:00", "2027-01-01T12:00") == [
        ("2026-12-28T22:00", "2026-12-29T06:00"),
        ("2026-12-30T22:00", "2026-12-31T06:00"),
    ]
    # Whole days: from midnight to midnight, or from noon to noon.
    whole = {**ODD, "start": "12:00", "end": "12:00"}
    assert spans(whole, "2026-12-20T00:00", "2027-01-20T00:00")[0] == ("2026-12-20T00:00", "2026-12-21T12:00")
    assert spans(whole, "2026-12-22T00:00", "2027-01-20T00:00") == [
        ("2026-12-28T12:00", "2027-01-11T12:00"),
        ("2027-01-18T12:00", "2027-01-20T00:00"),
    ]


def test_the_clocks_change_in_the_night() -> None:
    # Sunday 28 March 2027 is in week 12, and the night before it began on Saturday of the same week.
    night = {**NIGHT, "weeks": "even"}
    found = windows(night, at("2027-03-27T12:00"), at("2027-03-29T12:00"), LONDON)[0]
    assert [high - low for low, high in found] == [timedelta(hours=7), timedelta(hours=8)]
    # Sunday 31 October 2027 is in week 43: an hour more.
    found = windows(NIGHT, at("2027-10-30T12:00"), at("2027-11-01T12:00"), LONDON)[0]
    assert [high - low for low, high in found] == [timedelta(hours=9), timedelta(hours=8)]
    # A time that is skipped or comes twice does not move a day to another week.
    skipped = {**DAYTIME, "start": "01:30", "end": "03:00", "cycle": {"on": 1, "off": 1, "from": "2027-03-28"}}
    assert spans(skipped, "2027-03-27T00:00", "2027-03-30T00:00") == [("2027-03-28T02:00", "2027-03-28T03:00")]


def test_it_goes_by_the_clock_of_home_assistant() -> None:
    """The same moment is Sunday of week 1 in London, and Monday of week 2 in Auckland."""
    moment = at("2027-01-10T12:00")
    auckland = moment.astimezone(ZoneInfo("Pacific/Auckland"))
    assert auckland.isoformat()[:16] == "2027-01-11T01:00"
    rule = {**ODD, "start": "00:00", "end": "00:00"}
    for local, answer in ((moment, True), (auckland, False)):
        assert (
            rule_says_off(
                conditions(rule)[0],
                entity_state=None,
                sun_state=None,
                switch_on=False,
                local=local,
                now=moment,
                track=PowerTrack(),
            )[0]
            is answer
        )
    zone = ZoneInfo("Pacific/Auckland")
    assert spans(ODD, "2027-01-10T00:00", "2027-01-19T00:00", zone) == [
        ("2027-01-10T09:00", "2027-01-10T17:00"),
        ("2027-01-18T09:00", "2027-01-18T17:00"),
    ]


def test_on_duty_hours_leave_the_other_weeks_off_duty() -> None:
    rule = {**ODD, "on_duty": True, "days": ["mon"]}
    assert not off(rule, "2026-12-28T12:00") and off(rule, "2026-12-28T17:00")
    assert off(rule, "2026-12-21T12:00") and off(rule, "2027-01-11T12:00")
    # From the Monday of week 1 to that of week 3.
    assert spans(rule, "2027-01-04T12:00", "2027-01-18T12:00") == [("2027-01-04T17:00", "2027-01-18T09:00")]
    assert all(off(rule, f"2027-01-{day:02}T{hour:02}:30") is not off({**ODD, "days": ["mon"]}, f"2027-01-{day:02}T{hour:02}:30") for day in range(1, 29) for hour in range(24))  # fmt: skip


def test_as_an_exception_it_is_the_other_way_round() -> None:
    rule = RULE_SCHEMA({"rule": "unless", "condition": PLUG_OFF, "unless": [ODD, SHIFT]})
    assert rule == {"rule": "unless", "condition": PLUG_OFF, "unless": [ODD, SHIFT]}
    assert [one["rule"] for one in exceptions(rule)] == ["times", "times"]
    turned = everything(rule)[1]
    assert turned == {**ODD, "rule": "times", "on_duty": True}
    alone = {"rule": "unless", "condition": {"rule": "times", "start": "00:00", "end": "00:00"}, "unless": [ODD]}
    assert not off(alone, "2026-12-28T12:00") and off(alone, "2026-12-28T18:00") and off(alone, "2026-12-21T12:00")
    # One that is outside the times already is between them again.
    back = everything({**alone, "unless": [{**ODD, "on_duty": True}]})[1]
    assert back == {**ODD, "rule": "times"}
    # And one that cannot be read keeps the device on duty.
    for broken in BROKEN:
        assert not off({**alone, "unless": [broken]}, "2026-12-21T12:00"), broken


# ---------------------------------------------------------------------- how it is kept


@pytest.mark.parametrize("rule", [ODD, EVEN, NIGHT, SHIFT, {**SHIFT, "on_duty": True, "days": ["mon", "fri"]}])
def test_it_is_kept_as_a_kind_of_its_own(rule: dict) -> None:
    assert RULE_SCHEMA(rule) == rule and GROUP_RULE_SCHEMA(rule) == rule
    (condition,) = conditions(rule)
    assert condition == {**rule, "rule": "times"}
    assert closed(condition) == rule and closed(rule) == rule
    more = {"boot_delay": 30, "wait": 5.0, "start_early": 5}
    assert RULE_SCHEMA({**rule, **more}) == {**rule, **more}
    assert closed({**condition, **more}) == {**rule, **more}
    for shape in (
        {**rule, "join": "and", "second": PLUG_OFF},
        {**PLUG_OFF, "join": "or", "second": rule},
        {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"join": "and", "conditions": [rule, PLUG_OFF]}]},
        {"rule": "unless", "condition": rule, "unless": [rule]},
    ):
        assert RULE_SCHEMA(shape) == shape and stored(shape) == shape and GROUP_RULE_SCHEMA(shape) == shape
    # Two that were sent as a list are kept as ever.
    assert RULE_SCHEMA({"rule": "combined", "join": "or", "conditions": [rule, PLUG_OFF]}) == {
        **rule,
        "join": "or",
        "second": PLUG_OFF,
    }


@pytest.mark.parametrize("rule", BROKEN)
def test_what_cannot_be_read_is_refused_and_never_holds(rule: dict) -> None:
    for shape in (
        rule,
        {**PLUG_OFF, "join": "or", "second": rule},
        {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, PLUG_OFF, rule]},
        {"rule": "unless", "condition": rule, "unless": [PLUG_OFF]},
        {"rule": "unless", "condition": PLUG_OFF, "unless": [rule]},
    ):
        for schema in (RULE_SCHEMA, GROUP_RULE_SCHEMA):
            with pytest.raises(vol.Invalid):
                schema(shape)
    # From edited storage. Never as times of every week.
    for kept in (rule, {**rule, "on_duty": True}):
        assert conditions(kept) == [{"rule": "weeks"}]
        assert not any(off(kept, f"2026-12-{day}T{hour}:00") for day in range(14, 32) for hour in (12, 20))
        assert ahead(kept, at("2026-12-28T12:00"), LONDON) is None
        assert describe(kept, {}) == "Off duty its rule says so."


def test_plain_times_have_no_weeks_and_it_is_not_turned_round() -> None:
    for wrong in (
        {**ODD, "rule": "times"},
        {**SHIFT, "rule": "times"},
        {"rule": "not", "condition": ODD},
        {**ODD, "days": []},
        {"rule": "weeks", "weeks": "odd"},
    ):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(wrong)


# ---------------------------------------------------------------------- looking ahead


def test_the_preview_says_when_the_next_one_begins() -> None:
    def next_of(rule: dict, text: str) -> tuple:
        found = ahead(rule, at(text).astimezone(UTC), LONDON)
        assert found["quiet"] == [] and found["days"] == 372
        local = [moment and moment.astimezone(LONDON).isoformat()[:16] for moment in (found["off_at"], found["on_at"])]
        return found["off_now"], *local

    assert next_of(SHIFT, "2026-12-28T12:00") == (True, "2026-12-28T12:00", "2026-12-28T17:00")
    assert next_of(SHIFT, "2027-01-05T18:00") == (False, "2027-01-20T09:00", "2027-01-20T17:00")
    # The even weeks around the new year are 52 and 2: two weeks lie between them.
    assert next_of(EVEN, "2026-12-27T18:00") == (False, "2027-01-11T09:00", "2027-01-11T17:00")
    assert next_of({**EVEN, "days": ["mon"]}, "2026-12-21T18:00")[1] == "2027-01-11T09:00"
    assert next_of({**ODD, "on_duty": True}, "2027-01-10T18:00") == (True, "2027-01-10T18:00", "2027-01-18T09:00")
    # The longest pattern there is.
    long = {**DAYTIME, "cycle": {"on": 1, "off": 180, "from": "2026-12-27"}}
    assert next_of(long, "2026-12-28T12:00")[1] == "2027-06-26T09:00"
    # A Monday that comes by once in 181 weeks, and then not in this year.
    assert next_of({**long, "days": ["mon"]}, "2026-12-28T12:00") == (False, None, None)


def test_the_end_is_known_for_starting_early() -> None:
    now, until = at("2026-12-28T16:50").astimezone(UTC), at("2026-12-28T18:00").astimezone(UTC)
    assert ends_at(SHIFT, now, until, LONDON, [True]) == at("2026-12-28T17:00")
    assert ends_at(EVEN, now, until, LONDON, [False]) is None


def _plan(rule: dict, start: str, end: str) -> list:
    return stretches([Device("dev", "Desk monitor", rule)], at(start), at(end), LONDON, ([], []), {}, {})


def test_the_calendar() -> None:
    found = _plan(ODD, "2026-12-26T00:00", "2027-01-20T00:00")
    days = [one.start.day for one in found]
    # Weeks 53 and 1 follow each other, then week 3.
    assert days == [28, 29, 30, 31, *range(1, 11), 18, 19]
    assert found[0].description == "Off duty between 09:00 and 17:00 in odd weeks."
    (found,) = _plan({**SHIFT, "days": ["wed"]}, "2026-12-23T00:00", "2026-12-24T00:00")
    assert found.description == (
        "Off duty between 09:00 and 17:00 on Wed, 14 days on and 14 days off from 23 Dec 2026."
    )
    # The stretch around the hours on duty is longer than a week: it has its real start and end.
    rule = {**ODD, "on_duty": True, "days": ["mon"]}
    (found,) = _plan(rule, "2027-01-12T00:00", "2027-01-13T00:00")
    assert (found.start, found.end) == (at("2027-01-04T17:00"), at("2027-01-18T09:00"))
    long = {**DAYTIME, "on_duty": True, "cycle": {"on": 1, "off": 180, "from": "2027-01-01"}}
    (found,) = _plan(long, "2027-04-01T00:00", "2027-04-02T00:00")
    assert (found.start, found.end) == (at("2027-01-01T17:00"), at("2027-07-01T09:00"))


async def test_the_next_event_can_be_months_away(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(at("2026-12-28T12:00"))
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    rule = {**DAYTIME, "cycle": {"on": 1, "off": 99, "from": "2026-12-27"}}
    await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get("calendar.off_duty").attributes["start_time"] == "2027-04-06 09:00:00"


# ---------------------------------------------------------------------- the device


async def test_a_device_goes_off_duty_in_its_own_week_only(house: House) -> None:  # noqa: F811
    # Friday 9 January 2026 is in week 2, Monday the 12th in week 3.
    rule = {**NIGHT, "start_early": 5}
    await house.start({"lounge_tv": rule}, at("2026-01-11T21:59"))
    await house.to(at("2026-01-11T22:05"))
    assert not house.state().off_duty and house.tv.state is ConfigEntryState.LOADED
    house.freezer.move_to(at("2026-01-12T21:59"))
    await house.look()
    await house.to(at("2026-01-12T22:01"))
    assert house.state().off_duty and house.tv.state is ConfigEntryState.NOT_LOADED
    assert house.state().reason == "Between 22:00 and 06:00"
    # Its end is known, so its integration starts five minutes before it.
    house.freezer.move_to(at("2026-01-13T05:53"))
    await house.look()
    assert house.tv.state is ConfigEntryState.NOT_LOADED
    await house.to(at("2026-01-13T05:56"))
    assert house.tv.state is ConfigEntryState.LOADED


async def test_a_rule_for_a_label(hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any) -> None:  # noqa: F811
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(at("2026-12-28T12:00"))
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(device_id(hass, "lounge_tv"), labels={label})
    od = await add_off_duty(hass, {})
    client = await connect()

    async def give(rule: dict) -> dict:
        await client.send_json_auto_id({"type": "off_duty/group/set", "label": label, "rule": rule})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        await evaluate(hass, od)
        return answer

    assert not (await give(DAYTIME))["success"]
    assert (await give(EVEN))["success"]
    assert tv.state is ConfigEntryState.LOADED
    assert (await give(SHIFT))["success"]
    assert od.options["groups"] == [{"label": label, **SHIFT}]
    assert tv.state is ConfigEntryState.NOT_LOADED


async def test_the_preview_and_the_question_why_not(house: House, connect: Any) -> None:  # noqa: F811
    await house.start({"lounge_tv": {**EVEN, "days": ["mon", "tue"]}}, at("2026-01-12T12:00"))
    client = await connect()

    async def asked(kind: str, **more: Any) -> dict:
        await client.send_json_auto_id({"type": f"off_duty/{kind}", **more})
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]

    shown = await asked("preview", rule=EVEN)
    assert shown["off_at"] == "2026-01-19T09:00:00+00:00" and shown["off_days"] == 7
    dev = device_id(house.hass, "lounge_tv")
    said = WhyNot(house.hass, dev).answer(house.od.runtime_data)["items"][0]["conditions"][0]
    assert (said["how"], said["off"], said["rule"]["rule"]) == ("answered", False, "times")
    assert said["next"] == {"at": "2026-01-19T09:00:00+00:00", "days": 7}


# ---------------------------------------------------------------------- the past


def test_the_past_and_no_better_times() -> None:
    """The nights of week 51 only: 14 to 20 December 2026."""
    rule = {"rule": "weeks", "start": "23:00", "end": "07:00", "weeks": "odd"}
    question = ask({**rule, "rule": "times"})
    answer = run(question, own=nights("23:41", "06:58"))
    assert [start for start, _ in times(answer, "rule", OFF)] == [f"{day} 23:00" for day in range(14, 21)]
    # Other times would be looked for in every week, and drop the pattern.
    assert answer["better"] is None
    assert run(ask({"rule": "times", "start": "23:00", "end": "07:00"}), own=nights("23:41", "06:58"))["better"]


# ---------------------------------------------------------------------- what is said about it


async def test_what_is_said(hass: HomeAssistant) -> None:
    (condition,) = conditions(SHIFT)
    assert await why(hass, [condition], None) == "between 09:00 and 17:00"
    assert await why(hass, conditions({**ODD, "on_duty": True}), None) == "outside 09:00 to 17:00"
    # Nothing in it names somebody.
    assert for_reader({"devices": [{"id": "a", "rule": SHIFT}]})["devices"][0]["rule"] == SHIFT
    assert for_reader({"devices": [{"id": "a", "rule": ODD}]})["devices"][0]["rule"] == ODD
    alias = Aliases(hass)
    assert redacted_rule(SHIFT, alias) == SHIFT and redacted_rule(ODD, alias) == ODD
    private = {**DAYTIME, "weeks": "Grandma's", "cycle": {"on": "Grandma's", "off": 1, "from": "To Grandma", "x": "y"}}
    assert "Grandma" not in str(redacted_rule(private, alias))
    assert redacted_rule({**DAYTIME, "cycle": "Grandma"}, alias)["cycle"] == "(str)"


@pytest.mark.parametrize(
    ("fields", "kept"),
    [
        ({"weeks": "odd"}, {"weeks": "odd"}),
        (
            {"cycle_on": 14.0, "cycle_off": 7.0, "cycle_from": "2026-12-23"},
            {"cycle": {"on": 14, "off": 7, "from": "2026-12-23"}},
        ),
        ({"cycle_on": 14.0}, {"cycle_on": "cycle"}),
        ({"cycle_from": "2026-12-23"}, {"cycle_on": "cycle"}),
        ({"cycle_on": 1.5, "cycle_off": 7.0, "cycle_from": "2026-12-23"}, {"cycle_on": "cycle"}),
        (
            {"weeks": "even", "cycle_on": 14.0, "cycle_off": 7.0, "cycle_from": "2026-12-23"},
            {"weeks": "weeks_mix"},
        ),
    ],
)
async def test_the_options_flow(hass: HomeAssistant, fields: dict, kept: dict) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["desk"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "desk")
    configure = hass.config_entries.options.async_configure
    flow = (await hass.config_entries.options.async_init(entry.entry_id))["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    await configure(flow, {"device": dev, "rule": "times"})
    hours = {"start_time": "09:00:00", "end_time": "17:00:00", "days": ["mon"], "start_early": 5.0}
    result = await configure(flow, {**hours, **fields})
    if result["type"] is FlowResultType.FORM:
        assert result["errors"] == kept
        return
    rule = {**DAYTIME, "days": ["mon"], **kept, "start_early": 5}
    assert entry.options["devices"][dev] == rule
    assert RULE_SCHEMA(rule) == rule


# ---------------------------------------------------------------------- an older Off Duty


def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path) -> None:
    """1.0.1 has no weeks. It must not take the times for those of every week."""
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict, now: datetime) -> bool:
        said = [
            old.rule_says_off(
                one,
                entity_state="on",
                sun_state=None,
                switch_on=False,
                local=now,
                now=now,
                track=old.PowerTrack(),
            )
            for one in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    group = {"join": "and", "conditions": [ODD, SHIFT]}
    for day in range(28):
        for hour in (3, 12, 20):
            now = at("2026-12-20T00:00") + timedelta(days=day, hours=hour)
            for rule in (
                ODD,
                EVEN,
                SHIFT,
                {**ODD, "on_duty": True},
                {**ODD, "join": "or", "second": PLUG_OFF},
                {**PLUG_OFF, "join": "or", "second": SHIFT},
                {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, group]},
                {"rule": "unless", "condition": ODD, "unless": [PLUG_OFF]},
            ):
                assert answer(rule, now) is False, (rule, now)
    # What the kind of its own is for: with one more key on the times, the wrong week would count.
    assert not off(ODD, "2026-12-21T12:00") and answer({**ODD, "rule": "times"}, at("2026-12-21T12:00"))
