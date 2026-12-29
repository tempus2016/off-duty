"""A device that is away for the same season every year is offered a rule with dates (`seasonal.py`). Nothing is changed."""

from __future__ import annotations

import json
import time
from collections.abc import Iterable
from datetime import UTC, date, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.sensor import SensorStateClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import session_scope
from homeassistant.util import dt as dt_util
from sqlalchemy import insert

from custom_components.off_duty.const import RULE_MUST_STAY_ON, RULE_SWITCH, RULES
from custom_components.off_duty.daily import Day, Totals, daily
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.loans import lend
from custom_components.off_duty.rules import conditions, in_date_range
from custom_components.off_duty.seasonal import (
    APART,
    HOLIDAY,
    MOST,
    SEASON_DAYS,
    Quiet,
    Season,
    counted,
    fits,
    habit,
    quiet,
    seasons,
    silences,
    with_chart,
    with_dates,
    year_on,
)
from custom_components.off_duty.transfer import export
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import FAKE, FakeSensor, add_fake_entry, add_off_duty, device_id, install_fake

ZONE = ZoneInfo("Europe/Amsterdam")
HOUR = 3600
MANUAL = {"rule": "manual"}


def _o(text: str) -> int:
    return date.fromisoformat(text).toordinal()


def _days(first: str, last: str, *away: tuple[str, str], unknown: Iterable[tuple[str, str]] = ()) -> dict[int, bool]:
    """The days from the first to the last: away in these stretches, and nothing known in those."""

    def within(day: int, spans: Iterable[tuple[str, str]]) -> bool:
        return any(_o(low) <= day <= _o(high) for low, high in spans)

    unknown = list(unknown)
    return {day: within(day, away) for day in range(_o(first), _o(last) + 1) if not within(day, unknown)}


def _habit(days: dict[int, bool], today: str, back: bool = False) -> dict[str, Any] | None:
    found = habit(days, _o(today), back)
    if found:
        RULE_SCHEMA(with_dates(MANUAL, found["start"], found["end"]))
    return found


WINTER = ("2027-10-03", "2028-03-28")


# ---------------------------------------------------------------------- the seasons


def test_the_winter_of_last_year_and_the_one_that_began() -> None:
    days = _days("2027-09-20", "2028-10-20", WINTER, ("2028-10-06", "2028-10-20"))
    assert _habit(days, "2028-10-20") == {
        # The later beginning, and the end of last year.
        "start": "10-06",
        "end": "03-28",
        "last": ["2027-10-03", "2028-03-28"],
        "now": ["2028-10-06", None],
    }
    # Earlier than last year: the date of last year.
    days = _days("2027-09-20", "2028-10-20", WINTER, ("2028-09-25", "2028-10-20"))
    assert _habit(days, "2028-10-20")["start"] == "10-03"


def test_one_year_says_nothing() -> None:
    assert _habit(_days("2027-09-20", "2028-03-01", ("2027-10-03", "2028-03-01")), "2028-03-01") is None
    assert _habit(_days("2027-09-20", "2028-09-01", WINTER), "2028-09-01") is None
    assert _habit(_days("2027-09-20", "2028-09-01", WINTER), "2028-09-01", back=True) is None
    assert _habit({}, "2028-09-01") is None


@pytest.mark.parametrize(("apart", "found"), [(-APART - 1, False), (-APART, True), (APART, True), (APART + 1, False)])
def test_three_weeks(apart: int, found: bool) -> None:
    began = date(2028, 10, 3) + timedelta(days=apart)
    today = (began + timedelta(days=20)).isoformat()
    days = _days("2027-09-20", today, WINTER, (began.isoformat(), today))
    assert bool(_habit(days, today)) is found


@pytest.mark.parametrize(("lasts", "found"), [(SEASON_DAYS - 1, False), (SEASON_DAYS, True)])
def test_ten_days(lasts: int, found: bool) -> None:
    assert SEASON_DAYS == 10
    today = (date(2028, 10, 3) + timedelta(days=lasts - 1)).isoformat()
    assert bool(_habit(_days("2027-09-20", today, WINTER, ("2028-10-03", today)), today)) is found
    # And the season of last year too.
    ended = (date(2027, 10, 3) + timedelta(days=lasts - 1)).isoformat()
    days = _days("2027-09-20", "2028-10-12", ("2027-10-03", ended), ("2028-10-03", "2028-10-12"))
    assert bool(_habit(days, "2028-10-12")) is found


def test_over_new_year_and_for_most_of_the_year() -> None:
    # Christmas lights: here for a month, away for the rest.
    days = _days("2027-12-01", "2029-01-25", ("2028-01-07", "2028-11-30"), ("2029-01-09", "2029-01-25"))
    found = _habit(days, "2029-01-25")
    assert (found["start"], found["end"]) == ("01-09", "11-30")
    # A heater that is away over New Year only.
    days = _days("2027-12-01", "2029-01-02", ("2027-12-20", "2028-01-05"), ("2028-12-22", "2029-01-02"))
    found = _habit(days, "2029-01-02")
    assert (found["start"], found["end"]) == ("12-22", "01-05")


def test_a_leap_year() -> None:
    assert date.fromordinal(year_on(_o("2028-02-29"))) == date(2029, 2, 28)
    assert date.fromordinal(year_on(_o("2028-03-01"))) == date(2029, 3, 1)
    days = _days("2027-10-20", "2028-11-20", ("2027-11-01", "2028-02-29"), ("2028-11-03", "2028-11-20"))
    assert _habit(days, "2028-11-20")["end"] == "02-28"
    # A beginning on that day is one too, and three weeks are three weeks.
    days = _days("2028-02-10", "2029-03-25", ("2028-02-29", "2028-08-10"), ("2029-03-05", "2029-03-25"))
    assert _habit(days, "2029-03-25")["start"] == "03-05"
    days = _days("2027-02-10", "2028-03-15", ("2027-02-25", "2027-08-10"), ("2028-02-29", "2028-03-15"))
    found = _habit(days, "2028-03-15")
    assert found["start"] == "02-29"
    # A rule that begins on that day begins on 1 March in other years.
    rule = with_dates(MANUAL, found["start"], found["end"])
    for day, off in (("2029-02-28", False), ("2029-03-01", True), ("2028-02-29", True)):
        assert in_date_range(date.fromisoformat(day), rule["start"], rule["end"]) is off, day


def test_days_nobody_knows() -> None:
    now = ("2028-10-06", "2028-10-20")
    # A few in the middle, and a few at an edge, are no harm.
    for gap in (("2027-12-20", "2028-01-10"), ("2028-06-01", "2028-06-20"), ("2028-10-03", "2028-10-05")):
        assert _habit(_days("2027-09-20", "2028-10-20", WINTER, now, unknown=[gap]), "2028-10-20"), gap
    # An edge nobody saw, too much of the winter, too much of the summer, the days right before today.
    for gap in (
        ("2027-09-28", "2027-10-06"),
        ("2028-03-25", "2028-04-02"),
        ("2028-10-01", "2028-10-07"),
        ("2027-11-15", "2028-01-20"),
        ("2028-06-01", "2028-08-15"),
        ("2028-10-18", "2028-10-20"),
    ):
        assert _habit(_days("2027-09-20", "2028-10-20", WINTER, now, unknown=[gap]), "2028-10-20") is None, gap
    # It was away already when the counting began.
    assert _habit(_days("2027-10-10", "2028-10-20", WINTER, now), "2028-10-20") is None


def test_a_look_is_no_end() -> None:
    now = ("2028-10-06", "2028-10-20")
    for tried, found in ((("2027-10-03", "2027-12-31"), 2), (("2027-10-03", "2027-12-30"), 3)):
        rest = ("2028-01-03", "2028-03-28")
        days = _days("2027-09-20", "2028-10-20", tried, rest, now)
        assert len(seasons(days)) == found
    # A day or two in two years, and today.
    days = _days("2027-09-20", "2028-10-20", WINTER, ("2028-10-06", "2028-10-18"))
    assert _habit(days, "2028-10-20") is None


def test_away_every_few_days_is_no_season() -> None:
    # On two days a week: that is somebody who uses it.
    days = {day: day % 7 > 1 for day in range(_o("2027-01-01"), _o("2028-10-20") + 1)}
    assert seasons(days) == []
    # Two weeks in every six: it would fit a year ago as well.
    days = {day: day % 42 < 14 for day in range(_o("2027-01-01"), _o("2028-10-20") + 1)}
    for today in range(_o("2028-09-01"), _o("2028-10-20")):
        assert habit({day: away for day, away in days.items() if day <= today}, today) is None


def test_last_year_it_was_back_by_now() -> None:
    days = _days("2027-09-20", "2029-03-28", WINTER, ("2028-10-06", "2029-03-28"))
    assert _habit(days, "2029-03-28")
    later = _days("2027-09-20", "2029-03-29", WINTER, ("2028-10-06", "2029-03-29"))
    assert _habit(later, "2029-03-29") is None


def test_the_end_of_a_season_that_is_over() -> None:
    # The first winter had begun already when Off Duty started to count.
    winters = (("2027-12-01", "2028-03-28"), ("2028-10-06", "2029-04-02"))
    days = _days("2027-12-20", "2029-04-20", *winters)
    assert _habit(days, "2029-04-20") is None
    assert _habit(days, "2029-04-20", back=True) == {
        # The earlier end: unloading a device somebody uses is the worse mistake.
        "start": "10-06",
        "end": "03-28",
        "last": [None, "2028-03-28"],
        "now": ["2028-10-06", "2029-04-02"],
    }
    # Back for a few days only: nobody knows yet whether that is the end.
    assert _habit(_days("2027-12-20", "2029-04-10", *winters), "2029-04-10", back=True) is None
    # The ends lie too far apart, or the beginnings do when both are known.
    far = _days("2027-12-20", "2029-05-20", winters[0], ("2028-10-06", "2029-04-30"))
    assert _habit(far, "2029-05-20", back=True) is None
    begins = _days("2027-09-20", "2029-04-20", ("2027-11-20", "2028-03-28"), winters[1])
    assert _habit(begins, "2029-04-20", back=True) is None


def test_two_holidays_are_no_season() -> None:
    def years(lasts: int) -> dict[int, bool]:
        spans = [(f"{year}-07-01", (date(year, 7, 1) + timedelta(days=lasts - 1)).isoformat()) for year in (2027, 2028)]
        return _days("2027-06-01", "2028-09-01", *spans)

    assert _habit(years(HOLIDAY), "2028-09-01", back=True) is None
    assert _habit(years(HOLIDAY + 1), "2028-09-01", back=True)


# ---------------------------------------------------------------------- the daily totals


def test_what_a_day_is() -> None:
    day, full = date(2028, 1, 1), 86400
    kinds = {
        1: Day(full, full, 0),
        2: Day(full, 0, 0),
        # Off duty every night, also a long one, is no day away.
        3: Day(full, 16 * HOUR, 0),
        # Used for an hour.
        4: Day(full, 23 * HOUR, 0),
        # The clock was changed that day.
        5: Day(23 * HOUR, 23 * HOUR, 0),
        6: Day(25 * HOUR, 25 * HOUR, 0),
        # Hardly watched: not known.
        7: Day(5 * HOUR, 5 * HOUR, 0),
        8: Day(6 * HOUR, 6 * HOUR, 0),
    }
    found = counted({day + timedelta(days=at): one for at, one in kinds.items()})
    first = day.toordinal()
    assert {at - first: away for at, away in found.items()} == {
        1: True,
        2: False,
        3: False,
        4: True,
        5: True,
        6: True,
        8: True,
    }


def test_which_rules_can_have_dates() -> None:
    dates = {"rule": "dates", "start": "11-01", "end": "03-31"}
    plug, night = {"rule": "plug_off", "entity": "switch.plug"}, {"rule": "times", "start": "23:00", "end": "07:00"}
    kept = {"boot_delay": 90, "whole_integration": True, "note": "In the shed"}
    assert with_dates({**MANUAL, **kept}, "10-06", "03-28") == {
        "rule": "dates",
        "start": "10-06",
        "end": "03-28",
        **kept,
    }
    beside = with_dates({**night, **kept, "wait": 5}, "10-06", "03-28")
    assert RULE_SCHEMA(beside) == beside
    assert [one["rule"] for one in conditions(beside)] == ["times", "dates"]
    for rule in (
        dates,
        {**plug, "join": "or", "second": night},
        {**plug, "join": "and", "second": dates},
        {"rule": "combined", "join": "or", "conditions": [plug, night, dates]},
        {"rule": "unless", "condition": night, "unless": [dates]},
        {"rule": "not", "condition": dates},
        {"rule": "saved", "saved": "a", "condition": dates},
        {"rule": "switch"},
    ):
        assert not fits(rule), rule


SAMPLES: dict[str, dict[str, Any]] = {
    "plug_off": {"entity": "switch.plug"},
    "plug_power": {"entity": "sensor.watts", "watts": 5, "minutes": 2},
    "times": {"start": "23:00", "end": "07:00"},
    "sun_down": {},
    "entity": {"entity": "input_boolean.x", "state": "off"},
    "number": {"entity": "sensor.outside", "below": 3, "minutes": 5},
    "away": {"person": ["person.sim"], "minutes": 5},
    "calendar": {"entity": "calendar.sim"},
    "no_answer": {"host": "tv.example", "minutes": 2},
    "template": {"template": "{{ true }}"},
    "follows": {"device": "other"},
    "manual": {},
}


def test_what_is_offered_is_a_rule_that_can_be_saved() -> None:
    for kind, more in SAMPLES.items():
        assert kind in RULES
        rule = {"rule": kind, **more}
        assert fits(rule)
        offered = with_dates(rule, "10-06", "03-28")
        RULE_SCHEMA(offered)
        assert conditions(offered)[-1] == {"rule": "dates", "start": "10-06", "end": "03-28"}
    assert {RULE_SWITCH, RULE_MUST_STAY_ON}.isdisjoint(SAMPLES)


# ---------------------------------------------------------------------- the statistics, as they are read


def _at(text: str) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=ZONE).timestamp()


def test_a_day_without_a_line() -> None:
    first, last = _at("2028-03-20T00:00"), _at("2028-04-10T12:00")
    # The clock goes forward on 26 March: from 23:00 to 0:00 the day after next is 24 hours, and a whole day without.
    short = [(_at("2028-03-25T23:00"), _at("2028-03-27T00:00"))]
    found = quiet([(first, last, short)], ZONE)
    assert found == Quiet(_o("2028-03-20"), _o("2028-04-10"), frozenset({_o("2028-03-26")}))
    # More than a day, and no whole day.
    assert quiet([(first, last, [(_at("2028-03-30T08:00"), _at("2028-03-31T20:00"))])], ZONE).silent == frozenset()
    # One sensor with a line is enough, also one that is newer or that is gone.
    long = [(_at("2028-03-22T08:00"), _at("2028-04-02T20:00"))]
    newer = (_at("2028-03-28T09:00"), _at("2028-03-30T09:00"), [])
    silent = quiet([(first, last, long), newer], ZONE).silent
    assert silent == {_o(f"2028-03-{day}") for day in (23, 24, 25, 26, 27, 31)} | {_o("2028-04-01")}
    assert quiet([], ZONE) is None


def test_the_whole_house_was_off() -> None:
    first, last = _o("2028-01-01"), _o("2028-01-31")
    device = Quiet(first, last - 5, frozenset(range(first + 5, first + 15)))
    house = Quiet(first + 2, last, frozenset(range(first + 5, first + 12)))
    found = silences(device, house, last)
    # What only the device knows from before is a day it was here. Off together is not known.
    assert [at - first for at, away in found.items() if not away] == [0, 1, 2, 3, 4, *range(15, 26)]
    assert [at - first for at, away in found.items() if away] == [12, 13, 14, *range(26, 31)]


def test_the_chart_has_both_seasons() -> None:
    now = _at("2028-10-20T12:00")
    found = _habit(_days("2027-09-20", "2028-10-20", WINTER, ("2028-10-06", "2028-10-20")), "2028-10-20")
    chart = with_chart(found, now, ZONE)["chart"]
    assert chart == {
        "start": _at("2027-09-03T00:00"),
        "end": now,
        "down": [[_at("2027-10-03T00:00"), _at("2028-03-29T00:00")], [_at("2028-10-06T00:00"), None]],
    }
    # A beginning nobody saw is at the edge of the chart.
    found = {**found, "last": [None, "2028-03-28"]}
    chart = with_chart(found, now, ZONE)["chart"]
    assert chart["down"][0][0] == chart["start"] == _at("2028-02-27T00:00")


# ---------------------------------------------------------------------- a device without a rule


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


@pytest.fixture
async def shed(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
) -> FrozenDateTimeFactory:
    # Home Assistant keeps statistics of a sensor that has this.
    monkeypatch.setattr(FakeSensor, "_attr_state_class", SensorStateClass.MEASUREMENT)
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime.fromisoformat("2028-10-20T12:30").replace(tzinfo=ZONE).astimezone(UTC))
    install_fake(hass)
    return freezer


async def _statistics(hass: HomeAssistant, lines: dict[str, list[tuple[str, str]]], source: str = "recorder") -> None:
    """A line for each hour in these stretches."""

    def store() -> None:
        with session_scope(hass=hass) as session:
            for entity, spans in lines.items():
                meta = StatisticsMeta(
                    statistic_id=entity, source=source, has_sum=False, mean_type=StatisticMeanType.ARITHMETIC
                )
                session.add(meta)
                session.flush()
                rows = [
                    {"metadata_id": meta.id, "start_ts": float(at), "mean": 1.0}
                    for low, high in spans
                    for at in range(int(_at(low)), int(_at(high)), HOUR)
                ]
                session.execute(insert(Statistics), rows)

    await get_instance(hass).async_add_executor_job(store)


async def _away(hass: HomeAssistant, *keys: str) -> list[str]:
    """Devices with a sensor that has statistics, unavailable now, and a house that goes on."""
    await add_fake_entry(hass, list(keys))
    registry, found = er.async_get(hass), []
    for key in keys:
        entity_id = registry.async_get_entity_id("sensor", FAKE, f"{key}_power")
        hass.states.async_set(entity_id, "unavailable")
        found.append(entity_id)
    hass.states.async_set("sensor.house", "21", {"state_class": "measurement"})
    return found


async def _found(hass: HomeAssistant, od: Any) -> list[dict[str, Any]]:
    await od.runtime_data.scanner.async_scan()
    await hass.async_block_till_done()
    return od.runtime_data.scanner.snapshot()["items"]


HOUSE = [("2027-01-01T00:00", "2028-10-20T12:00")]
PUMP = [("2027-04-01T09:00", "2027-10-02T15:00"), ("2028-03-29T10:00", "2028-10-05T17:00")]


async def test_found_in_the_statistics(hass: HomeAssistant, shed: Any, hass_ws_client: Any) -> None:
    [pump] = await _away(hass, "pump")
    await _statistics(hass, {pump: PUMP, "sensor.house": HOUSE})
    od = await add_off_duty(hass, {})
    [item] = await _found(hass, od)
    chart = item.pop("chart")
    assert len(chart["down"]) == 2 and chart["down"][1][1] is None
    assert item == {
        "kind": "season",
        "id": device_id(hass, "pump"),
        "name": "Pump",
        "integration": item["integration"],
        "retrying": False,
        "start": "10-06",
        "end": "03-28",
        "last": ["2027-10-03", "2028-03-28"],
        "now": ["2028-10-06", None],
    }
    # Nothing is saved without somebody looking at it: the guide has no rule for it.
    assert od.runtime_data.scanner.ready_rules() == {}
    # The diagnostics have how many, and no date.
    data = await async_get_config_entry_diagnostics(hass, od)
    assert data["suggestions"]["found"] == {"season": 1}
    for private in ("2027-10-03", "2028-03-28", "10-06", str(chart["start"])):
        assert private not in json.dumps(data)
    assert not od.runtime_data.log
    # Ignored: for good, also after another look.
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/suggestions/ignore", "device_id": item["id"]})
    assert (await client.receive_json())["success"]
    assert await _found(hass, od) == []
    assert od.runtime_data.scanner.snapshot()["ignored"] == 1
    od.runtime_data.scanner.async_forget_ignored()
    assert [one["kind"] for one in await _found(hass, od)] == ["season"]


@pytest.mark.parametrize(
    ("pump", "house"),
    [
        # Bought this summer, so there is one winter only.
        ([("2028-03-29T10:00", "2028-10-05T17:00")], HOUSE),
        # Home Assistant itself was off last winter.
        (PUMP, [("2027-01-01T00:00", "2027-10-02T15:00"), ("2028-03-29T09:00", "2028-10-20T12:00")]),
        # It was not there yet.
        (PUMP, [("2028-03-01T00:00", "2028-10-20T12:00")]),
        # Nothing has a line today: nobody can tell that the statistics are still written.
        (PUMP, [("2027-01-01T00:00", "2028-10-10T12:00")]),
        # Gone for a week.
        ([("2027-04-01T09:00", "2027-10-10T15:00"), ("2028-03-29T10:00", "2028-10-13T17:00")], HOUSE),
        # Gone since last winter: nobody uses it any more.
        ([("2026-04-01T09:00", "2026-10-02T15:00"), ("2027-03-29T10:00", "2027-10-05T17:00")], HOUSE),
    ],
)
async def test_nothing_is_said_when_nobody_can_know(hass: HomeAssistant, shed: Any, pump: Any, house: Any) -> None:
    [entity] = await _away(hass, "pump")
    await _statistics(hass, {entity: pump, "sensor.house": house})
    od = await add_off_duty(hass, {})
    assert [one for one in await _found(hass, od) if one["kind"] == "season"] == []


async def test_which_devices_are_looked_at(hass: HomeAssistant, shed: Any) -> None:
    pump, lights, fan, ruled = await _away(hass, "pump", "lights", "fan", "ruled")
    # The lights are there now. The fan has no statistics of its own, only ones another integration put in.
    hass.states.async_set(lights, "42")
    await _statistics(hass, {pump: PUMP, lights: PUMP, ruled: PUMP, "sensor.house": HOUSE})
    await _statistics(hass, {fan: PUMP}, source="other")
    od = await add_off_duty(hass, {device_id(hass, "ruled"): {"rule": "plug_off", "entity": "switch.plug"}})
    seasonal = [one["id"] for one in await _found(hass, od) if one["kind"] == "season"]
    assert seasonal == [device_id(hass, "pump")]


async def test_it_takes_the_place_of_what_says_less(hass: HomeAssistant, shed: Any) -> None:
    [pump] = await _away(hass, "pump")
    await _statistics(hass, {pump: PUMP, "sensor.house": HOUSE})
    od = await add_off_duty(hass, {})
    dev = device_id(hass, "pump")
    scanner = od.runtime_data.scanner
    # What another look found about the same device: "mostly offline" stays until it is back, a season replaces it.
    scanner.items = [{"device_id": dev, "kind": "offline", "percent": 100, "days": 7}]
    assert [one["kind"] for one in await _found(hass, od)] == ["season"]
    # An integration that cannot connect has no dates to offer.
    failing = od.runtime_data.failing
    failing_items = failing.items
    failing.items = lambda: [{"device_id": dev, "kind": "failing", "about": None}]
    assert [one["kind"] for one in scanner.snapshot()["items"]] == ["season"]
    failing.items = failing_items
    # A device of its own after it got a rule: nothing.
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: MANUAL}})
    await hass.async_block_till_done()
    assert od.runtime_data.scanner.snapshot()["items"] == []


async def test_a_big_house_is_not_read_as_a_whole(hass: HomeAssistant, shed: Any) -> None:
    keys = [f"pump{at}" for at in range(MOST + 5)]
    entities = await _away(hass, *keys)
    short = [("2027-09-25T00:00", "2027-10-02T15:00"), ("2028-03-29T10:00", "2028-10-05T17:00")]
    await _statistics(hass, {**dict.fromkeys(entities, short), "sensor.house": HOUSE})
    od = await add_off_duty(hass, {})
    began = time.monotonic()
    assert len(await _found(hass, od)) == MOST
    assert time.monotonic() - began < 20


async def test_a_device_of_a_hub_is_left_out(hass: HomeAssistant, shed: Any) -> None:
    install_fake(hass, "mqtt")
    await add_fake_entry(hass, ["string"], "mqtt")
    entity_id = er.async_get(hass).async_get_entity_id("sensor", "mqtt", "string_power")
    hass.states.async_set(entity_id, "unavailable")
    hass.states.async_set("sensor.house", "21", {"state_class": "measurement"})
    await _statistics(hass, {entity_id: PUMP, "sensor.house": HOUSE})
    od = await add_off_duty(hass, {})
    assert await _found(hass, od) == []


# ---------------------------------------------------------------------- a device with a rule


async def _fill(hass: HomeAssistant, dev: str, days: dict[int, bool]) -> None:
    numbers = []
    first = min(days)
    for day in range(first, max(days) + 1):
        numbers += [86400, 86400 * days[day], 0] if day in days else [0, 0, 0]
    daily(hass)._totals[dev] = Totals(first, numbers)


def _shown(od: Any, dev: str) -> dict[str, Any] | None:
    od.runtime_data._habits.clear()
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)["season"]


NOW = ("2028-10-06", "2028-10-20")


@pytest.fixture
async def fountain(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> tuple[Any, str]:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime.fromisoformat("2028-10-20T12:30").replace(tzinfo=ZONE).astimezone(UTC))
    install_fake(hass)
    await add_fake_entry(hass, ["fountain"])
    dev = device_id(hass, "fountain")
    od = await add_off_duty(hass, {dev: {**MANUAL, "boot_delay": 90}})
    await _fill(hass, dev, _days("2027-09-20", "2028-10-20", WINTER, NOW))
    return od, dev


async def test_set_off_duty_by_hand_every_winter(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fountain: Any, hass_ws_client: Any, hass_storage: Any
) -> None:
    od, dev = fountain
    # It is on duty: this may be a day on which somebody tries it.
    assert _shown(od, dev) is None
    await od.runtime_data.async_set([dev], None, False)
    found = _shown(od, dev)
    assert found["rule"] == {"rule": "dates", "start": "10-06", "end": "03-28", "boot_delay": 90}
    assert (found["last"], found["now"]) == (["2027-10-03", "2028-03-28"], ["2028-10-06", None])
    # Not one that the weekly summary counts, and nothing was changed.
    snapshot = od.runtime_data.snapshot()["suggestions"]
    assert (snapshot["items"], snapshot["ignored"]) == ([], 0)
    assert od.options["devices"][dev] == {**MANUAL, "boot_delay": 90}
    data = await async_get_config_entry_diagnostics(hass, od)
    assert (data["suggestions"]["seasons"], data["suggestions"]["ignored_seasons"]) == (1, 0)
    assert "2027-10-03" not in json.dumps(data) and "10-06" not in json.dumps(data)
    assert "2027-10-03" not in json.dumps(await export(hass, od.runtime_data))
    assert "2027" not in json.dumps(od.runtime_data.log)

    client = await hass_ws_client(hass)

    async def call(command: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return answer

    # Ignoring another suggestion about it is something else.
    for more in ({}, {"about": "rule"}, {"about": "log"}):
        assert (await call("suggestions/ignore", device_id=dev, **more))["success"]
        assert _shown(od, dev) == found
    assert (await call("suggestions/ignore", device_id=dev, about="season"))["success"]
    assert _shown(od, dev) is None
    assert od.runtime_data.snapshot()["suggestions"]["ignored"] == 1
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _shown(od, dev) is None
    assert od.runtime_data.scanner.saved()["ignored_seasons"] == [dev]
    await call("suggestions/reset")
    assert _shown(od, dev) == found
    assert "ignored_seasons" not in od.runtime_data.scanner.saved()
    # Saved: a rule with dates needs none.
    assert (await call("rule/set", device_id=dev, rule=found["rule"]))["success"]
    assert _shown(od, dev) is None


async def test_the_answer_is_kept_for_a_day(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fountain: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    od, dev = fountain
    await od.runtime_data.async_set([dev], None, False)
    assert _shown(od, dev)
    asked = []
    monkeypatch.setattr(daily(hass), "days", lambda device: asked.append(device) or {})
    for _ in range(3):
        assert next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)["season"]
    assert asked == []
    freezer.tick(timedelta(days=1))
    assert next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)["season"] is None
    assert asked == [dev]


async def test_only_what_somebody_set_by_hand(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, fountain: Any
) -> None:
    od, dev = fountain
    manager = od.runtime_data

    async def rule(new: dict[str, Any]) -> None:
        hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: new}})
        await hass.async_block_till_done()

    # Beside a rule that says something else.
    await rule({"rule": "times", "start": "23:00", "end": "07:00"})
    manager = od.runtime_data
    await manager.async_set([dev], None, False)
    assert _shown(od, dev)["rule"]["second"] == {"rule": "dates", "start": "10-06", "end": "03-28"}
    # Woken for a while, a holiday, a loan, a device of a rule that sees the season by itself.
    await manager.async_wake([dev])
    assert _shown(od, dev) is None
    await manager.async_set([dev], None, False)
    assert _shown(od, dev)
    kept = manager.overrides[dev]
    manager.overrides[dev] = {**kept, "holiday": True}
    assert _shown(od, dev) is None
    manager.overrides[dev] = lend(kept, "Sim Alex", date(2028, 11, 1), dt_util.utcnow())
    assert _shown(od, dev) is None
    manager.overrides[dev] = kept
    hass.states.async_set("switch.plug", "off")
    await rule({"rule": "plug_off", "entity": "switch.plug"})
    od.runtime_data.overrides.clear()
    await od.runtime_data.async_evaluate()
    assert od.runtime_data.devices[dev].off_duty and _shown(od, dev) is None
    # Suggestions are turned off.
    await rule(MANUAL)
    await od.runtime_data.async_set([dev], None, False)
    assert _shown(od, dev)
    hass.config_entries.async_update_entry(od, options={**od.options, "suggestions": False})
    await hass.async_block_till_done()
    assert _shown(od, dev) is None


async def test_back_from_the_second_winter(hass: HomeAssistant, freezer: FrozenDateTimeFactory, fountain: Any) -> None:
    od, dev = fountain
    freezer.move_to(datetime.fromisoformat("2029-04-20T12:30").replace(tzinfo=ZONE).astimezone(UTC))
    await _fill(
        hass, dev, _days("2028-01-20", "2029-04-20", ("2028-01-01", "2028-03-28"), ("2028-10-06", "2029-04-02"))
    )
    found = _shown(od, dev)
    assert (found["rule"]["start"], found["rule"]["end"]) == ("10-06", "03-28")
    # A rule that goes by something else has its own reasons to be back.
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {dev: {"rule": "plug_off", "entity": "switch.plug"}}}
    )
    await hass.async_block_till_done()
    assert _shown(od, dev) is None


async def test_a_store_that_says_anything(hass: HomeAssistant, fountain: Any) -> None:
    od, dev = fountain
    scanner = od.runtime_data.scanner
    for saved, kept in (({}, set()), (None, set()), ("x", set()), ([1, None, dev], {dev})):
        scanner.restore({"ignored_seasons": saved})
        assert scanner.ignored_seasons == kept
    # A device that is gone is forgotten.
    dr.async_get(hass).async_remove_device(dev)
    await hass.async_block_till_done()
    scanner.ignored_seasons = {dev}
    scanner._forget_gone()
    assert scanner.ignored_seasons == set()


def test_seasons_have_the_edges_that_were_seen() -> None:
    days = _days("2028-01-05", "2028-04-30", ("2028-01-01", "2028-03-28"), ("2028-04-15", "2028-04-30"))
    first, second = seasons(days)
    assert first == Season(None, _o("2028-03-28"), _o("2028-01-05"), _o("2028-03-28"))
    assert second == Season(_o("2028-04-15"), None, _o("2028-04-15"), _o("2028-04-30"))
