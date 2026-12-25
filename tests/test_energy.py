"""About how much energy the devices did not use while off duty: an estimate from the plug's own figures."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder, get_instance
from homeassistant.components.recorder.db_schema import StatisticsMeta, StatisticsShortTerm
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.components.sensor import SensorDeviceClass
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import session_scope
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.energy import (
    FIRST_LOOK,
    FRESH,
    KEEP_DAYS,
    LITTLE,
    LOOK_EVERY,
    MANY_METERS,
    MARGIN,
    MIN_OFF,
    MIN_ON,
    NO_LESS,
    NO_METER,
    SHARED,
    WINDOW_DAYS,
    Level,
    edges,
    level,
    look,
    off_seconds,
    sort_slots,
    tally,
)
from custom_components.off_duty.suggestions import Change, Slot
from custom_components.off_duty.timeline import OFF, ON, UNKNOWN

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake

HOUR = 3600
DAY = 24 * HOUR
ZONE = ZoneInfo("Europe/Amsterdam")
METER = "sensor.shelf_plug_power"
RULE = {"rule": "plug_power", "entity": METER, "watts": 5, "minutes": 2}


def _slots(start: float, end: float, watts: float) -> list[Slot]:
    return [Slot(at, watts, watts, watts) for at in range(int(start), int(end), 300)]


# ---------------------------------------------------------------- which 5 minutes count


def test_five_minutes_count_when_they_are_wholly_in_a_stretch_and_away_from_its_ends() -> None:
    found = [(0.0, ON), (2 * HOUR, OFF), (4 * HOUR, UNKNOWN), (5 * HOUR, ON)]
    slots = _slots(0, 2 * HOUR, 50) + _slots(2 * HOUR, 4 * HOUR, 0.5) + _slots(4 * HOUR, 6 * HOUR, 7)
    on, off = sort_slots(slots, found, 6 * HOUR)
    # 10 minutes at each end of a stretch are left out: the power moves before the sensor does.
    per_stretch = (2 * HOUR - 2 * MARGIN) // 300
    assert off == [0.5] * per_stretch
    # The hour nobody knows about counts for nothing; of the last hour the 10 minutes at each end go too.
    assert on == [50] * per_stretch + [7] * ((HOUR - 2 * MARGIN) // 300)


def test_five_minutes_without_a_mean_and_a_stretch_that_is_too_short_count_for_nothing() -> None:
    found = [(0.0, ON), (HOUR, OFF), (HOUR + 2 * MARGIN, ON)]
    slots = [Slot(at, 1, 2, None) for at in range(0, HOUR, 300)] + _slots(HOUR, 3 * HOUR, 9)
    on, off = sort_slots(slots, found, 3 * HOUR)
    assert off == []
    assert set(on) == {9}


# ---------------------------------------------------------------- what a device draws


def test_the_low_end_of_on_duty_is_what_the_device_would_have_drawn() -> None:
    """A printer that sits idle at 8 W most of the time and prints at 150 W: idle is what it would have done."""
    on = [8.0] * 70 + [150.0] * 30
    off = [0.5] * 40
    known = level(on, off)
    assert (known.low, known.off, known.why_not) == (8.0, 0.5, None)
    assert known.less == 7.5


def test_a_device_that_is_mostly_busy_still_counts_as_its_quietest_fifth() -> None:
    known = level([40.0] * 10 + [60.0] * 20 + [80.0] * 20, [0.0] * MIN_OFF)
    assert known.low == 60.0


def test_too_few_measurements_give_no_figure() -> None:
    assert level([8.0] * (MIN_ON - 1), [0.5] * 40).why_not == LITTLE
    assert level([8.0] * MIN_ON, [0.5] * (MIN_OFF - 1)).why_not == LITTLE
    assert level([], []).why_not == LITTLE
    assert level([8.0] * MIN_ON, [0.5] * MIN_OFF).why_not is None


def test_what_was_measured_before_stands_while_there_is_too_little_now() -> None:
    """Off the whole window: no on-duty power now, so the one from the last time it was on is used."""
    known = level([], [0.4] * 100, Level(8.0, 0.5))
    assert (known.low, known.off, known.why_not) == (8.0, 0.4, None)
    assert level([9.0] * MIN_ON, [], Level(8.0, 0.5)) == Level(9.0, 0.5)


def test_a_meter_that_measures_more_than_the_device_gives_no_figure() -> None:
    """The plug still measures 250 W while the device is off duty: it is the meter of the whole house."""
    assert level([900.0] * 50, [250.0] * 50).why_not == SHARED
    assert level([900.0] * 50, [20.0] * 50).why_not is None


def test_a_device_that_draws_as_much_while_off_gives_no_figure() -> None:
    assert level([3.0] * 50, [3.0] * 50).why_not == NO_LESS
    assert level([0.0] * 50, [0.5] * 50).why_not == NO_LESS


# ---------------------------------------------------------------- hours off duty by day


def test_the_days_are_the_days_where_home_assistant_is() -> None:
    days = edges(datetime(2026, 12, 14, 12, tzinfo=ZONE), ZONE)
    assert len(days) == WINDOW_DAYS
    assert (days[0][0], days[-1][0]) == ("2026-12-01", "2026-12-14")
    assert days[-1][1] == datetime(2026, 12, 14, tzinfo=ZONE).timestamp()
    assert days[-1][2] == datetime(2026, 12, 15, tzinfo=ZONE).timestamp()
    assert all(end - start == DAY for _, start, end in days)


@pytest.mark.parametrize(
    ("now", "day", "hours"), [((2026, 10, 27), "2026-10-25", 25), ((2026, 3, 31), "2026-03-29", 23)]
)
def test_a_day_with_a_clock_change_is_as_long_as_it_was(now: tuple[int, int, int], day: str, hours: int) -> None:
    moment = datetime(*now, 12, tzinfo=ZONE)
    days = edges(moment, ZONE)
    length = {name: end - start for name, start, end in days}
    assert length[day] == hours * HOUR
    # Off duty the whole week: that day has 23 or 25 hours of it, the others 24, today 12.
    seconds = off_seconds([(days[0][1], OFF)], days, moment.timestamp())
    assert seconds[day] == hours * HOUR
    assert seconds[days[-1][0]] == 12 * HOUR
    assert sum(seconds.values()) == round(moment.timestamp() - days[0][1])


def test_off_duty_time_goes_to_the_day_it_was_in() -> None:
    days = edges(datetime(2026, 12, 14, 12, tzinfo=ZONE), ZONE)
    start = days[-3][1]
    found = [
        (start - DAY, ON),
        (start + 22 * HOUR, OFF),
        (start + DAY + 7 * HOUR, ON),
        (start + 2 * DAY + 6 * HOUR, UNKNOWN),
    ]
    assert off_seconds(found, days, start + 2 * DAY + 12 * HOUR) == {"2026-12-12": 2 * HOUR, "2026-12-13": 7 * HOUR}
    # Still off duty: until now, not until midnight.
    assert off_seconds([(start + 2 * DAY + HOUR, OFF)], days, start + 2 * DAY + 12 * HOUR) == {"2026-12-14": 11 * HOUR}


def test_today_is_counted_again_and_an_earlier_day_never_gets_shorter() -> None:
    kept = {"2026-12-12": [10 * HOUR, 80.0], "2026-12-13": [5 * HOUR, 40.0], "2026-12-14": [HOUR, 8.0]}
    seconds = {"2026-12-12": 6 * HOUR, "2026-12-13": 7 * HOUR, "2026-12-14": 2 * HOUR}
    assert tally(kept, seconds, 10.0, "2026-12-14") == {
        # The recorder lost a part of this day: what was counted stays.
        "2026-12-12": [10 * HOUR, 80.0],
        # More of it was found.
        "2026-12-13": [7 * HOUR, 70.0],
        "2026-12-14": [2 * HOUR, 20.0],
    }
    # The same hours with another power: the figure of a day that is over stays what it was.
    assert tally(kept, {"2026-12-13": 5 * HOUR}, 99.0, "2026-12-14")["2026-12-13"] == [5 * HOUR, 40.0]


# ---------------------------------------------------------------- one look


def _device(history: dict[str, list[Change]], now: datetime, record: Any = None) -> dict[str, Any]:
    last = history["binary_sensor.tv"][-1]
    return {"id": "tv", "meter": METER, "sensor": ("binary_sensor.tv", (last.at, last.state)), "record": record}


def _week(now: datetime, off_watts: float = 0.5) -> tuple[dict[str, list[Change]], dict[str, list[Slot]], float]:
    """Seven days: off duty from 22:00 to 07:00, idle at 8 W by day with two hours at 150 W."""
    start = datetime(2026, 12, 7, tzinfo=ZONE).timestamp()
    changes = [Change(start - 10 * DAY, "off", None)]
    slots: list[Slot] = []
    for day in range(7):
        base = start + day * DAY
        changes += [Change(base + 22 * HOUR, "on", "off"), Change(base + 31 * HOUR, "off", "on")]
        slots += _slots(base + 7 * HOUR, base + 12 * HOUR, 8) + _slots(base + 12 * HOUR, base + 14 * HOUR, 150)
        slots += _slots(base + 14 * HOUR, base + 22 * HOUR, 8) + _slots(base + 22 * HOUR, base + 31 * HOUR, off_watts)
    changes = [change for change in changes if change.at < now.timestamp()]
    return {"binary_sensor.tv": changes}, {METER: [slot for slot in slots if slot.at < now.timestamp()]}, start


def test_a_week_of_nights_off_gives_the_kwh_of_each_day() -> None:
    now = datetime(2026, 12, 14, 12, tzinfo=ZONE)
    history, power, _ = _week(now)
    record = look([_device(history, now)], history, None, power, now, ZONE)[0]["tv"]
    assert (record["low"], record["off"]) == (8.0, 0.5)
    # 7.5 W less. The first night began at 22:00: 2 hours on the 7th. Then 7 hours and 2 hours on each day.
    assert record["days"]["2026-12-07"] == [2 * HOUR, 15.0]
    assert record["days"]["2026-12-10"] == [9 * HOUR, 67.5]
    assert record["days"]["2026-12-14"] == [7 * HOUR, 52.5]
    assert sum(seconds for seconds, _ in record["days"].values()) == 7 * 9 * HOUR
    assert sum(wh for _, wh in record["days"].values()) == 7 * 9 * 7.5
    # Known from the start of the window: the sensor said "off" before it.
    assert look([_device(history, now)], history, None, power, now, ZONE)[1] == edges(now, ZONE)[0][1]


def test_a_plug_that_measures_the_whole_house_gets_no_days() -> None:
    now = datetime(2026, 12, 14, 12, tzinfo=ZONE)
    history, power, _ = _week(now, off_watts=250)
    record = look([_device(history, now)], history, None, power, now, ZONE)[0]["tv"]
    assert record == {"low": 8.0, "off": 250.0, "days": {}}


def test_without_statistics_there_is_no_level_and_no_day() -> None:
    now = datetime(2026, 12, 14, 12, tzinfo=ZONE)
    history, _, _ = _week(now)
    assert look([_device(history, now)], history, None, {}, now, ZONE)[0]["tv"] == {
        "low": None,
        "off": None,
        "days": {},
    }


def test_a_device_that_was_off_the_whole_window_keeps_the_power_from_before() -> None:
    now = datetime(2026, 12, 14, 12, tzinfo=ZONE)
    start = edges(now, ZONE)[0][1]
    history = {"binary_sensor.tv": [Change(start - 5 * DAY, "on", None)]}
    power = {METER: _slots(start, now.timestamp(), 0.5)}
    old = (now - timedelta(days=KEEP_DAYS + 1)).date().isoformat()
    before = {"low": 8.0, "off": 0.4, "days": {"2026-11-30": [DAY, 180.0], old: [DAY, 180.0]}}
    record = look([_device(history, now, before)], history, None, power, now, ZONE)[0]["tv"]
    assert (record["low"], record["off"]) == (8.0, 0.5)
    # Every day of the window in full, today until noon. A day from before the window stays, a very old one goes.
    assert record["days"]["2026-12-01"] == [DAY, 180.0]
    assert record["days"]["2026-12-14"] == [12 * HOUR, 90.0]
    assert record["days"]["2026-11-30"] == [DAY, 180.0]
    assert old not in record["days"]
    # And without anything from before: no figure, it was never seen on.
    assert look([_device(history, now)], history, None, power, now, ZONE)[0]["tv"]["days"] == {}


def test_time_the_recorder_was_off_counts_for_nothing() -> None:
    now = datetime(2026, 12, 14, 12, tzinfo=ZONE)
    history, power, start = _week(now)
    # Home Assistant was off from the 9th at 23:00 until the 10th at 05:00.
    runs = [(start - 30 * DAY, start + 2 * DAY + 23 * HOUR), (start + 3 * DAY + 5 * HOUR, None)]
    record = look([_device(history, now)], history, runs, power, now, ZONE)[0]["tv"]
    assert record["days"]["2026-12-09"][0] == 8 * HOUR
    assert record["days"]["2026-12-10"][0] == 4 * HOUR


# ---------------------------------------------------------------- with Home Assistant


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


@pytest.fixture
def connect(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> Any:
    """Open a connection with a fresh token: the usual one expires while days go by."""

    async def connect() -> Any:
        refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    return connect


async def _by_hand(hass: HomeAssistant, freezer: FrozenDateTimeFactory, action: str, dev: str, after: float) -> None:
    freezer.tick(after)
    await hass.services.async_call(DOMAIN, action, {"device_id": [dev]}, blocking=True)
    await hass.async_block_till_done()
    await async_wait_recording_done(hass)


async def _measure(hass: HomeAssistant, spans: list[tuple[float, float, float]], unit: str = "W") -> None:
    """Write 5-minute statistics for the plug: (from, to, mean power)."""

    def store() -> None:
        with session_scope(hass=hass) as session:
            meta = StatisticsMeta(
                statistic_id=METER,
                source="recorder",
                unit_of_measurement=unit,
                has_sum=False,
                mean_type=StatisticMeanType.ARITHMETIC,
            )
            session.add(meta)
            session.flush()
            for start, end, watts in spans:
                for at in range(int(start), int(end), 300):
                    session.add(
                        StatisticsShortTerm(
                            metadata_id=meta.id, start_ts=at, min=watts * 0.9, max=watts * 1.2, mean=watts
                        )
                    )

    await get_instance(hass).async_add_executor_job(store)


async def _house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, **options: Any) -> tuple[Any, str, list[float]]:
    """A TV behind a plug that measures, off duty by hand twice: 6 hours on the 5th, a day from the 7th at noon."""
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime(2026, 12, 4, 12, tzinfo=ZONE))
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    hass.states.async_set(METER, "50", {"device_class": "power", "unit_of_measurement": "W"})
    od = await add_off_duty(hass, {tv: RULE}, **options)
    await async_wait_recording_done(hass)
    began = dt_util.utcnow().timestamp()
    await _by_hand(hass, freezer, "set", tv, DAY)
    await _by_hand(hass, freezer, "clear", tv, 6 * HOUR)
    await _by_hand(hass, freezer, "set", tv, 2 * DAY - 6 * HOUR)
    await _by_hand(hass, freezer, "clear", tv, DAY)
    freezer.tick(2 * DAY)
    marks = [began + DAY, began + DAY + 6 * HOUR, began + 3 * DAY, began + 4 * DAY, began + 6 * DAY]
    return od, tv, [began, *marks]


async def test_the_panel_gets_the_month_from_the_plug_and_the_hours_off_duty(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any
) -> None:
    od, tv, (began, off1, on1, off2, on2, now) = await _house(hass, freezer, energy_price=0.25)
    # 12 W idle with a busy evening, and 0.5 W while it is off.
    await _measure(
        hass,
        [
            (began, off1 - 2 * HOUR, 12),
            (off1 - 2 * HOUR, off1, 90),
            (off1, on1, 0.5),
            (on1, off2, 12),
            (off2, on2, 0.5),
            (on2, now, 12),
        ],
    )
    energy = od.runtime_data.energy
    await energy.async_look()
    reads = energy.reads
    shown = energy.snapshot()
    assert (shown["month"], shown["price"], shown["currency"]) == ("2026-12", 0.25, hass.config.currency)
    # 11.5 W less for 30 hours.
    assert shown["devices"] == [
        {"id": tv, "kwh": 0.345, "hours": 30.0, "watts": 11.5, "low": 12.0, "off": 0.5, "counted": True}
    ]
    assert (shown["kwh"], shown["none"]) == (0.345, [])
    # Off Duty's sensor is there since the 4th: before that day nothing was counted, and the panel says so.
    assert shown["since"] == energy.began == "2026-12-04"
    assert energy.records[tv]["days"] == {
        "2026-12-05": [6 * HOUR, 69.0],
        "2026-12-07": [12 * HOUR, 138.0],
        "2026-12-08": [12 * HOUR, 138.0],
    }
    # The panel gets it with everything else, and that reads no database.
    client = await connect()
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["energy"]["devices"] == shown["devices"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert energy.reads == reads
    # It is in the store, and a reload finds it there without a look.
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    again = od.runtime_data.energy
    assert again is not energy
    assert (again.reads, again.snapshot()["devices"]) == (0, shown["devices"])
    # Diagnostics: the figures, no names.
    told = (await async_get_config_entry_diagnostics(hass, od))["energy"]
    assert told["devices"] == [{"kwh": 0.345, "hours": 30.0, "watts": 11.5, "low": 12.0, "off": 0.5, "counted": True}]
    assert (told["kwh"], told["none"], told["kept_days"], told["price"], told["began"]) == (
        0.345,
        {},
        3,
        True,
        "2026-12-04",
    )


async def test_the_database_is_read_once_a_day_and_when_the_panel_opens_after_an_hour(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory, connect: Any
) -> None:
    od, tv, (began, off1, on1, off2, on2, now) = await _house(hass, freezer)
    await _measure(hass, [(began, off1, 12), (off1, on1, 0.5), (on1, off2, 12), (off2, on2, 0.5), (on2, now, 12)])
    energy = od.runtime_data.energy

    async def opened() -> int:
        client = await connect()
        await client.send_json_auto_id({"type": "off_duty/subscribe"})
        await client.receive_json()
        await client.receive_json()
        await hass.async_block_till_done(wait_background_tasks=True)
        return energy.reads - reads

    # Never looked: the panel opening does it.
    await hass.async_block_till_done(wait_background_tasks=True)
    reads, energy.at, energy.records = energy.reads, None, {}
    assert energy.snapshot()["devices"] == []
    assert await opened() == 1
    assert energy.snapshot()["devices"][0]["kwh"] == 0.345
    assert await opened() == 1
    freezer.tick(FRESH - timedelta(minutes=1))
    assert await opened() == 1
    freezer.tick(timedelta(minutes=2))
    assert await opened() == 2
    # And by itself once a day, with nobody looking.
    freezer.tick(LOOK_EVERY + FIRST_LOOK)
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert energy.reads - reads == 3
    # Without money: nobody gave a price.
    assert energy.snapshot()["price"] is None


async def test_a_meter_in_kw_and_a_count_that_began_before_this_month(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    od, tv, (began, off1, on1, off2, on2, now) = await _house(hass, freezer)
    await _measure(
        hass,
        [(began, off1, 0.012), (off1, on1, 0.0005), (on1, off2, 0.012), (off2, on2, 0.0005), (on2, now, 0.012)],
        "kW",
    )
    energy = od.runtime_data.energy
    # Counted since a day of last month: the month is whole, nothing to say.
    energy.began = "2026-11-20"
    await energy.async_look()
    shown = energy.snapshot()
    assert shown["devices"][0]["watts"] == 11.5
    assert (energy.began, shown["since"]) == ("2026-11-20", None)
    # Next month nothing is counted yet, and what December came to is still kept.
    freezer.move_to(datetime(2027, 1, 2, 12, tzinfo=ZONE))
    assert energy.snapshot()["devices"] == []
    assert len(energy.records[tv]["days"]) == 3


async def test_no_figure_says_why(recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime(2026, 12, 4, 12, tzinfo=ZONE))
    install_fake(hass)
    for key in ("tv", "printer", "lamp", "radio", "clock", "freezer"):
        await add_fake_entry(hass, [key])
    tv, printer, lamp, radio, clock, freezer_id = (
        device_id(hass, key) for key in ("tv", "printer", "lamp", "radio", "clock", "freezer")
    )
    # Plugs: one helper without a device, one device with a power sensor, one with two of them.
    registry, devices = er.async_get(hass), dr.async_get(hass)
    plugs = MockConfigEntry(domain="plugs")
    plugs.add_to_hass(hass)
    for name, meters in (("one", ["power"]), ("strip", ["power_a", "power_b"])):
        plug = devices.async_get_or_create(config_entry_id=plugs.entry_id, identifiers={("plugs", name)})
        registry.async_get_or_create("switch", "plugs", name, device_id=plug.id, suggested_object_id=f"plug_{name}")
        for meter in meters:
            registry.async_get_or_create(
                "sensor",
                "plugs",
                f"{name}_{meter}",
                device_id=plug.id,
                suggested_object_id=f"plug_{name}_{meter}",
                original_device_class=SensorDeviceClass.POWER,
            )
        registry.async_get_or_create(
            "sensor", "plugs", f"{name}_volt", device_id=plug.id, original_device_class=SensorDeviceClass.VOLTAGE
        )
    for entity_id in ("input_boolean.helper", "switch.plug_one", "switch.plug_strip", METER):
        hass.states.async_set(entity_id, "on" if entity_id != METER else "50")
    od = await add_off_duty(
        hass,
        {
            tv: {"rule": "plug_off", "entity": "input_boolean.helper"},
            printer: {"rule": "plug_off", "entity": "switch.plug_one"},
            lamp: {"rule": "plug_off", "entity": "switch.plug_strip"},
            radio: RULE,
            # No plug in its rule, and one that must stay on: neither is ever named.
            clock: {"rule": "times", "start": "23:00", "end": "07:00"},
            freezer_id: {"rule": "must_stay_on"},
        },
    )
    energy = od.runtime_data.energy
    assert energy.meter(od.options["devices"][printer]) == ("sensor.plug_one_power", None)
    assert energy.meter(od.options["devices"][tv]) == (None, NO_METER)
    assert energy.meter(od.options["devices"][lamp]) == (None, MANY_METERS)
    assert energy.meter(od.options["devices"][clock]) == (None, None)
    # A rule with more conditions: the plug in it counts.
    both = {"rule": "times", "start": "23:00", "end": "07:00", "join": "or", "second": RULE}
    assert energy.meter(both) == (METER, None)
    await async_wait_recording_done(hass)
    freezer.tick(HOUR)
    await energy.async_look()
    shown = energy.snapshot()
    assert shown["devices"] == []
    assert {item["id"]: item["why"] for item in shown["none"]} == {
        tv: NO_METER,
        lamp: MANY_METERS,
        # A meter, and nothing measured yet.
        printer: LITTLE,
        radio: LITTLE,
    }
    told = (await async_get_config_entry_diagnostics(hass, od))["energy"]
    assert told["none"] == {LITTLE: 2, MANY_METERS: 1, NO_METER: 1}
    assert told["price"] is False


async def test_without_a_recorder_nothing_is_read_and_nothing_is_shown(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    hass.states.async_set(METER, "50")
    od = await add_off_duty(hass, {tv: RULE})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    await client.receive_json()
    shown = (await client.receive_json())["event"]["energy"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert (od.runtime_data.energy.reads, shown["devices"], shown["none"], shown["kwh"]) == (0, [], [], 0)


async def test_a_store_from_before_and_a_broken_one_load(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    hass.states.async_set(METER, "50")
    month = dt_util.now().strftime("%Y-%m")
    hass_storage[DOMAIN] = {
        "version": 1,
        "minor_version": 1,
        "key": DOMAIN,
        "data": {
            "energy": {
                "at": "soon",
                "began": 7,
                "pairs": "none",
                "devices": {
                    tv: {
                        "low": 8,
                        "off": "little",
                        "days": {
                            f"{month}-01": [3600, 8.0],
                            "yesterday": [1, 1],
                            f"{month}-02": "long",
                            f"{month}-03": [-5, 2],
                        },
                    },
                    "gone": "nothing",
                },
            }
        },
    }
    od = await add_off_duty(hass, {tv: RULE})
    energy = od.runtime_data.energy
    assert (energy.at, energy.began, energy.pairs) == (None, None, [])
    assert energy.records[tv] == {
        "low": 8.0,
        "off": None,
        "days": {f"{month}-01": [3600, 8.0], f"{month}-03": [0, 2.0]},
    }
    # Its power while off was never measured: no figure, also not the Wh that are kept.
    assert energy.snapshot()["devices"] == []
    assert energy.snapshot()["none"] == [{"id": tv, "why": LITTLE}]


@pytest.mark.parametrize("price", [-1, 1001, "dear"])
async def test_a_price_that_cannot_be_is_refused(hass: HomeAssistant, hass_ws_client: Any, price: Any) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    answer = await _call(client, "settings", boot_delay=60, missing_minutes=5, energy_price=price)
    assert not answer["success"]
    assert "energy_price" not in od.options


async def test_a_price_is_saved_and_0_takes_it_away(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "settings", boot_delay=60, missing_minutes=5, energy_price="0.28"))["success"]
    await hass.async_block_till_done()
    assert od.options["energy_price"] == 0.28
    assert od.runtime_data.energy.price == 0.28
    assert (await _call(client, "settings", boot_delay=60, missing_minutes=5, energy_price=0))["success"]
    await hass.async_block_till_done()
    assert od.runtime_data.energy.price is None
    # A file of rules never carries it: the price is the one of this house.
    assert "energy_price" not in (await _call(client, "export"))["result"]["settings"]


def test_the_panel_has_words_for_every_reason_to_have_no_figure() -> None:
    from pathlib import Path

    panel = (Path(__file__).parents[1] / "custom_components/off_duty/www/off-duty-panel.js").read_text()
    for why in (NO_METER, MANY_METERS, LITTLE, SHARED, NO_LESS):
        assert f'{why}: N("' in panel, why
    # It never says that Off Duty saved the energy.
    assert "Off Duty saved" not in panel


async def test_two_devices_behind_one_plug_are_counted_once(
    recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    od, tv, _ = await _house(hass, freezer, energy_price=0.25)
    energy = od.runtime_data.energy
    month = dt_util.now().strftime("%Y-%m")
    days = {"tv": 138.0, "amp": 207.0, "printer": 50.0}
    energy.records = {name: {"low": 12.0, "off": 0.5, "days": {f"{month}-05": [DAY, wh]}} for name, wh in days.items()}
    metered = [
        {"id": "tv", "meter": "sensor.plug"},
        {"id": "amp", "meter": "sensor.plug"},
        {"id": "printer", "meter": "sensor.other"},
    ]
    with patch.object(energy, "_devices", return_value=(metered, {})):
        shown = energy.snapshot()
    assert {device["id"]: device["counted"] for device in shown["devices"]} == {
        "tv": False,
        "amp": True,
        "printer": True,
    }
    assert shown["kwh"] == 0.257
