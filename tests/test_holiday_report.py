"""The holiday report: one message when a holiday of a day or more is over, with figures that are kept anyway."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.access import log_for_reader
from custom_components.off_duty.daily import daily
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.diary import MAX_OUTAGES, Diary, Outage
from custom_components.off_duty.energy import Energy
from custom_components.off_duty.holiday_report import Report, Trip, a_day, outages_in

from .conftest import FAKE, evaluate
from .test_calendar import ROTA, _rota
from .test_calendar import remove_the_calendars as remove_the_calendars  # the fixture, for this file too
from .test_disturb import NIGHT
from .test_energy import METER, RULE, _house, _measure
from .test_energy import mock_recorder_before_hass as mock_recorder_before_hass
from .test_energy import recorder as recorder
from .test_holiday_auto import AWAY, PHONE, House, _everybody

TITLE = "Holiday report"
DAY = timedelta(days=1)
START = datetime(2026, 12, 1, 12, tzinfo=UTC)


class Away(House):
    """The house, that is left for days. Off Duty looks every 4 minutes, so all the time is known."""

    clock: FrozenDateTimeFactory
    storage: dict[str, Any]

    async def leave(self, *, start: bool = True, **options: Any) -> Away:
        await self.hass.config.async_set_time_zone("UTC")
        self.clock.move_to(START)
        self.every: list[dict[str, Any]] = []
        await self.build(**options)

        async def record(call: ServiceCall) -> None:
            self.every.append(dict(call.data))

        self.hass.services.async_register("notify", "mobile_app_pixel", record)
        if start:
            await self.begin()
        return self

    async def begin(self, *devices: str, until: date | None = None) -> None:
        await self.manager.async_start_holiday(list(devices or (self.tv, self.radio)), until)
        await self.look()

    async def end(self) -> None:
        await self.manager.async_end_holiday()
        await self.passes()

    async def passes(self) -> None:
        """The report goes out a pass or two after the end: the energy of the last day is asked for first."""
        for _ in range(3):
            self.clock.tick(15)
            await self.look()
            await self.hass.async_block_till_done(wait_background_tasks=True)

    async def pass_(self, **time: float) -> None:
        """Time goes by, with nobody looking at more than the daily totals: hundreds of passes would take minutes."""
        until = dt_util.utcnow() + timedelta(**time)
        look, totals = self.manager.devices, daily(self.hass)
        while (left := until - dt_util.utcnow()) > timedelta(0):
            self.clock.tick(min(left, timedelta(minutes=4)))
            totals.look(dt_util.utcnow(), dict.fromkeys(look, 0))
        await self.look()

    async def later(self, minutes: float) -> None:
        self.clock.tick(timedelta(minutes=minutes))
        await self.look()

    async def restart(self) -> None:
        await self.hass.config_entries.async_unload(self.od.entry_id)
        self.hass.set_state(CoreState.starting)
        assert await self.hass.config_entries.async_setup(self.od.entry_id)
        await self.hass.async_block_till_done()
        self.hass.set_state(CoreState.running)
        self.hass.bus.async_fire("homeassistant_started")
        await self.hass.async_block_till_done()

    def freezer_is(self, state: str) -> None:
        self.hass.states.async_set("sensor.freezer", state)

    async def outage(self, minutes: float) -> None:
        self.freezer_is("unavailable")
        await self.look()
        await self.pass_(minutes=minutes)
        self.freezer_is("42")
        await self.look()

    @property
    def reports(self) -> list[list[str]]:
        return [call["message"].split("\n") for call in self.every if call["title"] == TITLE]

    @property
    def trip(self) -> Trip | None:
        return self.manager.holiday_report.trip


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]) -> Away:
    house = Away(hass)
    house.clock, house.storage = freezer, hass_storage
    return house


# ---------------------------------------------------------------------- what it says


async def test_one_message_after_a_holiday_with_nothing_special(house: Away) -> None:
    await house.leave()
    await house.pass_(days=3)
    assert house.reports == [] and house.logged("holiday_report") == []
    await house.end()
    assert house.reports == [
        ["From 2026-12-01 to 2026-12-04. Devices that were off duty: 2.", "What must stay on had no outage."]
    ]
    # In the place of the message that the holiday began or ended.
    assert next(call for call in house.every if call["title"] == TITLE)["data"]["tag"] == "off_duty_holiday"
    assert house.logged("holiday_report") == [
        "From 2026-12-01 until 2026-12-04, devices off duty: 2, outages: 0, not back: 0"
    ]
    await house.later(600)
    assert len(house.reports) == 1 and house.trip is None


async def test_the_outages_in_it_and_only_the_part_that_lies_in_it(house: Away) -> None:
    await house.leave(start=False)
    house.freezer_is("unavailable")
    await house.look()
    await house.pass_(minutes=60)
    # It is gone for an hour already when the holiday begins, and for half an hour after that.
    await house.begin()
    await house.pass_(minutes=30)
    house.freezer_is("42")
    await house.look()
    await house.pass_(days=1)
    await house.outage(20)
    await house.end()
    assert house.reports[0][1:] == ["Outages of Freezer: 2, 50 min in all."]
    assert house.logged("holiday_report")[0].endswith("outages: 2, not back: 0")


async def test_an_outage_that_still_goes_on(house: Away) -> None:
    await house.leave()
    await house.pass_(days=2)
    house.freezer_is("unavailable")
    await house.look()
    await house.pass_(hours=3)
    await house.end()
    assert house.reports[0][1:] == ["Outages of Freezer: 1, 3 hours so far. The last one still goes on."]


async def test_what_did_not_come_back_is_named_after_its_time(house: Away) -> None:
    await house.leave(boot_delay=60, not_back_minutes=10)
    await house.pass_(days=2)
    house.hass.data[f"{FAKE}_fail"] = True
    await house.end()
    await house.later(5)
    assert house.reports == [], "it still has its time"
    for _ in range(4):
        await house.later(3)
    assert len(house.reports) == 1
    assert house.reports[0][-1] == "Not back yet: Lounge Tv, Radio."
    assert house.logged("holiday_report")[0].endswith("not back: 2")


async def test_with_that_alert_off_it_waits_all_the_same(house: Away) -> None:
    await house.leave(boot_delay=60, not_back_minutes=0)
    await house.pass_(days=2)
    house.hass.data[f"{FAKE}_fail"] = True
    await house.end()
    await house.later(5)
    assert house.reports == []
    await house.later(7)
    assert house.reports[0][-1] == "Not back yet: Lounge Tv, Radio."


async def test_time_nobody_watched_is_said_and_no_outage_is_not_claimed(house: Away) -> None:
    await house.leave()
    await house.pass_(days=1)
    house.clock.tick(timedelta(hours=5))
    await house.look()
    await house.pass_(days=1)
    await house.end()
    assert house.reports[0][1:] == ["Nothing is known about 5 h of it: Home Assistant or Off Duty was off."]


async def test_a_gap_on_the_first_day_before_it_began_is_not_in_it(house: Away) -> None:
    # Off Duty began at noon, so nobody knows about 12 hours of that day.
    await house.leave()
    await house.pass_(days=1)
    await house.end()
    assert house.reports[0][1:] == ["What must stay on had no outage."]


def test_more_outages_than_are_kept() -> None:
    def outages(count: int, note: str = "") -> Diary:
        starts = [START + timedelta(hours=n) for n in range(count)]
        return Diary([Outage(at, "missing", at + timedelta(minutes=10), note=note) for at in starts])

    end = START + timedelta(days=9)
    found = outages_in("Freezer", outages(MAX_OUTAGES), START, end)
    assert (found.count, found.seconds, found.more) == (50, 30000, True)
    # One from before is still kept, so none of these had to go. With a note it says nothing about the others.
    assert outages_in("Freezer", outages(MAX_OUTAGES), START + timedelta(hours=1), end).more is False
    assert outages_in("Freezer", outages(MAX_OUTAGES, "x"), START + timedelta(hours=1), end).more is True
    assert outages_in("Freezer", outages(3), START + timedelta(hours=3), end) is None
    lost = Diary([Outage(START, "missing", lost=True)])
    assert outages_in("Freezer", lost, START, end) is None


async def test_the_lines_of_a_bad_holiday(house: Away) -> None:
    await house.leave(start=False)
    of = lambda name, more=False: outages_in(  # noqa: E731
        name,
        Diary([Outage(START, "missing", START + timedelta(minutes=150))] * (50 if more else 1)),
        START,
        START + DAY,
    )
    first, last = date(2026, 12, 1), date(2026, 12, 15)
    outages = [of("A", True), of("B"), of("C"), of("D"), of("E")]
    report = Report(first, last, 9, True, outages, 12.34, 7, ["TV", "Radio", "Fan", "Lamp"])
    assert await house.manager.holiday_report._lines(report) == [
        "From 2026-12-01 to 2026-12-15. Devices that were off duty: 9.",
        "Outages of A: 50+, 125 hours+ in all.",
        "Outages of B: 1, 2 hours in all.",
        "Outages of C: 1, 2 hours in all.",
        "And 2 more.",
        "Nothing is known about 7 h of it: Home Assistant or Off Duty was off.",
        "About 12 kWh not used.",
        "Not back yet: TV, Radio, Fan and 1 more.",
    ]
    assert report.reason.endswith("outages: 54, not back: 4, about 12 kWh not used")
    # Nothing must stay on: that nothing went wrong with it is no news.
    plain = Report(first, last, 1, False, [], 0.01, 0, [])
    assert await house.manager.holiday_report._lines(plain) == [
        "From 2026-12-01 to 2026-12-15. Devices that were off duty: 1."
    ]


# ---------------------------------------------------------------------- the energy


async def test_the_energy_of_the_days_in_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-12-20 12:00:00+00:00")
    house = await House(hass).build()
    energy: Energy = house.manager.energy
    states = house.manager.devices
    states[house.tv].rule = states[house.radio].rule = RULE
    end = datetime(2026, 12, 5, 6, tzinfo=UTC)

    def record(*wh: float, off: float = 0.5) -> dict[str, Any]:
        days = {f"2026-12-0{n}": [86400, used] for n, used in enumerate(wh, 1)}
        return {"low": 10.0, "off": off, "days": days}

    def told(*devices: str, start: datetime = START) -> float | None:
        return energy.between(devices, start, end, dt_util.utcnow())

    energy.records = {house.tv: record(240, 240, 240, 240, 240, 240)}
    assert told(house.tv) is None, "nobody knows since when it was counted"
    energy.began = "2026-11-20"
    # Half of the first day, three whole ones and a quarter of the last.
    assert told(house.tv) == pytest.approx(0.9)
    assert told(house.radio) is None
    # Behind one plug: once, for the one that comes to more.
    energy.records[house.radio] = record(120, 120, 120, 120, 120)
    assert told(house.tv, house.radio) == pytest.approx(0.9)
    assert told(house.radio) == pytest.approx(0.45)
    # A figure nobody can stand for now, and days that do not go back to the beginning.
    energy.records[house.tv] = record(240, 240, off=50)
    assert told(house.tv) is None
    energy.began = "2026-12-02"
    assert told(house.radio) is None
    energy.began = "2026-01-01"
    assert told(house.radio, start=datetime(2026, 10, 1, tzinfo=UTC)) is None


async def test_the_last_day_is_read_before_it_goes_out(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    sent: list[str] = []

    async def record(call: ServiceCall) -> None:
        sent.append(call.data["message"])

    hass.services.async_register("notify", "mobile_app_pixel", record)
    od, tv, (began, off1, on1, off2, on2, now) = await _house(hass, freezer, notify=[PHONE])
    await _measure(hass, [(began, off1, 12), (off1, on1, 0.5), (on1, off2, 12), (off2, on2, 0.5), (on2, now, 12)])
    manager = od.runtime_data
    # A holiday that goes on since the first day that was counted, and ends now.
    manager.holiday_report.trip = Trip(dt_util.utc_from_timestamp(off1), devices={tv}, last={tv}, before=0)
    hass.states.async_set(METER, "12")
    await hass.async_block_till_done(wait_background_tasks=True)
    freezer.tick(60)
    reads = manager.energy.reads
    for _ in range(3):
        await evaluate(hass, od)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert manager.energy.reads == reads + 1
    found = [message for message in sent if message.startswith("From ")]
    assert len(found) == 1 and "About 0.3 kWh not used." in found[0].split("\n")


async def test_a_look_that_began_before_the_end_is_not_enough(house: Away) -> None:
    await house.leave()
    await house.pass_(days=1)
    energy = house.manager.energy
    async with energy._lock:
        await house.end()
        assert house.reports == [] and not house.manager.holiday_report._reads
    await house.passes()
    assert len(house.reports) == 1


async def test_a_recorder_that_hangs_does_not_hold_it_up(house: Away) -> None:
    await house.leave()
    await house.pass_(days=1)
    async with house.manager.energy._lock:
        await house.end()
        await house.later(1)
        assert house.reports == []
        await house.later(1)
        assert len(house.reports) == 1


# ---------------------------------------------------------------------- when


def test_a_day_is_one_by_the_clock_at_home() -> None:
    zone = dt_util.get_time_zone("Europe/London")
    dt_util.set_default_time_zone(zone)
    # 23 hours in March, and 25 in October.
    assert a_day(datetime(2027, 3, 27, 12, tzinfo=zone), datetime(2027, 3, 28, 12, tzinfo=zone))
    assert not a_day(datetime(2027, 10, 30, 12, tzinfo=zone), datetime(2027, 10, 31, 11, 30, tzinfo=zone))
    dt_util.set_default_time_zone(UTC)
    assert a_day(START, START + DAY) and not a_day(START, START + DAY - timedelta(seconds=1))


async def test_a_short_holiday_has_none(house: Away) -> None:
    await house.leave()
    await house.pass_(hours=23)
    await house.end()
    assert house.reports == [] and house.logged("holiday_report") == [] and house.trip is None


async def test_turned_off_there_is_nothing_at_all(house: Away) -> None:
    await house.leave(holiday_report=False)
    await house.pass_(days=2)
    await house.end()
    assert house.reports == [] and house.logged("holiday_report") == [] and house.trip is None


async def test_without_a_place_the_log_has_it(house: Away) -> None:
    await house.leave(notify=[], **NIGHT)
    await house.pass_(days=2, hours=11)
    await house.end()
    assert house.every == []
    # Also in the hours of Do not disturb: nobody is woken by a line.
    assert len(house.logged("holiday_report")) == 1


async def test_it_ends_on_its_last_day(house: Away) -> None:
    await house.leave(start=False)
    await house.begin(until=date(2026, 12, 3))
    await house.pass_(days=2, hours=11)
    assert house.reports == []
    await house.pass_(hours=1, minutes=1)
    await house.passes()
    assert house.reports[0][0] == "From 2026-12-01 to 2026-12-04. Devices that were off duty: 2."


async def test_its_last_device_is_woken(house: Away) -> None:
    await house.leave()
    await house.pass_(days=1)
    await house.manager.async_wake([house.tv])
    await house.pass_(days=1)
    assert house.reports == []
    await house.manager.async_wake([house.radio])
    await house.look()
    assert house.reports[0][0] == "From 2026-12-01 to 2026-12-03. Devices that were off duty: 2."


async def test_changed_while_it_goes_on_it_is_one_holiday(house: Away) -> None:
    await house.leave(start=False)
    await house.begin(house.tv)
    await house.pass_(days=1)
    await house.begin(house.radio)
    await house.pass_(days=1)
    assert house.trip.last == {house.radio} and house.trip.devices == {house.tv, house.radio}
    await house.end()
    assert house.reports[0][0] == "From 2026-12-01 to 2026-12-03. Devices that were off duty: 2."


async def test_a_rule_that_is_deleted_meanwhile(house: Away) -> None:
    await house.leave()
    await house.pass_(days=2)
    rules = {key: rule for key, rule in house.od.options["devices"].items() if key == house.radio}
    house.hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": rules})
    await house.hass.async_block_till_done()
    await house.look()
    await house.end()
    assert house.reports == [["From 2026-12-01 to 2026-12-03. Devices that were off duty: 2."]]


async def test_ended_during_a_pause(house: Away) -> None:
    await house.leave()
    await house.pass_(days=2)
    await house.manager.async_pause()
    await house.look()
    await house.end()
    assert len(house.reports) == 1


async def test_paused_all_the_time_nothing_was_off_duty(house: Away) -> None:
    await house.leave(start=False)
    await house.manager.async_pause()
    await house.begin()
    await house.pass_(days=2)
    await house.end()
    assert house.reports[0][0].endswith("Devices that were off duty: 0.")


async def test_ended_by_mistake_and_started_again_it_goes_on(house: Away) -> None:
    await house.leave(boot_delay=60)
    await house.pass_(days=2)
    await house.manager.async_end_holiday()
    assert house.trip.ended and house.reports == []
    await house.begin()
    assert house.trip.began == START and house.trip.ended is None
    await house.pass_(days=1)
    await house.end()
    await house.later(2)
    await house.later(2)
    assert [lines[0] for lines in house.reports] == ["From 2026-12-01 to 2026-12-04. Devices that were off duty: 2."]


async def test_somebody_on_the_way_home_who_does_not_arrive(house: Away) -> None:
    """The hour of a mistake (coming_home.py) gives no report, and the holiday is told as one."""
    await house.leave(start=False, **AWAY)
    _everybody(house.hass, "not_home")
    await house.look()
    await house.pass_(days=1)
    assert house.auto.by == "away"
    await house.pass_(days=2)
    auto, devices, now = house.auto, house.manager.on_holiday, dt_util.utcnow()
    auto._end("near", None, now)
    auto.expected, auto.expected_devices, auto.early_done = now, devices, True
    await house.look()
    await house.later(30)
    assert house.reports == [] and house.trip.ended == now and house.off() == set()
    await house.later(31)
    assert house.auto.by == "away" and house.trip.ended is None
    await house.pass_(days=1)
    _everybody(house.hass, "home")
    await house.look()
    await house.look()
    assert len(house.reports) == 1
    assert house.reports[0][0] == "From 2026-12-02 to 2026-12-05. Devices that were off duty: 2."


async def test_somebody_on_the_way_home_who_arrives(house: Away) -> None:
    await house.leave(start=False, **AWAY)
    _everybody(house.hass, "not_home")
    await house.look()
    await house.pass_(days=1)
    await house.pass_(days=2)
    auto, devices, now = house.auto, house.manager.on_holiday, dt_util.utcnow()
    auto._end("near", None, now)
    auto.expected, auto.expected_devices, auto.early_done = now, devices, True
    await house.later(10)
    assert house.reports == []
    _everybody(house.hass, "home")
    await house.look()
    assert len(house.reports) == 1


async def test_a_holiday_of_the_calendar(house: Away) -> None:
    house.clock.move_to(START)
    rota = await _rota(house.hass)
    rota.add("Away", START + timedelta(hours=1), START + timedelta(days=2, hours=1))
    await house.leave(start=False, holiday_calendar=ROTA)
    await house.pass_(hours=1, minutes=5)
    assert house.auto.by == "calendar"
    await house.pass_(days=2)
    await house.passes()
    assert len(house.reports) == 1
    assert [call["title"] for call in house.every] == ["Holiday mode started", "Holiday mode ended", TITLE]


# ---------------------------------------------------------------------- Do not disturb


async def test_it_waits_for_the_end_of_do_not_disturb_and_says_it_once(house: Away) -> None:
    await house.leave(start=False, **AWAY, **NIGHT)
    _everybody(house.hass, "not_home")
    await house.look()
    await house.pass_(days=1)
    await house.pass_(days=1, hours=11)
    house.every.clear()
    _everybody(house.hass, "home")
    await house.look()
    await house.later(30)
    assert house.every == [] and house.trip.held
    assert len(house.logged("held_back")) == 1, "one line for the end and its report"
    await house.restart()
    await house.pass_(hours=7, minutes=20)
    await house.passes()
    assert house.every == []
    await house.later(15)
    # Not also that holiday mode ended: the report says so.
    assert [call["title"] for call in house.every] == [TITLE]


# ---------------------------------------------------------------------- the store


async def test_a_restart_never_sends_it_twice(house: Away) -> None:
    await house.leave()
    await house.pass_(days=2)
    await house.end()
    assert len(house.reports) == 1
    assert house.storage["off_duty"]["data"]["holiday_report"] is None, "saved before it was sent"
    await house.restart()
    await house.later(10)
    assert len(house.reports) == 1


async def test_a_restart_in_the_holiday_and_before_the_report(house: Away) -> None:
    await house.leave(boot_delay=60)
    await house.pass_(days=1)
    await house.restart()
    assert house.trip.began == START
    await house.pass_(days=1)
    await house.manager.async_end_holiday()
    assert house.reports == []
    await house.restart()
    await house.later(1)
    assert house.reports == [], "not in the minutes after a start"
    await house.later(5)
    await house.later(2)
    assert len(house.reports) == 1


async def test_a_holiday_from_before_this_was_kept_has_no_beginning(house: Away) -> None:
    await house.leave()
    await house.pass_(days=2)
    await house.hass.config_entries.async_unload(house.od.entry_id)
    del house.storage["off_duty"]["data"]["holiday_report"]
    assert await house.hass.config_entries.async_setup(house.od.entry_id)
    await house.hass.async_block_till_done()
    assert house.trip == Trip(None, None, house.trip.devices, house.trip.last)
    await house.restart()
    assert house.trip.began is None
    await house.pass_(days=2)
    await house.end()
    assert house.reports == [] and house.trip is None
    # The next one has.
    await house.begin()
    await house.pass_(days=1)
    await house.end()
    assert len(house.reports) == 1


@pytest.mark.parametrize("broken", ["x", 5, [], {"began": 5, "devices": "x", "last": {}, "before": "a", "held": 1}])
def test_a_broken_store(broken: Any) -> None:
    trip = Trip.restored(broken)
    assert trip is None or trip == Trip(None, before=0.0)


# ---------------------------------------------------------------------- settings, readers, diagnostics


async def test_the_setting_and_who_sees_what(house: Away, hass_ws_client: Any) -> None:
    client = await hass_ws_client(house.hass)
    await house.leave()
    assert house.manager.snapshot()["holiday_report"] is True
    settings = {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "holiday_report": False}
    await client.send_json_auto_id(settings)
    assert (await client.receive_json())["success"]
    await house.hass.async_block_till_done()
    assert house.od.options["holiday_report"] is False and house.od.state is ConfigEntryState.LOADED
    assert house.trip.began == START, "it is followed all the same, for who turns it on again"
    flow = house.hass.config_entries.options
    result = await flow.async_init(house.od.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    filled = {str(key): key.default() for key in result["data_schema"].schema}
    assert filled["holiday_report"] is False
    await flow.async_configure(result["flow_id"], {**filled, "holiday_report": True})
    await house.hass.async_block_till_done()
    assert house.od.options["holiday_report"] is True


async def test_no_name_leaves_by_the_log_or_the_diagnostics(house: Away) -> None:
    await house.leave()
    await house.pass_(days=1)
    await house.outage(20)
    entry: MockConfigEntry = house.od
    told = (await async_get_config_entry_diagnostics(house.hass, entry))["holiday"]["report"]
    assert told["devices"] == told["last"] == 2 and told["began"].startswith("2026-12-01T12:00")
    assert house.tv not in json.dumps(told)
    await house.end()
    line = next(line for line in house.manager.log if line["action"] == "holiday_report")
    assert log_for_reader([line])[0]["reason"] == line["reason"]
    assert "Freezer" not in line["reason"] and "Freezer" in house.reports[0][1]
    assert (await async_get_config_entry_diagnostics(house.hass, entry))["holiday"]["report"] is None
