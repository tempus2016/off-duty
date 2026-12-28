"""About how long a battery lasts: the line, what is read for it, the answer to the editor, and the notification."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.off_duty import forecast as module
from custom_components.off_duty.access import for_reader
from custom_components.off_duty.forecast import WINDOW, BatteryForecast, fit, forecast
from custom_components.off_duty.websocket import NOT_IN_A_FILE

from .conftest import add_off_duty
from .test_battery_quiet import BATTERY, Leak
from .test_readers import _connect

TODAY = 20800
# Noon in the time zone of the tests, some hours after the daily look.
START = datetime(2026, 12, 1, 20, 0, tzinfo=UTC)
CELL = "sensor.leak_cell_2"


def days(count: int, level: Callable[[int], float], until: int = TODAY) -> dict[int, float]:
    """The level on each of the last days. `level` gets the number of the day, from 0."""
    return {until - count + 1 + n: level(n) for n in range(count)}


def weeks(levels: dict[int, float], below: float = 15) -> int | None:
    line = fit(levels, TODAY)
    found = forecast([line], [levels[max(levels)]], below) if line else None
    return found.weeks if found else None


# --------------------------------------------------------------------- the line


def test_a_battery_that_goes_down_evenly() -> None:
    # From 80 to 50 in 60 days: half a point a day, so 35 points take 70 days.
    levels = days(61, lambda n: 80 - n / 2)
    assert weeks(levels) == 10
    # Without a limit until it is empty, and with one it is under already as well.
    assert weeks(levels, 0) == 14
    found = forecast([fit(levels, TODAY)], [50], 60)
    assert found.below == 0 and found.weeks == 14


def test_two_weeks_and_five_points_are_needed() -> None:
    assert weeks(days(14, lambda n: 60 - n)) == 5
    assert weeks(days(13, lambda n: 60 - n)) is None
    assert weeks(days(60, lambda n: 30 - n * 4.9 / 59)) is None
    assert weeks(days(60, lambda n: 30 - n * 5.1 / 59)) is not None


def test_never_beyond_half_a_year() -> None:
    # 0.1 a day: 18 points are 180 days, 19 are too many.
    assert weeks(days(90, lambda n: 33 + 8.9 - n / 10)) == 26
    assert weeks(days(90, lambda n: 34 + 8.9 - n / 10)) is None


def test_it_is_never_less_than_a_week() -> None:
    assert weeks(days(30, lambda n: 15.5 + (29 - n) / 2)) == 1


def test_no_line_no_forecast() -> None:
    # Never moves, goes up and down, and goes up.
    assert weeks(days(90, lambda n: 100)) is None
    assert weeks(days(90, lambda n: 60 + (n % 20 if n % 40 < 20 else 20 - n % 20) / 3)) is None
    assert weeks(days(90, lambda n: 40 + n / 10)) is None
    assert weeks({}) is None
    # Fast at first, and then it stopped.
    assert weeks(days(60, lambda n: max(40, 100 - n * 1.5))) is None
    # It said nothing for days.
    assert weeks(days(60, lambda n: 80 - n / 2, until=TODAY - 3)) is None
    assert weeks(days(60, lambda n: 80 - n / 2, until=TODAY - 2)) is not None


@pytest.mark.parametrize("step", [5, 10, 20])
def test_a_sensor_that_goes_in_steps(step: int) -> None:
    # One step is no line, wherever it was.
    for at in range(1, 90):
        assert weeks(days(90, lambda n, at=at: 100 if n < at else 100 - step)) is None
    # Two even ones are: a step in 30 days.
    levels = days(90, lambda n: 100 - n // 30 * step)
    line = fit(levels, TODAY)
    assert line is not None and line.fall == pytest.approx(step / 30, rel=0.15)


def test_a_new_battery_begins_again() -> None:
    old = days(40, lambda n: 50 - n, until=TODAY - 20)
    assert weeks(old | days(20, lambda n: 100 - n)) == 9
    # Not enough days of the new one, or one that did not go down yet.
    assert weeks(days(80, lambda n: 90 - n, until=TODAY - 10) | days(10, lambda n: 100 - n)) is None
    assert weeks(old | days(20, lambda n: 100)) is None
    # Charged slowly, over days: those days do not count either.
    charged = days(30, lambda n: min(100, 20 + n * 2.7), until=TODAY - 20)
    line = fit(charged | days(20, lambda n: 99 - n), TODAY)
    assert line is not None and line.levels[0] >= 90 and line.fall == pytest.approx(1, rel=0.2)


def test_a_battery_that_gets_warm_is_the_same_battery() -> None:
    # Six points up for ten days in the middle.
    levels = days(60, lambda n: 80 - n + (6 if 30 <= n < 40 else 0))
    line = fit(levels, TODAY)
    assert line is not None and len(line.days) == 60 and line.fall == pytest.approx(1, rel=0.1)
    # A sensor in steps of ten that hesitates between two of them.
    levels = days(60, lambda n: 100 - n // 20 * 10 + (10 if n in (22, 24, 43) else 0))
    line = fit(levels, TODAY)
    assert line is not None and len(line.days) == 60


def test_days_that_are_missing_are_no_problem() -> None:
    levels = {day: level for day, level in days(60, lambda n: 80 - n).items() if day % 3}
    assert weeks(levels) == 1


def test_the_battery_that_is_first_counts() -> None:
    slow, fast = fit(days(60, lambda n: 80 - n / 2), TODAY), fit(days(30, lambda n: 90 - n), TODAY)
    assert forecast([slow, fast], [50, 61], 15).line is fast
    assert forecast([], [50], 15) is None
    # One of them is under the limit, and that was told: when is the first one empty?
    assert forecast([slow, fast], [50.5, 10], 15).below == 0


def test_what_the_panel_gets() -> None:
    shown = forecast([fit(days(61, lambda n: 80 - n / 2), TODAY)], [50], 15).shown()
    assert shown["points"][0] == [0, 80] and shown["points"][-1] == [60, 50]
    assert {key: value for key, value in shown.items() if key != "points"} == {
        "weeks": 10, "below": 15, "since": "2026-10-14", "from": 80, "to": 50,
    }  # fmt: skip


# --------------------------------------------------------------------- the notification


class Cells(Leak):
    """A leak sensor whose history of the battery is what the test says."""

    history: dict[str, dict[int, float]]
    reads = 0
    fails = False

    def falls(self, entity_id: str = BATTERY, now: float = 25, a_day: float = 1, count: int = 40) -> None:
        """It went down evenly, to what it says now."""
        today = int(dt_util.utcnow().timestamp() // 86400)
        self.history[entity_id] = {today - n: now + n * a_day for n in range(count)}
        self.hass.states.async_set(entity_id, str(now))

    async def read(self, sensors: list[str], _now: datetime) -> dict[str, dict[int, float]] | None:
        self.reads += 1
        return None if self.fails else {key: self.history[key] for key in sensors if key in self.history}

    async def begin(self, now: float = 25, **options: Any) -> None:
        self.clock.move_to(START)
        self.history = {}
        await self.install()
        self.add(BATTERY, None)
        self.falls(now=now)
        rule = options.pop("rule", {"battery_below": 15})
        options = {"notify": ["notify.mobile_app_pixel"], "battery_forecast": True, **options}
        self.od = await add_off_duty(self.hass, {self.dev: {"rule": "must_stay_on", **rule}}, **options)
        await self.look()

    async def look(self, **later: float) -> None:
        self.clock.tick(timedelta(**later))
        for _ in range(3):
            await self.od.runtime_data.async_evaluate()
            await self.hass.async_block_till_done(wait_background_tasks=True)

    async def set_options(self, **new: Any) -> None:
        self.hass.config_entries.async_update_entry(self.od, options={**self.od.options, **new})
        await self.hass.async_block_till_done()
        await self.look()

    @property
    def forecast(self) -> BatteryForecast:
        return self.od.runtime_data.forecast

    def told(self) -> list[str]:
        out, self.messages = self.messages, []
        return out


@pytest.fixture
def cells(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Iterator[Cells]:
    house = Cells(hass, freezer)
    with patch.object(BatteryForecast, "_read", lambda _self, sensors, now: house.read(sensors, now)):
        yield house


async def test_nothing_is_read_or_told_unless_somebody_turned_it_on(cells: Cells) -> None:
    await cells.begin(battery_forecast=False)
    await cells.look(days=2)
    assert cells.reads == 0 and cells.sent == []
    await cells.set_options(battery_forecast=True)
    assert cells.sent == ["The battery of Leak runs out soon"]
    assert cells.messages == ["Leak: at 25%, probably under 15% within 2 weeks."]
    assert cells.tags == ["off_duty_battery_forecast"]


async def test_it_is_told_once_and_read_once_a_day(cells: Cells) -> None:
    await cells.begin(now=40)
    assert cells.reads == 1 and cells.told() == []
    for _ in range(5):
        await cells.look(minutes=30)
    assert cells.reads == 1
    # Ten in the morning is the next look.
    await cells.look(hours=18)
    assert cells.reads == 1
    cells.falls(now=28)
    await cells.look(hours=2)
    assert cells.reads == 2 and len(cells.told()) == 1
    for level in range(27, 15, -1):
        cells.falls(now=level)
        await cells.look(days=1)
    assert cells.told() == [] and cells.reads == 14
    # Now the warning, which is another message. And not this one again when the battery gets a little warmer.
    cells.falls(now=14)
    await cells.look(days=1)
    assert cells.told() == ["Its battery is at 14%."]
    cells.falls(now=21)
    await cells.look(days=1)
    assert cells.told() == ["Its battery is no longer low."]
    await cells.look(days=1)
    assert cells.told() == []


async def test_a_new_battery_is_told_again(cells: Cells) -> None:
    await cells.begin()
    assert len(cells.told()) == 1
    cells.falls(now=100)
    await cells.look(days=1)
    await cells.look(days=29)
    cells.falls(now=22)
    await cells.look(days=1)
    assert cells.told() == ["Leak: at 22%, probably under 15% within 2 weeks."]


async def test_a_battery_that_was_told_as_low_is_not_told_after_that(cells: Cells) -> None:
    await cells.begin(now=14)
    assert cells.told() == ["Its battery is at 14%."]
    cells.falls(now=21)
    await cells.look(days=1)
    await cells.look(days=1)
    assert cells.told() == ["Its battery is no longer low."]


async def test_without_a_limit_it_is_until_empty(cells: Cells) -> None:
    await cells.begin(now=9, rule={})
    assert cells.told() == ["Leak: at 9%, probably empty within 2 weeks."]


async def test_two_cells_are_one_message(cells: Cells) -> None:
    await cells.begin(now=60)
    cells.add(CELL, None)
    cells.falls(now=20)
    cells.falls(CELL, now=22)
    await cells.look(days=1)
    await cells.look(days=1)
    assert cells.told() == ["Leak: at 20%, probably under 15% within 2 weeks."]
    assert len(cells.forecast.told) == 2


async def test_it_waits_for_the_end_of_do_not_disturb_and_a_restart_loses_nothing(cells: Cells) -> None:
    await cells.hass.config.async_set_time_zone("UTC")
    quiet = {"do_not_disturb": True, "do_not_disturb_from": "19:00", "do_not_disturb_to": "23:00"}
    await cells.begin(**quiet)
    assert cells.told() == [] and list(cells.forecast.waiting) == [cells.dev]
    # A restart: it reads again, and waits again.
    await cells.hass.config_entries.async_reload(cells.od.entry_id)
    await cells.look(hours=1)
    assert cells.told() == [] and cells.reads == 2
    await cells.look(hours=2)
    assert len(cells.told()) == 1
    await cells.hass.config_entries.async_reload(cells.od.entry_id)
    await cells.look(hours=1)
    assert cells.told() == [] and cells.reads == 2


async def test_after_a_start_of_home_assistant_it_waits_until_all_is_there(cells: Cells) -> None:
    cells.hass.set_state(CoreState.starting)
    await cells.begin()
    assert cells.reads == 0
    cells.hass.set_state(CoreState.running)
    cells.hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await cells.look(minutes=2)
    assert cells.reads == 0
    await cells.look(minutes=4)
    assert len(cells.told()) == 1


async def test_work_on_the_device_and_nobody_to_tell(cells: Cells) -> None:
    await cells.begin(now=60)
    await cells.od.runtime_data.async_start_maintenance([cells.dev])
    cells.falls(now=25)
    await cells.look(days=1)
    assert not any("probably" in message for message in cells.told())
    await cells.od.runtime_data.async_end_maintenance([cells.dev])
    await cells.look(days=1)
    assert len(cells.told()) == 1
    # Nobody to tell: whoever is chosen later is told.
    cells.falls(now=100)
    await cells.look(days=1)
    await cells.set_options(notify=[])
    cells.falls(now=25)
    await cells.look(days=1)
    assert cells.told() == []
    await cells.set_options(notify=["notify.mobile_app_pixel"])
    assert len(cells.told()) == 1


async def test_a_read_that_fails_is_tried_again_after_an_hour(cells: Cells) -> None:
    cells.fails = True
    await cells.begin()
    await cells.look(minutes=30)
    assert cells.reads == 1
    cells.fails = False
    await cells.look(minutes=31)
    assert cells.reads == 2 and len(cells.told()) == 1


async def test_a_device_that_may_be_off_is_not_told(cells: Cells) -> None:
    await cells.begin(rule={"rule": "manual"})
    assert cells.told() == []


async def test_ten_lines_are_enough(cells: Cells) -> None:
    await cells.begin(battery_forecast=False)
    found = forecast([fit(days(40, lambda n: 60 - n), TODAY)], [21], 15)
    cells.od.runtime_data.alerts.batteries([(f"Sensor {n}", found) for n in range(12)])
    await cells.hass.async_block_till_done()
    assert cells.sent == ["12 batteries run out soon"]
    assert len(cells.messages[0].split("\n")) == 11 and "2" in cells.messages[0].split("\n")[-1]


@pytest.mark.parametrize(
    "stored",
    [None, 5, {}, {"looked": 5, "told": []}, {"looked": "x", "told": {"a": "b"}}, {"looked": "2026-12-01T10:00"}],
)
async def test_a_store_that_is_not_right_begins_again(cells: Cells, stored: Any) -> None:
    await cells.begin(battery_forecast=False)
    fresh = BatteryForecast(cells.hass, cells.od.runtime_data)
    fresh.restore(stored)
    assert fresh.looked is None and fresh.told == {}


async def test_what_is_stored_comes_back(cells: Cells) -> None:
    await cells.begin()
    fresh = BatteryForecast(cells.hass, cells.od.runtime_data)
    fresh.restore(json.loads(json.dumps(cells.forecast.saved())))
    assert (fresh.looked, fresh.told) == (cells.forecast.looked, cells.forecast.told)
    entity = er.async_get(cells.hass).async_get(BATTERY)
    assert fresh.told == {entity.id: 25}


# --------------------------------------------------------------------- the editor and the setting


async def test_the_editor_asks_for_its_own_limit(
    cells: Cells, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await cells.begin(now=60, battery_forecast=False)
    client = await _connect(hass, hass_ws_client, hass_admin_user)

    async def ask(**more: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/battery", "device_id": cells.dev, **more})
        return await client.receive_json()

    answer = (await ask(below=15))["result"]
    assert (answer["weeks"], answer["below"], answer["to"]) == (6, 15, 60)
    assert (await ask(below=39))["result"]["weeks"] == 3
    assert (await ask())["result"]["below"] == 0
    # What was read is good for an hour.
    assert cells.reads == 1
    # But not when somebody put in a new battery since.
    hass.states.async_set(BATTERY, "100")
    assert (await ask(below=15))["result"] is None
    hass.states.async_set(BATTERY, "unavailable")
    assert (await ask(below=15))["result"]["weeks"] == 6
    assert not (await ask(below=100))["success"]
    await client.send_json_auto_id({"type": "off_duty/battery", "device_id": "nothing"})
    assert (await client.receive_json())["result"] is None
    cells.clock.tick(3601)
    cells.fails = True
    assert (await ask(below=15))["result"] is None


async def test_without_a_recorder_there_is_none(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    leak = Leak(hass, freezer)
    await leak.start("50", {"battery_forecast": True}, battery_below=15)
    await leak.wait(60)
    assert await leak.od.runtime_data.forecast.async_ask(leak.dev, 15) is None
    assert leak.sent == []


async def test_the_setting_everywhere(
    cells: Cells, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await cells.begin(battery_forecast=False)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    snapshot = cells.od.runtime_data.snapshot()
    assert snapshot["battery_forecast"] is False
    assert "battery_forecast" not in for_reader(snapshot)
    await client.send_json_auto_id(
        {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "battery_forecast": True}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert cells.od.options["battery_forecast"] is True
    assert "battery_forecast" not in NOT_IN_A_FILE
    flow = hass.config_entries.options
    result = await flow.async_init(cells.od.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    filled = result["data_schema"]({})
    assert filled["battery_forecast"] is True
    result = await flow.async_configure(result["flow_id"], {**filled, "battery_forecast": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY and cells.od.options["battery_forecast"] is False


def test_the_window_is_longer_than_what_is_needed() -> None:
    assert WINDOW > 2 * module.MIN_DAYS
