"""The sun rule: plain, with minutes before or after sunset and sunrise, and with a height of the sun."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.off_duty.rules import PowerTrack, rule_says_off, sun_window, sun_windows
from custom_components.off_duty.sun import sun_events
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

OFF_DUTY = "binary_sensor.off_duty_lounge_tv"
# London on 22 December 2026: the sun rises at 08:04:32 and sets at 15:53:34, and local time is UTC.
SUNSET = datetime(2026, 12, 22, 15, 53, 34, tzinfo=UTC)
SUNRISE = datetime(2026, 12, 23, 8, 4, 58, tzinfo=UTC)


def at(text: str) -> datetime:
    return datetime.fromisoformat(text).replace(tzinfo=UTC)


async def _london(hass: HomeAssistant) -> None:
    hass.config.latitude, hass.config.longitude, hass.config.elevation = 51.5, -0.12, 0
    await hass.config.async_set_time_zone("Europe/London")


async def _tromso(hass: HomeAssistant) -> None:
    hass.config.latitude, hass.config.longitude, hass.config.elevation = 69.65, 18.96, 0
    await hass.config.async_set_time_zone("Europe/Oslo")


def says(rule: dict, now: datetime, sun_state: str = "above_horizon", **more: Any) -> tuple[bool, str]:
    return rule_says_off(
        {"rule": "sun_down", **rule},
        entity_state=None,
        sun_state=sun_state,
        switch_on=False,
        local=now,
        now=now,
        track=PowerTrack(),
        **more,
    )


async def test_sunsets_and_sunrises_come_from_home_assistant(hass: HomeAssistant) -> None:
    await _london(hass)
    sunsets, sunrises = sun_events(hass, at("2026-12-22T12:00"))
    assert [f"{t:%d %H:%M:%S}" for t in sunsets[1:4]] == ["21 15:53:03", "22 15:53:34", "23 15:54:08"]
    assert [f"{t:%d %H:%M:%S}" for t in sunrises[1:4]] == ["21 08:04:02", "22 08:04:32", "23 08:04:58"]
    assert len(sunsets) == len(sunrises) == 5


async def test_the_plain_rule_looks_at_the_state_only(hass: HomeAssistant) -> None:
    await _london(hass)
    events = sun_events(hass, SUNSET)
    # An hour after sunset, with a sun entity that has not followed yet: nothing but its state counts.
    assert says({}, SUNSET + timedelta(hours=1), sun_events=events) == (False, "")
    assert says({}, SUNSET - timedelta(hours=1), "below_horizon", sun_events=events) == (True, "The sun is down")
    assert says({"start_offset": 0, "end_offset": 0}, SUNSET + timedelta(hours=1), sun_events=events) == (False, "")


@pytest.mark.parametrize(
    ("rule", "now", "expected"),
    [
        # 30 minutes after sunset to 15 minutes before sunrise: 16:23:34 to 07:49:58.
        ({"start_offset": 30, "end_offset": -15}, "2026-12-22T16:23", False),
        ({"start_offset": 30, "end_offset": -15}, "2026-12-22T16:24", True),
        ({"start_offset": 30, "end_offset": -15}, "2026-12-23T07:49", True),
        ({"start_offset": 30, "end_offset": -15}, "2026-12-23T07:50", False),
        # The night that began the day before ends 15 minutes before this sunrise, at 07:49:32.
        ({"start_offset": 30, "end_offset": -15}, "2026-12-22T07:49", True),
        ({"start_offset": 30, "end_offset": -15}, "2026-12-22T07:50", False),
        # 20 minutes before sunset to 45 minutes after sunrise: 15:33:34 to 08:49:58.
        ({"start_offset": -20, "end_offset": 45}, "2026-12-22T15:33", False),
        ({"start_offset": -20, "end_offset": 45}, "2026-12-22T15:34", True),
        ({"start_offset": -20, "end_offset": 45}, "2026-12-23T08:49", True),
        ({"start_offset": -20, "end_offset": 45}, "2026-12-23T08:50", False),
        # Only one end moved.
        ({"start_offset": 60}, "2026-12-22T16:53", False),
        ({"start_offset": 60}, "2026-12-22T16:54", True),
        ({"start_offset": 60}, "2026-12-23T08:04", True),
        ({"start_offset": 60}, "2026-12-23T08:05", False),
        ({"end_offset": -60}, "2026-12-22T15:54", True),
        ({"end_offset": -60}, "2026-12-23T07:05", False),
    ],
)
async def test_minutes_before_and_after_sunset_and_sunrise(
    hass: HomeAssistant, rule: dict, now: str, expected: bool
) -> None:
    await _london(hass)
    moment = at(now)
    # The state of the sun is not asked: with an offset it is the wrong answer around sunset and sunrise.
    for sun_state in ("above_horizon", "below_horizon"):
        assert says(rule, moment, sun_state, sun_events=sun_events(hass, moment))[0] is expected


async def test_the_reason_gives_the_times_of_this_night(hass: HomeAssistant) -> None:
    await _london(hass)
    now = at("2026-12-22T20:00")
    rule = {"start_offset": 30, "end_offset": -15}
    assert says(rule, now, sun_events=sun_events(hass, now)) == (True, "Between 16:23 and 07:49")


async def test_the_reason_is_in_local_time(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    from homeassistant.util import dt as dt_util

    now = at("2026-12-22T20:00")
    answer = rule_says_off(
        {"rule": "sun_down", "start_offset": 30},
        entity_state=None,
        sun_state="below_horizon",
        switch_on=False,
        local=dt_util.as_local(now),
        now=now,
        track=PowerTrack(),
        sun_events=([SUNSET], [SUNRISE]),
    )
    assert answer == (True, "Between 17:23 and 09:04")


def test_offsets_that_leave_nothing_of_the_night() -> None:
    # A night of two hours, starting three hours late.
    sunsets, sunrises = (
        [at("2026-06-20T22:00"), at("2026-06-21T22:00")],
        [at("2026-06-21T00:00"), at("2026-06-22T00:00")],
    )
    assert sun_windows(sunsets, sunrises, 180, 0) == []
    assert (
        says({"start_offset": 180}, at("2026-06-21T23:00"), "below_horizon", sun_events=(sunsets, sunrises))[0] is False
    )
    # And longer than a night: off duty all day when the day is shorter than what the offsets add.
    windows = sun_windows(sunsets, sunrises, -240, 240)
    assert sun_window(windows, at("2026-06-21T19:00")) == (at("2026-06-21T18:00"), at("2026-06-22T04:00"))


def test_a_night_can_be_open_at_either_end() -> None:
    """Near the poles the sunset or the sunrise can be days away."""
    sunset, sunrise = at("2026-11-26T11:00"), at("2027-01-15T11:30")
    assert sun_windows([sunset], [], 30, 0) == [(sunset + timedelta(minutes=30), None)]
    assert says({"start_offset": 30}, sunset + timedelta(days=1), sun_events=([sunset], [])) == (
        True,
        "The sun is down",
    )
    assert says({"start_offset": 30}, sunset, sun_events=([sunset], []))[0] is False
    assert sun_windows([], [sunrise], 0, -30) == [(None, sunrise - timedelta(minutes=30))]
    assert says({"end_offset": -30}, sunrise - timedelta(days=1), sun_events=([], [sunrise]))[0] is True
    assert says({"end_offset": -30}, sunrise, sun_events=([], [sunrise]))[0] is False


@pytest.mark.parametrize(
    ("day", "sun_state", "expected"), [("2026-06-21", "above_horizon", False), ("2026-12-21", "below_horizon", True)]
)
async def test_a_day_without_sunset_or_sunrise(hass: HomeAssistant, day: str, sun_state: str, expected: bool) -> None:
    """Tromsø: the sun does not set in June and does not rise in December, so there is nothing to count from."""
    await _tromso(hass)
    now = at(f"{day}T12:00")
    events = sun_events(hass, now)
    assert events == ([], [])
    answer = says({"start_offset": 30, "end_offset": -15}, now, sun_state, sun_events=events)
    assert answer == ((True, "The sun is down") if expected else (False, ""))


async def test_the_days_after_the_last_sunset_of_the_year(hass: HomeAssistant) -> None:
    """Tromsø: the sun sets on 22 November 2026 at 11:44 UTC and does not rise the next day."""
    await _tromso(hass)
    rule = {"start_offset": 30, "end_offset": -15}
    for now, expected in (("2026-11-22T12:13", False), ("2026-11-22T12:15", True), ("2026-11-23T12:00", True)):
        answer = says(rule, at(now), sun_events=sun_events(hass, at(now)))
        assert answer == ((True, "The sun is down") if expected else (False, ""))


def test_the_height_of_the_sun() -> None:
    now = at("2026-12-22T16:30")
    assert says({"below": -6}, now, sun_elevation=-6.62) == (True, "The sun is below -6°")
    assert says({"below": -6}, now, "below_horizon", sun_elevation=-5.9) == (False, "")
    assert says({"below": 7.5}, now, sun_elevation=7.4) == (True, "The sun is below 7.5°")
    assert says({"below": 7.5}, now, sun_elevation=7.5) == (False, "")


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "sun_down", "start_offset": 30, "end_offset": -15},
        {"rule": "sun_down", "start_offset": -240},
        {"rule": "sun_down", "below": -6},
        {"rule": "plug_off", "entity": "switch.plug", "join": "and", "second": {"rule": "sun_down", "below": 3.5}},
    ],
)
def test_rules_that_are_accepted(rule: dict) -> None:
    assert RULE_SCHEMA(rule) == rule


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "sun_down", "start_offset": 241},
        {"rule": "sun_down", "end_offset": -241},
        {"rule": "sun_down", "start_offset": "soon"},
        {"rule": "sun_down", "below": 61},
        {"rule": "sun_down", "below": -31},
        {"rule": "sun_down", "below": -6, "start_offset": 30},
        {
            "rule": "plug_off",
            "entity": "switch.plug",
            "join": "or",
            "second": {"rule": "sun_down", "below": 1, "end_offset": 5},
        },
        {"rule": "times", "start": "23:00", "end": "07:00", "below": -6},
    ],
)
def test_rules_that_are_refused(rule: dict) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA(rule)


async def _tv(hass: HomeAssistant, rule: dict, **sun: Any):
    install_fake(hass)
    hass.states.async_set("sun.sun", "above_horizon", sun)
    await add_fake_entry(hass, ["lounge_tv"])
    return await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "sun_down", **rule}})


async def test_off_duty_from_after_sunset_to_before_sunrise(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await _london(hass)
    freezer.move_to("2026-12-22T15:50:00+00:00")
    od = await _tv(hass, {"start_offset": 30, "end_offset": -15})
    hass.states.async_set("sun.sun", "below_horizon")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"

    freezer.move_to("2026-12-22T16:24:00+00:00")
    await evaluate(hass, od)
    state = hass.states.get(OFF_DUTY)
    assert (state.state, state.attributes["reason"]) == ("on", "Between 16:23 and 07:49")

    # The next day's times are worked out when the date changes.
    freezer.move_to("2026-12-23T07:49:00+00:00")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "on"
    freezer.move_to("2026-12-23T07:50:00+00:00")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"


async def test_an_unavailable_sun_keeps_the_last_answer(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await _london(hass)
    freezer.move_to("2026-12-22T20:00:00+00:00")
    od = await _tv(hass, {"start_offset": 30})
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "on"
    hass.states.async_set("sun.sun", "unavailable")
    freezer.move_to("2026-12-23T12:00:00+00:00")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "on"
    hass.states.async_set("sun.sun", "above_horizon")
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"


async def test_off_duty_while_the_sun_is_low(hass: HomeAssistant) -> None:
    od = await _tv(hass, {"below": -6}, elevation=-5.2)
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"
    hass.states.async_set("sun.sun", "below_horizon", {"elevation": -6.4})
    await evaluate(hass, od)
    state = hass.states.get(OFF_DUTY)
    assert (state.state, state.attributes["reason"]) == ("on", "The sun is below -6°")
    # A sun that does not say how high it is keeps the last answer.
    hass.states.async_set("sun.sun", "above_horizon", {})
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "on"
    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 2})
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"


async def test_the_old_rule_without_the_new_keys_works_as_before(hass: HomeAssistant) -> None:
    od = await _tv(hass, {}, elevation=-20)
    await evaluate(hass, od)
    assert hass.states.get(OFF_DUTY).state == "off"
    hass.states.async_set("sun.sun", "below_horizon", {"elevation": 20})
    await evaluate(hass, od)
    state = hass.states.get(OFF_DUTY)
    assert (state.state, state.attributes["reason"]) == ("on", "The sun is down")


@pytest.mark.parametrize(
    ("rule", "suffix"),
    [
        ({}, "the sun is down"),
        ({"start_offset": -30}, "between sunset and sunrise"),
        ({"below": 4.5}, "the sun is below 4.5°"),
    ],
)
async def test_the_reason_in_the_name(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, rule: dict, suffix: str
) -> None:
    await _london(hass)
    freezer.move_to("2026-12-22T20:00:00+00:00")
    install_fake(hass)
    hass.states.async_set("sun.sun", "below_horizon", {"elevation": -30})
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "sun_down", **rule}}, show_reason=True)
    await evaluate(hass, od)
    assert tv.title == f"lounge_tv (off duty: {suffix})"


async def test_the_editor_gets_the_sunsets_and_sunrises(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await _london(hass)
    freezer.move_to("2026-12-22T12:00:00+00:00")
    od = await _tv(hass, {})
    sun = od.runtime_data.device_info(device_id(hass, "lounge_tv"))["sun"]
    assert sun["sunsets"][2].startswith("2026-12-22T15:53:34") and sun["sunsets"][2].endswith("+00:00")
    assert sun["sunrises"][3].startswith("2026-12-23T08:04:58")
    assert (len(sun["sunsets"]), len(sun["sunrises"])) == (5, 5)


async def _options_flow(hass: HomeAssistant):
    install_fake(hass)
    await add_fake_entry(hass, ["desk"])
    entry = await add_off_duty(hass, {})
    dev = device_id(hass, "desk")
    configure = hass.config_entries.options.async_configure
    flow = (await hass.config_entries.options.async_init(entry.entry_id))["flow_id"]
    await configure(flow, {"next_step_id": "add_device"})
    await configure(flow, {"device": dev, "rule": "sun_down"})
    return entry, dev, lambda data: configure(flow, data)


@pytest.mark.parametrize(
    ("given", "saved"),
    [
        ({"start_offset": 0, "end_offset": 0}, {}),
        ({"start_offset": 30, "end_offset": -15}, {"start_offset": 30, "end_offset": -15}),
        ({"start_offset": 0, "end_offset": 0, "below": -6}, {"below": -6.0}),
    ],
)
async def test_the_options_flow_asks_for_them(hass: HomeAssistant, given: dict, saved: dict) -> None:
    entry, dev, configure = await _options_flow(hass)
    result = await configure(given)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert entry.options["devices"][dev] == {"rule": "sun_down", **saved}
    assert RULE_SCHEMA(entry.options["devices"][dev])


async def test_the_options_flow_takes_minutes_or_a_height(hass: HomeAssistant) -> None:
    entry, dev, configure = await _options_flow(hass)
    result = await configure({"start_offset": 30, "end_offset": 0, "below": -6})
    assert result["errors"] == {"below": "sun_mix"}
    assert entry.options["devices"] == {}
