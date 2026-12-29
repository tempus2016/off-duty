"""The calendar of planned off duty times: what the rules will do, going by what is known ahead."""

from __future__ import annotations

import time as clock
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar import CalendarEvent as Appointment
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed
from pytest_homeassistant_custom_component.typing import ClientSessionGenerator

from custom_components.off_duty.calendar import NEXT_DAYS, _as_events
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.devices import refused_calendar, refused_entity
from custom_components.off_duty.planned import (
    IF_THE_REST,
    MAX_DAYS,
    MAX_EVENTS,
    MAX_SOURCE_EVENTS,
    Device,
    Stretch,
    describe,
    stretches,
)
from custom_components.off_duty.rules import CalendarEvent

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_calendar import _rota, remove_the_calendars  # noqa: F401 - the fixture removes the calendars

ZONE = ZoneInfo("Europe/Amsterdam")
CALENDAR = "calendar.off_duty"
NIGHTS = {"rule": "times", "start": "23:00", "end": "07:00"}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.tv_plug"}
WINTER = {"rule": "dates", "start": "12-20", "end": "01-05"}


def at(text: str) -> datetime:
    """A moment on the clock in Amsterdam."""
    return datetime.fromisoformat(text).replace(tzinfo=ZONE)


def plan(rule: dict, start: str, end: str, **more: Any) -> list[Stretch]:
    return stretches(
        [Device("dev", "Desk monitor", rule)],
        at(start),
        at(end),
        ZONE,
        more.get("sun", ([], [])),
        more.get("planned", {}),
        more.get("names", {}),
    )


def spans(found: list[Stretch]) -> list[tuple[str, str]]:
    return [(s.start.isoformat()[:16], s.end.isoformat()[:16]) for s in found]


# ---------------------------------------------------------------------- times


def test_a_night_on_weekdays_is_an_event_for_each_night() -> None:
    rule = {**NIGHTS, "days": ["mon", "tue", "wed", "thu", "fri"]}
    # Monday 28 December 2026 to the Monday after.
    found = plan(rule, "2026-12-28T00:00", "2027-01-04T00:00")
    assert spans(found) == [
        ("2026-12-28T23:00", "2026-12-29T07:00"),
        ("2026-12-29T23:00", "2026-12-30T07:00"),
        ("2026-12-30T23:00", "2026-12-31T07:00"),
        ("2026-12-31T23:00", "2027-01-01T07:00"),
        ("2027-01-01T23:00", "2027-01-02T07:00"),
    ]
    assert {s.summary for s in found} == {"Desk monitor"}
    assert found[0].description == "Off duty between 23:00 and 07:00 on Mon, Tue, Wed, Thu, Fri."
    assert not found[0].all_day
    assert found[0].start.utcoffset() == timedelta(hours=1)


def test_a_night_that_began_before_the_days_asked_has_its_real_start_and_the_same_uid() -> None:
    whole = plan(NIGHTS, "2026-12-28T00:00", "2026-12-30T00:00")
    part = plan(NIGHTS, "2026-12-29T02:00", "2026-12-29T03:00")
    assert spans(part) == [("2026-12-28T23:00", "2026-12-29T07:00")]
    assert part[0].uid in {s.uid for s in whole}
    # One that ended before, or begins after, is not in it.
    assert plan(NIGHTS, "2026-12-29T07:00", "2026-12-29T23:00") == []


def test_times_the_device_is_in_use_give_the_hours_around_them() -> None:
    rule = {"rule": "times", "start": "08:00", "end": "17:00", "on_duty": True, "days": ["mon", "tue"]}
    found = plan(rule, "2026-12-28T00:00", "2027-01-04T00:00")
    # In use on Monday and Tuesday: off duty from Tuesday 17:00 to the Monday after.
    assert spans(found) == [
        ("2026-12-22T17:00", "2026-12-28T08:00"),
        ("2026-12-28T17:00", "2026-12-29T08:00"),
        ("2026-12-29T17:00", "2027-01-04T08:00"),
    ]
    assert found[0].description == "Off duty outside 08:00 to 17:00 on Mon, Tue."


def test_the_night_the_clocks_go_forward_is_an_hour_shorter() -> None:
    found = plan(NIGHTS, "2027-03-27T12:00", "2027-03-28T12:00")
    assert spans(found) == [("2027-03-27T23:00", "2027-03-28T07:00")]
    assert found[0].high - found[0].low == timedelta(hours=7)
    assert (found[0].start.utcoffset(), found[0].end.utcoffset()) == (timedelta(hours=1), timedelta(hours=2))
    # A start in the hour that is skipped is at the change.
    skipped = plan({"rule": "times", "start": "02:30", "end": "04:00"}, "2027-03-28T00:00", "2027-03-28T12:00")
    assert spans(skipped) == [("2027-03-28T03:00", "2027-03-28T04:00")]


def test_the_night_the_clocks_go_back_is_an_hour_longer() -> None:
    found = plan(NIGHTS, "2027-10-30T12:00", "2027-10-31T12:00")
    assert spans(found) == [("2027-10-30T23:00", "2027-10-31T07:00")]
    assert found[0].high - found[0].low == timedelta(hours=9)


def test_a_wait_moves_the_start_and_drops_what_is_shorter() -> None:
    found = plan({**NIGHTS, "wait": 30}, "2026-12-28T12:00", "2026-12-29T12:00")
    assert spans(found) == [("2026-12-28T23:30", "2026-12-29T07:00")]
    assert found[0].description == "Off duty between 23:00 and 07:00. After a wait of 30 min."
    short = {"rule": "times", "start": "23:00", "end": "23:05", "wait": 10}
    assert plan(short, "2026-12-28T12:00", "2026-12-29T12:00") == []


# ---------------------------------------------------------------------- dates


def test_dates_are_one_all_day_event_across_the_new_year() -> None:
    found = plan(WINTER, "2026-12-28T00:00", "2027-01-04T00:00")
    assert len(found) == 1
    event = found[0]
    assert event.all_day
    # The end of an all-day event is the day after its last day.
    assert (event.start, event.end) == (date(2026, 12, 20), date(2027, 1, 6))
    assert event.description == "Off duty from 20 Dec to 5 Jan, every year."
    assert event.uid == "dev-2026-12-20"


def test_dates_come_back_every_year() -> None:
    found = plan(WINTER, "2027-01-01T00:00", "2027-04-10T00:00")
    assert [(s.start, s.end) for s in found] == [(date(2026, 12, 20), date(2027, 1, 6))]
    assert plan(WINTER, "2027-01-06T00:00", "2027-04-10T00:00") == []
    later = plan(WINTER, "2027-12-01T00:00", "2028-01-10T00:00")
    assert [(s.start, s.end) for s in later] == [(date(2027, 12, 20), date(2028, 1, 6))]


def test_a_long_season_has_its_real_start_from_any_week_in_it() -> None:
    season = {"rule": "dates", "start": "11-01", "end": "03-31"}
    found = plan(season, "2027-01-11T00:00", "2027-01-18T00:00")
    assert [(s.start, s.end) for s in found] == [(date(2026, 11, 1), date(2027, 4, 1))]


def test_dates_with_times_are_events_with_hours() -> None:
    rule = {**WINTER, "join": "and", "second": NIGHTS}
    found = plan(rule, "2027-01-03T12:00", "2027-01-08T00:00")
    # The last night begins on 5 January and ends at midnight, with the dates.
    assert spans(found) == [
        ("2027-01-03T23:00", "2027-01-04T07:00"),
        ("2027-01-04T23:00", "2027-01-05T07:00"),
        ("2027-01-05T23:00", "2027-01-06T00:00"),
    ]
    assert not found[0].all_day
    assert found[0].description == "Off duty from 20 Dec to 5 Jan, every year and between 23:00 and 07:00."


# ---------------------------------------------------------------------- the sun


def _sun(days: int = 12) -> tuple[list[datetime], list[datetime]]:
    first = at("2026-12-24T00:00")
    sunsets = [first + timedelta(days=day, hours=16, minutes=12) for day in range(days)]
    sunrises = [first + timedelta(days=day, hours=8, minutes=40) for day in range(days)]
    return sunsets, sunrises


def test_the_sun_gives_each_night_from_sunset_to_sunrise() -> None:
    found = plan({"rule": "sun_down"}, "2026-12-28T00:00", "2026-12-30T00:00", sun=_sun())
    assert spans(found) == [
        ("2026-12-27T16:12", "2026-12-28T08:40"),
        ("2026-12-28T16:12", "2026-12-29T08:40"),
        ("2026-12-29T16:12", "2026-12-30T08:40"),
    ]
    assert found[0].description == "Off duty the sun is down."


def test_the_sun_with_offsets() -> None:
    rule = {"rule": "sun_down", "start_offset": 30, "end_offset": -15}
    found = plan(rule, "2026-12-28T12:00", "2026-12-29T12:00", sun=_sun())
    assert spans(found) == [("2026-12-28T16:42", "2026-12-29T08:25")]
    assert found[0].description == "Off duty from 30 min after sunset to 15 min before sunrise."


def test_how_high_the_sun_stands_is_not_known_ahead() -> None:
    assert plan({"rule": "sun_down", "below": -6}, "2026-12-28T00:00", "2026-12-30T00:00", sun=_sun()) == []


# ---------------------------------------------------------------------- a calendar a rule reads

ROTA = "calendar.shift_rota"


def _shifts() -> dict[str, list[CalendarEvent]]:
    return {
        ROTA: [
            CalendarEvent(at("2026-12-30T19:00"), at("2026-12-31T03:00"), "Nights ward 3"),
            CalendarEvent(at("2026-12-31T09:00"), at("2026-12-31T10:00"), "Dentist"),
        ]
    }


def test_the_events_of_a_calendar_that_was_read_are_planned() -> None:
    rule = {"rule": "calendar", "entity": ROTA}
    found = plan(rule, "2026-12-28T00:00", "2027-01-04T00:00", planned=_shifts(), names={ROTA: "Shift rota"})
    assert spans(found) == [("2026-12-30T19:00", "2026-12-31T03:00"), ("2026-12-31T09:00", "2026-12-31T10:00")]
    assert found[0].summary == "Desk monitor · Shift rota"
    assert found[0].description == "Off duty during an event of Shift rota."


def test_only_the_events_with_the_word_and_never_their_names() -> None:
    rule = {"rule": "calendar", "entity": ROTA, "word": "nights"}
    found = plan(rule, "2026-12-28T00:00", "2027-01-04T00:00", planned=_shifts(), names={ROTA: "Shift rota"})
    assert spans(found) == [("2026-12-30T19:00", "2026-12-31T03:00")]
    for text in (found[0].summary, found[0].description, found[0].uid):
        assert "ward" not in text and "ights" not in text


def test_a_calendar_that_was_not_read_is_not_known_ahead() -> None:
    rule = {"rule": "calendar", "entity": ROTA}
    assert plan(rule, "2026-12-28T00:00", "2027-01-04T00:00") == []
    both = {**NIGHTS, "join": "and", "second": rule}
    found = plan(both, "2026-12-28T12:00", "2026-12-29T12:00")
    assert [s.summary for s in found] == [f"Desk monitor · {IF_THE_REST}"]


# ---------------------------------------------------------------------- more than one condition


def test_nothing_is_planned_for_what_nobody_knows_ahead() -> None:
    for rule in (
        PLUG_OFF,
        {"rule": "plug_power", "entity": "sensor.tv_power", "watts": 3, "minutes": 2},
        {"rule": "entity", "entity": "input_boolean.away", "state": "on"},
        {"rule": "number", "entity": "sensor.outside", "below": 5},
        {"rule": "idle", "entity": "sensor.x", "hours": 3},
        {"rule": "room", "room": "study", "minutes": 30},
        {"rule": "gone", "device": "ap", "minutes": 10},
        {"rule": "away"},
        {"rule": "no_answer", "host": "tv.local"},
        {"rule": "template", "template": "{{ true }}"},
        {"rule": "follows", "device": "other"},
        {"rule": "switch"},
        {"rule": "manual"},
        {"rule": "must_stay_on"},
        {**PLUG_OFF, "join": "or", "second": {"rule": "away"}},
    ):
        assert plan(rule, "2026-12-28T00:00", "2027-01-04T00:00") == [], rule


def test_hours_and_a_plug_never_promise_off_duty() -> None:
    rule = {**NIGHTS, "join": "and", "second": PLUG_OFF}
    found = plan(rule, "2026-12-28T12:00", "2026-12-29T12:00")
    assert spans(found) == [("2026-12-28T23:00", "2026-12-29T07:00")]
    assert found[0].summary == "Desk monitor · if its plug is off"
    assert found[0].description == "Off duty between 23:00 and 07:00 and its plug is off (switch.tv_plug)."


def test_hours_or_a_plug_give_the_hours_and_say_the_rest_in_the_description() -> None:
    rule = {**NIGHTS, "join": "or", "second": PLUG_OFF}
    found = plan(rule, "2026-12-28T12:00", "2026-12-29T12:00")
    assert spans(found) == [("2026-12-28T23:00", "2026-12-29T07:00")]
    assert found[0].summary == "Desk monitor"
    assert found[0].description == "Off duty between 23:00 and 07:00, or its plug is off (switch.tv_plug)."


def test_two_things_nobody_knows_are_the_rest_of_the_rule() -> None:
    rule = {
        "rule": "combined",
        "join": "and",
        "conditions": [NIGHTS, PLUG_OFF, {"rule": "away", "person": "person.anna"}],
    }
    found = plan(rule, "2026-12-28T12:00", "2026-12-29T12:00", names={"person.anna": "Anna"})
    assert found[0].summary == f"Desk monitor · {IF_THE_REST}"
    assert found[0].description == (
        "Off duty between 23:00 and 07:00 and its plug is off (switch.tv_plug) and Anna is away for 5 min."
    )


def test_groups_are_worked_out_as_the_manager_does() -> None:
    weekend = {"rule": "times", "start": "00:00", "end": "00:00", "days": ["sat", "sun"]}
    rule = {
        "rule": "combined",
        "join": "or",
        "conditions": [
            {"join": "and", "conditions": [NIGHTS, {"rule": "dates", "start": "12-01", "end": "12-31"}]},
            weekend,
        ],
    }
    found = plan(rule, "2026-12-31T12:00", "2027-01-04T12:00")
    # The night of 31 December ends with the month; Saturday 2 and Sunday 3 January are whole days.
    assert spans(found) == [("2026-12-31T23:00", "2027-01-01T00:00"), ("2027-01-02T00:00", "2027-01-04T00:00")]
    assert found[0].description == (
        "Off duty (between 23:00 and 07:00 and from 1 Dec to 31 Dec, every year), or between 00:00 and 00:00 on Sat, Sun."
    )


def test_the_words_of_every_kind_of_condition() -> None:
    names = {"person.anna": "Anna", "other": "Printer"}
    for condition, words in (
        ({"rule": "plug_power", "entity": "sensor.p", "watts": 3, "minutes": 2}, "its plug draws under 3 W (sensor.p)"),
        ({"rule": "entity", "entity": "input_boolean.away", "state": "on"}, "input_boolean.away is on"),
        ({"rule": "number", "entity": "sensor.o", "above": 25.5}, "sensor.o is over 25.5 for 5 min"),
        ({"rule": "number", "entity": "sensor.o", "below": 5, "minutes": 10}, "sensor.o is under 5 for 10 min"),
        ({"rule": "idle", "entity": "sensor.o", "hours": 1.5}, "sensor.o was not used for 1.5 h"),
        ({"rule": "room", "room": "gone", "minutes": 30}, "its room has been empty for 30 min"),
        ({"rule": "gone", "device": "ap", "minutes": 5}, "its access point has been gone for 5 min"),
        ({"rule": "away"}, "nobody is home for 5 min"),
        ({"rule": "no_answer", "host": "tv.local"}, "its address does not answer"),
        ({"rule": "template", "template": "{{ secret }}"}, "its template is true"),
        ({"rule": "follows", "device": "other"}, "Printer is off duty"),
        ({"rule": "follows", "device": "gone"}, "the device it follows is off duty"),
        ({"rule": "sun_down", "below": -6}, "the sun is below -6°"),
        ({"rule": "calendar", "entity": ROTA, "word": "nights"}, f"during an event of {ROTA}"),
    ):
        assert describe(condition, names) == f"Off duty {words}."


def test_a_rule_that_cannot_be_read_is_left_out() -> None:
    found = stretches(
        [Device("a", "Broken", {"rule": "times", "start": "soon", "end": "later"}), Device("b", "Fine", NIGHTS)],
        at("2026-12-28T12:00"),
        at("2026-12-29T12:00"),
        ZONE,
        ([], []),
        {},
        {},
    )
    assert [s.summary for s in found] == ["Fine"]


# ---------------------------------------------------------------------- many


def test_each_device_has_its_own_events_in_the_order_of_their_start() -> None:
    devices = [
        Device("a", "TV", NIGHTS),
        Device("b", "Printer", {**NIGHTS, "boot_delay": 30}),
        Device("c", "Pump", WINTER),
    ]
    found = stretches(devices, at("2026-12-28T12:00"), at("2026-12-29T12:00"), ZONE, ([], []), {}, {})
    assert [(s.summary, s.uid) for s in found] == [
        ("Pump", "c-2026-12-20"),
        ("Printer", f"b-{int(at('2026-12-28T23:00').timestamp())}"),
        ("TV", f"a-{int(at('2026-12-28T23:00').timestamp())}"),
    ]


def test_a_month_of_200_devices_is_quick_enough() -> None:
    devices = [
        Device(f"d{i}", f"Device {i}", {"rule": "times", "start": f"{22 + i % 2}:{i % 60:02d}", "end": "07:00"})
        for i in range(200)
    ]
    start = at("2027-03-01T00:00")
    began = clock.perf_counter()
    found = _as_events(devices, start, start + timedelta(days=30), ZONE, ([], []), {}, {})
    took = clock.perf_counter() - began
    assert len(found) == 200 * 31
    # About half a second on a laptop, and it runs outside the event loop. The bound is for a slow CI runner.
    assert took < 5, took
    assert found[0].uid and found[0].start.tzinfo is not None


def test_there_are_never_more_events_than_the_most() -> None:
    devices = [Device(f"d{i}", f"Device {i}", NIGHTS) for i in range(200)]
    start = at("2027-03-01T00:00")
    found = stretches(devices, start, start + timedelta(days=MAX_DAYS), ZONE, ([], []), {}, {})
    assert len(found) == MAX_EVENTS
    # The first ones are kept.
    assert found[-1].low < start + timedelta(days=60)


# ---------------------------------------------------------------------- the entity


async def _house(hass: HomeAssistant, rules: dict[str, dict], **options: Any):
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    install_fake(hass)
    await add_fake_entry(hass, list(rules))
    ids = {key: device_id(hass, key) for key in rules}
    od = await add_off_duty(hass, {ids[key]: rule for key, rule in rules.items()}, **options)
    await hass.async_block_till_done(wait_background_tasks=True)
    return od, ids


async def _events(hass: HomeAssistant, start: datetime, end: datetime) -> list[dict[str, Any]]:
    answer = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": CALENDAR, "start_date_time": start.isoformat(), "end_date_time": end.isoformat()},
        blocking=True,
        return_response=True,
    )
    return answer[CALENDAR]["events"]


async def test_one_calendar_on_the_off_duty_device(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    od, _ = await _house(hass, {"desk_monitor": NIGHTS})
    entity = er.async_get(hass).async_get(CALENDAR)
    assert entity is not None
    assert entity.unique_id == f"{od.entry_id}_calendar"
    assert entity.disabled_by is None
    device = dr.async_get(hass).async_get(entity.device_id)
    assert device.identifiers == {(DOMAIN, od.entry_id)}
    assert hass.states.get(CALENDAR).name == "Off Duty"
    assert len(hass.states.async_entity_ids("calendar")) == 1


async def test_its_state_is_the_current_or_the_next_event(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    await _house(hass, {"desk_monitor": NIGHTS, "garden_fountain": {"rule": "dates", "start": "03-01", "end": "03-31"}})
    state = hass.states.get(CALENDAR)
    assert state.state == "off"
    assert state.attributes["message"] == "Desk Monitor"
    assert state.attributes["start_time"] == "2026-12-28 23:00:00"
    assert state.attributes["end_time"] == "2026-12-29 07:00:00"
    assert state.attributes["description"] == "Off duty between 23:00 and 07:00."
    assert state.attributes["all_day"] is False

    # Home Assistant's own timer of a calendar writes the state at the start.
    freezer.move_to(at("2026-12-28T23:00:01"))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(CALENDAR).state == "on"

    # At the end the next one is worked out.
    freezer.move_to(at("2026-12-29T07:00:01"))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(CALENDAR)
    assert state.state == "off"
    assert state.attributes["start_time"] == "2026-12-29 23:00:00"


async def test_a_season_months_away_is_the_next_event(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    await _house(hass, {"garden_fountain": {"rule": "dates", "start": "11-01", "end": "03-31"}, "tv": PLUG_OFF})
    state = hass.states.get(CALENDAR)
    assert state.state == "on"
    assert state.attributes["all_day"] is True
    assert state.attributes["start_time"] == "2026-11-01 00:00:00"
    assert state.attributes["end_time"] == "2027-04-01 00:00:00"

    hass.config_entries.async_update_entry(
        hass.config_entries.async_entries(DOMAIN)[0],
        options={
            **hass.config_entries.async_entries(DOMAIN)[0].options,
            "devices": {device_id(hass, "garden_fountain"): {"rule": "dates", "start": "06-01", "end": "06-30"}},
        },
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    state = hass.states.get(CALENDAR)
    assert NEXT_DAYS < 100
    assert state.state == "off"
    assert state.attributes["start_time"] == "2027-06-01 00:00:00"


async def test_without_anything_planned_it_is_off_and_empty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    await _house(hass, {"tv": PLUG_OFF})
    state = hass.states.get(CALENDAR)
    assert state.state == "off"
    assert "message" not in state.attributes
    assert await _events(hass, at("2026-12-28T00:00"), at("2027-01-04T00:00")) == []


async def test_the_events_of_a_week_through_the_action_and_the_api(
    hass: HomeAssistant, hass_client: ClientSessionGenerator
) -> None:
    await _house(
        hass,
        {
            "desk_monitor": {**NIGHTS, "days": ["mon", "tue", "wed", "thu", "fri"]},
            "garden_fountain": WINTER,
            "freezer": {"rule": "must_stay_on"},
            "tv": PLUG_OFF,
            "printer": {**NIGHTS, "trial_until": "2027-01-10T12:00:00+00:00"},
        },
    )
    events = await _events(hass, at("2026-12-28T00:00"), at("2027-01-04T00:00"))
    assert [(e["summary"], e["start"], e["end"]) for e in events] == [
        ("Garden Fountain", "2026-12-20", "2027-01-06"),
        ("Desk Monitor", "2026-12-28T23:00:00+01:00", "2026-12-29T07:00:00+01:00"),
        ("Desk Monitor", "2026-12-29T23:00:00+01:00", "2026-12-30T07:00:00+01:00"),
        ("Desk Monitor", "2026-12-30T23:00:00+01:00", "2026-12-31T07:00:00+01:00"),
        ("Desk Monitor", "2026-12-31T23:00:00+01:00", "2027-01-01T07:00:00+01:00"),
        ("Desk Monitor", "2027-01-01T23:00:00+01:00", "2027-01-02T07:00:00+01:00"),
    ]
    assert events[1]["description"] == "Off duty between 23:00 and 07:00 on Mon, Tue, Wed, Thu, Fri."

    client = await hass_client()
    answer = await client.get(
        f"/api/calendars/{CALENDAR}", params={"start": "2026-12-28T00:00:00+01:00", "end": "2027-01-04T00:00:00+01:00"}
    )
    assert answer.status == 200
    listed = await answer.json()
    assert len(listed) == 6
    assert listed[0]["start"] == {"date": "2026-12-20"}
    assert listed[1]["start"] == {"dateTime": "2026-12-28T23:00:00+01:00"}
    assert len({event["uid"] for event in listed}) == 6


async def test_a_changed_rule_changes_the_events(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    od, ids = await _house(hass, {"desk_monitor": NIGHTS})
    day = at("2026-12-28T12:00"), at("2026-12-29T12:00")
    assert [e["start"] for e in await _events(hass, *day)] == ["2026-12-28T23:00:00+01:00"]

    later = {"rule": "times", "start": "22:15", "end": "06:00"}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {ids["desk_monitor"]: later}})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert [e["start"] for e in await _events(hass, *day)] == ["2026-12-28T22:15:00+01:00"]
    assert hass.states.get(CALENDAR).attributes["start_time"] == "2026-12-28 22:15:00"
    # The same entity, not a second one.
    assert len(er.async_entries_for_config_entry(er.async_get(hass), od.entry_id)) == len(
        {e.unique_id for e in er.async_entries_for_config_entry(er.async_get(hass), od.entry_id)}
    )
    assert er.async_get(hass).async_get(CALENDAR).unique_id == f"{od.entry_id}_calendar"

    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert await _events(hass, *day) == []
    assert hass.states.get(CALENDAR).state == "off"
    assert "message" not in hass.states.get(CALENDAR).attributes


async def test_no_more_than_100_days_in_one_question(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    await _house(hass, {"desk_monitor": NIGHTS})
    start = at("2027-01-01T00:00")
    events = await _events(hass, start, start + timedelta(days=400))
    assert len(events) == MAX_DAYS + 1
    last = datetime.fromisoformat(events[-1]["start"])
    assert last < start + timedelta(days=MAX_DAYS)


async def test_the_sun_of_the_place_home_assistant_is_in(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    hass.config.latitude, hass.config.longitude = 52.37, 4.9
    await _house(hass, {"solar_inverter": {"rule": "sun_down"}})
    events = await _events(hass, at("2026-12-28T00:00"), at("2026-12-31T00:00"))
    assert [e["summary"] for e in events] == ["Solar Inverter"] * 4
    # Amsterdam at the end of December: the sun sets at about half past four and rises at about ten to nine.
    begin, end = datetime.fromisoformat(events[1]["start"]), datetime.fromisoformat(events[1]["end"])
    assert at("2026-12-28T16:15") < begin < at("2026-12-28T16:45")
    assert at("2026-12-29T08:35") < end < at("2026-12-29T09:00")
    assert hass.states.get(CALENDAR).attributes["message"] == "Solar Inverter"


async def test_the_events_of_a_calendar_a_rule_reads_are_in_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    rota = await _rota(hass)
    rota.add("Nights ward 3", at("2026-12-30T19:00"), at("2026-12-31T03:00"))
    rota.add("Dentist", at("2026-12-31T09:00"), at("2026-12-31T10:00"))
    await _house(hass, {"bedroom_tv": {"rule": "calendar", "entity": ROTA, "word": "nights"}})
    events = await _events(hass, at("2026-12-28T00:00"), at("2027-01-04T00:00"))
    assert [(e["summary"], e["start"], e["end"]) for e in events] == [
        ("Bedroom Tv · Shift rota", "2026-12-30T19:00:00+01:00", "2026-12-31T03:00:00+01:00")
    ]
    assert "ward" not in str(events)
    assert hass.states.get(CALENDAR).attributes["message"] == "Bedroom Tv · Shift rota"

    # A calendar that does not answer: its rule is not known ahead, and nothing is promised.
    rota.fail = True
    assert await _events(hass, at("2026-12-28T00:00"), at("2027-01-04T00:00")) == []


async def test_a_calendar_with_too_many_events_is_not_looked_ahead_in(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    rota = await _rota(hass)
    first = at("2026-12-28T00:00")
    for number in range(MAX_SOURCE_EVENTS + 1):
        begin = first + timedelta(minutes=10 * number)
        rota.events.append(Appointment(start=begin, end=begin + timedelta(minutes=5), summary="Break"))
    await _house(hass, {"bedroom_tv": {"rule": "calendar", "entity": ROTA}})
    assert await _events(hass, at("2026-12-28T00:00"), at("2027-01-04T00:00")) == []


async def test_a_rule_cannot_read_the_calendar_of_off_duty(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """It would wait for itself: off duty during the events that say when it is off duty."""
    freezer.move_to(at("2026-12-28T12:00"))
    _, ids = await _house(hass, {"desk_monitor": NIGHTS, "tv": PLUG_OFF})
    for dev in ids.values():
        assert refused_calendar(hass, dev, CALENDAR) == "off_duty_entity"
        assert refused_entity(hass, dev, CALENDAR, unloads=False) == "off_duty_entity"


async def test_a_rule_in_storage_that_reads_it_all_the_same_does_not_ask_for_ever(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to(at("2026-12-28T12:00"))
    await _house(hass, {"desk_monitor": {"rule": "calendar", "entity": CALENDAR}, "tv": NIGHTS})
    events = await _events(hass, at("2026-12-28T12:00"), at("2026-12-29T12:00"))
    assert [e["summary"] for e in events] == ["Tv"]


async def test_looking_at_the_calendar_does_not_work_in_the_event_loop_on_every_update(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The plan is worked out at the start and at the end of an event, not when a device changes."""
    freezer.move_to(at("2026-12-28T12:00"))
    od, _ = await _house(hass, {"desk_monitor": NIGHTS})
    entity = hass.data["calendar"].get_entity(CALENDAR)
    asked = 0
    real = entity._async_prepare

    async def counted(*args: Any, **kwargs: Any):
        nonlocal asked
        asked += 1
        return await real(*args, **kwargs)

    entity._async_prepare = counted
    for _ in range(5):
        await od.runtime_data.async_evaluate()
        freezer.tick(timedelta(seconds=15))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert asked == 0
    # Once an hour, for what changed outside Off Duty.
    freezer.tick(timedelta(hours=1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert asked == 1
    assert dt_util.utcnow().tzinfo is UTC
