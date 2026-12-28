"""Times that treat a public holiday in their own way, and where those days come from. Not holiday mode."""

from __future__ import annotations

from collections.abc import Iterable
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
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.diagnostics import Aliases, _settings, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.past import OFF, UNKNOWN
from custom_components.off_duty.planned import NOT_KNOWN, Device, describe, stretches
from custom_components.off_duty.public_holidays import AHEAD, BACK, days_of, sensor_says
from custom_components.off_duty.rules import (
    CalendarEvent,
    PowerTrack,
    ahead,
    closed,
    combine,
    conditions,
    ends_at,
    everything,
    rule_says_off,
    windows,
)
from custom_components.off_duty.timeline import hours
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_calendar import ROTA, _rota, remove_the_calendars, settle  # noqa: F401 - a fixture
from .test_is_not import _version
from .test_past import ask, connect, nights, run, times  # noqa: F401 - a fixture

LONDON = ZoneInfo("Europe/London")
WEEK = ["mon", "tue", "wed", "thu", "fri"]
SENSOR = "binary_sensor.workday_sensor"
OFFICE = {"rule": "weeks", "start": "08:00", "end": "17:00", "days": WEEK, "on_duty": True, "public_holidays": "skip"}
NIGHT = {"rule": "weeks", "start": "22:00", "end": "06:00", "public_holidays": "skip"}
SUNDAYS = {"rule": "weeks", "start": "09:00", "end": "17:00", "days": ["sun"], "public_holidays": "sunday"}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
# Christmas Day 2026 is a Friday, Boxing Day a Saturday (its day off is Monday the 28th), New Year's Day a Friday.
DAYS = frozenset(date.fromisoformat(day) for day in ("2026-12-25", "2026-12-26", "2026-12-28", "2027-01-01"))
WORKDAY = {"workdays": WEEK, "excludes": ["sat", "sun", "holiday"], "days_offset": 0}


def public(day: date) -> bool:
    return day in DAYS


def only(*known: str):
    """What a sensor knows: these days, and nothing of any other."""
    days = {date.fromisoformat(day) for day in known}
    return lambda day: day in DAYS if day in days else None


def at(text: str, zone: ZoneInfo = LONDON) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=zone)


def said(rule: dict, text: str, days: Any = public, zone: ZoneInfo = LONDON) -> tuple[bool, str]:
    now = at(text, zone)
    about = {"entity_state": None, "sun_state": None, "switch_on": False, "local": now, "now": now, "public": days}
    return combine(rule, [rule_says_off(one, **about, track=PowerTrack()) for one in everything(rule)])


def off(rule: dict, text: str, days: Any = public, zone: ZoneInfo = LONDON) -> bool:
    return said(rule, text, days, zone)[0]


# ---------------------------------------------------------------------- the rule


def test_a_public_holiday_is_no_working_day() -> None:
    assert not off(OFFICE, "2026-12-24T12:00") and said(OFFICE, "2026-12-24T18:00") == (True, "Outside 08:00 to 17:00")
    assert said(OFFICE, "2026-12-25T12:00") == (True, "Public holiday")
    # Before and after the hours it would have had, the hours are why.
    assert said(OFFICE, "2026-12-25T07:00") == said(OFFICE, "2026-12-25T18:00") == (True, "Outside 08:00 to 17:00")
    assert said(OFFICE, "2026-12-28T12:00") == (True, "Public holiday") and not off(OFFICE, "2026-12-29T12:00")
    # Not one of its days anyway.
    assert said(OFFICE, "2026-12-26T12:00") == (True, "Outside 08:00 to 17:00")
    # Without anybody who knows, and for a day nobody knows of, it is an ordinary day.
    assert not off(OFFICE, "2026-12-25T12:00", None) and not off(OFFICE, "2026-12-25T12:00", only("2026-12-24"))


def test_as_a_sunday() -> None:
    assert off(SUNDAYS, "2026-12-27T12:00") and off(SUNDAYS, "2026-12-25T12:00") and off(SUNDAYS, "2026-12-28T12:00")
    assert not off(SUNDAYS, "2026-12-29T12:00") and not off(SUNDAYS, "2026-12-25T12:00", None)
    # A holiday on a Saturday is a Sunday, and no Saturday any more.
    saturdays = {**SUNDAYS, "days": ["sat"]}
    assert not off(saturdays, "2026-12-26T12:00") and off(saturdays, "2027-01-02T12:00")
    # Every day has Sundays in it.
    every = {key: value for key, value in SUNDAYS.items() if key != "days"}
    assert off(every, "2026-12-25T12:00") and off(every, "2026-12-29T12:00")
    # Monday to Friday has none: then the two ways are the same.
    assert off({**OFFICE, "public_holidays": "sunday"}, "2026-12-25T12:00")


def test_a_night_belongs_to_the_day_it_begins_on() -> None:
    # Christmas Eve is ordinary: its night runs into Christmas Day.
    assert off(NIGHT, "2026-12-24T23:00") and off(NIGHT, "2026-12-25T05:59") and not off(NIGHT, "2026-12-25T06:00")
    # That of Christmas Day is not there, nor that of the 26th. The one of Sunday the 27th runs into the 28th.
    assert not off(NIGHT, "2026-12-25T23:00") and not off(NIGHT, "2026-12-26T03:00")
    assert not off(NIGHT, "2026-12-27T03:00") and off(NIGHT, "2026-12-27T23:00") and off(NIGHT, "2026-12-28T03:00")
    assert not off(NIGHT, "2026-12-28T23:00") and not off(NIGHT, "2026-12-29T03:00")


def test_beside_weeks_and_patterns() -> None:
    # Week 53 is odd: its Monday is a public holiday, and a Sunday in the same week.
    odd = {**SUNDAYS, "weeks": "odd"}
    assert off(odd, "2026-12-28T12:00") and off(odd, "2027-01-01T12:00")
    # Christmas Day is in week 52.
    assert not off(odd, "2026-12-25T12:00") and off({**SUNDAYS, "weeks": "even"}, "2026-12-25T12:00")
    shift = {**SUNDAYS, "cycle": {"on": 2, "off": 2, "from": "2026-12-25"}}
    assert off(shift, "2026-12-25T12:00") and off(shift, "2026-12-26T12:00") and not off(shift, "2026-12-28T12:00")
    assert not off({**shift, "public_holidays": "skip", "days": ["fri"]}, "2026-12-25T12:00")


def test_as_an_exception_and_with_others() -> None:
    always = {"rule": "times", "start": "00:00", "end": "00:00"}
    # Never during office hours, but a public holiday has none.
    besides = {key: value for key, value in OFFICE.items() if key != "on_duty"}
    rule = RULE_SCHEMA({"rule": "unless", "condition": always, "unless": [besides]})
    assert not off(rule, "2026-12-24T12:00") and off(rule, "2026-12-25T12:00")
    # The exception is no part of the reason.
    assert said(rule, "2026-12-25T12:00")[1] == "Between 00:00 and 00:00"
    both = RULE_SCHEMA({**OFFICE, "join": "and", "second": {**NIGHT, "public_holidays": "sunday"}})
    assert off(both, "2026-12-25T23:00") and not off(both, "2026-12-25T12:00")


@pytest.mark.parametrize("rule", [OFFICE, NIGHT, SUNDAYS, {**SUNDAYS, "weeks": "odd"}])
def test_it_is_kept_as_a_kind_of_its_own(rule: dict) -> None:
    assert RULE_SCHEMA(rule) == rule and GROUP_RULE_SCHEMA(rule) == rule
    (condition,) = conditions(rule)
    assert condition == {**rule, "rule": "times"} and closed(condition) == rule
    for wrong in ({**rule, "rule": "times"}, {"rule": "not", "condition": rule}, {**rule, "public_holidays": "monday"}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(wrong)
    # From edited storage: never as times of every week.
    assert conditions({**rule, "public_holidays": None}) == [{"rule": "weeks"}]
    assert not off({**rule, "public_holidays": True}, "2026-12-29T03:00")


# ---------------------------------------------------------------------- looking ahead


def spans(rule: dict, start: str, end: str, days: Any = public, zone: ZoneInfo = LONDON) -> list[tuple[str, str]]:
    found = windows(rule, at(start, zone).astimezone(UTC), at(end, zone).astimezone(UTC), zone, public=days)
    assert found is not None and found[1] is False
    return [tuple(moment.astimezone(zone).isoformat()[:16] for moment in span) for span in found[0]]


def test_the_stretches() -> None:
    # Christmas, its weekend and the Monday after it are one stretch.
    assert spans(OFFICE, "2026-12-24T12:00", "2026-12-30T12:00") == [
        ("2026-12-24T17:00", "2026-12-29T08:00"),
        ("2026-12-29T17:00", "2026-12-30T08:00"),
    ]
    assert spans(OFFICE, "2026-12-24T12:00", "2026-12-26T12:00", only("2026-12-24"))[0][1] == "2026-12-25T08:00"


@pytest.mark.parametrize(
    ("zone", "day", "ends"),
    [
        # Good Friday 2027, two nights before the clocks go forward in London, and a night in which they do.
        ("Europe/London", "2027-03-27", ["2027-03-27T06:00", "2027-03-29T06:00"]),
        ("America/New_York", "2027-11-06", ["2027-11-06T06:00", "2027-11-08T06:00"]),
        ("Asia/Kathmandu", "2027-11-06", ["2027-11-06T06:00", "2027-11-08T06:00"]),
        ("Pacific/Auckland", "2027-04-03", ["2027-04-03T06:00", "2027-04-05T06:00"]),
    ],
)
def test_the_clocks_and_other_time_zones(zone: str, day: str, ends: list[str]) -> None:
    """The day after the holiday is the one the clocks change on. A day is one where Home Assistant is."""
    where, holiday = ZoneInfo(zone), date.fromisoformat(day)
    before, after = holiday - timedelta(days=1), holiday + timedelta(days=2)
    found = spans(NIGHT, f"{before}T12:00", f"{after}T12:00", lambda one: one == holiday, where)
    assert [end for _, end in found] == ends
    for start, end in found:
        moment = at(start, where).astimezone(UTC)
        while moment < at(end, where).astimezone(UTC):
            local = moment.astimezone(where)
            says = {"entity_state": None, "sun_state": None, "switch_on": False, "local": local, "now": moment}
            assert rule_says_off(conditions(NIGHT)[0], **says, track=PowerTrack(), public=lambda one: one == holiday)[
                0
            ], local
            moment += timedelta(minutes=30)


def _ahead(rule: dict, text: str, days: Any) -> dict:
    return ahead(rule, at(text).astimezone(UTC), LONDON, public=days)


def _local(moment: datetime | None) -> str | None:
    return moment and moment.astimezone(LONDON).isoformat()[:16]


def test_the_preview_with_a_calendar() -> None:
    found = _ahead(OFFICE, "2026-12-24T12:00", public)
    assert (_local(found["off_at"]), _local(found["on_at"])) == ("2026-12-24T17:00", "2026-12-29T08:00")
    assert (found["off_how"], found["on_how"], found["unknown"]) == ("exact", "exact", [])
    # No list of quiet days: no two weeks have to be the same.
    assert found["days"] == 372 and found["quiet"] == []


def test_the_preview_with_a_sensor_says_what_it_does_not_know() -> None:
    today = only("2026-12-23", "2026-12-24")
    found = _ahead(OFFICE, "2026-12-24T12:00", today)
    assert (_local(found["off_at"]), found["off_how"]) == ("2026-12-24T17:00", "exact")
    # The next working day, unless that is a public holiday.
    assert (_local(found["on_at"]), found["on_how"]) == ("2026-12-25T08:00", "earliest")
    assert found["unknown"] == ["public_holidays"]
    # Off duty on Sunday for sure, and sooner on a public holiday.
    found = _ahead(SUNDAYS, "2026-12-24T18:00", today)
    assert (_local(found["off_at"]), found["off_how"]) == ("2026-12-27T09:00", "sooner")
    # Tonight for certain, because today is known. Its end belongs to today as well.
    found = _ahead(NIGHT, "2026-12-24T12:00", today)
    assert (_local(found["off_at"]), found["off_how"]) == ("2026-12-24T22:00", "exact")
    assert (_local(found["on_at"]), found["on_how"]) == ("2026-12-25T06:00", "exact")
    # Tomorrow night only if tomorrow is an ordinary day.
    found = _ahead(NIGHT, "2026-12-25T07:00", only("2026-12-24"))
    assert (_local(found["off_at"]), found["off_how"]) == ("2026-12-25T22:00", "earliest")
    # A rule in which it makes no difference is known.
    everyday = {**SUNDAYS, "days": ["sun", *WEEK, "sat"]}
    assert _ahead(everyday, "2026-12-24T18:00", today)["unknown"] == []
    # Nor without a setting: every day is an ordinary one then.
    assert _ahead(OFFICE, "2026-12-24T12:00", None)["unknown"] == []


def test_the_preview_is_quick() -> None:
    import time

    began = time.perf_counter()
    _ahead({**OFFICE, "join": "or", "second": NIGHT}, "2026-12-24T12:00", only("2026-12-24"))
    assert time.perf_counter() - began < 1


def test_the_end_for_an_early_start() -> None:
    now, until = at("2026-12-28T07:40").astimezone(UTC), at("2026-12-28T09:00").astimezone(UTC)
    assert ends_at(OFFICE, now, until, LONDON, [True], public=public) is None
    assert ends_at(OFFICE, now, until, LONDON, [True]) == at("2026-12-28T08:00")


def _plan(rule: dict, start: str, end: str, days: Any) -> list:
    device = Device("dev", "Office printer", rule)
    return stretches([device], at(start), at(end), LONDON, ([], []), {}, {}, days)


def test_the_calendar_and_the_timeline_say_what_is_not_known() -> None:
    (found,) = _plan(OFFICE, "2026-12-26T00:00", "2026-12-27T00:00", public)
    assert (found.start, found.end) == (at("2026-12-24T17:00"), at("2026-12-29T08:00"))
    words = "Off duty outside 08:00 to 17:00 on Mon, Tue, Wed, Thu, Fri, not on public holidays."
    assert found.description == words
    (found,) = _plan(OFFICE, "2026-12-26T00:00", "2026-12-27T00:00", only("2026-12-26"))
    assert found.start == at("2026-12-25T17:00") and found.description == f"{words} {NOT_KNOWN}"
    assert describe(SUNDAYS, {}).endswith("on Sun, public holidays as a Sunday.")
    # Without the setting there is nothing to wait for.
    assert _plan(OFFICE, "2026-12-26T00:00", "2026-12-27T00:00", None)[0].description == words

    def bar(rule: dict, days: Any) -> dict:
        ends = at("2026-12-24T00:00").timestamp(), at("2026-12-26T00:00").timestamp()
        return hours(rule, *ends, LONDON, ([], []), days)

    assert "guess" not in bar(OFFICE, public) and "guess" not in bar(OFFICE, None)
    assert bar(OFFICE, only("2026-12-24"))["guess"] is True
    assert "guess" not in bar({"rule": "times", "start": "08:00", "end": "17:00"}, only("2026-12-24"))


def test_the_past() -> None:
    """The nights of 14 to 23 December, as the clock had them, with a public holiday on the 18th."""
    holiday = date(2026, 12, 18)
    rule = {"rule": "weeks", "start": "23:00", "end": "07:00", "public_holidays": "skip"}
    question = ask({**rule, "rule": "times"})
    question.public = lambda day: day == holiday
    answer = run(question, own=nights("23:41", "06:58"))
    begun = [start for start, _ in times(answer, "rule", OFF)]
    assert "17 23:00" in begun and "18 23:00" not in begun and "19 23:00" in begun
    # Other times would be looked for on every day.
    assert answer["better"] is None
    # A sensor that is there since the 20th: before that day, nobody knows about the nights.
    question.public = lambda day: False if day >= date(2026, 12, 20) else None
    answer = run(question, own=nights("23:41", "06:58"))
    assert [start for start, _ in times(answer, "rule", OFF)][0] == "20 23:00"
    assert "18 23:00" in [start for start, _ in times(answer, "rule", UNKNOWN)]


# ---------------------------------------------------------------------- which days


def _event(start: str, end: str, all_day: bool = False, zone: ZoneInfo = LONDON) -> CalendarEvent:
    return CalendarEvent(at(start, zone).astimezone(UTC), at(end, zone).astimezone(UTC), "Any name", all_day)


@pytest.fixture
async def london(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")


@pytest.mark.parametrize(
    ("event", "days"),
    [
        (_event("2026-12-25T00:00", "2026-12-26T00:00", True), ["2026-12-25"]),
        (_event("2026-12-25T00:00", "2026-12-27T00:00", True), ["2026-12-25", "2026-12-26"]),
        # Some calendars end a day on itself.
        (_event("2026-12-25T00:00", "2026-12-25T00:00", True), ["2026-12-25"]),
        # The day with 23 hours, and the one with 25.
        (_event("2027-03-28T00:00", "2027-03-29T00:00", True), ["2027-03-28"]),
        (_event("2026-10-25T00:00", "2026-10-26T00:00", True), ["2026-10-25"]),
        # With hours: at least half of the day.
        (_event("2026-12-25T00:00", "2026-12-25T23:59"), ["2026-12-25"]),
        (_event("2026-12-25T12:00", "2026-12-26T00:00"), ["2026-12-25"]),
        (_event("2026-12-25T12:01", "2026-12-26T00:00"), []),
        (_event("2026-12-25T10:00", "2026-12-25T11:00"), []),
        # A whole day of UTC, in a summer an hour ahead of it.
        (CalendarEvent(datetime(2027, 8, 30, tzinfo=UTC), datetime(2027, 8, 31, tzinfo=UTC), "x"), ["2027-08-30"]),
        # Never outside the days that are asked, however long it is.
        (_event("2000-01-01T00:00", "2099-01-01T00:00", True), None),
    ],
)
async def test_the_days_an_event_takes_up(london: None, event: CalendarEvent, days: list[str] | None) -> None:
    first, last = date(2026, 10, 1), date(2027, 9, 30)
    found = days_of([event], first, last)
    if days is None:
        assert len(found) == (last - first).days + 1
        return
    assert sorted(day.isoformat() for day in found) == days


def test_what_a_workday_sensor_says() -> None:
    friday, saturday = date(2026, 12, 25), date(2026, 12, 26)
    assert sensor_says("off", WORKDAY, friday) is True and sensor_says("on", WORKDAY, friday) is False
    # At the weekend it is off anyway: nobody can tell, so it is an ordinary Saturday.
    assert sensor_says("off", WORKDAY, saturday) is False
    for state in ("unavailable", "unknown", ""):
        assert sensor_says(state, WORKDAY, friday) is None
    for wrong in ({"days_offset": 1}, {"excludes": ["sat", "sun"]}, {"excludes": None}, {"workdays": "mon"}):
        assert sensor_says("off", {**WORKDAY, **wrong}, friday) is None
    assert sensor_says("off", {}, friday) is None


# ---------------------------------------------------------------------- the device


async def _office(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, now: str, source: str, rule: dict = OFFICE, **options: Any
):
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(at(now))
    install_fake(hass)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {dev: rule}, public_holidays_from=source, **options)
    await settle(hass, od)
    return printer, od, od.runtime_data.devices[dev]


def _sensor(hass: HomeAssistant, state: str | None, **more: Any) -> None:
    er.async_get(hass).async_get_or_create("binary_sensor", "workday", "one", suggested_object_id="workday_sensor")
    if state is None:
        hass.states.async_remove(SENSOR)
    else:
        hass.states.async_set(SENSOR, state, {**WORKDAY, **more})


async def _to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, texts: str | Iterable[str]) -> None:
    for text in [texts] if isinstance(texts, str) else texts:
        freezer.move_to(at(text))
        await settle(hass, od)


async def test_with_a_calendar(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    rota = await _rota(hass)
    rota.add("Whatever it is called", date(2026, 12, 25), date(2026, 12, 26))
    printer, od, state = await _office(hass, freezer, "2026-12-24T12:00", ROTA)
    assert printer.state is ConfigEntryState.LOADED and not state.health
    await _to(hass, freezer, od, "2026-12-24T17:01")
    assert printer.state is ConfigEntryState.NOT_LOADED and state.reason == "Outside 08:00 to 17:00"
    since = state.since
    await _to(hass, freezer, od, "2026-12-25T09:00")
    assert state.off_duty and state.reason == "Public holiday" and state.since == since
    # Another reason is no other stretch: one line in the log.
    assert [line["action"] for line in od.runtime_data.log].count("off_duty") == 1
    shown = od.runtime_data.public_holidays.snapshot()
    assert shown == {
        "from": ROTA,
        "ahead": True,
        "today": True,
        "yesterday": False,
        "next": None,
        "waiting": False,
    }
    # Boxing Day in lieu is added on the day itself: a change of the calendar is seen at once.
    rota.add("In lieu", date(2026, 12, 28), date(2026, 12, 29))
    await _to(hass, freezer, od, "2026-12-28T09:00")
    assert state.off_duty and state.reason == "Public holiday"
    await _to(hass, freezer, od, "2026-12-29T08:01")
    assert not state.off_duty


async def test_a_calendar_that_does_not_answer(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    rota = await _rota(hass)
    rota.add("Christmas", date(2026, 12, 25), date(2026, 12, 29))
    _, od, state = await _office(hass, freezer, "2026-12-24T18:00", ROTA)
    rota.fail = True
    # What it said stands for 25 hours.
    await _to(hass, freezer, od, "2026-12-25T12:00")
    assert state.off_duty and not state.health
    # After that every day is an ordinary one, and the rule is pointed out.
    await _to(hass, freezer, od, "2026-12-28T12:00")
    await _to(hass, freezer, od, "2026-12-28T12:06")
    assert not state.off_duty and [problem.key for problem in state.health] == ["public_holidays_unknown"]
    assert not state.health[0].entity and not state.health[0].stuck
    issues = [issue for issue in ir.async_get(hass).issues.values() if issue.domain == "off_duty"]
    assert [issue.translation_key for issue in issues] == ["rule_public_holidays_unknown"]
    rota.fail = False
    await _to(hass, freezer, od, "2026-12-28T12:30")
    assert state.off_duty and not state.health
    assert not [issue for issue in ir.async_get(hass).issues.values() if issue.domain == "off_duty"]


async def test_the_last_answer_stands_until_the_calendar_was_read(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    rota = await _rota(hass)
    rota.add("Christmas", date(2026, 12, 25), date(2026, 12, 26))
    printer, od, _ = await _office(hass, freezer, "2026-12-25T09:00", ROTA)
    assert printer.state is ConfigEntryState.NOT_LOADED
    # A reload on Christmas Day, while the calendar's server is down.
    rota.fail = True
    assert await hass.config_entries.async_reload(od.entry_id)
    await settle(hass, od)
    (state,) = od.runtime_data.devices.values()
    assert state.off_duty and not state.health and od.runtime_data.public_holidays.snapshot()["waiting"]
    await _to(hass, freezer, od, "2026-12-25T09:04")
    assert state.off_duty
    # After five minutes it is an ordinary Friday.
    await _to(hass, freezer, od, "2026-12-25T09:06")
    assert not state.off_duty and state.health


async def test_a_new_rule_does_nothing_before_the_calendar_was_read(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    rota = await _rota(hass)
    rota.fail = True
    printer, od, state = await _office(hass, freezer, "2026-12-26T12:00", ROTA)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED
    await _to(hass, freezer, od, "2026-12-26T12:06")
    assert state.off_duty


async def test_with_a_sensor(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-24T12:00"))
    _sensor(hass, "on")
    _, od, state = await _office(hass, freezer, "2026-12-24T12:00", SENSOR, NIGHT)
    assert not state.off_duty and not state.health
    await _to(hass, freezer, od, "2026-12-24T22:01")
    assert state.off_duty
    # A moment after midnight, before the sensor looked at the new day: the night belongs to the day before.
    await _to(hass, freezer, od, "2026-12-25T00:00:01")
    assert od.runtime_data.public_holidays.on(date(2026, 12, 25)) is None and state.off_duty and not state.health
    _sensor(hass, "off")
    await _to(hass, freezer, od, "2026-12-25T00:01")
    assert od.runtime_data.public_holidays.on(date(2026, 12, 25)) is True and state.off_duty
    await _to(hass, freezer, od, "2026-12-25T06:01")
    assert not state.off_duty
    await _to(hass, freezer, od, "2026-12-25T23:00")
    assert not state.off_duty
    # The next day is a Saturday, and the night of Christmas Day is still not there. Also after a reload.
    freezer.move_to(at("2026-12-26T00:00"))
    _sensor(hass, "off")
    assert await hass.config_entries.async_reload(od.entry_id)
    await _to(hass, freezer, od, "2026-12-26T03:00")
    (state,) = od.runtime_data.devices.values()
    assert not state.off_duty and od.runtime_data.public_holidays.on(date(2026, 12, 25)) is True
    await _to(hass, freezer, od, "2026-12-26T22:01")
    assert state.off_duty
    shown = od.runtime_data.public_holidays.snapshot()
    assert (shown["ahead"], shown["today"], shown["yesterday"], shown["next"]) == (False, False, True, None)


async def test_the_first_seconds_of_a_day(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The sensor still says what yesterday was. A whole day begins then, so that may not count for a moment."""
    freezer.move_to(at("2026-12-28T12:00"))
    _sensor(hass, "off")
    rule = {**SUNDAYS, "start": "00:00", "end": "00:00"}
    printer, od, state = await _office(hass, freezer, "2026-12-28T12:00", SENSOR, rule)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED
    await _to(hass, freezer, od, ["2026-12-29T00:00:01", "2026-12-29T00:01"])
    assert state.off_duty
    _sensor(hass, "on")
    await _to(hass, freezer, od, "2026-12-29T00:01:30")
    assert not state.off_duty
    # And a sensor that says nothing for the new day is waited for five minutes.
    await _to(hass, freezer, od, "2026-12-30T00:04")
    assert not state.health
    await _to(hass, freezer, od, "2026-12-30T00:06")
    assert [problem.key for problem in state.health] == ["public_holidays_unknown"]


async def test_a_sensor_that_is_gone(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-25T12:00"))
    _sensor(hass, "off")
    _, od, state = await _office(hass, freezer, "2026-12-25T12:00", SENSOR)
    assert state.off_duty
    # Unavailable: what it said of today stands.
    hass.states.async_set(SENSOR, "unavailable")
    await _to(hass, freezer, od, "2026-12-25T13:00")
    assert state.off_duty and not state.health
    hass.states.async_remove(SENSOR)
    er.async_get(hass).async_remove(SENSOR)
    await _to(hass, freezer, od, "2026-12-25T13:10")
    assert state.off_duty
    await _to(hass, freezer, od, "2026-12-25T13:16")
    assert not state.off_duty and state.health


async def test_without_the_setting(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, _, state = await _office(hass, freezer, "2026-12-25T12:00", "")
    assert not state.off_duty and [problem.key for problem in state.health] == ["public_holidays_unknown"]


# ---------------------------------------------------------------------- the setting


async def test_the_setting(hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any) -> None:  # noqa: F811
    freezer.move_to(at("2026-12-24T12:00"))
    await _rota(hass)
    registry = er.async_get(hass)
    _sensor(hass, "on")
    _, od, _ = await _office(hass, freezer, "2026-12-24T12:00", "")
    client = await connect()

    async def save(source: str) -> str:
        await client.send_json_auto_id(
            {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "public_holidays_from": source}
        )
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return "" if answer["success"] else answer["error"]["code"]

    assert await save(ROTA) == "" and od.options["public_holidays_from"] == ROTA
    assert await save(SENSOR) == "" and od.options["public_holidays_from"] == SENSOR
    assert await save("calendar.nowhere") == "public_holidays_gone"
    assert await save("calendar.off_duty") == "public_holidays_own"
    # The calendar of Workday has the days that are worked.
    registry.async_get_or_create("calendar", "workday", "one", suggested_object_id="workday_calendar")
    hass.states.async_set("calendar.workday_calendar", "on")
    assert await save("calendar.workday_calendar") == "public_holidays_workdays"
    hass.states.async_set("binary_sensor.door", "off")
    assert await save("binary_sensor.door") == "public_holidays_sensor"
    assert await save("switch.plug") == "invalid_format"
    # One that looks at tomorrow says nothing about today.
    registry.async_get_or_create("binary_sensor", "workday", "two", suggested_object_id="tomorrow")
    hass.states.async_set("binary_sensor.tomorrow", "off", {**WORKDAY, "days_offset": 1})
    assert await save("binary_sensor.tomorrow") == "public_holidays_sensor"
    assert od.options["public_holidays_from"] == SENSOR
    # The other settings can be saved while the one from before is gone.
    registry.async_remove(SENSOR)
    hass.states.async_remove(SENSOR)
    assert await save(SENSOR) == ""
    assert await save("") == "" and od.options["public_holidays_from"] == ""


async def test_a_rename_is_followed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-25T12:00"))
    _sensor(hass, "off")
    _, od, _ = await _office(hass, freezer, "2026-12-25T12:00", SENSOR)
    er.async_get(hass).async_update_entity(SENSOR, new_entity_id="binary_sensor.scotland")
    hass.states.async_remove(SENSOR)
    hass.states.async_set("binary_sensor.scotland", "off", WORKDAY)
    await hass.async_block_till_done()
    assert od.runtime_data.public_holidays.saved()["source"] == "binary_sensor.scotland"
    freezer.tick(3)
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert od.options["public_holidays_from"] == "binary_sensor.scotland"
    await settle(hass, od)
    (state,) = od.runtime_data.devices.values()
    assert state.off_duty and not state.health


async def test_what_leaves_the_house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any) -> None:  # noqa: F811
    await _rota(hass)
    _, od, _ = await _office(hass, freezer, "2026-12-24T12:00", ROTA)
    client = await connect()
    await client.send_json_auto_id({"type": "off_duty/export"})
    file = (await client.receive_json())["result"]
    assert file["rules"][0]["rule"] == OFFICE and "shift_rota" not in str(file)
    shown = od.runtime_data.snapshot()
    assert shown["public_holidays"]["from"] == ROTA
    reader = for_reader(shown)
    assert "shift_rota" not in str(reader) and "public_holidays" not in reader
    assert reader["devices"][0]["rule"] == OFFICE
    alias = Aliases(hass)
    assert redacted_rule(OFFICE, alias) == OFFICE
    out = _settings(dict(od.options), alias)
    assert out["public_holidays_from"] and "shift_rota" not in str(out) and "left_out" not in out


async def test_what_is_said(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(at("2026-12-25T12:00"))
    install_fake(hass)
    await add_off_duty(hass, {})
    assert await why(hass, conditions(OFFICE), None, public=public) == "public holiday"
    assert await why(hass, conditions(OFFICE), None) == "outside 08:00 to 17:00"
    freezer.move_to(at("2026-12-25T19:00"))
    assert await why(hass, conditions(OFFICE), None, public=public) == "outside 08:00 to 17:00"


async def test_the_preview_and_why(hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any) -> None:  # noqa: F811
    rota = await _rota(hass)
    rota.add("Christmas", date(2026, 12, 25), date(2026, 12, 29))
    _, od, state = await _office(hass, freezer, "2026-12-24T18:00", ROTA)
    client = await connect()

    async def asked(kind: str, **more: Any) -> dict:
        await client.send_json_auto_id({"type": f"off_duty/{kind}", **more})
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]

    assert (await asked("preview", rule=OFFICE))["on_at"] == "2026-12-29T08:00:00+00:00"
    from custom_components.off_duty.why_not import WhyNot

    def condition() -> dict:
        return WhyNot(hass, state.device_id).answer(od.runtime_data)["items"][0]["conditions"][0]

    assert condition()["now"] == {"public_holiday": False}
    assert condition()["next"] == {"at": "2026-12-29T08:00:00+00:00", "days": 5}
    await _to(hass, freezer, od, "2026-12-25T12:00")
    assert condition()["now"] == {"public_holiday": True}
    start, end = dt_util.utcnow(), dt_util.utcnow() + timedelta(days=2)
    (event,) = await hass.data["calendar"].get_entity("calendar.off_duty").async_get_events(hass, start, end)
    assert event.end == at("2026-12-29T08:00") and NOT_KNOWN not in event.description
    assert timedelta(days=11) < BACK and timedelta(days=372) < AHEAD


@pytest.mark.parametrize("source", [ROTA, ""])
async def test_the_options_flow(hass: HomeAssistant, freezer: FrozenDateTimeFactory, source: str) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["desk"])
    entry = await add_off_duty(hass, {}, public_holidays_from=source)
    dev = device_id(hass, "desk")
    configure = hass.config_entries.options.async_configure
    flow = (await hass.config_entries.options.async_init(entry.entry_id))["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    form = await configure(flow, {"device": dev, "rule": "times"})
    assert ("public_holidays" in form["data_schema"].schema) is bool(source)
    if not source:
        return
    fields = {"start_time": "08:00:00", "end_time": "17:00:00", "days": WEEK, "on_duty": True}
    result = await configure(flow, {**fields, "public_holidays": "skip"})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    rule = {key: value for key, value in entry.options["devices"][dev].items() if key in OFFICE}
    assert rule == OFFICE and RULE_SCHEMA(entry.options["devices"][dev])


# ---------------------------------------------------------------------- an older Off Duty


def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path) -> None:
    """1.0.1 knows nothing about public holidays. It must not take one for an ordinary day."""
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict, now: datetime) -> bool:
        about = {"entity_state": "on", "sun_state": None, "switch_on": False, "local": now, "now": now}
        return old.combine(
            rule, [old.rule_says_off(one, **about, track=old.PowerTrack()) for one in old.conditions(rule)]
        )[0]

    for day in range(14):
        for hour in (3, 12, 23):
            now = at("2026-12-20T00:00") + timedelta(days=day, hours=hour)
            for rule in (
                OFFICE,
                NIGHT,
                SUNDAYS,
                {**OFFICE, "join": "or", "second": PLUG_OFF},
                {**PLUG_OFF, "join": "or", "second": NIGHT},
                {"rule": "unless", "condition": NIGHT, "unless": [PLUG_OFF]},
            ):
                assert answer(rule, now) is False, (rule, now)
    # What the kind of its own is for: as one more key on the times, the night of a holiday would count.
    assert not off(NIGHT, "2026-12-25T23:00") and answer({**NIGHT, "rule": "times"}, at("2026-12-25T23:00"))
