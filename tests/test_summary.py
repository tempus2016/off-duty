"""The weekly summary: one notification a week, at a weekday and time of day in local time."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import CLIENT_ID, MockUser, async_fire_time_changed
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.off_duty.summary import SETTLE, last_slot, next_slot

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PHONE = "notify.mobile_app_pixel"
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
MUST = {"rule": "must_stay_on"}
ON = {"boot_delay": 0, "summary": True, "summary_day": "sun", "summary_time": "18:00", "notify": [PHONE]}


@pytest.fixture
def sent(hass: HomeAssistant) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def record(call: ServiceCall) -> None:
        calls.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_pixel", record)
    return calls


async def _client(hass: HomeAssistant, hass_ws_client: WebSocketGenerator, user: MockUser) -> Any:
    """A connection whose token was made at the time the test is set to."""
    refresh = await hass.auth.async_create_refresh_token(user, CLIENT_ID)
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


def _utc(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=dt_util.UTC)


async def _to(hass: HomeAssistant, freezer: FrozenDateTimeFactory, when: datetime) -> None:
    freezer.move_to(when)
    async_fire_time_changed(hass, when)
    await hass.async_block_till_done()


async def _tv(hass: HomeAssistant, **options: Any) -> tuple[Any, Any, str]:
    """A TV with a plug rule, and Off Duty with the summary on."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: PLUG}, **{**ON, **options})
    return od, tv, dev


async def _cycle(hass: HomeAssistant, od: Any) -> None:
    """The plug goes off and on: one unload, one set up."""
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)


# ---------------------------------------------------------------------- the moment


async def test_the_slot_is_a_weekday_and_time_in_local_time(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    # Wednesday 23 December 2026, in winter: local time is UTC.
    now = _utc("2026-12-23T12:00:00")
    assert last_slot(now, "sun", "18:00") == _utc("2026-12-20T18:00:00")
    assert next_slot(now, "sun", "18:00") == _utc("2026-12-27T18:00:00")
    # On the day itself: before the time it is last week's, from the time on it is this one.
    assert last_slot(_utc("2026-12-27T17:59:59"), "sun", "18:00") == _utc("2026-12-20T18:00:00")
    assert last_slot(_utc("2026-12-27T18:00:00"), "sun", "18:00") == _utc("2026-12-27T18:00:00")
    assert next_slot(_utc("2026-12-27T18:00:00"), "sun", "18:00") == _utc("2026-01-03T18:00:00".replace("2026", "2027"))
    # In summer 18:00 in London is 17:00 UTC.
    assert last_slot(_utc("2026-07-01T12:00:00"), "sun", "18:00") == _utc("2026-06-28T17:00:00")


async def test_the_weeks_the_clocks_change_have_one_slot_each(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    await hass.config.async_set_time_zone("Europe/London")
    # The clocks go forward on Sunday 29 March 2026 and back on Sunday 25 October 2026.
    for day, at, start, days in (
        ("sun", "18:00", "2026-03-15T00:00:00", 28),
        ("sun", "18:00", "2026-10-11T00:00:00", 28),
        # 01:30 does not exist on 29 March, and comes twice on 25 October.
        ("sun", "01:30", "2026-03-15T00:00:00", 28),
        ("sun", "01:30", "2026-10-11T00:00:00", 28),
        ("mon", "00:00", "2026-03-15T00:00:00", 28),
    ):
        slots: list[datetime] = []
        now = _utc(start)
        for _ in range(days * 24 * 4):
            now += timedelta(minutes=15)
            slot = last_slot(now, day, at)
            assert slot <= now < next_slot(now, day, at)
            if not slots or slots[-1] != slot:
                slots.append(slot)
        # One for the week before the first, then one for each of the 4 weeks.
        assert len(slots) == 5, (day, at, slots)
        gaps = {(b - a) / timedelta(hours=1) for a, b in zip(slots, slots[1:], strict=False)}
        assert gaps <= {167.0, 168.0, 169.0} and len(gaps) == 2, (day, at, gaps)
    # The hour that does not exist is the one after it; the one that comes twice is the first.
    assert last_slot(_utc("2026-03-29T12:00:00"), "sun", "01:30") == _utc("2026-03-29T01:30:00")
    assert last_slot(_utc("2026-10-25T12:00:00"), "sun", "01:30") == _utc("2026-10-25T00:30:00")


# ---------------------------------------------------------------------- sending


async def test_one_summary_a_week_with_what_was_done(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, tv, _ = await _tv(hass)
    manager = od.runtime_data
    assert manager.snapshot()["summary_next"] == "2026-12-27T18:00:00+00:00"
    await _cycle(hass, od)
    await _cycle(hass, od)
    assert tv.state is ConfigEntryState.LOADED

    await _to(hass, freezer, _utc("2026-12-27T17:59:59"))
    assert not sent
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert len(sent) == 1
    assert sent[0]["title"] == "Off Duty, this week"
    assert sent[0]["message"] == "2 unloaded, 2 set up again."
    assert sent[0]["data"]["tag"] == "off_duty_summary"
    assert manager.snapshot()["summary_next"] == "2027-01-03T18:00:00+00:00"

    # The next week starts from nothing: a week with nothing in it sends nothing.
    await _to(hass, freezer, _utc("2027-01-03T18:00:01"))
    assert len(sent) == 1
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2027-01-10T18:00:01"))
    assert [c["message"] for c in sent][1:] == ["1 unloaded, 1 set up again."]


async def test_off_by_default_and_old_options_load(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    # Options as every version before this one wrote them: no key of the summary.
    od = await add_off_duty(hass, {dev: PLUG}, notify=[PHONE], boot_delay=0)
    assert od.state is ConfigEntryState.LOADED
    shown = od.runtime_data.snapshot()
    assert (shown["summary"], shown["summary_day"], shown["summary_time"], shown["summary_next"]) == (
        False,
        "sun",
        "18:00",
        None,
    )
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2027-01-10T18:00:01"))
    assert not sent
    assert "summary" not in od.options


async def test_a_store_from_before_the_summary_loads(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list, hass_storage: dict[str, Any]
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _cycle(hass, od)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage["off_duty"]["data"]
    assert stored["summary"]["counts"] and stored["summary"]["mark"]
    # As an older version wrote it, and with something in it that Off Duty never wrote.
    del stored["summary"]
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert od.state is ConfigEntryState.LOADED
    assert od.runtime_data.summary.counts == {}
    await hass.config_entries.async_unload(od.entry_id)
    hass_storage["off_duty"]["data"]["summary"] = {
        "mark": 5,
        "counts": {"x": [1], "7": "no"},
        "events": [1, {}],
        "seen": 3,
    }
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert od.state is ConfigEntryState.LOADED
    summary = od.runtime_data.summary
    assert (summary.counts, summary.events, summary.seen) == ({}, [], [])
    assert od.runtime_data.snapshot()["summary_next"] == "2026-12-27T18:00:00+00:00"


async def test_a_reload_sends_none_twice_and_loses_none(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _cycle(hass, od)
    # Every change of the options reloads Off Duty: what was counted is kept.
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["1 unloaded, 1 set up again."]
    for delay in (45, 50):
        hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": delay})
        await hass.async_block_till_done()
        await _to(hass, freezer, dt_util.utcnow() + timedelta(minutes=5))
    assert len(sent) == 1
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-03T18:00:00+00:00"


async def test_missed_while_home_assistant_was_off_is_sent_once_after_the_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _cycle(hass, od)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    # Off over Sunday 18:00, and over the Sunday after it as well.
    freezer.move_to(_utc("2027-01-04T09:00:00.5"))
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert not sent
    await _to(hass, freezer, dt_util.utcnow() + SETTLE + timedelta(seconds=1))
    # What was counted is older than 7 days by now; the plug went off and on just before.
    assert not sent
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-10T18:00:00+00:00"

    await _cycle(hass, od)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    freezer.move_to(_utc("2027-01-10T20:00:00.5"))
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    await _to(hass, freezer, dt_util.utcnow() + SETTLE + timedelta(seconds=1))
    assert [c["message"] for c in sent] == ["1 unloaded, 1 set up again."]
    await _to(hass, freezer, dt_util.utcnow() + timedelta(hours=3))
    assert len(sent) == 1
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-17T18:00:00+00:00"


async def test_turning_it_on_or_moving_it_waits_for_the_next_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    # A Wednesday. Sunday 18:00 has passed this week, and the summary was off then.
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass, summary=False)
    await _cycle(hass, od)
    hass.config_entries.async_update_entry(od, options={**od.options, "summary": True})
    await hass.async_block_till_done()
    await _to(hass, freezer, dt_util.utcnow() + timedelta(minutes=10))
    assert not sent
    # Moved to Tuesday 08:30, which has passed this week too.
    hass.config_entries.async_update_entry(od, options={**od.options, "summary_day": "tue", "summary_time": "08:30"})
    await hass.async_block_till_done()
    await _to(hass, freezer, dt_util.utcnow() + timedelta(minutes=10))
    assert not sent
    assert od.runtime_data.snapshot()["summary_next"] == "2026-12-29T08:30:00+00:00"
    await _to(hass, freezer, _utc("2026-12-29T08:30:01"))
    assert [c["message"] for c in sent] == ["1 unloaded, 1 set up again."]
    # Turned off and on again: nothing is owed for the weeks in between.
    hass.config_entries.async_update_entry(od, options={**od.options, "summary": False})
    await hass.async_block_till_done()
    assert od.runtime_data.summary.mark is None
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2027-01-20T12:00:00"))
    hass.config_entries.async_update_entry(od, options={**od.options, "summary": True})
    await hass.async_block_till_done()
    await _to(hass, freezer, dt_util.utcnow() + timedelta(minutes=10))
    assert len(sent) == 1


async def test_one_summary_in_the_week_the_clocks_change(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-03-18T08:00:00.5"))
    od, _, _ = await _tv(hass)
    times: list[datetime] = []
    now = dt_util.utcnow()
    # Three weeks, hour by hour, with something to tell in each. The clocks go forward on 29 March.
    while now < _utc("2026-04-06T00:00:00"):
        if now.hour == 9 and now.weekday() == 2:
            await _cycle(hass, od)
        now += timedelta(hours=1)
        before = len(sent)
        await _to(hass, freezer, now)
        if len(sent) > before:
            times.append(now.replace(microsecond=0))
    # 18:00 local: 18:00 UTC in winter, 17:00 UTC in summer.
    assert times == [_utc("2026-03-22T18:00:00"), _utc("2026-03-29T17:00:00"), _utc("2026-04-05T17:00:00")]


async def test_moved_to_later_on_the_day_it_came_sends_no_second_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert len(sent) == 1
    # Something to tell again, and the summary moved to 5 minutes from now.
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2026-12-27T18:02:00"))
    hass.config_entries.async_update_entry(od, options={**od.options, "summary_time": "18:05"})
    await hass.async_block_till_done()
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-03T18:05:00+00:00"
    await _to(hass, freezer, _utc("2026-12-27T18:06:00"))
    assert len(sent) == 1
    # Neither does a day and a time shortly after it, also when Off Duty is reloaded after that time.
    hass.config_entries.async_update_entry(od, options={**od.options, "summary_day": "tue", "summary_time": "08:30"})
    await hass.async_block_till_done()
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-05T08:30:00+00:00"
    await _to(hass, freezer, _utc("2026-12-29T08:31:00"))
    assert len(sent) == 1
    await _to(hass, freezer, _utc("2026-12-31T12:00:00"))
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    await _to(hass, freezer, dt_util.utcnow() + SETTLE + timedelta(seconds=1))
    assert len(sent) == 1
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-05T08:30:00+00:00"
    # The week after it comes, with what happened since the last one.
    await _to(hass, freezer, _utc("2027-01-05T08:30:01"))
    assert [c["message"] for c in sent][1:] == ["1 unloaded, 1 set up again."]
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-12T08:30:00+00:00"


async def test_moved_by_some_days_still_gives_one_that_week(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    await _cycle(hass, od)
    # From Sunday to Thursday: 4 days after the last one.
    hass.config_entries.async_update_entry(od, options={**od.options, "summary_day": "thu"})
    await hass.async_block_till_done()
    assert od.runtime_data.snapshot()["summary_next"] == "2026-12-31T18:00:00+00:00"
    await _to(hass, freezer, _utc("2026-12-31T18:00:01"))
    assert len(sent) == 2


async def test_a_store_without_the_last_summary_loads(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list, hass_storage: dict[str, Any]
) -> None:
    """As the first build of the summary wrote it: no `sent`."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await _cycle(hass, od)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    del hass_storage["off_duty"]["data"]["summary"]["sent"]
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data.summary.sent is None
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["1 unloaded, 1 set up again."]


# ---------------------------------------------------------------------- what is counted


def _logged(od: Any, action: str) -> int:
    return [line["action"] for line in od.runtime_data.log].count(action)


async def test_a_restart_with_a_device_off_duty_counts_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, tv, dev = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    since = od.runtime_data.devices[dev].since
    for _ in range(3):
        freezer.tick(timedelta(hours=2))
        await hass.config_entries.async_unload(od.entry_id)
        await hass.async_block_till_done()
        # A restart: Home Assistant sets every integration up itself, and Off Duty unloads this one again.
        hass.data["off_duty"].pop("unloaded", None)
        await hass.config_entries.async_setup(tv.entry_id)
        hass.set_state(CoreState.starting)
        await hass.config_entries.async_setup(od.entry_id)
        await hass.async_block_till_done()
        hass.set_state(CoreState.running)
        od.runtime_data._started_cb(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        await evaluate(hass, od)
        assert tv.state is ConfigEntryState.NOT_LOADED
        assert od.runtime_data.devices[dev].since == since
    # The log says what was done, as before.
    assert _logged(od, "unloaded") == 4
    assert od.runtime_data.summary.gather(dt_util.utcnow())["unloaded"] == 1
    # And a real change after it counts.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["1 unloaded, 1 set up again."]


async def test_a_reload_with_a_device_off_duty_counts_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, tv, _ = await _tv(hass)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    for delay in (30, 45):
        freezer.tick(timedelta(hours=2))
        hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": delay})
        await hass.async_block_till_done()
        await evaluate(hass, od)
        assert tv.state is ConfigEntryState.NOT_LOADED
    # Somebody reloads the integration of the TV by hand, and Off Duty unloads it again.
    await hass.config_entries.async_setup(tv.entry_id)
    await hass.async_block_till_done()
    hass.data["off_duty"].pop("unloaded", None)
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 50})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert _logged(od, "unloaded") == 2
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["1 unloaded, 0 set up again."]


async def test_a_device_whose_integration_stayed_loaded_is_not_counted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    # The soundbar has no rule, so the integration of the two is never unloaded.
    tv = await add_fake_entry(hass, ["lounge_tv", "soundbar"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): PLUG}, **ON)
    await _cycle(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    assert (_logged(od, "off_duty"), _logged(od, "unloaded")) == (1, 0)
    assert od.runtime_data.summary.stage == {}
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert not sent


async def test_a_device_that_is_only_marked_is_not_counted(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {**PLUG, "mark_only": True}}, **ON)
    await _cycle(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    assert _logged(od, "off_duty") == 1
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert not sent


# ---------------------------------------------------------------------- what it tells


async def test_it_names_the_device_that_did_not_come_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-21T12:00:00.5"))
    od, tv, _ = await _tv(hass, not_back_minutes=10)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    # Tuesday: the plug goes on, the TV does not answer.
    freezer.move_to(_utc("2026-12-22T14:00:00.5"))
    hass.data[f"{FAKE}_fail"] = True
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    freezer.tick(timedelta(minutes=10, seconds=1))
    await evaluate(hass, od)
    assert [c["title"] for c in sent] == ["Lounge Tv did not come back"]
    events = od.runtime_data.summary.events
    assert [(e["name"], e["action"]) for e in events] == [("Lounge Tv", "not_back")]

    sent.clear()
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    summaries = [c for c in sent if c["title"] == "Off Duty, this week"]
    assert len(summaries) == 1
    assert summaries[0]["message"].split("\n")[:2] == [
        "1 unloaded, 0 set up again.",
        "Lounge Tv did not come back on Tuesday.",
    ]
    assert od.runtime_data.summary.events == []


async def test_it_names_a_must_stay_on_device_that_went_missing_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-21T12:00:00.5"))
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(hass, {dev: MUST}, **ON)
    for _ in range(2):
        # Twice in the week: told once, with the last day.
        hass.states.async_set("sensor.freezer", "unavailable")
        await evaluate(hass, od)
        freezer.tick(timedelta(minutes=5, seconds=1))
        await evaluate(hass, od)
        hass.states.async_set("sensor.freezer", "-18")
        await evaluate(hass, od)
        freezer.tick(timedelta(days=1))
    assert len(od.runtime_data.summary.events) == 2
    sent.clear()
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["Freezer was missing on Tuesday."]


async def test_the_lists_are_short_enough_for_a_phone(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    summary = od.runtime_data.summary
    found = summary.gather(dt_util.utcnow())
    assert found["events"] == [] and found["new"] == 0 and found["broken"] == []
    found["events"] = [
        {"name": f"Device {n}", "at": "2026-12-22T10:00:00+00:00", "text": "summary_not_back"} for n in range(9)
    ]
    found["broken"] = [f"Rule {n}" for n in range(7)]
    found |= {"new": 2, "unused": 1, "unused_days": 60, "trials": 3, "unloaded": 41, "set_up": 39}
    title, message = await summary._text(found)
    assert title == "Off Duty, this week"
    assert message.split("\n") == [
        "41 unloaded, 39 set up again.",
        "Device 0 did not come back on Tuesday.",
        "Device 1 did not come back on Tuesday.",
        "Device 2 did not come back on Tuesday.",
        "And 6 more.",
        "Rules that cannot work: Rule 0, Rule 1, Rule 2 and 4 more.",
        "2 new suggestions. 1 rule not used for 60 days. 3 trials are over.",
    ]
    found |= {"new": 1, "unused": 2, "trials": 1, "events": [], "broken": []}
    assert (await summary._text(found))[1].split("\n")[1] == (
        "1 new suggestion. 2 rules not used for 60 days. 1 trial is over."
    )


async def test_what_is_kept_for_the_week_stays_small(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-01T12:00:00.5"))
    od, _, _ = await _tv(hass, summary=False)
    summary = od.runtime_data.summary
    for _ in range(24 * 30):
        freezer.tick(timedelta(hours=1))
        now = dt_util.utcnow()
        summary.changed("d1", True)
        for action in ("unloaded", "unloaded", "set_up", "set_up", "not_back", "missing", "on_duty"):
            summary.note("d1", "Device", action, now)
        summary.changed("d1", False)
    # 10 days: a summary that was moved may come that long after the last one.
    assert len(summary.counts) == 10 * 24 + 1
    assert len(summary.events) == 50
    assert summary.stage == {}
    found = summary.gather(dt_util.utcnow())
    assert (found["unloaded"], found["set_up"]) == (169, 169)
    # One device, two things that happened to it.
    assert [e["text"] for e in found["events"]] == ["summary_not_back", "summary_missing"]


async def test_new_suggestions_are_counted_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    await add_fake_entry(hass, ["speakers"])
    await add_fake_entry(hass, ["printer"])
    scanner = od.runtime_data.scanner
    scanner.items = [
        {"device_id": device_id(hass, "speakers"), "kind": "offline", "days": 9},
        {"device_id": device_id(hass, "printer"), "kind": "offline", "days": 9},
    ]
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["2 new suggestions."]
    # Still there a week later, and nothing else happened: not told again.
    await _to(hass, freezer, _utc("2027-01-03T18:00:01"))
    assert len(sent) == 1
    await add_fake_entry(hass, ["fountain"])
    scanner.items.append({"device_id": device_id(hass, "fountain"), "kind": "offline", "days": 9})
    await _to(hass, freezer, _utc("2027-01-10T18:00:01"))
    assert [c["message"] for c in sent][1:] == ["1 new suggestion."]


async def test_it_tells_about_a_rule_that_cannot_work(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass)
    hass.states.async_remove("switch.plug")
    await evaluate(hass, od)
    # Gone for longer than a moment: see rule_health.py.
    await _to(hass, freezer, dt_util.utcnow() + timedelta(minutes=6))
    await evaluate(hass, od)
    assert od.runtime_data.snapshot()["devices"][0]["health"]
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert [c["message"] for c in sent] == ["Rules that cannot work: Lounge Tv."]


# ---------------------------------------------------------------------- settings and sending by hand


async def test_settings_and_send_now(
    hass: HomeAssistant,
    hass_ws_client: WebSocketGenerator,
    hass_admin_user: MockUser,
    freezer: FrozenDateTimeFactory,
    sent: list,
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass, summary=False, notify=[])
    client = await _client(hass, hass_ws_client, hass_admin_user)
    settings = {"type": "off_duty/settings", "boot_delay": 0, "missing_minutes": 5}
    for wrong in ({"summary_day": "someday"}, {"summary_time": "25:00"}, {"summary_time": "soon"}):
        await client.send_json_auto_id({**settings, **wrong})
        assert not (await client.receive_json())["success"]
    await client.send_json_auto_id({**settings, "summary": True, "summary_day": "fri", "summary_time": "07:15"})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert (od.options["summary"], od.options["summary_day"], od.options["summary_time"]) == (True, "fri", "07:15")
    assert od.runtime_data.snapshot()["summary_next"] == "2026-12-25T07:15:00+00:00"

    # Nowhere to send it to yet.
    await client.send_json_auto_id({"type": "off_duty/summary/send"})
    answer = await client.receive_json()
    assert not answer["success"] and answer["error"]["code"] == "no_targets"
    await client.send_json_auto_id({**settings, "notify": [PHONE]})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()

    await client.send_json_auto_id({"type": "off_duty/summary/send"})
    assert (await client.receive_json())["success"]
    assert [c["message"] for c in sent] == ["Nothing to report this week."]
    await _cycle(hass, od)
    await client.send_json_auto_id({"type": "off_duty/summary/send"})
    assert (await client.receive_json())["success"]
    assert sent[-1]["message"] == "1 unloaded, 1 set up again."
    # Sending it by hand takes nothing from the week's own summary.
    await _to(hass, freezer, _utc("2026-12-25T07:15:01"))
    assert [c["message"] for c in sent][2:] == ["1 unloaded, 1 set up again."]


async def test_a_notifier_that_fails_is_told(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, hass_admin_user: MockUser, freezer: FrozenDateTimeFactory
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))

    async def broken(call: ServiceCall) -> None:
        raise ValueError("phone is off")

    hass.services.async_register("notify", "mobile_app_pixel", broken)
    od, _, _ = await _tv(hass)
    client = await _client(hass, hass_ws_client, hass_admin_user)
    await client.send_json_auto_id({"type": "off_duty/summary/send"})
    answer = await client.receive_json()
    assert not answer["success"] and "phone is off" in answer["error"]["message"]
    assert od.runtime_data.log[-1]["action"] == "notify_failed"
    # The week's own summary must not stop Off Duty either.
    await _cycle(hass, od)
    await _to(hass, freezer, _utc("2026-12-27T18:00:01"))
    assert od.state is ConfigEntryState.LOADED
    assert od.runtime_data.snapshot()["summary_next"] == "2027-01-03T18:00:00+00:00"


async def test_the_options_flow_has_the_summary(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(_utc("2026-12-23T12:00:00.5"))
    od, _, _ = await _tv(hass, summary=False)
    result = await hass.config_entries.options.async_init(od.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    defaults = {"boot_delay": 60, "missing_minutes": 5, "not_back_minutes": 10, "notify": [PHONE], "notify_repeat": 0}
    result = await hass.config_entries.options.async_configure(
        result["flow_id"],
        {
            **defaults,
            "suggestions": True,
            "show_reason": False,
            "group_alerts": True,
            "summary": True,
            "summary_day": "sat",
            "summary_time": "09:30:00",
        },
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert (od.options["summary"], od.options["summary_day"], od.options["summary_time"]) == (True, "sat", "09:30")
    assert od.runtime_data.snapshot()["summary_next"] == "2026-12-26T09:30:00+00:00"
