"""The last sign of life before a power cut, from a real recorder."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import States
from homeassistant.core import HomeAssistant
from homeassistant.helpers.recorder import session_scope
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.off_duty.power import _last_state


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


async def test_only_what_was_written_before_this_start(recorder: Recorder, hass: HomeAssistant) -> None:
    hass.states.async_set("sensor.now", "1")
    await async_wait_recording_done(hass)
    assert await recorder.async_add_executor_job(_last_state, hass) is None
    last = dt_util.utcnow() - timedelta(minutes=40)
    with session_scope(hass=hass) as session:
        for minutes in (0, 5):
            session.add(States(state="1", last_updated_ts=(last - timedelta(minutes=minutes)).timestamp()))
    found = await recorder.async_add_executor_job(_last_state, hass)
    assert found is not None and abs((found - last).total_seconds()) < 1
