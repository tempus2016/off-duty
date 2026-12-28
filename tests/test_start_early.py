"""An integration can start some minutes before the rule ends (`start_early`): ready at that moment, not after it."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers.dispatcher import async_dispatcher_connect
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
)

from custom_components.off_duty import calendars
from custom_components.off_duty import manager as manager_module
from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import EVENT_CHANGED, EVENT_NOT_BACK
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.figures import tries
from custom_components.off_duty.rules import CalendarEvent, ahead, conditions, early_of, ends_at, parts, stored
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule
from custom_components.off_duty.why_not import WhyNot

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

LONDON = ZoneInfo("Europe/London")
NIGHT = {"rule": "times", "start": "23:00", "end": "07:00"}
EARLY = {**NIGHT, "start_early": 5}
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
OR_PLUG = {**EARLY, "join": "or", "second": PLUG}
FAIL = f"{FAKE}_fail"
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
RETRY, ERROR = ConfigEntryState.SETUP_RETRY, ConfigEntryState.SETUP_ERROR


def at(clock: str, day: int = 12, month: int = 1) -> datetime:
    """A moment of a day in 2026, by the clock on the wall in London."""
    hour, minute, *second = (int(part) for part in clock.split(":"))
    return datetime(2026, month, day, hour, minute, *second, tzinfo=LONDON)


MORNING = at("06:00")


class House:
    """One fake integration, what Off Duty did to it, and a clock."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.moves: list[str] = []
        self.tv: MockConfigEntry
        self.od: MockConfigEntry

    async def start(self, rules: dict[str, dict], now: datetime = MORNING, **options: Any) -> None:
        await self.hass.config.async_set_time_zone("Europe/London")
        self.freezer.move_to(now)
        install_fake(self.hass)
        self.tv = await add_fake_entry(self.hass, list(rules) if len(rules) > 1 else [*rules])
        self._count()
        self.od = await add_off_duty(
            self.hass, {device_id(self.hass, key): rule for key, rule in rules.items() if rule}, **options
        )
        await evaluate(self.hass, self.od)

    def _count(self) -> None:
        """Write down every set-up and every unloading, whoever asks for it."""
        entries = self.hass.config_entries
        set_up, unload = entries.async_setup, entries.async_unload

        async def counted_set_up(entry_id: str, *args: Any, **kwargs: Any) -> bool:
            if entry_id == self.tv.entry_id:
                self.moves.append("set up")
            return await set_up(entry_id, *args, **kwargs)

        async def counted_unload(entry_id: str, *args: Any, **kwargs: Any) -> bool:
            if entry_id == self.tv.entry_id:
                self.moves.append("unload")
            return await unload(entry_id, *args, **kwargs)

        entries.async_setup, entries.async_unload = counted_set_up, counted_unload

    def state(self, key: str = "lounge_tv") -> Any:
        return self.od.runtime_data.devices[device_id(self.hass, key)]

    async def to(self, moment: datetime) -> None:
        """Let the clock run to this moment. Only Off Duty's own timers do anything."""
        now = dt_util.utcnow()
        while now < moment:
            # Bigger steps on the way there: one pass takes some milliseconds.
            left = (moment - now).total_seconds()
            now = min(now + timedelta(seconds=60 if left > 150 else 5), moment)
            self.freezer.move_to(now)
            async_fire_time_changed(self.hass, now)
            await self.hass.async_block_till_done(wait_background_tasks=True)

    async def look(self) -> None:
        await evaluate(self.hass, self.od)

    def log(self, action: str | None = None) -> list[tuple[str, str]]:
        return [(x["action"], x["reason"]) for x in self.od.runtime_data.log if action in (None, x["action"])]

    def sensor(self) -> Any:
        return self.hass.states.get("binary_sensor.off_duty_lounge_tv")


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


# ---------------------------------------------------------------------- the setting


def test_which_rules_can_start_early() -> None:
    assert RULE_SCHEMA({**NIGHT, "start_early": "5"}) == EARLY
    for known in (
        {"rule": "dates", "start": "11-01", "end": "03-31"},
        {"rule": "sun_down"},
        {"rule": "calendar", "entity": "calendar.shifts"},
        {**PLUG, "join": "and", "second": NIGHT},
        {"rule": "switch", "join": "or", "second": NIGHT},
        {"rule": "combined", "join": "and", "conditions": [PLUG, {"join": "or", "conditions": [NIGHT, PLUG]}, PLUG]},
    ):
        assert RULE_SCHEMA({**known, "start_early": 60})["start_early"] == 60
    # Nobody knows ahead when these end: the setting is left out.
    for unknown in (PLUG, {"rule": "sun_down", "below": -6}, {"rule": "away"}, {"rule": "switch"}):
        assert "start_early" not in RULE_SCHEMA({**unknown, "start_early": 5})
    for wrong in (0, 61, -1, "soon", None):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA({**NIGHT, "start_early": wrong})
    for other in ({"rule": "must_stay_on"}, {"rule": "manual"}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA({**other, "start_early": 5})
    # Chosen for one device, not for a label or a room.
    with pytest.raises(vol.Invalid):
        GROUP_RULE_SCHEMA(EARLY)


def test_it_is_of_the_rule_not_of_a_condition() -> None:
    assert conditions(EARLY) == [NIGHT]
    assert parts(EARLY) == parts(NIGHT)
    three = {"rule": "combined", "join": "or", "conditions": [NIGHT, PLUG, {"rule": "away"}], "start_early": 9}
    assert stored(three)["start_early"] == 9
    assert stored({**three, "conditions": [NIGHT, PLUG]})["start_early"] == 9


@pytest.mark.parametrize(
    ("rule", "minutes"),
    [
        (NIGHT, 0),
        (EARLY, 5),
        ({**EARLY, "mark_only": True}, 0),
        ({**PLUG, "start_early": 5}, 0),
        # Whatever is in edited storage.
        ({**NIGHT, "start_early": 999}, 60),
        ({**NIGHT, "start_early": -3}, 0),
        ({**NIGHT, "start_early": "many"}, 0),
    ],
)
def test_how_early(rule: dict, minutes: int) -> None:
    assert early_of(rule) == timedelta(minutes=minutes)


def test_a_copy_keeps_its_own() -> None:
    assert _copied_rule(EARLY, {}) == NIGHT
    assert _copied_rule(NIGHT, {**PLUG, "start_early": 9}) == {**NIGHT, "start_early": 9}
    assert _copied_rule(PLUG, EARLY) == PLUG


# ---------------------------------------------------------------------- when a rule ends


def _end(rule: dict, now: datetime, answers: list[bool], hours: float = 24, **more: Any) -> datetime | None:
    now = now.astimezone(UTC)
    return ends_at(rule, now, now + timedelta(hours=hours), LONDON, answers, **more)


def test_the_end_takes_the_other_conditions_as_they_are_now() -> None:
    now = at("06:00")
    assert _end(NIGHT, now, [True]) == at("07:00")
    assert _end(NIGHT, now, [True], hours=1) is None
    assert _end(NIGHT, at("07:00"), [False]) is None
    either, both = {**NIGHT, "join": "or", "second": PLUG}, {**NIGHT, "join": "and", "second": PLUG}
    assert _end(either, now, [True, False]) == at("07:00")
    assert _end(either, now, [True, True]) is None
    assert _end(both, now, [True, True]) == at("07:00")
    assert _end(both, now, [True, False]) is None
    assert _end(PLUG, now, [True]) is None


def test_the_end_of_an_event_and_of_events_that_follow_each_other() -> None:
    rule = {"rule": "calendar", "entity": "calendar.shifts"}
    events = [CalendarEvent(at("05:00"), at("07:00"), "a"), CalendarEvent(at("07:00"), at("08:00"), "b")]
    assert _end(rule, at("06:00"), [True], planned={"calendar.shifts": events[:1]}) == at("07:00")
    assert _end(rule, at("06:00"), [True], planned={"calendar.shifts": events}) == at("08:00")
    assert _end(rule, at("06:00"), [True]) is None


@pytest.mark.parametrize(
    ("day", "month", "end", "wall"),
    # The clocks go forward at 01:00 on 29 March 2026, and back at 02:00 on 25 October.
    [(29, 3, "01:30", "2026-03-29T01:00:00+00:00"), (25, 10, "01:30", "2026-10-25T00:30:00+00:00")],
)
def test_the_end_on_a_night_the_clocks_change(day: int, month: int, end: str, wall: str) -> None:
    rule = {"rule": "times", "start": "23:00", "end": end}
    assert _end(rule, at("00:10", day, month), [True]).isoformat() == wall


def test_the_preview_says_when_it_starts() -> None:
    now = at("12:00").astimezone(UTC)
    assert "early_at" not in ahead(NIGHT, now, LONDON)
    assert "early_at" not in ahead({**EARLY, "mark_only": True}, now, LONDON)
    found = ahead(EARLY, now, LONDON)
    assert (found["early_at"], found["early_short"]) == (at("06:55", 13), False)
    short = {**EARLY, "start": "06:58"}
    assert ahead(short, now, LONDON)["early_short"] is True
    # The wait takes most of it.
    assert ahead({**EARLY, "start": "06:00", "wait": 57}, now, LONDON)["early_short"] is True
    assert ahead({"rule": "times", "start": "00:00", "end": "00:00", "start_early": 5}, now, LONDON)["early_at"] is None


# ---------------------------------------------------------------------- the start


async def test_it_runs_before_the_rule_ends_and_the_device_stays_off_duty(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    changes = async_capture_events(hass, EVENT_CHANGED)
    assert house.tv.state is NOT_LOADED and house.moves == ["unload"]
    await house.to(at("06:54:55"))
    assert house.tv.state is NOT_LOADED
    await house.to(at("06:55:05"))
    assert house.tv.state is LOADED and house.moves == ["unload", "set up"]
    state = house.state()
    assert state.off_duty and not state.unloaded and state.since == at("06:00")
    assert house.sensor().state == "on"
    assert house.sensor().attributes["note"] == "Running early: its rule ends at 07:00"
    assert house.sensor().attributes["rule"] == "times"
    assert house.sensor().attributes["reason"] == "Between 23:00 and 07:00"
    assert house.log()[-1] == ("set_up", "Its rule ends at 07:00")
    await house.to(at("06:59:55"))
    assert state.off_duty and not changes
    await house.to(at("07:00:05"))
    # On the second, and without a boot delay.
    assert not state.off_duty and at("07:00") <= state.since <= at("07:00:01") + timedelta(seconds=4)
    assert house.sensor().state == "off" and house.sensor().attributes["setup_at"] is None
    assert len(changes) == 1
    await house.to(at("07:20"))
    assert house.moves == ["unload", "set up"]
    assert not state.not_back and state.starts == [] and not state.early_started
    assert [action for action, _ in house.log()] == ["off_duty", "unloaded", "set_up", "on_duty"]


async def test_without_the_setting_nothing_changes(house: House) -> None:
    await house.start({"lounge_tv": NIGHT})
    await house.to(at("07:00:30"))
    assert house.tv.state is NOT_LOADED and house.state().unloaded
    await house.to(at("07:01:10"))
    assert house.tv.state is LOADED
    assert "early" not in house.state().saved()


async def test_the_counts_have_one_unloading_and_one_set_up(house: House) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("07:10"))
    figures = house.od.runtime_data.snapshot()["figures"]
    assert (figures["unloaded"], figures["set_up"]) == (1, 1)
    # The tries that were not made are those of the 55 minutes it was unloaded, not of the hour it was off duty.
    assert figures["tries"] == tries(55 * 60)


# ---------------------------------------------------------------------- a rule that does not end after all


async def test_a_plug_that_goes_off_calls_it_off_once(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    await house.start({"lounge_tv": OR_PLUG})
    await house.to(at("06:55:05"))
    assert house.tv.state is LOADED
    hass.states.async_set("switch.plug", "off")
    await house.to(at("06:55:55"))
    # A plug may drop out for a moment.
    assert house.tv.state is LOADED
    await house.to(at("06:56:20"))
    assert house.tv.state is NOT_LOADED and house.state().off_duty
    # Whatever the plug does now: no second start before the end.
    for minute in (57, 58, 59):
        hass.states.async_set("switch.plug", "on")
        await house.to(at(f"06:{minute}:20"))
        hass.states.async_set("switch.plug", "off")
        await house.to(at(f"06:{minute}:40"))
    assert house.moves == ["unload", "set up", "unload"]
    await house.to(at("07:30"))
    assert house.state().off_duty and house.moves == ["unload", "set up", "unload"]
    # Its next end is the plug's: the normal way, with the boot delay.
    hass.states.async_set("switch.plug", "on")
    await house.to(at("07:30:30"))
    assert not house.state().off_duty and house.tv.state is NOT_LOADED
    await house.to(at("07:31:10"))
    assert house.tv.state is LOADED


async def test_a_plug_that_drops_out_for_a_moment_changes_nothing(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    await house.start({"lounge_tv": OR_PLUG})
    await house.to(at("06:55:05"))
    for minute in (55, 56, 57, 58):
        hass.states.async_set("switch.plug", "off")
        await house.to(at(f"06:{minute}:40"))
        hass.states.async_set("switch.plug", "on")
        await house.to(at(f"06:{minute}:50"))
    await house.to(at("07:00:05"))
    assert not house.state().off_duty and house.moves == ["unload", "set up"]


async def test_no_early_start_while_something_else_keeps_it_off_duty(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    await house.start({"lounge_tv": OR_PLUG})
    await house.to(at("07:10"))
    assert house.moves == ["unload"] and house.state().off_duty
    # The plug goes on in the middle of the early minutes of the next morning: it starts then.
    house.freezer.move_to(at("06:57", 13))
    hass.states.async_set("switch.plug", "on")
    await house.look()
    assert house.tv.state is LOADED and house.state().off_duty


async def test_a_rule_that_ends_sooner_goes_the_normal_way(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    await house.start({"lounge_tv": {**EARLY, "join": "and", "second": PLUG}})
    await house.to(at("06:30"))
    hass.states.async_set("switch.plug", "on")
    await house.to(at("06:30:30"))
    assert not house.state().off_duty and house.tv.state is NOT_LOADED
    await house.to(at("06:31:10"))
    assert house.tv.state is LOADED


async def test_what_nobody_knows_ahead_never_starts_early(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    await house.start({"lounge_tv": {**PLUG, "start_early": 60}})
    await house.to(at("06:05"))
    assert house.moves == ["unload"] and house.od.runtime_data._early_timers == {}


# ---------------------------------------------------------------------- a start that fails


async def test_a_start_that_fails_takes_the_normal_way_at_the_end(house: House, hass: HomeAssistant) -> None:
    """Its plug is only turned on when the rule ends, so it cannot answer before."""
    alerts = async_capture_events(hass, EVENT_NOT_BACK)
    await house.start({"lounge_tv": {**EARLY, "start_early": 30}}, not_back_minutes=2)
    hass.data[FAIL] = True
    await house.to(at("06:59:30"))
    state = house.state()
    assert house.tv.state is RETRY and state.off_duty and not state.not_back and not alerts
    assert ("not_started", "Home Assistant tries again by itself") in house.log()
    assert house.sensor().attributes["note"] == "Not started yet: its rule ends at 07:00"
    await house.to(at("07:00:05"))
    # Home Assistant's own next try could be 10 minutes away: Off Duty starts it after the boot delay.
    assert house.tv.state is NOT_LOADED and state.unloaded and not state.off_duty
    hass.data[FAIL] = False
    await house.to(at("07:01:10"))
    assert house.tv.state is LOADED and not alerts and not state.not_back
    # The boot delay is learned from this one: it began when the rule ended.
    assert [(start["seconds"], start["measured"]) for start in state.starts] == [(60, False)]
    assert not house.log("set_up_failed")


async def test_off_dutys_own_tries_go_on_and_nothing_counts_as_failed(house: House, hass: HomeAssistant) -> None:
    alerts = async_capture_events(hass, EVENT_NOT_BACK)
    await house.start({"lounge_tv": {**EARLY, "start_early": 30, "tries": 3}}, not_back_minutes=1)
    hass.data[FAIL] = "error"
    await house.to(at("06:50"))
    assert house.tv.state is ERROR and house.state().off_duty
    assert house.log("not_started") == [
        ("not_started", "Try 2 in 1 min"),
        ("not_started", "Try 3 in 2 min"),
        ("not_started", "Tried again when its rule ends"),
    ]
    assert not house.log("set_up_failed") and not alerts
    assert house.od.runtime_data.snapshot()["week"]["failed"] == 0
    await house.to(at("07:00:05"))
    assert house.state().unloaded
    # Still broken: from here on it is a failure like any other, with all its tries and then the alert.
    await house.to(at("07:10"))
    assert house.log("set_up_failed") == [("set_up_failed", "Gave up after 3 tries")]
    assert house.state().not_back and len(alerts) == 1


async def test_a_try_that_works_before_the_end(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    hass.data[FAIL] = "error"
    await house.to(at("06:55:30"))
    assert house.tv.state is ERROR
    hass.data[FAIL] = False
    await house.to(at("06:56:20"))
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "Its rule ends at 07:00")
    await house.to(at("07:05"))
    assert house.tv.state is LOADED and not house.state().off_duty
    assert house.moves.count("unload") == 1 + 1  # the second only makes the failed entry one that can be set up


async def test_one_that_asks_to_sign_in_is_not_tried_again(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    hass.data[FAIL] = "auth"
    await house.to(at("06:59"))
    assert house.log()[-1] == ("not_started", "It asks to sign in again")
    await house.to(at("07:03"))
    assert house.moves == ["unload", "set up"]
    assert house.log("set_up_failed") == [("set_up_failed", "It asks to sign in again")]
    assert house.state().boot_from is None


# ---------------------------------------------------------------------- several devices


async def test_the_first_device_that_ends_starts_the_integration_of_all(house: House) -> None:
    later = {**NIGHT, "end": "09:00"}
    await house.start({"lounge_tv": EARLY, "sound_bar": later, "game_box": {**later, "start_early": 10}})
    await house.to(at("06:55:05"))
    assert house.tv.state is LOADED and house.moves == ["unload", "set up"]
    assert house.log("set_up") == [
        ("set_up", "Its rule ends at 07:00"),
        ("set_up", "Together with Lounge Tv"),
        ("set_up", "Together with Lounge Tv"),
    ]
    await house.to(at("08:55"))
    # One of them is on duty, so it stays loaded: the others are marked only, as ever.
    assert not house.state().off_duty and house.state("sound_bar").off_duty
    await house.to(at("09:05"))
    assert house.moves == ["unload", "set up"]


async def test_a_device_without_the_setting_that_ends_first_gets_the_boot_delay(house: House) -> None:
    await house.start({"lounge_tv": {**EARLY, "end": "09:00"}, "sound_bar": NIGHT})
    await house.to(at("07:00:30"))
    assert house.tv.state is NOT_LOADED
    await house.to(at("07:01:10"))
    assert house.tv.state is LOADED


async def test_a_failed_start_for_one_does_not_start_again_for_the_next(house: House, hass: HomeAssistant) -> None:
    """Both rules end shortly after each other, and the integration does not start."""
    await house.start({"lounge_tv": {**EARLY, "start_early": 10}, "sound_bar": {**EARLY, "end": "07:04"}})
    hass.data[FAIL] = True
    await house.to(at("07:00:05"))
    assert house.moves == ["unload", "set up", "unload"]
    await house.to(at("07:10"))
    # Once more after the boot delay. What comes after that is Home Assistant's, also when the second one ends.
    assert house.moves == ["unload", "set up", "unload", "set up"]


async def test_a_rule_for_the_whole_integration(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": {**EARLY, "whole_integration": True}, "spool": {}})
    assert house.tv.state is NOT_LOADED
    await house.to(at("06:55:05"))
    assert house.tv.state is LOADED
    assert house.sensor().attributes["included_devices"] == [device_id(hass, "spool")]
    await house.to(at("07:05"))
    assert house.moves == ["unload", "set up"]


async def test_a_device_that_is_only_marked(house: House) -> None:
    await house.start({"lounge_tv": {**EARLY, "mark_only": True}})
    await house.to(at("07:05"))
    assert house.moves == [] and house.state().early_until is None


async def test_a_follower_stays_off_duty_until_the_real_end(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    lounge = device_id(hass, "lounge_tv")
    install_fake(hass, "fake_amp")
    amp = await add_fake_entry(hass, ["amp"], "fake_amp")
    follower = device_id(hass, "amp", "fake_amp")
    hass.config_entries.async_update_entry(
        house.od,
        options={**house.od.options, "devices": {lounge: EARLY, follower: {"rule": "follows", "device": lounge}}},
    )
    await hass.async_block_till_done()
    await house.to(at("06:56"))
    states = house.od.runtime_data.devices
    assert house.tv.state is LOADED and amp.state is NOT_LOADED and states[follower].off_duty
    await house.to(at("07:00:05"))
    assert not states[follower].off_duty and amp.state is NOT_LOADED
    await house.to(at("07:01:10"))
    assert amp.state is LOADED


# ---------------------------------------------------------------------- what somebody does


async def test_not_for_a_device_that_is_off_duty_by_hand_or_for_a_holiday(house: House) -> None:
    await house.start({"lounge_tv": EARLY})
    manager = house.od.runtime_data
    await manager.async_set([house.state().device_id], None, False)
    await house.to(at("07:05"))
    assert house.moves == ["unload"] and house.state().off_duty
    await manager.async_clear([house.state().device_id])
    await house.to(at("07:06:10"))
    await manager.async_start_holiday([house.state().device_id], None)
    house.freezer.move_to(at("06:57", 13))
    await house.look()
    assert house.tv.state is NOT_LOADED


async def test_set_by_hand_in_the_early_minutes_unloads_at_once(house: House) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:56"))
    await house.od.runtime_data.async_set([house.state().device_id], None, False)
    assert house.tv.state is NOT_LOADED and house.state().unloaded
    await house.to(at("07:05"))
    assert house.moves == ["unload", "set up", "unload"]


async def test_a_pause_in_the_early_minutes(house: House) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:56"))
    await house.od.runtime_data.async_pause()
    assert not house.state().off_duty and house.state().early_until is None
    await house.to(at("06:58"))
    await house.od.runtime_data.async_resume()
    # Its rule still holds, and ends in two minutes: not worth unloading.
    assert house.state().off_duty and house.tv.state is LOADED
    await house.to(at("07:05"))
    assert house.moves == ["unload", "set up"]


async def test_a_pause_after_an_early_start_that_failed(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    hass.data[FAIL] = True
    await house.to(at("06:56"))
    hass.data[FAIL] = False
    await house.od.runtime_data.async_pause()
    await house.look()
    assert house.tv.state is LOADED


async def test_a_rule_on_trial_never_starts_anything(house: House) -> None:
    until = at("06:00", 20).astimezone(UTC).isoformat()
    await house.start({"lounge_tv": {**EARLY, "trial_until": until}})
    await house.to(at("07:05"))
    assert house.moves == []


async def test_a_wake_in_the_early_minutes(house: House) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:56"))
    await house.od.runtime_data.async_wake([house.state().device_id])
    assert not house.state().off_duty and house.tv.state is LOADED
    await house.to(at("07:05"))
    assert not house.state().off_duty and house.moves == ["unload", "set up"]


async def test_a_wake_after_an_early_start_that_failed_tries_at_once(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    hass.data[FAIL] = True
    await house.to(at("06:56"))
    assert house.tv.state is RETRY
    hass.data[FAIL] = False
    await house.od.runtime_data.async_wake([house.state().device_id])
    await house.to(dt_util.utcnow() + timedelta(seconds=5))
    assert house.tv.state is LOADED


async def test_a_wake_for_a_while_that_ends_in_the_early_minutes(house: House) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:10"))
    await house.od.runtime_data.async_wake([house.state().device_id], at("06:57").astimezone(UTC))
    assert house.tv.state is LOADED
    await house.to(at("06:57:10"))
    assert house.state().off_duty and house.tv.state is LOADED
    await house.to(at("07:05"))
    assert house.moves == ["unload", "set up"]


async def test_a_wake_that_turns_a_plug_on_after_an_early_start_that_failed(house: House, hass: HomeAssistant) -> None:
    assert await async_setup_component(hass, "switch", {})
    hass.states.async_set("switch.tv_plug", "off")
    hass.services.async_remove("switch", "turn_on")

    async def turn_on(call: Any) -> None:
        hass.states.async_set("switch.tv_plug", "on")
        hass.data[FAIL] = False

    hass.services.async_register("switch", "turn_on", turn_on)
    await house.start({"lounge_tv": {**EARLY, "wake_switch": "switch.tv_plug"}})
    hass.data[FAIL] = True
    await house.to(at("06:56"))
    await house.od.runtime_data.async_wake([house.state().device_id])
    assert hass.states.get("switch.tv_plug").state == "on"
    # It has only just got its power: the boot delay, as for any other wake with a plug.
    assert house.tv.state is NOT_LOADED and house.state().unloaded
    await house.to(at("06:57:10"))
    assert house.tv.state is LOADED


async def test_its_automations_stay_off_until_the_real_end(house: House, hass: HomeAssistant) -> None:
    config = {"alias": "TV done", "triggers": [{"trigger": "event", "event_type": "e"}], "actions": []}
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await house.start({"lounge_tv": {**EARLY, "automations": ["automation.tv_done"]}})
    assert hass.states.get("automation.tv_done").state == "off"
    await house.to(at("06:59"))
    assert house.tv.state is LOADED and hass.states.get("automation.tv_done").state == "off"
    await house.to(at("07:00:10"))
    assert hass.states.get("automation.tv_done").state == "on"


# ---------------------------------------------------------------------- short rules, waits, other ends


async def test_a_rule_shorter_than_the_early_minutes_unloads_nothing(house: House) -> None:
    await house.start({"lounge_tv": {"rule": "times", "start": "06:10", "end": "06:30", "start_early": 30}})
    await house.to(at("06:11"))
    assert house.state().off_duty and house.tv.state is LOADED
    assert house.state().note == "Running early: its rule ends at 06:30"
    await house.to(at("06:35"))
    assert not house.state().off_duty and house.moves == []


async def test_a_wait_that_ends_in_the_early_minutes(house: House) -> None:
    await house.start({"lounge_tv": {**EARLY, "wait": 57}})
    assert house.state().waiting_until is not None
    await house.to(at("06:58"))
    assert house.state().off_duty and house.moves == []


async def test_the_sun(house: House, hass: HomeAssistant) -> None:
    rule = {"rule": "sun_down", "end_offset": -30, "start_early": 5}
    hass.states.async_set("sun.sun", "below_horizon")
    await house.start({"lounge_tv": rule}, at("05:00"))
    manager = house.od.runtime_data
    _, rises = manager.sun_times.events(dt_util.utcnow())
    end = next(rise for rise in rises if rise > dt_util.utcnow()) - timedelta(minutes=30)
    await house.to(end - timedelta(minutes=5, seconds=10))
    assert house.tv.state is NOT_LOADED
    await house.to(end - timedelta(minutes=4, seconds=50))
    assert house.tv.state is LOADED and house.state().off_duty
    await house.to(end + timedelta(seconds=10))
    assert not house.state().off_duty and house.moves == ["unload", "set up"]


@pytest.mark.parametrize("rule", [{}, {"word": "night"}])
async def test_an_event_that_ends_and_one_that_is_moved(
    house: House, hass: HomeAssistant, rule: dict, monkeypatch: pytest.MonkeyPatch
) -> None:
    found = [CalendarEvent(at("01:00"), at("07:00"), "Night shift")]

    async def fetch(*_: Any) -> list[CalendarEvent]:
        return list(found)

    def shown() -> None:
        end = found[0].end
        hass.states.async_set("calendar.shifts", "on" if dt_util.utcnow() < end else "off", {"end_time": str(end)})

    monkeypatch.setattr(calendars, "async_fetch", fetch)
    house.freezer.move_to(at("06:00"))
    shown()
    await house.start({"lounge_tv": {"rule": "calendar", "entity": "calendar.shifts", "start_early": 5, **rule}})
    await house.to(at("06:55:05"))
    assert house.tv.state is LOADED and house.state().off_duty
    # A few minutes longer: it stays loaded.
    found[0] = CalendarEvent(at("01:00"), at("07:10"), "Night shift")
    shown()
    await house.to(at("06:58"))
    assert house.tv.state is LOADED and house.state().early_until == at("07:10")
    # Two hours longer: unloaded again, and started for the new end.
    found[0] = CalendarEvent(at("01:00"), at("09:00"), "Night shift")
    shown()
    await house.to(at("07:30"))
    assert house.tv.state is NOT_LOADED and house.state().off_duty
    await house.to(at("08:55:05"))
    assert house.tv.state is LOADED
    await house.to(at("09:00"))
    shown()
    await house.to(at("09:05"))
    assert not house.state().off_duty and house.moves == ["unload", "set up", "unload", "set up"]


async def test_an_event_that_is_not_read_yet_changes_nothing(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("calendar.shifts", "on")
    await house.start({"lounge_tv": {"rule": "calendar", "entity": "calendar.shifts", "start_early": 5}})
    state = house.state()
    state.early_until = at("06:03").astimezone(UTC)
    assert house.od.runtime_data.calendars.events("calendar.shifts", dt_util.utcnow()) is None
    await house.to(at("06:02:50"))
    assert state.early_until is not None and state.early_lost is None


@pytest.mark.parametrize(("day", "month"), [(29, 3), (25, 10)])
async def test_a_night_the_clocks_change(house: House, day: int, month: int) -> None:
    await house.start({"lounge_tv": {**EARLY, "end": "03:00"}}, at("00:30", day, month))
    end = at("03:00", day, month)
    await house.to(end.astimezone(UTC) - timedelta(minutes=5, seconds=10))
    assert house.moves == ["unload"]
    await house.to(end.astimezone(UTC) - timedelta(minutes=4, seconds=50))
    assert house.tv.state is LOADED and house.state().off_duty
    await house.to(end.astimezone(UTC) + timedelta(seconds=10))
    assert not house.state().off_duty and house.moves == ["unload", "set up"]


# ---------------------------------------------------------------------- reloads and restarts


async def test_a_reload_of_off_duty_in_the_early_minutes(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:56"))
    await hass.config_entries.async_reload(house.od.entry_id)
    await house.look()
    state = house.state()
    assert state.off_duty and state.early_until == at("07:00") and state.early_started
    assert house.tv.state is LOADED
    await house.to(at("07:05"))
    assert not house.state().off_duty and house.moves == ["unload", "set up"]


async def test_a_reload_after_a_failed_start_still_takes_the_normal_way(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    hass.data[FAIL] = True
    await house.to(at("06:56"))
    await hass.config_entries.async_reload(house.od.entry_id)
    await house.to(at("07:00:05"))
    assert house.state().unloaded and not house.state().off_duty
    hass.data[FAIL] = False
    await house.to(at("07:01:10"))
    assert house.tv.state is LOADED


async def test_a_reload_after_it_was_called_off_does_not_start_again(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    await house.start({"lounge_tv": OR_PLUG})
    await house.to(at("06:55:05"))
    hass.states.async_set("switch.plug", "off")
    await house.to(at("06:56:30"))
    assert house.tv.state is NOT_LOADED
    await hass.config_entries.async_reload(house.od.entry_id)
    hass.states.async_set("switch.plug", "on")
    await house.to(at("06:59"))
    assert house.moves == ["unload", "set up", "unload"]


async def test_the_setting_taken_away_in_the_early_minutes(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:56"))
    hass.config_entries.async_update_entry(
        house.od, options={**house.od.options, "devices": {device_id(hass, "lounge_tv"): NIGHT}}
    )
    await hass.async_block_till_done()
    await house.look()
    assert house.tv.state is NOT_LOADED and "early" not in house.state().saved()


async def test_a_restart_in_the_early_minutes_unloads_nothing(house: House, hass: HomeAssistant, hass_storage) -> None:
    """Home Assistant set everything up, and Off Duty finds a device whose rule ends in 3 minutes."""
    await house.start({"lounge_tv": EARLY})
    await hass.config_entries.async_unload(house.od.entry_id)
    await hass.async_block_till_done()
    manager_module.unloaded_entries(hass).clear()
    if house.tv.state is NOT_LOADED:
        await hass.config_entries.async_setup(house.tv.entry_id)
    house.freezer.move_to(at("06:57"))
    house.moves.clear()
    hass.set_state(CoreState.starting)
    await hass.config_entries.async_setup(house.od.entry_id)
    await hass.async_block_till_done()
    assert house.state().off_duty
    hass.set_state(CoreState.running)
    hass.bus.async_fire("homeassistant_started")
    await hass.async_block_till_done()
    await house.look()
    assert house.state().off_duty and house.tv.state is LOADED and house.moves == []
    await house.to(at("07:05"))
    assert not house.state().off_duty and house.moves == []


# ---------------------------------------------------------------------- who sees it


async def test_the_download_and_what_a_reader_gets(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    await house.to(at("06:56"))
    found = await async_get_config_entry_diagnostics(hass, house.od)
    text = json.dumps(found, default=str)
    assert '"start_early": 5' in text and '"started": true' in text
    shown = for_reader(house.od.runtime_data.snapshot())["devices"][0]
    assert "start_early" not in shown["rule"] and shown["note"] == "Running early: its rule ends at 07:00"
    assert not ir.async_get(hass).issues


async def test_the_panel_is_told(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    told: list[bool] = []
    async_dispatcher_connect(hass, manager_module.SIGNAL_UPDATE, lambda: told.append(True))
    await house.to(at("06:55:05"))
    assert told


# ---------------------------------------------------------------------- why is it off duty?


def _besides(house: House, key: str = "lounge_tv") -> list[dict[str, Any]]:
    return WhyNot(house.hass, device_id(house.hass, key)).answer(house.od.runtime_data)["besides"]


async def test_the_answer_names_an_early_start(house: House) -> None:
    await house.start({"lounge_tv": EARLY, "tv_remote": {**NIGHT, "end": "09:00"}})
    assert _besides(house) == []
    await house.to(at("06:56"))
    assert house.tv.state is LOADED
    said = {"key": "early", "until": at("07:00").astimezone(UTC).isoformat(), "runs": True, "name": None}
    assert _besides(house) == [said]
    # The other device is off duty for hours yet: it says whose rule it is.
    (other,) = _besides(house, "tv_remote")
    assert other["name"] and other == {**said, "name": other["name"]}
    await house.to(at("07:01"))
    assert "early" not in [x["key"] for x in _besides(house)]


async def test_the_answer_names_an_early_start_that_failed(house: House, hass: HomeAssistant) -> None:
    await house.start({"lounge_tv": EARLY})
    hass.data[FAIL] = "retry"
    await house.to(at("06:56"))
    assert [(x["key"], x["runs"]) for x in _besides(house)] == [("early", False)]


async def test_the_answer_names_an_early_start_that_was_called_off(house: House, hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    await house.start({"lounge_tv": OR_PLUG})
    await house.to(at("06:56"))
    assert [x["key"] for x in _besides(house)] == ["early"]
    hass.states.async_set("switch.plug", "off")
    await house.to(at("06:58"))
    assert _besides(house) == [{"key": "not_early", "until": at("07:00").astimezone(UTC).isoformat()}]
    # Only until the end it was called off for.
    await house.to(at("07:01"))
    assert _besides(house) == []
