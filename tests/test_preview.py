"""The preview in the editor: when a rule would next have its device off duty and back."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import SUN_EVENT_SUNRISE, SUN_EVENT_SUNSET
from homeassistant.core import HomeAssistant
from homeassistant.helpers.sun import get_astral_event_next
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.typing import WebSocketGenerator

from custom_components.off_duty.rules import AHEAD_DAYS, AHEAD_DAYS_DATES, PowerTrack, ahead, combine, rule_says_off

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake

LONDON = ZoneInfo("Europe/London")
NEW_YORK = ZoneInfo("America/New_York")
WEEK = ["mon", "tue", "wed", "thu", "fri"]
NIGHTS = {"rule": "times", "start": "23:00", "end": "07:00", "days": WEEK}
PLUG = {"rule": "plug_off", "entity": "switch.plug"}


def at(text: str, zone: ZoneInfo = LONDON) -> datetime:
    """A local time as the moment it is."""
    return datetime.fromisoformat(text).replace(tzinfo=zone).astimezone(UTC)


def test_the_mockup() -> None:
    """Thursday 24 December 2026, 14:20: off duty today at 23:00, back tomorrow at 07:00, nothing on Sat and Sun."""
    found = ahead(NIGHTS, at("2026-12-24 14:20"), LONDON)
    assert found["off_at"] == at("2026-12-24 23:00")
    assert found["on_at"] == at("2026-12-25 07:00")
    assert (found["off_days"], found["on_days"]) == (0, 1)
    assert (found["off_how"], found["on_how"], found["off_now"]) == ("exact", "exact", False)
    assert found["quiet"] == ["sat", "sun"]
    assert found["unknown"] == []
    assert found["days"] == AHEAD_DAYS
    # Today: until 07:00 and from 23:00.
    assert found["day"]["start"] == at("2026-12-24 00:00")
    assert found["day"]["end"] == at("2026-12-25 00:00")
    assert found["day"]["sure"] == [
        [at("2026-12-24 00:00"), at("2026-12-24 07:00")],
        [at("2026-12-24 23:00"), at("2026-12-25 00:00")],
    ]
    assert found["day"]["could"] == []


def test_inside_the_window() -> None:
    found = ahead(NIGHTS, at("2026-12-24 02:00"), LONDON)
    assert found["off_now"]
    assert found["off_at"] == at("2026-12-24 02:00")
    assert found["on_at"] == at("2026-12-24 07:00")
    assert (found["off_days"], found["on_days"]) == (0, 0)


def test_friday_night_ends_on_saturday_and_then_nothing_until_monday() -> None:
    found = ahead(NIGHTS, at("2026-12-26 08:00"), LONDON)
    assert found["off_at"] == at("2026-12-28 23:00")
    assert found["off_days"] == 2
    assert found["on_at"] == at("2026-12-29 07:00")
    assert found["on_days"] == 3


def test_the_time_zone_is_home_assistants() -> None:
    """The same moment is another time of day elsewhere: 14:20 in London is 09:20 in New York."""
    found = ahead(NIGHTS, at("2026-12-24 14:20"), NEW_YORK)
    assert found["off_at"] == at("2026-12-24 23:00", NEW_YORK) == at("2026-12-25 04:00")
    assert found["off_days"] == 0
    assert found["day"]["start"] == at("2026-12-24 00:00", NEW_YORK)
    # Late in the evening there it is tomorrow in London already, and still today for Home Assistant.
    found = ahead(NIGHTS, at("2026-12-24 21:00", NEW_YORK), NEW_YORK)
    assert (found["off_days"], found["on_days"]) == (0, 1)


def test_hours_in_use_are_the_other_way_round() -> None:
    rule = {"rule": "times", "start": "08:00", "end": "18:00", "days": WEEK, "on_duty": True}
    # Friday noon: in use. Off duty from 18:00, all weekend, until Monday 08:00.
    found = ahead(rule, at("2026-12-25 12:00"), LONDON)
    assert not found["off_now"]
    assert found["off_at"] == at("2026-12-25 18:00")
    assert found["on_at"] == at("2026-12-28 08:00")
    assert found["on_days"] == 3
    # Saturday and Sunday are off duty all day: that is not "nothing".
    assert found["quiet"] == []
    found = ahead(rule, at("2026-12-26 12:00"), LONDON)
    assert found["off_now"]
    assert found["on_at"] == at("2026-12-28 08:00")
    assert found["day"]["sure"] == [[at("2026-12-26 00:00"), at("2026-12-27 00:00")]]


def test_all_day_every_day_never_ends() -> None:
    found = ahead({"rule": "times", "start": "00:00", "end": "00:00"}, at("2026-12-24 14:20"), LONDON)
    assert found["off_now"]
    assert found["on_at"] is None
    assert found["on_days"] is None
    assert found["quiet"] == []


def test_a_time_the_clocks_skip_begins_when_they_change() -> None:
    """28 March 2027 in London: 01:00 becomes 02:00, so there is no 01:30. The manager sees 02:00 next, inside."""
    rule = {"rule": "times", "start": "01:30", "end": "03:00"}
    found = ahead(rule, at("2027-03-27 12:00"), LONDON)
    assert found["off_at"] == datetime(2027, 3, 28, 1, 0, tzinfo=UTC)
    assert found["off_at"].astimezone(LONDON).strftime("%H:%M") == "02:00"
    assert found["on_at"] == datetime(2027, 3, 28, 2, 0, tzinfo=UTC)
    assert found["off_days"] == 1
    # A window that is all in the hour that is skipped never comes that night.
    found = ahead({"rule": "times", "start": "01:15", "end": "01:45"}, at("2027-03-27 12:00"), LONDON)
    assert found["off_at"] == at("2027-03-29 01:15")
    # The day is 23 hours long.
    assert found["day"]["end"] - found["day"]["start"] == timedelta(hours=24)
    found = ahead(rule, at("2027-03-28 12:00"), LONDON)
    assert found["day"]["end"] - found["day"]["start"] == timedelta(hours=23)


def test_a_time_that_comes_twice_begins_twice() -> None:
    """31 October 2027 in London: 02:00 becomes 01:00, so 01:30 to 01:45 comes twice."""
    rule = {"rule": "times", "start": "01:30", "end": "01:45"}
    found = ahead(rule, at("2027-10-30 12:00"), LONDON)
    assert found["off_at"] == datetime(2027, 10, 31, 0, 30, tzinfo=UTC)
    assert found["on_at"] == datetime(2027, 10, 31, 0, 45, tzinfo=UTC)
    # Between the two.
    found = ahead(rule, datetime(2027, 10, 31, 1, 0, tzinfo=UTC), LONDON)
    assert found["off_at"] == datetime(2027, 10, 31, 1, 30, tzinfo=UTC)
    assert found["on_at"] == datetime(2027, 10, 31, 1, 45, tzinfo=UTC)
    assert found["off_days"] == 0
    assert found["day"]["end"] - found["day"]["start"] == timedelta(hours=25)
    assert found["day"]["sure"] == [
        [datetime(2027, 10, 31, 0, 30, tzinfo=UTC), datetime(2027, 10, 31, 0, 45, tzinfo=UTC)],
        [datetime(2027, 10, 31, 1, 30, tzinfo=UTC), datetime(2027, 10, 31, 1, 45, tzinfo=UTC)],
    ]


def brute(rule: dict[str, Any], now: datetime, zone: ZoneInfo, minutes: int) -> tuple[datetime | None, datetime | None]:
    """The first minute from `now` at which the manager's own check says off duty, and the first after it that does not."""

    def off(moment: datetime) -> bool:
        return rule_says_off(
            rule,
            entity_state=None,
            sun_state=None,
            switch_on=False,
            local=moment.astimezone(zone),
            now=moment,
            track=PowerTrack(),
        )[0]

    start = next((now + timedelta(minutes=m) for m in range(minutes) if off(now + timedelta(minutes=m))), None)
    if start is None:
        return None, None
    return start, next(
        (start + timedelta(minutes=m) for m in range(minutes) if not off(start + timedelta(minutes=m))), None
    )


@pytest.mark.parametrize("zone", [LONDON, NEW_YORK, ZoneInfo("Australia/Lord_Howe"), ZoneInfo("Asia/Kathmandu")])
@pytest.mark.parametrize(
    "rule",
    [
        NIGHTS,
        {"rule": "times", "start": "01:30", "end": "02:30"},
        {"rule": "times", "start": "02:15", "end": "01:45", "days": ["sat", "sun"]},
        {"rule": "times", "start": "00:00", "end": "03:00", "days": ["sun"], "on_duty": True},
        {"rule": "times", "start": "02:00", "end": "02:01"},
    ],
)
@pytest.mark.parametrize("start", ["2027-03-12T05:17", "2027-03-27T00:00", "2027-10-02T13:00", "2027-10-30T23:30"])
def test_the_preview_is_what_the_manager_does_minute_by_minute(
    rule: dict[str, Any], zone: ZoneInfo, start: str
) -> None:
    """Across the nights the clocks change, in zones that change by an hour, by half an hour and not at all."""
    for hours in (0, 7, 26, 50):
        now = datetime.fromisoformat(start).replace(tzinfo=UTC) + timedelta(hours=hours)
        found = ahead(rule, now, zone)
        off_at, on_at = brute(rule, now, zone, 8 * 24 * 60)
        assert found["off_at"] == off_at, (now, zone)
        assert found["on_at"] == on_at, (now, zone)
        assert found["off_now"] is (off_at == now)


def test_dates_over_the_new_year() -> None:
    rule = {"rule": "dates", "start": "11-01", "end": "03-31"}
    found = ahead(rule, at("2026-12-24 14:20"), LONDON)
    assert found["off_now"]
    assert found["on_at"] == at("2027-04-01 00:00")
    assert found["on_days"] == 98
    assert found["days"] == AHEAD_DAYS_DATES
    # A rule with dates says nothing about the days of this week.
    assert found["quiet"] == []
    found = ahead(rule, at("2027-06-01 09:00"), LONDON)
    assert not found["off_now"]
    assert found["off_at"] == at("2027-11-01 00:00")
    assert found["on_at"] == at("2028-04-01 00:00")
    # The last day counts whole.
    found = ahead(rule, at("2027-03-31 23:59"), LONDON)
    assert found["off_now"]
    assert found["on_at"] == at("2027-04-01 00:00")


def test_one_day_a_year() -> None:
    found = ahead({"rule": "dates", "start": "02-29", "end": "02-29"}, at("2027-06-01 09:00"), LONDON)
    # Not within the year looked at: the next one is in 2028.
    assert found["off_at"] == at("2028-02-29 00:00")
    found = ahead({"rule": "dates", "start": "02-29", "end": "02-29"}, at("2026-01-01 09:00"), LONDON)
    assert found["off_at"] is None
    assert found["on_at"] is None
    assert not found["off_now"]


def test_dates_and_times_together() -> None:
    rule = {"rule": "dates", "start": "11-01", "end": "03-31", "join": "and", "second": NIGHTS}
    found = ahead(rule, at("2027-06-01 09:00"), LONDON)
    # 1 November 2027 is a Monday. The night of Sunday does not count: it is not a day of the rule.
    assert found["off_at"] == at("2027-11-01 23:00")
    assert found["on_at"] == at("2027-11-02 07:00")
    # The last night ends at midnight with the season, not at 07:00.
    found = ahead(rule, at("2027-03-31 23:30"), LONDON)
    assert found["off_now"]
    assert found["on_at"] == at("2027-04-01 00:00")
    either = {**rule, "join": "or"}
    found = ahead(either, at("2027-06-01 09:00"), LONDON)
    assert found["off_at"] == at("2027-06-01 23:00")


# From two days before to two days after the days looked at, as the server gives them.
SUNSETS = [datetime(2026, 12, 22, 15, 50, tzinfo=UTC) + timedelta(days=day) for day in range(14)]
SUNRISES = [datetime(2026, 12, 22, 8, 5, tzinfo=UTC) + timedelta(days=day) for day in range(14)]


def test_the_sun() -> None:
    found = ahead({"rule": "sun_down"}, at("2026-12-24 14:20"), LONDON, (SUNSETS, SUNRISES))
    assert found["off_at"] == datetime(2026, 12, 24, 15, 50, tzinfo=UTC)
    assert found["on_at"] == datetime(2026, 12, 25, 8, 5, tzinfo=UTC)
    assert found["unknown"] == []
    found = ahead({"rule": "sun_down"}, at("2026-12-24 03:00"), LONDON, (SUNSETS, SUNRISES))
    assert found["off_now"]
    assert found["on_at"] == datetime(2026, 12, 24, 8, 5, tzinfo=UTC)
    assert found["day"]["sure"] == [
        [at("2026-12-24 00:00"), datetime(2026, 12, 24, 8, 5, tzinfo=UTC)],
        [datetime(2026, 12, 24, 15, 50, tzinfo=UTC), at("2026-12-25 00:00")],
    ]


def test_the_sun_with_minutes() -> None:
    rule = {"rule": "sun_down", "start_offset": 30, "end_offset": -45}
    found = ahead(rule, at("2026-12-24 14:20"), LONDON, (SUNSETS, SUNRISES))
    assert found["off_at"] == datetime(2026, 12, 24, 16, 20, tzinfo=UTC)
    assert found["on_at"] == datetime(2026, 12, 25, 7, 20, tzinfo=UTC)
    # Minutes that leave nothing of any night.
    found = ahead(
        {"rule": "sun_down", "start_offset": 720, "end_offset": -720},
        at("2026-12-24 14:20"),
        LONDON,
        (SUNSETS, SUNRISES),
    )
    assert found["off_at"] is None
    assert not found["off_now"]


def test_what_nobody_knows_ahead_gives_no_preview() -> None:
    now = at("2026-12-24 14:20")
    for rule in (
        PLUG,
        {"rule": "plug_power", "entity": "sensor.power", "watts": 3, "minutes": 2},
        {"rule": "entity", "entity": "sensor.x", "state": "idle"},
        {"rule": "number", "entity": "sensor.outside", "below": 5},
        {"rule": "away"},
        {"rule": "calendar", "entity": "calendar.x"},
        {"rule": "no_answer", "host": "printer.local"},
        {"rule": "follows", "device": "abc"},
        {"rule": "template", "template": "{{ true }}"},
        {"rule": "manual"},
        {"rule": "switch"},
        {"rule": "must_stay_on"},
        # How high the sun stands is not worked out ahead.
        {"rule": "sun_down", "below": -6},
        # Near the poles: no sunset and no sunrise to count from.
        {"rule": "sun_down"},
        {**PLUG, "join": "or", "second": {"rule": "away"}},
    ):
        assert ahead(rule, now, LONDON) is None, rule


def test_a_time_or_something_unknown_is_that_time_or_sooner() -> None:
    rule = {**NIGHTS, "join": "or", "second": PLUG}
    found = ahead(rule, at("2026-12-24 14:20"), LONDON)
    assert found["unknown"] == ["plug_off"]
    assert found["off_at"] == at("2026-12-24 23:00")
    assert found["off_how"] == "sooner"
    # At 07:00 the plug may still be off.
    assert found["on_at"] == at("2026-12-25 07:00")
    assert found["on_how"] == "earliest"
    assert found["quiet"] == []
    assert found["day"]["could"] == [[at("2026-12-24 00:00"), at("2026-12-25 00:00")]]
    assert len(found["day"]["sure"]) == 2
    # Inside the window it is sure.
    found = ahead(rule, at("2026-12-24 02:00"), LONDON)
    assert found["off_now"]
    assert found["off_how"] == "exact"


def test_a_time_and_something_unknown_is_that_time_at_the_earliest() -> None:
    rule = {**NIGHTS, "join": "and", "second": PLUG}
    found = ahead(rule, at("2026-12-24 14:20"), LONDON)
    assert found["unknown"] == ["plug_off"]
    assert found["off_at"] == at("2026-12-24 23:00")
    assert found["off_how"] == "earliest"
    assert found["on_at"] == at("2026-12-25 07:00")
    assert found["on_how"] == "latest"
    assert found["day"]["sure"] == []
    assert len(found["day"]["could"]) == 2
    found = ahead(rule, at("2026-12-24 02:00"), LONDON)
    # It could be off duty this minute: that is up to the plug.
    assert found["off_now"]
    assert found["off_how"] == "earliest"


def test_groups_and_several_unknowns() -> None:
    evening = {"rule": "times", "start": "20:00", "end": "22:00"}
    rule = {
        "rule": "combined",
        "join": "or",
        "conditions": [
            NIGHTS,
            {
                "join": "and",
                "conditions": [evening, PLUG, {"rule": "away"}, {"rule": "plug_off", "entity": "switch.b"}],
            },
        ],
    }
    found = ahead(rule, at("2026-12-24 14:20"), LONDON)
    assert found["unknown"] == ["plug_off", "away"]
    # For sure at 23:00, and from 20:00 if the plugs are off and nobody is home.
    assert found["off_at"] == at("2026-12-24 23:00")
    assert found["off_how"] == "sooner"
    assert found["on_at"] == at("2026-12-25 07:00")
    # After 07:00 the group cannot hold either.
    assert found["on_how"] == "exact"
    # An unknown that changes nothing about when: the times alone decide.
    same = {"rule": "combined", "join": "or", "conditions": [NIGHTS, {"join": "and", "conditions": [NIGHTS, PLUG]}]}
    found = ahead(same, at("2026-12-24 14:20"), LONDON)
    assert (found["off_how"], found["on_how"]) == ("exact", "exact")


def test_the_sun_height_with_a_time() -> None:
    rule = {**NIGHTS, "join": "and", "second": {"rule": "sun_down", "below": -6}}
    found = ahead(rule, at("2026-12-24 14:20"), LONDON)
    assert found["unknown"] == ["sun_down"]
    assert found["off_how"] == "earliest"


def test_the_wait_moves_the_time() -> None:
    found = ahead({**NIGHTS, "wait": 30}, at("2026-12-24 14:20"), LONDON)
    assert found["off_at"] == at("2026-12-24 23:30")
    assert found["on_at"] == at("2026-12-25 07:00")
    assert found["wait"] == 30
    # Over midnight: the day it goes off duty is tomorrow.
    found = ahead({**NIGHTS, "wait": 90}, at("2026-12-24 14:20"), LONDON)
    assert found["off_at"] == at("2026-12-25 00:30")
    assert found["off_days"] == 1
    # Inside the window the wait starts now.
    found = ahead({**NIGHTS, "wait": 30}, at("2026-12-24 02:00"), LONDON)
    assert not found["off_now"]
    assert found["off_at"] == at("2026-12-24 02:30")
    # What is left of this night is shorter than the wait: the next night.
    found = ahead({**NIGHTS, "wait": 30}, at("2026-12-24 06:45"), LONDON)
    assert found["off_at"] == at("2026-12-24 23:30")


def test_a_window_shorter_than_the_wait_never_counts() -> None:
    rule = {"rule": "times", "start": "12:00", "end": "12:20", "wait": 30}
    found = ahead(rule, at("2026-12-24 09:00"), LONDON)
    assert found["off_at"] is None
    assert found["on_at"] is None
    assert not found["off_now"]
    # The drawing still shows when the rule holds.
    assert found["day"]["sure"] == [[at("2026-12-24 12:00"), at("2026-12-24 12:20")]]


def test_the_answer_is_the_one_of_combine() -> None:
    """Whatever the rule, "sure" and "could" are the manager's own `combine` with the unknown ones false and true."""
    rule = {
        "rule": "combined",
        "join": "and",
        "conditions": [
            {"join": "or", "conditions": [NIGHTS, PLUG]},
            {"rule": "dates", "start": "12-01", "end": "12-31"},
        ],
    }
    now = at("2026-12-24 14:20")
    found = ahead(rule, now, LONDON)
    for assume, key in ((False, "sure"), (True, "could")):
        for minute in range(0, 24 * 60, 7):
            moment = found["day"]["start"] + timedelta(minutes=minute)
            local = moment.astimezone(LONDON)
            times = rule_says_off(
                NIGHTS, entity_state=None, sun_state=None, switch_on=False, local=local, now=moment, track=PowerTrack()
            )
            dates = (local.month == 12, "")
            expected = combine(rule, [times, (assume, ""), dates])[0]
            assert any(start <= moment < end for start, end in found["day"][key]) is expected, (key, local)


async def setup(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> tuple[Any, Any, str]:
    install_fake(hass)
    await add_fake_entry(hass, ["tv"])
    tv = device_id(hass, "tv")
    entry = await add_off_duty(hass, {tv: {"rule": "manual"}})
    return await hass_ws_client(hass), entry, tv


async def ask(client: Any, rule: dict[str, Any]) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/preview", "rule": rule})
    return await client.receive_json()


async def test_the_panel_asks_and_nothing_is_saved(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, freezer: FrozenDateTimeFactory
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    client, entry, _ = await setup(hass, hass_ws_client)
    freezer.move_to("2026-12-24 14:20:00+00:00")
    before = dict(entry.options)
    answer = await ask(client, {**NIGHTS, "wait": 15, "boot_delay": 60})
    assert answer["success"]
    found = answer["result"]
    assert dt_util.parse_datetime(found["off_at"]) == at("2026-12-24 23:15")
    assert dt_util.parse_datetime(found["on_at"]) == at("2026-12-25 07:00")
    assert found["quiet"] == ["sat", "sun"]
    assert found["off_how"] == "exact"
    assert entry.options == before
    assert (await ask(client, PLUG))["result"] is None
    assert (await ask(client, {"rule": "must_stay_on"}))["result"] is None


async def test_a_rule_that_is_not_valid_is_refused(hass: HomeAssistant, hass_ws_client: WebSocketGenerator) -> None:
    client, _, _ = await setup(hass, hass_ws_client)
    for rule in (
        {"rule": "times", "start": "25:00", "end": "07:00"},
        {"rule": "times", "start": "23:00"},
        {"rule": "x"},
    ):
        answer = await ask(client, rule)
        assert not answer["success"]
        assert answer["error"]["code"] == "invalid_format"


async def test_only_an_admin_may_ask(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    answer = await ask(client, NIGHTS)
    assert answer["error"]["code"] == "unauthorized"


async def test_the_sunset_comes_from_home_assistant(
    hass: HomeAssistant, hass_ws_client: WebSocketGenerator, freezer: FrozenDateTimeFactory
) -> None:
    client, _, _ = await setup(hass, hass_ws_client)
    freezer.move_to("2026-12-24 20:20:00+00:00")
    now = dt_util.utcnow()
    sunset = get_astral_event_next(hass, SUN_EVENT_SUNSET, now)
    sunrise = get_astral_event_next(hass, SUN_EVENT_SUNRISE, sunset)
    found = (await ask(client, {"rule": "sun_down"}))["result"]
    assert dt_util.parse_datetime(found["off_at"]) == sunset
    assert dt_util.parse_datetime(found["on_at"]) == sunrise
    found = (await ask(client, {"rule": "sun_down", "start_offset": 20, "end_offset": -10}))["result"]
    assert dt_util.parse_datetime(found["off_at"]) == sunset + timedelta(minutes=20)
    assert dt_util.parse_datetime(found["on_at"]) == sunrise - timedelta(minutes=10)
    # With dates the whole year is looked at, sunsets included.
    rule = {"rule": "sun_down", "join": "and", "second": {"rule": "dates", "start": "06-01", "end": "06-30"}}
    found = (await ask(client, rule))["result"]
    off_at = dt_util.parse_datetime(found["off_at"])
    assert dt_util.as_local(off_at).date().isoformat() == "2027-06-01"
    assert found["on_how"] == "exact"
