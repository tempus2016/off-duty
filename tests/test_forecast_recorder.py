"""What the forecast of a battery reads, from a real recorder."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util

from custom_components.off_duty.forecast import WINDOW, read_levels

from .test_battery_quiet import BATTERY, Leak

HOUR = 3600
DAY = 24 * HOUR


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


async def _write(hass: HomeAssistant, entity_id: str, hours: int, level: Any, unit: str = "%") -> None:
    """Hourly statistics up to the last whole hour. `level` gets how many hours ago it was."""
    last = int(dt_util.utcnow().timestamp() // HOUR) - 1

    def store() -> None:
        with session_scope(hass=hass) as session:
            meta = StatisticsMeta(
                statistic_id=entity_id,
                source="recorder",
                unit_of_measurement=unit,
                has_sum=False,
                mean_type=StatisticMeanType.ARITHMETIC,
            )
            session.add(meta)
            session.flush()
            session.add_all(
                Statistics(metadata_id=meta.id, start_ts=float((last - ago) * HOUR), mean=level(ago))
                for ago in range(hours)
            )

    await get_instance(hass).async_add_executor_job(store)


async def test_a_level_for_each_day(recorder: Recorder, hass: HomeAssistant) -> None:
    await _write(hass, "sensor.a", 100 * 24, lambda ago: 20 + ago / 24)
    await _write(hass, "sensor.volt", 48, lambda ago: 3.0, unit="V")
    await _write(hass, "sensor.other", 48, lambda ago: 50)
    now = dt_util.utcnow().timestamp()
    read = await recorder.async_add_executor_job(read_levels, hass, ["sensor.a", "sensor.none", "sensor.volt"], now)
    assert list(read) == ["sensor.a"]
    assert WINDOW - 1 <= len(read["sensor.a"]) <= WINDOW
    today = int(now // DAY)
    # The middle of each day, some hours either way.
    assert read["sensor.a"][today - 30] == pytest.approx(20 + 30 + (now % DAY) / DAY - 0.5, abs=0.3)


async def test_many_devices_are_read_in_parts(recorder: Recorder, hass: HomeAssistant) -> None:
    names = [f"sensor.b{n}" for n in range(3)]
    for name in names:
        await _write(hass, name, 48, lambda ago: 50)
    ask = [f"sensor.none{n}" for n in range(450)] + names
    read = await recorder.async_add_executor_job(read_levels, hass, ask, dt_util.utcnow().timestamp())
    assert sorted(read) == names


async def test_from_the_statistics_to_the_message(recorder: Recorder, hass: HomeAssistant, freezer: Any) -> None:
    leak = Leak(hass, freezer)
    await _write(hass, BATTERY, 40 * 24, lambda ago: 25 + ago / 24)
    await leak.start("25", {"battery_forecast": True}, battery_below=15)
    for _ in range(20):
        await recorder.async_add_executor_job(lambda: None)
        await hass.async_block_till_done(wait_background_tasks=True)
        await leak.wait()
        if leak.sent:
            break
    assert leak.sent == ["The battery of Leak runs out soon"]
    answer = await leak.od.runtime_data.forecast.async_ask(leak.dev, 15)
    assert answer["weeks"] in (1, 2) and 35 <= len(answer["points"]) <= 41


async def test_a_sensor_without_statistics_has_no_forecast(
    recorder: Recorder, hass: HomeAssistant, freezer: Any, caplog: Any
) -> None:
    leak = Leak(hass, freezer)
    await leak.start("25", {"battery_forecast": True}, battery_below=15)
    assert await leak.od.runtime_data.forecast.async_ask(leak.dev, 15) is None
    assert leak.sent == [] and "history of the batteries" not in caplog.text
