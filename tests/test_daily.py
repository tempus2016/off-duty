"""How long each device was off duty on each day: what is counted, and the file it is kept in (daily.py)."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.const import EVENT_HOMEASSISTANT_FINAL_WRITE
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import HomeAssistantError
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.backup import async_pre_backup
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.daily import KEEP_DAYS, LONGEST_DAY, MAX_SPAN, Daily, Day, Totals, daily, split
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.timeline import BAD, OFF, ON
from custom_components.off_duty.uptime import MAX_GAP_SECONDS

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

STORE = "off_duty.daily"
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
MUST = {"rule": "must_stay_on"}
ZONE = ZoneInfo("Europe/Amsterdam")
HOUR = 3600
DAY = 24 * HOUR
NEW_YEAR = date(2027, 1, 1)
FIRST = NEW_YEAR.toordinal()


def _at(*when: int, zone: Any = ZONE) -> datetime:
    return datetime(*when, tzinfo=zone).astimezone(UTC)


# ---------------------------------------------------------------- the days of one device


def test_seconds_add_up_by_what_the_device_was() -> None:
    totals = Totals()
    for seconds, kind in ((100, ON), (50.5, OFF), (20, BAD), (30, OFF)):
        totals.add(FIRST, seconds, kind)
    assert totals.of(FIRST) == Day(200.5, 80.5, 20)
    assert totals.of(FIRST - 1) is None and totals.of(FIRST + 1) is None


def test_a_day_nobody_watched_is_not_a_day_without_off_duty() -> None:
    totals = Totals()
    totals.add(FIRST, DAY, ON)
    totals.add(FIRST + 3, DAY, OFF)
    assert [totals.of(FIRST + at) for at in range(4)] == [Day(DAY, 0, 0), None, None, Day(DAY, DAY, 0)]
    # Together: only what is known counts.
    assert totals.of(FIRST - 5, 20) == Day(2 * DAY, DAY, 0)
    assert totals.of(FIRST + 1, 2) is None
    assert totals.text() == "86400,,,86400 86400"


def test_a_clock_that_is_put_back_adds_to_the_days_before() -> None:
    totals = Totals()
    totals.add(FIRST, 60, ON)
    totals.add(FIRST - 2, 60, OFF)
    assert (totals.first, totals.text()) == (FIRST - 2, "60 60,,60")


def test_a_clock_that_is_years_off_changes_nothing() -> None:
    totals = Totals()
    totals.add(FIRST, 60, ON)
    totals.add(FIRST + MAX_SPAN, 60, OFF)
    totals.add(FIRST - MAX_SPAN, 60, OFF)
    assert (totals.first, totals.text()) == (FIRST, "60")


def test_no_day_has_more_seconds_than_a_day() -> None:
    totals = Totals()
    for _ in range(30):
        totals.add(FIRST, HOUR, OFF)
    assert totals.of(FIRST) == Day(LONGEST_DAY, LONGEST_DAY, 0)


def test_the_text_and_back() -> None:
    totals = Totals(FIRST, (86400, 0, 0, 0, 0, 0, 86399.6, 100.4, 0, 500, 20, 30))
    assert totals.text() == "86400,,86400 100,500 20 30"
    back = Totals.read({"from": NEW_YEAR.isoformat(), "days": totals.text()})
    assert back is not None and back.first == FIRST and back.text() == totals.text()


@pytest.mark.parametrize(
    ("days", "good"),
    [
        ("86400 100,x,100", "86400 100,,100"),
        ("86400 100,1.5,100", "86400 100,,100"),
        ("999999 -5,60 90", "90000,60 60"),
        # Three numbers that were rounded, each by itself.
        ("10 6 5", "10 6 4"),
        ("nan,inf,60", ",,60"),
    ],
)
def test_a_day_that_cannot_be_read_is_not_known(days: str, good: str) -> None:
    found = Totals.read({"from": "2027-01-01", "days": days})
    assert found is not None and found.text() == good


@pytest.mark.parametrize(
    "saved", [None, [], "x", {}, {"from": "2027-01-01"}, {"from": "x", "days": "1"}, {"from": "2027-01-01", "days": 5}]
)
def test_what_is_no_device_is_left_out(saved: Any) -> None:
    assert Totals.read(saved) is None


def test_old_days_go_and_so_does_an_empty_start() -> None:
    totals = Totals(FIRST, (60, 0, 0, 0, 0, 0, 0, 0, 0, 70, 0, 0))
    totals.clip(FIRST)
    assert (totals.first, totals.text()) == (FIRST, "60,,,70")
    totals.clip(FIRST + 1)
    assert (totals.first, totals.text()) == (FIRST + 3, "70")
    totals.clip(FIRST + 100)
    assert not len(totals)


# ---------------------------------------------------------------- which day it is


def test_midnight_is_the_one_at_home() -> None:
    assert split(_at(2027, 1, 1, 23, 59, 50), _at(2027, 1, 2, 0, 0, 5), ZONE) == [(FIRST, 10), (FIRST + 1, 5)]


@pytest.mark.parametrize(("day", "hours"), [((2027, 3, 28), 23), ((2027, 10, 31), 25), ((2027, 6, 1), 24)])
def test_a_day_on_which_the_clock_changes(day: tuple[int, int, int], hours: int) -> None:
    start = _at(*day)
    after = date(*day) + timedelta(days=1)
    end = _at(after.year, after.month, after.day)
    assert split(start, end, ZONE) == [(date(*day).toordinal(), hours * HOUR)]
    # In steps, as Off Duty looks: nothing is lost or counted twice.
    found, at = 0.0, start
    while at < end:
        found += sum(
            seconds for _, seconds in split(at, at + timedelta(minutes=7), ZONE) if _ == date(*day).toordinal()
        )
        at += timedelta(minutes=7)
    assert found == hours * HOUR


# ---------------------------------------------------------------- the looks


@pytest.fixture
async def clock(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> FrozenDateTimeFactory:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(_at(2027, 1, 1, 12))
    return freezer


async def test_what_was_seen_holds_until_the_next_look(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    counted = Daily(hass)
    await counted.async_load()
    now = dt_util.utcnow()
    counted.look(now, {"a": ON, "b": OFF})
    counted.look(now + timedelta(seconds=15), {"a": OFF, "b": OFF})
    # A new one is counted from its first look, and one that is not watched any more is not counted on.
    counted.look(now + timedelta(seconds=25), {"a": ON, "c": ON})
    counted.look(now + timedelta(seconds=30), {"a": ON, "c": ON})
    assert counted.days("a") == {NEW_YEAR: Day(30, 10, 0)}
    assert counted.days("b") == {NEW_YEAR: Day(15, 15, 0)}
    assert counted.days("c") == {NEW_YEAR: Day(5, 0, 0)}
    assert counted.days("nobody") == {}


async def test_time_nobody_looked_is_not_known(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    counted = Daily(hass)
    await counted.async_load()
    now = dt_util.utcnow()
    for seconds in (0, 60, 61 + MAX_GAP_SECONDS, 71 + MAX_GAP_SECONDS, 40):
        counted.look(now + timedelta(seconds=seconds), {"a": OFF})
    assert counted.days("a") == {NEW_YEAR: Day(70, 70, 0)}


async def test_a_clock_from_before_off_duty_counts_nothing(hass: HomeAssistant) -> None:
    counted = Daily(hass)
    await counted.async_load()
    for seconds in (0, 15):
        counted.look(datetime(1970, 1, 1, 12, tzinfo=UTC) + timedelta(seconds=seconds), {"a": OFF})
    assert counted.counts == {"devices": 0, "days": 0}


async def test_once_an_hour_it_is_written_and_what_is_too_old_goes(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["tv"])
    known = device_id(hass, "tv")
    old = NEW_YEAR - timedelta(days=KEEP_DAYS)
    month_ago = NEW_YEAR - timedelta(days=31)
    hass_storage[STORE] = {
        "version": 1,
        "minor_version": 1,
        "key": STORE,
        "data": {
            "devices": {
                "a": {"from": old.isoformat(), "days": "86400,86400 5"},
                # Not watched now. Home Assistant knows the first one, and forgot the others.
                known: {"from": month_ago.isoformat(), "days": "86400"},
                "gone": {"from": month_ago.isoformat(), "days": "86400"},
                "just_gone": {"from": month_ago.isoformat(), "days": "86400,60"},
                "years_ahead": {"from": "2035-01-01", "days": "60"},
            }
        },
    }
    counted = Daily(hass)
    await counted.async_load()
    now = dt_util.utcnow()
    counted.look(now, {"a": ON})
    counted.look(now + timedelta(minutes=4), {"a": ON})
    assert counted.counts["devices"] == 5
    for minutes in range(8, 65, 4):
        counted.look(now + timedelta(minutes=minutes), {"a": ON})
    clock.tick(5)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    saved = hass_storage[STORE]["data"]["devices"]
    assert set(saved) == {"a", known, "just_gone"}
    assert saved["a"]["from"] == (old + timedelta(days=1)).isoformat()
    assert saved["a"]["days"].startswith("86400 5,,") and saved["a"]["days"].endswith(",3840")


@pytest.mark.parametrize("wrong", [HomeAssistantError, OSError, ValueError])
async def test_a_file_that_cannot_be_read_is_left_alone(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, wrong: type[Exception], caplog: pytest.LogCaptureFixture
) -> None:
    counted = Daily(hass)
    with patch.object(counted._store, "async_load", side_effect=wrong("private")):
        await counted.async_load()
    assert "could not be read" in caplog.text and "private" not in caplog.text
    now = dt_util.utcnow()
    counted.look(now, {"a": OFF})
    counted.look(now + timedelta(seconds=9), {"a": OFF})
    assert counted.days("a") == {NEW_YEAR: Day(9, 9, 0)}
    with patch.object(counted._store, "async_save") as save, patch.object(counted._store, "async_delay_save") as later:
        await counted.async_save()
        counted.async_save_later()
    assert not save.called and not later.called


async def test_a_file_of_a_newer_off_duty_is_left_alone(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    newer = {"version": 2, "minor_version": 1, "key": STORE, "data": {"something": "else"}}
    hass_storage[STORE] = dict(newer)
    counted = Daily(hass)
    await counted.async_load()
    await counted.async_save()
    assert hass_storage[STORE] == newer


# ---------------------------------------------------------------- what the panel gets


async def _with(hass: HomeAssistant, **devices: Totals) -> Daily:
    counted = Daily(hass)
    await counted.async_load()
    counted._totals = devices
    return counted


async def test_thirty_days(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    clock.move_to(_at(2027, 4, 10, 12))
    today = date(2027, 4, 10).toordinal()
    totals = Totals()
    totals.add(today - 40, DAY, OFF)
    totals.add(today - 1, DAY, ON)
    totals.add(today, 12 * HOUR, OFF)
    shown = (await _with(hass, tv=totals)).shown(["tv", "new"], "month")
    assert (shown["span"], shown["today"], shown["since"]) == ("month", "2027-04-10", "2027-03-01")
    assert len(shown["columns"]) == 30
    assert shown["columns"][0] == ["2027-03-12", DAY] and shown["columns"][-1] == ["2027-04-10", DAY]
    # The clock went forward.
    assert [one for one in shown["columns"] if one[1] != DAY] == [["2027-03-28", 23 * HOUR]]
    tv, new = shown["devices"]
    assert tv["bars"] == [None] * 28 + [[DAY, 0, 0], [12 * HOUR, 12 * HOUR, 0]]
    # Of these 30 days, and not of the one before them.
    assert (tv["known"], tv["off"], tv["bad"]) == (36 * HOUR, 12 * HOUR, 0)
    assert new == {"id": "new", "from": None, "known": 0, "off": 0, "bad": 0, "bars": [None] * 30}


@pytest.mark.parametrize("now", [(2027, 4, 5), (2027, 4, 7), (2027, 4, 11), (2026, 12, 31), (2028, 2, 29)])
async def test_a_year_in_weeks_from_monday(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, now: tuple[int, int, int]
) -> None:
    clock.move_to(_at(*now, 12))
    today = date(*now)
    totals = Totals()
    for back in range(KEEP_DAYS):
        totals.add(today.toordinal() - back, DAY, OFF if back % 2 else ON)
    shown = (await _with(hass, tv=totals)).shown(["tv"], "year")
    days = [date.fromisoformat(day) for day, _ in shown["columns"]]
    assert len(days) == 53 and all(day.weekday() == 0 for day in days)
    assert days[-1] <= today < days[-1] + timedelta(days=7)
    # At least a year, and no more than what is kept.
    assert 365 <= (today - days[0]).days + 1 <= KEEP_DAYS
    bars = shown["devices"][0]["bars"]
    assert all(known == 7 * DAY and off in (3 * DAY, 4 * DAY) for known, off, _ in bars[:-1])
    assert bars[-1][0] == (today.weekday() + 1) * DAY
    assert sum(known for known, _, _ in bars) == shown["devices"][0]["known"]
    assert sorted({seconds for _, seconds in shown["columns"]}) == [7 * DAY - HOUR, 7 * DAY, 7 * DAY + HOUR]


async def test_a_few_seconds_on_a_day_to_come_are_not_told(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    totals = Totals()
    totals.add(FIRST, 60, ON)
    totals.add(FIRST + 5, 60, OFF)
    assert (await _with(hass, tv=totals)).days("tv") == {NEW_YEAR: Day(60, 0, 0)}


async def test_a_big_house_fits(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    """200 devices that go off duty every night, for as long as is kept."""
    numbers = [number for at in range(KEEP_DAYS) for number in (DAY, 28800 + at, 0)]
    counted = await _with(hass, **{f"{at:032x}": Totals(FIRST, numbers) for at in range(200)})
    assert len(str(counted._data())) < 1_100_000


# ---------------------------------------------------------------- with Off Duty


async def _pass(hass: HomeAssistant, od: Any, clock: FrozenDateTimeFactory, seconds: float) -> None:
    clock.tick(seconds)
    await evaluate(hass, od)


async def _house(hass: HomeAssistant, **options: Any) -> tuple[Any, str, str]:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    for key in ("tv", "freezer"):
        await add_fake_entry(hass, [key])
    tv, freezer = device_id(hass, "tv"), device_id(hass, "freezer")
    od = await add_off_duty(hass, {tv: PLUG, freezer: MUST}, **options)
    await evaluate(hass, od)
    return od, tv, freezer


async def test_off_duty_alerts_and_work(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    od, tv, freezer = await _house(hass)
    start = daily(hass).days(tv).get(NEW_YEAR, Day(0, 0, 0)).known
    await _pass(hass, od, clock, 100)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].off_duty
    await _pass(hass, od, clock, 200)
    assert daily(hass).days(tv)[NEW_YEAR] == pytest.approx((start + 300, 200, 0))
    od.runtime_data.devices[freezer].missing = True
    od.runtime_data.daily.look(dt_util.utcnow(), {freezer: BAD, tv: OFF})
    await _pass(hass, od, clock, 50)
    assert daily(hass).days(freezer)[NEW_YEAR].bad == pytest.approx(50)
    await hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": freezer}, blocking=True)
    await evaluate(hass, od)
    before = daily(hass).days(freezer)[NEW_YEAR]
    await _pass(hass, od, clock, 30)
    after = daily(hass).days(freezer)[NEW_YEAR]
    # Worked on: off on purpose, as in the bars of 7 days.
    assert (after.off - before.off, after.bad - before.bad) == pytest.approx((30, 0))


async def test_the_day_goes_on_over_a_reload_and_a_deleted_rule(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, hass_ws_client: Any
) -> None:
    od, tv, freezer = await _house(hass)
    client = await hass_ws_client(hass)
    await _pass(hass, od, clock, 100)
    known = daily(hass).days(tv)[NEW_YEAR].known
    clock.tick(20)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    await _pass(hass, od, clock, 0)
    assert daily(hass).days(tv)[NEW_YEAR].known == pytest.approx(known + 20)

    async def call(command: str, **data: Any) -> Any:
        await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        assert answer["success"], answer
        return answer["result"]

    undo = (await call("rule/remove", device_id=tv))["undo"]
    await _pass(hass, od, clock, 10)
    shown = await call("timeline/long", span="month")
    assert [one["id"] for one in shown["devices"]] == [freezer]
    # The days stay with the device, and are there again after the undo. The time between is not known.
    await call("undo", undo=undo)
    await _pass(hass, od, clock, 0)
    assert daily(hass).days(tv)[NEW_YEAR].known == pytest.approx(known + 20)
    await _pass(hass, od, clock, 5)
    shown = await call("timeline/long", span="year")
    assert {one["id"] for one in shown["devices"]} == {tv, freezer}
    assert daily(hass).days(tv)[NEW_YEAR].known == pytest.approx(known + 25)


async def test_nothing_is_counted_while_home_assistant_starts(
    hass: HomeAssistant, clock: FrozenDateTimeFactory
) -> None:
    od, tv, _ = await _house(hass)
    od.runtime_data._started = False
    before = daily(hass).days(tv)
    await _pass(hass, od, clock, 60)
    assert daily(hass).days(tv) == before


async def test_a_restart_goes_on_with_the_day_and_a_crash_loses_what_was_not_written(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    od, tv, _ = await _house(hass)
    await _pass(hass, od, clock, 100)
    await od.runtime_data._leaving()
    written = hass_storage[STORE]["data"]["devices"][tv]
    assert written == {"from": "2027-01-01", "days": "100"}
    await _pass(hass, od, clock, 40)
    # What the next start reads: not the 40 seconds of after it was written, and not the time it was off.
    clock.tick(200)
    after = Daily(hass)
    await after.async_load()
    after.look(dt_util.utcnow(), {tv: ON})
    assert after.days(tv) == {NEW_YEAR: Day(100, 0, 0)}


async def test_it_is_written_for_a_backup_and_after_off_duty_is_turned_off(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    od, tv, _ = await _house(hass)
    await _pass(hass, od, clock, 60)
    await async_pre_backup(hass)
    assert hass_storage[STORE]["data"]["devices"][tv]["days"] == "60"
    await _pass(hass, od, clock, 60)
    await hass.config_entries.async_unload(od.entry_id)
    # Home Assistant stops before the minute is over.
    hass.bus.async_fire(EVENT_HOMEASSISTANT_FINAL_WRITE)
    await hass.async_block_till_done()
    assert hass_storage[STORE]["data"]["devices"][tv]["days"] == "120"


async def test_off_duty_that_is_removed_takes_it_along(
    hass: HomeAssistant, clock: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    od, tv, _ = await _house(hass)
    await _pass(hass, od, clock, 60)
    await daily(hass).async_save()
    assert STORE in hass_storage
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert daily(hass).counts == {"devices": 0, "days": 0}
    assert STORE not in hass_storage


async def test_who_may_read_it(hass: HomeAssistant, clock: FrozenDateTimeFactory, hass_ws_client: Any) -> None:
    users = [await hass.auth.async_create_user(name, group_ids=[GROUP_ID_USER]) for name in ("Sim Reader", "Sim Guest")]
    od, tv, freezer = await _house(hass, readers=[users[0].id])
    await _pass(hass, od, clock, 60)
    answers = []
    for user in users:
        refresh = await hass.auth.async_create_refresh_token(user, "http://example.com")
        client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
        await client.send_json_auto_id({"type": "off_duty/timeline/long", "span": "month"})
        answers.append(await client.receive_json())
    reader, guest = answers
    assert guest["error"]["code"] == "unauthorized"
    assert set(reader["result"]) == {"span", "today", "since", "columns", "devices"}
    assert {one["id"] for one in reader["result"]["devices"]} == {tv, freezer}
    assert all(set(one) == {"id", "from", "known", "off", "bad", "bars"} for one in reader["result"]["devices"])


async def test_the_diagnostics_have_two_counts(hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
    od, _, _ = await _house(hass)
    await _pass(hass, od, clock, 60)
    found = await async_get_config_entry_diagnostics(hass, od)
    assert found["daily_totals"] == {"devices": 2, "days": 2}
