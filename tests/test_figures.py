"""The figures at the top of the overview: today's tries that were not needed, and the last 7 days."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.figures import Figures, day_start, tries, tries_today

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = {"rule": "plug_off", "entity": "switch.plug"}


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=dt_util.UTC)


async def _to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: datetime) -> None:
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


async def _tv(hass: HomeAssistant, **options: Any) -> tuple[Any, Any, str]:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: PLUG}, **{"boot_delay": 0, **options})
    return od, tv, dev


async def _plug(hass: HomeAssistant, od: Any, on: bool) -> None:
    hass.states.async_set("switch.plug", "on" if on else "off")
    await evaluate(hass, od)
    await evaluate(hass, od)


def _figures(od: Any) -> dict[str, Any]:
    return od.runtime_data.snapshot()["figures"]


# ---------------------------------------------------------------------- the count


def test_the_tries_are_the_ones_home_assistant_makes() -> None:
    # After 5 s, then 10, 20, 40, 80, 160, 320: the moments are 5, 15, 35, 75, 155, 315, 635. Then every 600.
    assert [tries(s) for s in (0, 4.9, 5, 14, 15, 35, 75, 155, 315, 634, 635, 1234, 1235, 1835)] == [
        *(0, 0, 1, 1, 2, 3, 4, 5, 6, 6, 7, 7, 8, 9)
    ]
    # A whole day: 7 while the waits grow, and one every 10 minutes of the rest.
    assert tries(86400) == 7 + (86400 - 635) // 600 == 149
    # A year takes no longer to count.
    assert tries(365 * 86400) == 7 + (365 * 86400 - 635) // 600


def test_the_waits_are_the_ones_of_this_home_assistant() -> None:
    """If Home Assistant changes how it waits, this fails and figures.py has to follow."""
    import inspect

    assert config_entries.SETUP_RETRY_MAX_WAIT == 600
    assert "min(2**self._tries * 5, SETUP_RETRY_MAX_WAIT)" in inspect.getsource(config_entries.ConfigEntry)


async def test_only_the_part_of_a_period_that_is_today_counts(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    # Unloaded at 22:00 the day before, looked at at 01:00: 3 hours, 1 of them today.
    since, now = _utc("2026-12-22T22:00:00"), _utc("2026-12-23T01:00:00")
    assert day_start(now) == _utc("2026-12-23T00:00:00")
    assert tries_today(since, now) == tries(3 * 3600) - tries(2 * 3600) == 6
    # All of it today.
    assert tries_today(_utc("2026-12-23T00:30:00"), now) == tries(1800) == 8
    assert tries_today(now, now) == 0
    assert tries_today(now, now - timedelta(hours=1)) == 0


async def test_today_is_the_local_day_also_when_the_clocks_change(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    # Summer: the local day starts at 23:00 UTC.
    assert day_start(_utc("2026-07-01T12:00:00")) == _utc("2026-06-30T23:00:00")
    assert day_start(_utc("2026-07-01T23:30:00")) == _utc("2026-07-01T23:00:00")
    # The day the clocks go forward has 23 hours, the day they go back 25.
    spring, autumn = _utc("2026-03-29T00:00:00"), _utc("2026-10-24T23:00:00")
    assert day_start(spring + timedelta(hours=22, minutes=59)) == spring
    assert day_start(spring + timedelta(hours=23)) == spring + timedelta(hours=23)
    assert day_start(autumn + timedelta(hours=24, minutes=59)) == autumn
    assert day_start(autumn + timedelta(hours=25)) == autumn + timedelta(hours=25)
    # Unloaded all of that long day: 25 hours of tries, each every 10 minutes by then.
    since = autumn - timedelta(days=2)
    assert tries_today(since, autumn + timedelta(hours=25) - timedelta(seconds=1)) == 25 * 6
    assert tries_today(spring - timedelta(days=2), spring + timedelta(hours=23) - timedelta(seconds=1)) == 23 * 6
    # A time zone that is not a whole hour from UTC.
    await hass.config.async_set_time_zone("Asia/Kolkata")
    assert day_start(_utc("2026-12-23T12:00:00")) == _utc("2026-12-22T18:30:00")


async def test_the_count_starts_again_at_local_midnight(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    figures = Figures()
    figures.ended(_utc("2026-12-23T10:00:00"), _utc("2026-12-23T11:00:00"))
    assert figures.saved() == {"day": "2026-12-23", "tries": tries(3600)}
    assert figures.today([], _utc("2026-12-23T23:59:59")) == tries(3600)
    assert figures.today([], _utc("2026-12-24T00:00:00")) == 0
    assert figures.saved() == {"day": "2026-12-24", "tries": 0}
    # One that is unloaded through midnight has only the tries since then.
    assert figures.today([_utc("2026-12-23T10:00:00"), None], _utc("2026-12-24T01:00:00")) == 6
    # What a store may hold.
    for saved in (None, [], {"day": None}, {"day": "2026-12-24", "tries": "x"}, {"tries": -4}):
        other = Figures()
        other.restore(saved)
        assert other.today([], _utc("2026-12-24T01:00:00")) == 0


# ---------------------------------------------------------------------- in Off Duty


async def test_the_figures_follow_what_is_unloaded(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, tv, _ = await _tv(hass)
    assert _figures(od)["tries"] == 0
    await _plug(hass, od, False)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert _figures(od)["tries"] == 0
    freezer.tick(timedelta(seconds=36))
    assert _figures(od)["tries"] == 3
    freezer.tick(timedelta(hours=1))
    assert _figures(od)["tries"] == tries(3636) == 12
    # Set up again: the count stays, and time does not add to it.
    await _plug(hass, od, True)
    assert tv.state is ConfigEntryState.LOADED
    freezer.tick(timedelta(hours=1))
    assert _figures(od)["tries"] == 12
    assert od.runtime_data._data()["figures"] == {"day": "2026-12-23", "tries": 12}
    # A second time the waits begin short again.
    await _plug(hass, od, False)
    freezer.tick(timedelta(seconds=36))
    assert _figures(od)["tries"] == 15
    # Midnight, with the TV still unloaded: only what is after it.
    await _to(hass, freezer, _utc("2026-12-24T00:10:01"))
    assert _figures(od)["tries"] == 1
    await _plug(hass, od, True)
    assert od.runtime_data._data()["figures"] == {"day": "2026-12-24", "tries": 1}


async def test_a_reload_of_off_duty_changes_no_figure(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, tv, _ = await _tv(hass)
    await _plug(hass, od, False)
    freezer.tick(timedelta(hours=1))
    await _plug(hass, od, True)
    await _plug(hass, od, False)
    freezer.tick(timedelta(hours=1))
    before = _figures(od)
    assert before == {"tries": 22, "unloaded": 2, "set_up": 1, "since": "2026-12-23T12:00:00.500000+00:00"}
    for delay in (30, 45):
        hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": delay})
        await hass.async_block_till_done()
        await evaluate(hass, od)
        assert tv.state is ConfigEntryState.NOT_LOADED
        assert _figures(od) == before
    freezer.tick(timedelta(minutes=10))
    assert _figures(od) == {**before, "tries": 23}


async def test_a_restart_keeps_the_figures_and_the_time_down_is_not_counted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, tv, _ = await _tv(hass)
    await _plug(hass, od, False)
    freezer.tick(timedelta(hours=1))
    before = _figures(od)
    assert (before["tries"], before["unloaded"], before["set_up"]) == (11, 1, 0)
    # Home Assistant stops, is down for 2 hours, and sets every integration up when it starts.
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert _figures(od) == before
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    hass.data["off_duty"].pop("unloaded", None)
    freezer.tick(timedelta(hours=2))
    await hass.config_entries.async_setup(tv.entry_id)
    hass.set_state(CoreState.starting)
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    # Unloaded again, which is no change of the device: the 7 days say what they said.
    assert _figures(od) == before
    freezer.tick(timedelta(seconds=36))
    assert _figures(od) == {**before, "tries": 14}


async def test_a_store_from_before_the_figures_loads(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _plug(hass, od, False)
    await _plug(hass, od, True)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage["off_duty"]["data"]
    assert stored["figures"] == {"day": "2026-12-23", "tries": 0}
    # As a version that counted for the summary wrote it: no figures, and not since when it counts. That is
    # since the oldest hour it has something of, at the latest.
    del stored["figures"], stored["summary"]["told"], stored["summary"]["began"]
    kept = {key: value for key, value in stored.items() if key != "summary"}
    freezer.tick(timedelta(days=1))
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert _figures(od) == {"tries": 0, "unloaded": 1, "set_up": 1, "since": "2026-12-23T12:00:00+00:00"}
    freezer.tick(timedelta(days=5))
    assert _figures(od) == {"tries": 0, "unloaded": 1, "set_up": 1, "since": "2026-12-23T12:00:00+00:00"}
    # After 7 days the count is whole, and what is older than that has left it.
    freezer.tick(timedelta(days=1, hours=1))
    assert _figures(od) == {"tries": 0, "unloaded": 0, "set_up": 0, "since": None}
    # As the last release wrote it: nothing of the summary. Counted from the moment it is read.
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    hass_storage["off_duty"]["data"] = kept
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert _figures(od) == {"tries": 0, "unloaded": 0, "set_up": 0, "since": "2026-12-30T13:00:00.500000+00:00"}


async def test_the_7_days_go_on_through_a_weekly_summary(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The summary tells each change once, the figures show the last 7 days whatever was sent."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    calls: list[str] = []

    async def record(call: Any) -> None:
        calls.append(call.data["message"])

    hass.services.async_register("notify", "phone", record)
    weekly = {"summary": True, "summary_day": "sun", "summary_time": "18:00", "notify": ["notify.phone"]}
    od, _, _ = await _tv(hass, **weekly)
    await _plug(hass, od, False)
    await _plug(hass, od, True)
    # In the hour the summary is sent in, before it.
    await _to(hass, freezer, _utc("2026-12-27T17:50:00"))
    await _plug(hass, od, False)
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert calls == ["2 unloaded, 1 set up again."]
    assert (_figures(od)["unloaded"], _figures(od)["set_up"]) == (2, 1)
    # And after it, in the same hour.
    await _plug(hass, od, True)
    await _plug(hass, od, False)
    assert (_figures(od)["unloaded"], _figures(od)["set_up"]) == (3, 2)
    # A reload keeps what the summary told.
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 1})
    await hass.async_block_till_done()
    assert od.runtime_data.summary.gather(dt_util.utcnow())["unloaded"] == 1
    await _to(hass, freezer, _utc("2027-01-03T18:00:01"))
    assert calls[1:] == ["1 unloaded, 1 set up again."]
    # Of the 7 days before now, only the hour of the last summary is left.
    assert (_figures(od)["unloaded"], _figures(od)["set_up"]) == (1, 1)
