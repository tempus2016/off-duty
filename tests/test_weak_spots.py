"""What the outages of a must-stay-on device have in common (weak_spots.py), and above all: when there is nothing."""

from __future__ import annotations

import random
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from custom_components.off_duty.daily import Day
from custom_components.off_duty.diary import MAX_OUTAGES, Diary, Outage
from custom_components.off_duty.weak_spots import (
    FALSE_ALARM,
    at_least,
    complete,
    incidents,
    judge,
    ties,
    watched,
    weak_spots,
)

from .test_seen import MUST, PLUG, House

ZONE = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 20, 12, 0, tzinfo=UTC)
# A Saturday, midnight at home.
MIDNIGHT = datetime(2026, 12, 19, 0, 0, tzinfo=ZONE).astimezone(UTC)

Starts = list[datetime]


def outages(starts: Starts, minutes: float = 9) -> list[Outage]:
    return [Outage(one, "missing", one + timedelta(minutes=minutes)) for one in sorted(starts)]


def ask(starts: Starts, others: dict[str, Starts] | None = None, days: Any = None) -> dict[str, Any] | None:
    return judge(outages(starts), others or {}, days or {}, NOW, ZONE)


def told(found: dict[str, Any] | None) -> list[str]:
    return [key for key in ("hours", "weekday", "with") if found and found[key]]


def at(days_ago: int, hour: float) -> datetime:
    return MIDNIGHT - timedelta(days=days_ago) + timedelta(hours=hour)


# --------------------------------------------------------------------- chance


def any_moment(dice: random.Random, count: int, days: int) -> Starts:
    return [NOW - timedelta(seconds=dice.uniform(0, days * 86400)) for _ in range(count)]


def in_bursts(dice: random.Random, count: int, days: int) -> Starts:
    """Trouble comes in rows: a few outages within hours or a day or two of each other."""
    found: Starts = []
    while len(found) < count:
        one = NOW - timedelta(days=dice.uniform(3, days))
        for _ in range(dice.randint(1, 6)):
            found.append(one)
            one += timedelta(hours=dice.expovariate(1 / 9))
    return [one for one in found if one < NOW][: max(count, 5)]


def while_it_runs(dice: random.Random, count: int, days: int) -> Starts:
    """Home Assistant is off from 23:00 to 07:00 every night, so nothing is seen then."""
    found: Starts = []
    while len(found) < count:
        [one] = any_moment(dice, 1, days)
        if 7 <= one.astimezone(ZONE).hour < 23:
            found.append(one)
    return found


@pytest.mark.parametrize("make", [any_moment, in_bursts, while_it_runs])
def test_chance_gives_hardly_ever_a_pattern(make: Callable[[random.Random, int, int], Starts]) -> None:
    """Invented houses in which nothing has a pattern: hours, days and up to ten other devices at once."""
    dice, false, tries = random.Random(40), 0, 3000
    for _ in range(tries):
        days = dice.choice([10, 30, 90, 300])
        starts = make(dice, dice.randint(5, dice.choice([10, 50])), days)
        others = {str(n): make(dice, dice.randint(1, 20), days) for n in range(dice.choice([0, 3, 10]))}
        first = min(starts).astimezone(ZONE).date()
        seen = {first + timedelta(days=n): Day(57600, 0, 0) for n in range(days + 2)} if make is while_it_runs else {}
        false += bool(told(ask(starts, others, seen)))
    assert false <= tries * FALSE_ALARM


def test_it_stays_rare_while_a_diary_fills_up() -> None:
    """Looked at after every outage, from the fifth to the fiftieth: does chance ever give one in all that time?"""
    dice, false, tries = random.Random(41), 0, 300
    for _ in range(tries):
        starts = sorted(any_moment(dice, MAX_OUTAGES, 300))
        false += any(told(ask(starts[:count])) for count in range(5, MAX_OUTAGES + 1))
    assert false <= tries * 0.01


def test_two_devices_that_both_go_at_night_do_not_go_together_for_that() -> None:
    """Each goes somewhere in the same hour of most nights: that they meet within two minutes now and then is chance."""
    dice, false, tries = random.Random(42), 0, 2000
    for _ in range(tries):
        nights = range(1, dice.randint(6, 30))
        mine, theirs = ([at(n, 2 + dice.random()) for n in nights] for _ in range(2))
        false += "with" in told(ask(mine, {"other": theirs}))
    assert false <= tries * FALSE_ALARM


def test_the_best_hour_of_a_few_outages_is_no_pattern() -> None:
    # Three of five in one hour, and three of them on a Tuesday.
    assert told(ask([at(4, 2.1), at(11, 2.5), at(18, 2.8), at(7, 15), at(1, 20)])) == []


# --------------------------------------------------------------------- what is found


def test_the_hours() -> None:
    nights = [at(n, 2 + n / 30) for n in (1, 4, 9, 13, 18, 22, 27)]
    found = ask([*nights, at(6, 15), at(20, 19)])
    assert found and told(found) == ["hours"]
    bars = found["hours"].pop("bars")
    assert found["hours"] == {"from": 2, "to": 3, "count": 7}
    assert (len(bars), bars[2], bars[15], bars[19], sum(bars)) == (24, 7, 1, 1, 9)
    assert found["count"] == 9 and found["since"] == nights[-1].isoformat()


def test_hours_over_midnight() -> None:
    found = ask([at(n, 23.7 if n % 2 else 24.3) for n in range(1, 25, 3)])
    assert found and (found["hours"]["from"], found["hours"]["to"], found["hours"]["count"]) == (23, 1, 8)


def test_the_clock_at_home_through_the_change_of_the_clock() -> None:
    # 02:30 at home, before and after 25 October: another hour in UTC.
    starts = [datetime(2026, 10, 25, 2, 30, tzinfo=ZONE) + timedelta(days=n) for n in range(-8, 9, 2) if n]
    found = ask([one.astimezone(UTC) for one in starts])
    assert found and (found["hours"]["from"], found["hours"]["to"], found["hours"]["count"]) == (2, 3, len(starts))


def test_a_weekday_and_a_weekend() -> None:
    tuesdays = ask([at(4 + 7 * n, 3 + 4 * n) for n in range(5)])
    assert tuesdays and tuesdays["weekday"] == {"day": 1, "count": 5} and told(tuesdays) == ["weekday"]
    weekends = ask([at(7 * n - n % 2, 2 + 2.5 * n) for n in range(1, 9)])
    assert weekends and weekends["weekday"] == {"day": "weekend", "count": 8} and told(weekends) == ["weekday"]


def test_what_belongs_together_counts_once() -> None:
    one_evening = [at(1, 18 + n / 4) for n in range(12)]
    assert incidents(one_evening) == [one_evening[0]]
    assert told(ask(one_evening)) == []
    # Four bad weekends of two days each are four, not eight.
    assert told(ask([at(7 * n - day, 5 + 5 * n - day * 3) for n in range(1, 5) for day in (0, 1)])) == []
    # Six evenings with two outages each are six, and all twelve are said.
    twice = ask([at(3 * n, 20 + half) for n in range(1, 7) for half in (0.1, 0.6)])
    assert twice and twice["hours"]["count"] == twice["count"] == 12


def test_a_device_that_went_with_it() -> None:
    dice = random.Random(3)
    mine = any_moment(dice, 9, 30)
    boiler = [one + timedelta(seconds=dice.uniform(-90, 90)) for one in mine[:6]]
    found = ask(mine, {"boiler": boiler, "pump": any_moment(dice, 9, 30), "once": [mine[0]]})
    assert found and found["with"] == [{"id": "boiler", "count": 6}]
    late = [one + timedelta(minutes=5) for one in mine]
    assert told(ask(mine, {"late": late})) == []


def test_at_the_same_minute_every_night_is_both() -> None:
    nights = [at(n, 2) for n in range(1, 9)]
    found = ask(nights, {"other": [one + timedelta(seconds=40) for one in nights]})
    assert found and found["hours"]["count"] == 8 and found["with"] == [{"id": "other", "count": 8}]


def test_how_long_is_a_fact() -> None:
    lengths = [4, 5, 5, 6, 120]
    kept = [
        Outage(one, "missing", one + timedelta(minutes=n))
        for one, n in zip([at(9 - n, n * 5) for n in range(5)], lengths, strict=True)
    ]
    found = judge(kept, {}, {}, NOW, ZONE)
    assert found and found["length"] == {"half": 300, "longest": 7200}
    # Of the one that goes on nobody knows it.
    kept[-1].end = None
    found = judge(kept, {}, {}, NOW, ZONE)
    assert found and found["length"] is None


# --------------------------------------------------------------------- what was watched


def test_time_nobody_watched_makes_it_harder() -> None:
    starts = [at(n, 2 + n / 40) for n in range(1, 21, 4)]
    assert told(ask(starts)) == ["hours"]
    first = min(starts).astimezone(ZONE).date()
    # Four hours of each day: then all outages are at those hours.
    days = {first + timedelta(days=n): Day(14400, 0, 0) for n in range(30)}
    assert told(ask(starts, days=days)) == []


def test_a_day_before_the_figures_counts_as_watched_and_a_gap_does_not() -> None:
    first = MIDNIGHT.astimezone(ZONE).date()
    days = {first + timedelta(days=n): Day(86400, 0, 0) for n in (7, 9)}
    seen = watched(days, first, first + timedelta(days=9))
    # Ten days, today among them, and one that nobody watched.
    assert seen.share == 1 and sum(seen.weekdays) == pytest.approx(1)
    assert seen.weekdays[(first.weekday() + 8) % 7] == pytest.approx(1 / 9)
    assert watched({first: Day(0, 0, 0)}, first, first).share == 1


def test_a_weekday_that_was_watched_more_is_no_pattern() -> None:
    starts = [at(4 + 7 * n, 3 + 4 * n) for n in range(5)]
    first = min(starts).astimezone(ZONE).date()
    every = [first + timedelta(days=n) for n in range(33)]
    assert told(ask(starts, days={day: Day(86400, 0, 0) for day in every})) == ["weekday"]
    assert told(ask(starts, days={day: Day(86400 if day.weekday() == 1 else 9000, 0, 0) for day in every})) == []


def test_chances_of_their_own() -> None:
    assert at_least(0, [0.3, 0.2]) == pytest.approx(1)
    assert at_least(1, [0.5, 0.5]) == pytest.approx(0.75)
    assert at_least(2, [0.5, 0.1, 0.0]) == pytest.approx(0.05)


# --------------------------------------------------------------------- which outages


def test_four_say_nothing_at_all() -> None:
    assert ask([at(n, 2) for n in range(4)]) is None
    assert ask([at(n, 2) for n in range(5)]) is not None


def test_only_the_last_year_and_no_part_with_holes() -> None:
    old = [NOW - timedelta(days=400), NOW - timedelta(days=30)]
    assert [one.start for one in complete(Diary(outages(old)), NOW)] == old[1:]
    full = Diary(outages([NOW - timedelta(days=n) for n in range(1, MAX_OUTAGES + 1)]))
    full.outages[0].note = full.outages[1].note = "kept for its note"
    assert complete(full, NOW) == full.outages[2:]
    # Before it is full nothing was dropped.
    full.outages.pop()
    assert complete(full, NOW) == full.outages


# --------------------------------------------------------------------- in a house


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    freezer.move_to(NOW)
    return House(hass, freezer)


NIGHTS = [at(n, 2 + n / 40) for n in range(1, 19, 3)]
KEYS = ("freezer", "boiler")


async def went(house: House, other: dict[str, Any], **options: Any) -> list[dict[str, Any]]:
    """Two devices that always go together: what is said about the freezer then. `other`: the rule of the boiler."""
    await house.start({"freezer": {**MUST, "entity": PLUG}, "boiler": other}, **options)
    for key in KEYS:
        house.state(key).diary = Diary(outages(NIGHTS))
    found = weak_spots(house.hass, house.manager.devices, house.ids["freezer"], NOW)
    assert found and found["hours"]
    return found["with"]


async def test_two_that_have_nothing_in_common_are_news(house: House) -> None:
    house.cloud = ("boiler",)
    assert await went(house, {**MUST, "entity": "switch.other"}) == [{"id": house.ids["boiler"], "count": 6}]


async def test_one_plug_is_no_news(house: House) -> None:
    assert await went(house, {**MUST, "entity": PLUG}) == []


async def test_one_hub_is_no_news(house: House) -> None:
    assert await went(house, MUST, hub=True) == []


async def test_both_through_the_internet_is_no_news(house: House) -> None:
    house.cloud = KEYS
    assert await went(house, MUST) == []


async def test_one_thing_known_to_two_integrations_is_no_news(hass: HomeAssistant, house: House) -> None:
    assert await went(house, MUST) != []
    for key in KEYS:
        dr.async_get(hass).async_update_device(house.ids[key], new_connections={("mac", "02:00:00:00:00:40")})
    found = weak_spots(hass, house.manager.devices, house.ids["freezer"], NOW)
    assert found and found["with"] == []


async def test_what_a_device_hangs_on(hass: HomeAssistant, house: House) -> None:
    await house.start({"freezer": {**MUST, "entity": "sensor.boiler"}, "boiler": MUST}, hub=True)
    freezer, boiler = (ties(hass, house.ids[key], house.state(key).rule) for key in KEYS)
    # Its plug is an entity of the boiler, and each has its own integration, behind one hub.
    assert "sensor.boiler" in freezer and house.ids["boiler"] in freezer
    entries = {tie for tie in freezer | boiler if isinstance(tie, tuple) and tie[0] == "entry"}
    assert len(entries) == 2 and len(freezer & boiler) == 2
    assert ties(hass, "gone", {}) == {"gone"}
    # It had to stay on once, and its rule now goes by its access point.
    assert ties(hass, "lamp", {"rule": "gone", "device": "ap"}) == {"lamp", "ap"}


async def test_the_command(house: House, hass_ws_client: Any, hass: HomeAssistant, hass_admin_user: Any) -> None:
    await dt_zone(hass)
    await house.start({"freezer": MUST})
    client = await hass_ws_client(hass)

    async def call(device: str) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/diary/pattern", "device_id": device})
        return await client.receive_json()

    assert (await call(house.ids["freezer"]))["result"] is None
    house.state("freezer").diary = Diary(outages(NIGHTS))
    found = (await call(house.ids["freezer"]))["result"]
    assert (found["hours"]["from"], found["hours"]["count"], found["count"]) == (2, 6, 6)
    assert (await call("nobody"))["error"]["code"] == "not_found"
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    assert (await call(house.ids["freezer"]))["error"]["code"] == "unauthorized"


async def dt_zone(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    assert str(dt_util.get_default_time_zone()) == "Europe/Amsterdam"
