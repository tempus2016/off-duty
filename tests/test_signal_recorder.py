"""What the watch over a signal reads, from a real recorder: the days at home, and the hour before an outage."""

from __future__ import annotations

from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import Statistics, StatisticsMeta
from homeassistant.components.recorder.models import StatisticMeanType
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import get_instance, session_scope
from homeassistant.util import dt as dt_util

from custom_components.off_duty.signal_watch import Question, Reading, read_signals

from .test_signal_watch import RSSI, RULE, WEAK, Radio

HOUR = 3600
LONDON = ZoneInfo("Europe/London")
# The clocks went back on 25 October 2026.
FIRST, END = datetime(2026, 10, 18, tzinfo=LONDON), datetime(2026, 11, 1, tzinfo=LONDON)
SUNDAY = datetime(2026, 10, 25, tzinfo=LONDON).date().toordinal()


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


async def _write(
    hass: HomeAssistant,
    entity_id: str,
    first: datetime,
    end: datetime,
    level: Callable[[datetime], float | None],
    unit: str | None = "dBm",
) -> None:
    """Hourly statistics from `first` until `end`. `level` gets the time at home; None is an hour without a row."""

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
            for at in range(int(first.timestamp()), int(end.timestamp()), HOUR):
                if (mean := level(datetime.fromtimestamp(at, first.tzinfo))) is not None:
                    session.add(Statistics(metadata_id=meta.id, start_ts=float(at), mean=mean))

    await get_instance(hass).async_add_executor_job(store)


async def _read(recorder: Recorder, hass: HomeAssistant, **questions: Question) -> dict[str, Reading]:
    return await recorder.async_add_executor_job(read_signals, hass, questions, FIRST, END, LONDON)


async def test_days_at_home(recorder: Recorder, hass: HomeAssistant) -> None:
    # Each day another level, and an hour at night that is far off.
    await _write(
        hass,
        "sensor.a",
        FIRST - timedelta(days=3),
        END + timedelta(days=1),
        lambda at: -90 if at.hour == 3 else -(60 + at.day % 10),
    )
    read = (await _read(recorder, hass, a=Question("sensor.a", "dBm", "dBm")))["a"]
    assert read.last == datetime(2026, 10, 31).date().toordinal() and read.scale == "dBm" and read.drops == ()
    assert len(read.days) == 14 and max(read.days) == read.last
    # Also the day of 25 hours is its own.
    assert [read.days[SUNDAY + n] for n in (-1, 0, 1)] == [-64, -65, -66]


async def test_days_that_are_not_known(recorder: Recorder, hass: HomeAssistant) -> None:
    def level(at: datetime) -> float | None:
        if at.day == 20:
            return None
        if at.day == 21:
            return -70 if at.hour < 11 else None
        if at.day == 22:
            # What a device sends when it does not know.
            return 0 if at.hour < 13 else -70
        return -70

    await _write(hass, "sensor.a", FIRST, END, level)
    await _write(hass, "sensor.b", FIRST, END, lambda at: 120, "lqi")
    await _write(hass, "sensor.c", FIRST, END, lambda at: 120, None)
    read = await _read(
        recorder,
        hass,
        a=Question("sensor.a", "dBm", "dBm"),
        b=Question("sensor.b", "lqi", "lqi"),
        c=Question("sensor.c", None, "lqi"),
        # The rows are in another unit, and there are none.
        d=Question("sensor.b", None, "lqi"),
        e=Question("sensor.none", "dBm", "dBm"),
    )
    assert len(read["a"].days) == 11 and set(read["a"].days.values()) == {-70}
    assert len(read["b"].days) == len(read["c"].days) == 14
    assert read["d"].days == read["e"].days == {}


async def test_the_last_whole_hour_before_an_outage(recorder: Recorder, hass: HomeAssistant) -> None:
    went = datetime(2026, 5, 3, 12, 40, tzinfo=LONDON)

    def level(at: datetime) -> float | None:
        # The hour in which it went, and the one before it.
        return {12: -99, 11: -84, 10: -70}.get(at.hour) if at.day == 3 else None

    await _write(hass, "sensor.a", went.replace(hour=0, minute=0), went.replace(hour=23, minute=0), level)
    other = datetime(2026, 5, 3, 14, 5, tzinfo=LONDON).timestamp()
    late = datetime(2026, 5, 3, 16, 5, tzinfo=LONDON).timestamp()
    outages = (went.timestamp(), other, late)
    read = await _read(recorder, hass, a=Question("sensor.a", "dBm", "dBm", outages))
    # Up to three hours back, and nothing for one that has none of those.
    assert read["a"].drops == (-84, -99)


async def test_from_the_statistics_to_the_message(recorder: Recorder, hass: HomeAssistant, freezer: Any) -> None:
    now = dt_util.utcnow()
    zone = dt_util.get_default_time_zone()
    today = dt_util.start_of_local_day()
    await _write(
        hass,
        RSSI,
        (today - timedelta(days=30)).astimezone(zone),
        now.replace(minute=0, second=0, microsecond=0).astimezone(zone),
        lambda at: -88 if at >= today - timedelta(days=4) else -70,
    )
    radio = Radio(hass, freezer)
    await radio.install()
    radio.add_signal()
    await radio.start_with(RULE)
    for _ in range(20):
        await recorder.async_add_executor_job(lambda: None)
        await hass.async_block_till_done(wait_background_tasks=True)
        await radio.wait()
        if radio.sent:
            break
    assert radio.sent == [WEAK] and radio.shown["signal"]["now"] == -88
    found = await radio.od.runtime_data.signals.async_ask(radio.dev, RSSI)
    assert found is not None and len(found["points"]) == 14 and found["limit"] is None
