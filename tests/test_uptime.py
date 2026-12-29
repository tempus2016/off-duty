"""Uptime of a must-stay-on device: the tally per day, the percentage, and the sensor that shows it."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.sensor import UptimeSensor
from custom_components.off_duty.uptime import KEEP_DAYS, KEEP_MONTHS, Uptime, day_by_day, percent

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_stay_on import PLUG, SENSOR, Freezer

UPTIME = "sensor.off_duty_freezer_uptime"
HOUR = 3600
DAY = 24 * HOUR


@pytest.fixture
async def london(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")


@pytest.fixture
def cold(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


def _watch(
    uptime: Uptime, start: datetime, seconds: int, down: bool = False, work: bool = False, step: int = 15
) -> datetime:
    """Look every `step` seconds for `seconds`, seeing the same thing each time. Returns the last moment."""
    at = start
    uptime.note(at, down, work)
    end = start + timedelta(seconds=seconds)
    while at < end:
        at = min(end, at + timedelta(seconds=step))
        uptime.note(at, down, work)
    return at


# ---------------------------------------------------------------------- the percentage


@pytest.mark.parametrize(
    ("known", "down", "expected"),
    [
        (HOUR - 1, 0, None),
        (HOUR, 0, 100.0),
        (30 * DAY, 0, 100.0),
        (30 * DAY, 30 * DAY, 0.0),
        (30 * DAY, 518, 99.98),
        (30 * DAY, 15 * DAY, 50.0),
        # Would round to 100: it never says that nothing happened.
        (30 * DAY, 60, 99.99),
        (DAY, 864, 99.0),
        (3 * HOUR, HOUR, 66.67),
    ],
)
def test_the_percentage(known: float, down: float, expected: float | None) -> None:
    assert percent(known, down) == expected


async def test_nothing_is_said_before_an_hour_is_known(london: None) -> None:
    uptime = Uptime()
    start = datetime(2026, 6, 10, 9, 0, tzinfo=UTC)
    at = _watch(uptime, start, HOUR - 60)
    assert uptime.figures["percent"] is None and uptime.figures["days_7"] is None
    assert uptime.figures["since"] == "2026-06-10"
    _watch(uptime, at, 60)
    assert uptime.figures["percent"] == 100.0 and uptime.figures["days_7"] == 100.0


# ---------------------------------------------------------------------- the tally


async def test_time_down_goes_to_the_day_it_was_on(london: None) -> None:
    """Down from 23:50 to 00:20 at home (BST: an hour ahead of UTC): 10 minutes on one day, 20 on the next."""
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 6, 10, 20, 50, tzinfo=UTC), 2 * HOUR)
    at = _watch(uptime, at, 30 * 60, down=True)
    _watch(uptime, at, 2 * HOUR)
    assert uptime.days["2026-06-10"] == [2 * HOUR + 600, 600, 1, 0]
    assert uptime.days["2026-06-11"] == [2 * HOUR + 1200, 1200, 0, 0]
    # One outage, on the day it began.
    assert uptime.figures["outages_30"] == 1
    assert uptime.figures["downtime_30"] == 1800
    assert uptime.figures["days"][-2:] == [[600, 2 * HOUR + 600, 1, 0], [1200, 2 * HOUR + 1200, 0, 0]]
    assert uptime.figures["days"][:-2] == [None] * 28


@pytest.mark.parametrize(("day", "hours"), [("2026-03-29", 23), ("2026-10-25", 25), ("2026-06-10", 24)])
async def test_a_day_the_clock_changes_has_its_real_length(london: None, day: str, hours: int) -> None:
    uptime = Uptime()
    start = datetime.fromisoformat(f"{day}T12:00:00+00:00") - timedelta(days=1)
    _watch(uptime, start, 2 * DAY, step=300)
    assert uptime.days[day][0] == hours * HOUR


async def test_a_short_outage_adds_its_seconds_but_is_not_counted(london: None) -> None:
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 6, 10, 9, 0, tzinfo=UTC), 2 * HOUR)
    for _ in range(12):
        at = _watch(uptime, at, 45, down=True)
        at = _watch(uptime, at, 300)
    assert uptime.days["2026-06-10"][1:3] == [12 * 45, 0]
    assert uptime.figures["outages_30"] == 0 and uptime.figures["downtime_30"] == 540
    assert uptime.figures["percent"] < 100
    # A minute is an outage, and one that goes on is not counted again.
    at = _watch(uptime, at, 60, down=True)
    assert uptime.days["2026-06-10"][2] == 1
    _watch(uptime, at, 600, down=True)
    assert uptime.days["2026-06-10"][2] == 1
    assert uptime.figures["outages_7"] == 1


async def test_time_worked_on_is_kept_apart(london: None) -> None:
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 6, 10, 9, 0, tzinfo=UTC), 2 * HOUR)
    # Down all through the work: planned, so it is no downtime and no outage.
    at = _watch(uptime, at, HOUR, down=True, work=True)
    at = _watch(uptime, at, HOUR)
    assert uptime.days["2026-06-10"] == [3 * HOUR, 0, 0, HOUR]
    assert uptime.figures["percent"] == 100.0
    assert uptime.figures["maintenance_30"] == HOUR
    # Still down when the work ends: the outage starts there.
    at = _watch(uptime, at, 600, down=True, work=True)
    _watch(uptime, at, 30, down=True)
    assert uptime.days["2026-06-10"][1:3] == [30, 0]


async def test_time_nobody_looked_is_not_counted(london: None) -> None:
    """Home Assistant hung, or its computer slept: between two looks that far apart nothing is known."""
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 6, 10, 9, 0, tzinfo=UTC), HOUR, down=True)
    uptime.note(at + timedelta(hours=5), True, False)
    assert uptime.days["2026-06-10"] == [HOUR, HOUR, 1, 0]


async def test_only_the_last_30_days_are_kept(london: None) -> None:
    uptime = Uptime()
    start = datetime(2026, 6, 1, 11, 0, tzinfo=UTC)
    at = _watch(uptime, start, HOUR, down=True)
    for _ in range(40):
        at = _watch(uptime, at + timedelta(hours=23), HOUR)
    assert len(uptime.days) == KEEP_DAYS
    assert min(uptime.days) == "2026-06-12" and max(uptime.days) == "2026-07-11"
    # The bad first day is gone, and so are its numbers.
    assert uptime.figures["percent"] == 100.0 and uptime.figures["outages_30"] == 0
    assert uptime.figures["since"] == "2026-06-12"
    assert len(uptime.figures["days"]) == KEEP_DAYS and None not in uptime.figures["days"]
    # The week is the last 7 of them.
    uptime.days["2026-07-04"][1:3] = [HOUR, 1]
    uptime.days["2026-07-05"][1:3] = [HOUR / 2, 2]
    uptime.refresh(at)
    assert uptime.figures["days_7"] == percent(7 * HOUR, HOUR / 2)
    assert uptime.figures["outages_7"] == 2 and uptime.figures["outages_30"] == 3


async def test_the_tally_asks_to_be_saved_on_changes_and_once_an_hour(london: None) -> None:
    uptime = Uptime()
    at = datetime(2026, 6, 10, 9, 0, tzinfo=UTC)
    assert uptime.note(at, False, False)
    asked = [uptime.note(at + timedelta(seconds=15 * n), False, False) for n in range(1, 241)]
    assert asked.count(True) == 1 and asked[-1]
    at += timedelta(hours=1, seconds=15)
    assert uptime.note(at, True, False)
    assert not uptime.note(at + timedelta(seconds=15), True, False)
    assert uptime.note(at + timedelta(seconds=30), False, False)
    # And at midnight at home (23:00 UTC in summer).
    late = datetime(2026, 6, 10, 22, 59, 50, tzinfo=UTC)
    uptime.note(late, False, False)
    assert uptime.note(late + timedelta(seconds=15), False, False)


# ---------------------------------------------------------------------- what the store has


async def test_a_reload_goes_on_counting_and_a_restart_does_not_guess(london: None) -> None:
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 6, 10, 9, 0, tzinfo=UTC), HOUR)
    at = _watch(uptime, at, 120, down=True)
    saved = uptime.saved()
    assert saved["days"] == {"2026-06-10": [HOUR + 120, 120, 1, 0]}
    later = at + timedelta(seconds=4)

    reloaded = Uptime.restored(saved, True, later)
    reloaded.note(later, True, False)
    assert reloaded.days["2026-06-10"] == [HOUR + 124, 124, 1, 0]

    # Home Assistant was off for 20 minutes: not up, not down. The device is still down: the same outage.
    after = at + timedelta(minutes=20)
    restarted = Uptime.restored(saved, False, after)
    assert restarted.figures["percent"] == percent(HOUR + 120, 120)
    restarted.note(after, True, False)
    _watch(restarted, after, 300, down=True)
    assert restarted.days["2026-06-10"] == [HOUR + 420, 420, 1, 0]

    # Back when Home Assistant is: the outage is over, and the next one counts.
    back = Uptime.restored(saved, False, after)
    at = _watch(back, after, 300)
    _watch(back, at, 90, down=True)
    assert back.days["2026-06-10"] == [HOUR + 510, 210, 2, 0]


async def test_a_short_outage_before_a_restart_is_counted_when_it_goes_on(london: None) -> None:
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 6, 10, 9, 0, tzinfo=UTC), HOUR)
    at = _watch(uptime, at, 30, down=True)
    assert uptime.saved()["outage"] == 30 and not uptime.saved()["counted"]
    after = at + timedelta(minutes=10)
    restarted = Uptime.restored(uptime.saved(), False, after)
    _watch(restarted, after, 45, down=True)
    assert restarted.days["2026-06-10"][1:3] == [75, 1]


@pytest.mark.parametrize(
    "saved",
    [
        None,
        {},
        7,
        {"days": None},
        {
            "days": {
                "2026-06-09": [10, 5],
                "nonsense": [1, 2, 3, 4],
                "2026-06-08": "abcd",
                "2026-06-07": [1, None, 2, 3],
            }
        },
        {"days": {}, "at": 5, "outage": "long"},
    ],
)
async def test_a_store_without_it_or_with_nonsense_starts_empty(london: None, saved: Any) -> None:
    now = datetime(2026, 6, 10, 9, 0, tzinfo=UTC)
    for reloading in (True, False):
        uptime = Uptime.restored(saved, reloading, now)
        assert uptime.days == {} and uptime.at is None
        assert uptime.figures["percent"] is None and uptime.figures["since"] is None
        assert uptime.figures["days"] == [None] * KEEP_DAYS


async def test_old_days_in_the_store_are_dropped(london: None) -> None:
    saved = {"days": {"2026-04-01": [DAY, DAY, 3, 0], "2026-06-09": [DAY, 0, 0, 0]}}
    uptime = Uptime.restored(saved, False, datetime(2026, 6, 10, 9, 0, tzinfo=UTC))
    assert list(uptime.days) == ["2026-06-09"]
    assert uptime.figures["percent"] == 100.0


# ---------------------------------------------------------------------- month by month


def _rows(uptime: Uptime) -> dict[str, dict[str, Any]]:
    return {row.pop("month"): row for row in uptime.by_month()["months"]}


async def test_the_months_say_the_same_as_the_30_days(london: None) -> None:
    """Over the end of a month, with an outage over it, work, and time nobody watched."""
    uptime = Uptime()
    start = datetime(2026, 11, 28, 9, 0, tzinfo=UTC)
    at = _watch(uptime, start, 2 * DAY + 14 * HOUR, step=300)
    at = _watch(uptime, at, 2 * HOUR, down=True, step=60)
    at = _watch(uptime, at, HOUR, work=True, step=300)
    at = _watch(uptime, at + timedelta(hours=5), 3 * HOUR, step=300)
    rows = _rows(uptime)
    assert list(rows) == ["2026-12", "2026-11"]
    # 2 days and 15 hours of November were counted, and the outage began in it.
    assert rows["2026-11"] == {
        "percent": percent(2 * DAY + 15 * HOUR, HOUR),
        "down": HOUR,
        "outages": 1,
        "work": 0,
        "unwatched": 0,
    }
    assert rows["2026-12"] == {
        "percent": percent(4 * HOUR, HOUR),
        "down": HOUR,
        "outages": 0,
        "work": HOUR,
        "unwatched": 5 * HOUR,
    }
    [total] = uptime.by_month()["totals"]
    shown = uptime.figures
    assert (total["percent"], total["down"], total["outages"], total["work"]) == (
        shown["percent"],
        shown["downtime_30"],
        shown["outages_30"],
        shown["maintenance_30"],
    )
    assert uptime.by_month()["since"] == start.isoformat()


async def test_the_months_are_of_the_same_moment_as_the_30_days(london: None) -> None:
    """The figures are worked out once a minute. On one page the two must not say two things in between."""
    uptime = Uptime()
    at = _watch(uptime, datetime(2026, 12, 2, 9, 0, tzinfo=UTC), 2 * HOUR)
    at = _watch(uptime, at, 600, down=True)
    for _ in range(30):
        at = _watch(uptime, at, 7, step=7)
        [row] = uptime.by_month()["months"]
        assert (row["percent"], row["down"]) == (uptime.figures["percent"], uptime.figures["downtime_30"])
        assert row["unwatched"] == 0


async def test_two_years_are_kept_and_a_clock_that_is_ahead_does_not_cost_them(london: None) -> None:
    uptime = Uptime()
    at = datetime(2027, 1, 10, 12, 0, tzinfo=UTC)
    for _ in range(30):
        at = _watch(uptime, at, 2 * HOUR, step=300)
        at += timedelta(days=30.44)
    at -= timedelta(days=30.44)
    # The oldest goes on the day after a new one began.
    assert KEEP_MONTHS <= len(uptime.months) <= KEEP_MONTHS + 1
    found = uptime.by_month()
    assert len(found["months"]) == KEEP_MONTHS and len(found["totals"]) == 2
    assert found["months"][0]["month"] == "2029-06" and found["months"][-1]["month"] == "2027-07"
    assert sum(row["unwatched"] for row in found["months"]) == sum(row["unwatched"] for row in found["totals"])
    before = dict(uptime.months)
    # Ten years ahead for a moment: the days are gone, the months are not.
    uptime.note(at + timedelta(days=3650), False, False)
    uptime.note(at + timedelta(seconds=60), False, False)
    assert {month: uptime.months[month] for month in list(before)[1:]} == dict(list(before.items())[1:])


async def test_since_a_clock_that_was_wrong_at_first(london: None) -> None:
    uptime = Uptime()
    uptime.note(datetime(1970, 1, 1, 5, tzinfo=UTC), False, False)
    assert uptime.since is None and uptime.by_month()["months"] == []
    uptime.note(datetime(2031, 1, 1, 5, tzinfo=UTC), False, False)
    now = datetime(2026, 12, 2, tzinfo=UTC)
    uptime.note(now, False, False)
    assert uptime.since == now and list(_rows(uptime)) == ["2026-12"]


async def test_a_store_from_before_the_months_gives_what_its_days_have(london: None) -> None:
    now = datetime(2026, 12, 10, 12, 0, tzinfo=UTC)
    # The first day was watched for 10 hours: the count began at 14:00.
    days = {"2026-11-29": [9 * HOUR, 0, 0, HOUR], "2026-11-30": [DAY, 600, 2, 0], "2026-12-01": [DAY, 0, 0, 0]}
    uptime = Uptime.restored({"days": days}, False, now)
    assert uptime.since == datetime(2026, 11, 29, 14, 0, tzinfo=UTC)
    rows = _rows(uptime)
    assert rows["2026-11"] == {
        "percent": percent(DAY + 9 * HOUR, 600),
        "down": 600,
        "outages": 2,
        "work": HOUR,
        "unwatched": 0,
    }
    assert rows["2026-12"]["unwatched"] == 8 * DAY + 12 * HOUR
    again = Uptime.restored(uptime.saved(), False, now)
    assert (again.months, again.since) == (uptime.months, uptime.since)


async def test_the_change_of_the_clock_is_no_time_that_was_missed(london: None) -> None:
    uptime = Uptime()
    _watch(uptime, datetime(2026, 9, 30, 23, 0, tzinfo=UTC), 31 * DAY + HOUR, step=300)
    row = _rows(uptime)["2026-10"]
    assert uptime.months["2026-10"][0] == 31 * DAY + HOUR and row["unwatched"] == 0


# ---------------------------------------------------------------------- the sensor


def _shown(cold: Freezer) -> dict[str, Any]:
    return cold.od.runtime_data.snapshot()["devices"][0]["uptime"]


def _tally(cold: Freezer) -> list[float]:
    """Seconds known, seconds down, outages and seconds worked on, over every day there is."""
    days = cold.od.runtime_data.devices[cold.dev].uptime.days.values()
    return [round(sum(day[n] for day in days)) for n in range(4)]


async def _hours(cold: Freezer, hours: float) -> None:
    for _ in range(round(hours * 12)):
        await cold.wait(300)


async def test_the_sensor_is_unknown_and_then_a_percentage(cold: Freezer) -> None:
    await cold.start()
    state = cold.hass.states.get(UPTIME)
    assert state.state == "unknown"
    assert state.attributes["unit_of_measurement"] == "%" and state.attributes["state_class"] == "measurement"
    assert state.attributes["device_id"] == cold.dev
    await _hours(cold, 1)
    state = cold.hass.states.get(UPTIME)
    assert state.state == "100.0"
    assert state.attributes["days_7"] == 100.0
    assert state.attributes["outages_30"] == 0 and state.attributes["outages_7"] == 0
    assert state.attributes["downtime_30"] == 0 and state.attributes["maintenance_30"] == 0
    assert state.attributes["since"] is not None
    assert _shown(cold)["percent"] == 100.0 and len(_shown(cold)["days"]) == 30


async def test_a_switch_that_is_off_is_downtime(cold: Freezer) -> None:
    await cold.start()
    await _hours(cold, 2)
    known = _tally(cold)[0]
    await cold.plug("off")
    await cold.wait(30)
    assert _tally(cold) == [known + 30, 30, 0, 0]
    await cold.wait(60)
    await cold.plug("on")
    await cold.wait(60)
    assert _tally(cold) == [known + 150, 90, 1, 0]
    state = cold.hass.states.get(UPTIME)
    assert state.state == str(percent(known + 150, 90))
    assert state.attributes["downtime_30"] == 90 and state.attributes["outages_30"] == 1


async def test_a_device_that_is_unavailable_is_downtime(cold: Freezer) -> None:
    await cold.start()
    await _hours(cold, 2)
    known = _tally(cold)[0]
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.wait(0)
    await cold.wait(120)
    cold.hass.states.async_set(SENSOR, "42")
    await cold.wait(0)
    await cold.wait(60)
    assert _tally(cold) == [known + 180, 120, 1, 0]
    # A plug that does not answer says nothing about the freezer.
    await cold.plug("unavailable")
    await cold.wait(120)
    assert _tally(cold) == [known + 300, 120, 1, 0]


async def test_working_on_it_is_not_downtime(cold: Freezer) -> None:
    await cold.start()
    await _hours(cold, 2)
    known = _tally(cold)[0]
    await cold.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": cold.dev}, blocking=True)
    await cold.plug("off")
    await cold.wait(300)
    await cold.plug("on")
    await cold.hass.services.async_call(DOMAIN, "end_maintenance", {"device_id": cold.dev}, blocking=True)
    await cold.wait(60)
    assert _tally(cold) == [known + 60, 0, 0, 300]
    state = cold.hass.states.get(UPTIME)
    assert state.state == "100.0" and state.attributes["maintenance_30"] == 300


async def test_the_state_is_not_written_on_every_look(cold: Freezer) -> None:
    await cold.start()
    await _hours(cold, 2)
    await cold.plug("off")
    await cold.wait(1)
    written: list[str] = []
    cold.hass.bus.async_listen(
        "state_changed", lambda e: written.append(e.data["entity_id"]) if e.data["entity_id"] == UPTIME else None
    )
    for _ in range(20):
        await cold.wait(15)
    await cold.hass.async_block_till_done()
    # Five minutes down: about once a minute, not 20 times.
    assert 4 <= len(written) <= 6


async def test_the_days_for_the_dashboard_card(cold: Freezer) -> None:
    """The same days as the bars of the panel, and nothing in them that grows while all is well."""
    await cold.start()
    about = cold.hass.states.get(UPTIME).attributes
    assert len(about["days"]) == 30 and about["days"][:-1] == [None] * 29 and about["outage_days"] == []
    assert about["today"] == _shown(cold)["today"]
    await _hours(cold, 2)
    about = cold.hass.states.get(UPTIME).attributes
    assert about["days"][-1] == 0
    written: list[str] = []
    cold.hass.bus.async_listen(
        "state_changed", lambda e: written.append(e.data["entity_id"]) if e.data["entity_id"] == UPTIME else None
    )
    for _ in range(20):
        await cold.wait(15)
    await cold.hass.async_block_till_done()
    assert written == [], "a device that is there gives no new state"

    await cold.plug("off")
    await cold.wait(30)
    await cold.plug("on")
    await cold.wait(60)
    about = cold.hass.states.get(UPTIME).attributes
    assert (about["days"][-1], about["outage_days"]) == (30, []), "too short to be an outage, as in the panel"
    await cold.plug("off")
    await cold.wait(90)
    await cold.plug("on")
    await cold.wait(60)
    about = cold.hass.states.get(UPTIME).attributes
    assert (about["days"][-1], about["outage_days"]) == (120, [about["today"]])


def test_the_days_are_red_when_the_panel_says_so() -> None:
    """[seconds down, seconds known, outages, seconds worked on], the oldest first."""
    days = [
        None,
        [0, 0, 0, 0],
        [0, 0, 0, 900],
        [0, 80000, 0, 900],
        [59, 80000, 0, 0],
        [60, 80000, 0, 0],
        [5, 80000, 1, 0],
    ]
    assert day_by_day({"today": "2027-01-02", "days": days}) == {
        "today": "2027-01-02",
        "days": [None, None, "work", 0, 59, 60, 5],
        "outage_days": ["2027-01-01", "2027-01-02"],
    }
    assert day_by_day({}) == {"today": None, "days": [], "outage_days": []}


async def test_the_days_are_not_kept_in_the_history(cold: Freezer) -> None:
    await cold.start()
    assert UptimeSensor._unrecorded_attributes == {"today", "days", "outage_days"}
    assert cold.hass.states.get(UPTIME).state_info["unrecorded_attributes"] >= {"today", "days", "outage_days"}


async def test_the_tally_survives_a_reload(cold: Freezer) -> None:
    await cold.start()
    await _hours(cold, 2)
    await cold.plug("off")
    await cold.wait(90)
    before = _tally(cold)
    assert before[1:3] == [90, 1]
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.hass.async_block_till_done()
    assert _tally(cold) == before
    await cold.wait(30)
    assert _tally(cold) == [before[0] + 30, 120, 1, 0]


def _stored(dev: str, **state: Any) -> dict[str, Any]:
    rule = {"rule": "must_stay_on", "entity": PLUG}
    saved = {"rule": rule, "missing": False, "switched_off": False, "was_on": True, **state}
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}


async def _restart(cold: Freezer, hass_storage: dict[str, Any], plug: str, **state: Any) -> None:
    """Home Assistant starts with this in the store."""
    hass = cold.hass
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    cold.dev = device_id(hass, "freezer")
    hass_storage["off_duty"] = _stored(cold.dev, **state)
    hass.states.async_set(PLUG, plug)
    hass.set_state(CoreState.starting)
    cold.od = await add_off_duty(hass, {cold.dev: {"rule": "must_stay_on", "entity": PLUG}})
    # While Home Assistant starts nothing is counted: every device is unavailable for a moment then.
    await cold.wait(120)
    hass.set_state(CoreState.running)
    cold.od.runtime_data._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await cold.wait(0)
    await cold.wait(1)


async def test_a_restart_in_the_middle_of_an_outage(cold: Freezer, hass_storage: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    today = dt_util.as_local(now).date().isoformat()
    tally = {
        "days": {today: [2 * HOUR, 200, 1, 0]},
        "at": (now - timedelta(minutes=30)).isoformat(),
        "down": True,
        "work": False,
        "outage": 200,
        "counted": True,
    }
    await _restart(cold, hass_storage, "off", uptime=tally)
    # The 30 minutes Home Assistant was away, and the 2 it took to start, are not known.
    assert _tally(cold) == [2 * HOUR + 1, 201, 1, 0]
    await cold.wait(59)
    assert _tally(cold) == [2 * HOUR + 60, 260, 1, 0]
    assert cold.hass.states.get(UPTIME).state == str(percent(2 * HOUR + 60, 260))


@pytest.mark.parametrize("state", [{}, {"uptime": None}, {"uptime": 3}, {"uptime": {"days": [1, 2]}}])
async def test_a_store_from_before_loads(cold: Freezer, hass_storage: dict[str, Any], state: dict[str, Any]) -> None:
    await _restart(cold, hass_storage, "on", **state)
    assert cold.hass.states.get(UPTIME).state == "unknown"
    assert _tally(cold) == [1, 0, 0, 0]
    await _hours(cold, 1)
    assert cold.hass.states.get(UPTIME).state == "100.0"


async def test_the_sensor_goes_with_the_rule(cold: Freezer) -> None:
    await cold.start()
    registry = er.async_get(cold.hass)
    assert registry.async_get(UPTIME).unique_id == f"{cold.dev}_uptime"
    options = {**cold.od.options, "devices": {cold.dev: {"rule": "manual"}}}
    cold.hass.config_entries.async_update_entry(cold.od, options=options)
    await cold.hass.async_block_till_done()
    assert registry.async_get(UPTIME) is None and cold.hass.states.get(UPTIME) is None
    assert cold.od.runtime_data.snapshot()["devices"][0]["uptime"] is None
    # And a device with an off-duty rule never has one.
    assert "uptime" not in cold.od.runtime_data.devices[cold.dev].saved()


async def _months(cold: Freezer, client: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/uptime/months", "device_id": cold.dev})
    return await client.receive_json()


async def test_the_months_in_the_panel(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    client = await hass_ws_client(cold.hass)
    await cold.wait(300)
    found = (await _months(cold, client))["result"]
    assert found["months"][0]["percent"] is None and found["totals"][0]["down"] == 0
    await client.send_json_auto_id({"type": "off_duty/uptime/months", "device_id": "nobody"})
    assert (await client.receive_json())["error"]["code"] == "not_found"


async def test_another_rule_stops_the_count_and_keeps_it(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    await _hours(cold, 0.25)
    before = _tally(cold)
    entry, must = cold.od, dict(cold.od.options)

    async def rule(options: dict[str, Any]) -> None:
        cold.hass.config_entries.async_update_entry(entry, options=options)
        await cold.hass.async_block_till_done()

    await cold.plug("off")
    await cold.wait(90)
    down = _tally(cold)
    assert down[1:3] == [90, 1]
    await rule({**must, "devices": {cold.dev: {"rule": "dates", "start": "01-01", "end": "01-02"}}})
    state = cold.od.runtime_data.devices[cold.dev]
    assert not state.must_stay_on and cold.od.runtime_data.snapshot()["devices"][0]["uptime"] is None
    await cold.wait(300)
    assert _tally(cold) == down
    assert (await _months(cold, await hass_ws_client(cold.hass)))["error"]["code"] == "not_found"
    await rule(must)
    # Off again for a minute: another outage, because nobody saw what was in between.
    await cold.wait(60)
    await cold.wait(60)
    assert before[0] < down[0] < _tally(cold)[0] and _tally(cold)[2] == 2


async def test_deleted_with_the_rule_and_back_with_the_undo(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    await _hours(cold, 0.25)
    months = dict(cold.od.runtime_data.devices[cold.dev].uptime.months)
    client = await hass_ws_client(cold.hass)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": cold.dev})
    undo = (await client.receive_json())["result"]["undo"]
    await cold.hass.async_block_till_done()
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": undo})
    assert (await client.receive_json())["success"]
    await cold.hass.async_block_till_done()
    back = cold.od.runtime_data.devices[cold.dev].uptime.months
    assert back.keys() == months.keys() and all(back[key][0] >= round(months[key][0]) for key in months)
