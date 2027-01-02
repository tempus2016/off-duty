"""The log: how many lines are kept, and that a log stored by an older version still loads."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.off_duty.access import log_for_reader
from custom_components.off_duty.const import DOMAIN, LOG_SIZE
from custom_components.off_duty.summary import unloaded_again

from .conftest import add_off_duty

START = datetime(2026, 6, 1, 8, 0, 0, 123456, tzinfo=UTC)


def _lines(count: int) -> list[dict[str, Any]]:
    """Lines as the manager writes them, oldest first. Some are about a device that is gone."""
    return [
        {
            "at": (START + timedelta(minutes=number)).isoformat(),
            "device_id": "gone" if number % 2 else None,
            "name": f"Line {number}",
            "action": "unloaded",
            "reason": "Its plug is off (switch.plug)",
        }
        for number in range(count)
    ]


def _stored(lines: list[dict[str, Any]]) -> dict[str, Any]:
    return {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"states": {}, "log": lines}}


def test_the_log_is_longer_than_before_and_still_small() -> None:
    assert 200 < LOG_SIZE <= 1000


async def test_a_log_of_the_old_length_loads_whole(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    old = _lines(200)
    hass_storage[DOMAIN] = _stored(old)
    od = await add_off_duty(hass, {})
    assert od.state is ConfigEntryState.LOADED
    assert od.runtime_data.log[:200] == old


async def test_a_longer_stored_log_keeps_its_newest_lines(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    stored = _lines(LOG_SIZE + 50)
    hass_storage[DOMAIN] = _stored(stored)
    od = await add_off_duty(hass, {})
    assert od.runtime_data.log[:LOG_SIZE] == stored[50:]


async def test_the_log_never_grows_past_its_size(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    manager = od.runtime_data
    for number in range(LOG_SIZE + 30):
        manager._log_raw("gone", "Deleted, with a comma", "unloaded", f"Line {number}")
    assert len(manager.log) == LOG_SIZE
    assert manager.log[-1]["reason"] == f"Line {LOG_SIZE + 29}"
    assert manager.log[0]["reason"] == "Line 30"
    assert len(manager._data()["log"]) == LOG_SIZE


async def test_the_panel_is_told_how_many_lines_are_kept(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    assert od.runtime_data.snapshot()["log_size"] == LOG_SIZE


def _did(*lines: tuple[str | None, str]) -> list[dict[str, Any]]:
    at = datetime.now(UTC) - timedelta(hours=1)
    return [
        {
            "at": (at + timedelta(seconds=n)).isoformat(),
            "device_id": dev,
            "name": str(dev),
            "action": action,
            "reason": "",
        }
        for n, (dev, action) in enumerate(lines)
    ]


def test_what_is_unloaded_again_after_a_restart_is_told_apart() -> None:
    log = _did(
        ("tv", "off_duty"),
        ("tv", "unloaded"),
        ("printer", "unloaded"),  # Its line from when it went off duty is not in the log any more.
        ("tv", "unloaded"),
        ("printer", "unloaded"),
        ("tv", "on_duty"),
        ("tv", "set_up"),
        ("printer", "unloaded"),
        ("tv", "off_duty"),
        ("tv", "unloaded"),
        (None, "unloaded"),
        (None, "unloaded"),
    )
    again = [n for n, found in enumerate(unloaded_again(log)) if found]
    assert again == [3, 4, 7]


def test_a_setup_that_failed_is_a_change() -> None:
    log = _did(("tv", "unloaded"), ("tv", "set_up_failed"), ("tv", "unloaded"), ("tv", "missing"), ("tv", "unloaded"))
    assert unloaded_again(log) == [False, False, False, False, True]


async def test_the_week_and_the_panel_leave_out_what_is_unloaded_again(
    hass: HomeAssistant, hass_ws_client: Any, hass_storage: dict[str, Any]
) -> None:
    """A log that is stored already is told apart as well, and is not changed by it."""
    log = _did(("tv", "off_duty"), ("tv", "unloaded"), ("tv", "unloaded"), ("tv", "unloaded"))
    hass_storage[DOMAIN] = _stored(log)
    od = await add_off_duty(hass, {})
    assert od.runtime_data.snapshot()["week"]["unloaded"] == 1
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/log"})
    lines = [line for line in (await client.receive_json())["result"] if line["device_id"] == "tv"]
    assert [line.get("again") for line in lines] == [True, True, None, None]
    assert all("again" not in line for line in od.runtime_data.log)
    assert [line.get("again") for line in log_for_reader(lines)] == [True, True, None, None]
