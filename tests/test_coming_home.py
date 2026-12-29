"""A holiday that started because everybody was away ends already when somebody is on the way home."""

from __future__ import annotations

import json
import logging
import re
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Event, HomeAssistant, callback
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.coming_home import ComingHome
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.websocket import NOT_IN_A_FILE

from .conftest import evaluate
from .test_calendar import ROTA, _rota
from .test_calendar import remove_the_calendars as remove_the_calendars  # the fixture, for this file too
from .test_holiday_auto import House, _person

# Invented: nobody lives there. A degree of latitude is 110.6 km here.
HOME = (10.0, 20.0)
KM = 1 / 110.6
FIVE = {"holiday_away": True, "holiday_near": 5}


def _zone(hass: HomeAssistant, **attributes: Any) -> None:
    hass.states.async_set("zone.home", "0", {"latitude": HOME[0], "longitude": HOME[1], "radius": 100, **attributes})


def _at(hass: HomeAssistant, km: float, name: str = "alex", accuracy: Any = 20, **more: Any) -> None:
    """This person is so many km north of home."""
    attributes = {
        "friendly_name": name.title(),
        "device_trackers": [f"device_tracker.{name}_phone"],
        "source": f"device_tracker.{name}_phone",
        "latitude": HOME[0] + km * KM,
        "longitude": HOME[1],
        "gps_accuracy": accuracy,
        **more,
    }
    hass.states.async_set(
        f"person.{name}", "not_home", {key: value for key, value in attributes.items() if value is not None}
    )


class Trip:
    """A house on holiday because everybody was away for 24 hours, and the way home."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.house = House(hass)

    async def begin(self, km: float = 60, **options: Any) -> Trip:
        self.freezer.move_to("2026-12-22 12:00:00+00:00")
        _zone(self.hass)
        _at(self.hass, km)
        _person(self.hass, "sam", "not_home")
        await self.house.build(**{**FIVE, **options})
        await self.house.look()
        self.freezer.tick(timedelta(hours=24))
        await self.house.look()
        assert self.on and len(self.house.sent) == 1
        return self

    @property
    def on(self) -> bool:
        return bool(self.house.manager.on_holiday)

    async def go(self, *places: Any, minutes: float = 5, **more: Any) -> list[bool]:
        """One position after the other, and whether the holiday runs after each."""
        seen = []
        for km in places:
            self.freezer.tick(timedelta(minutes=minutes))
            _at(self.hass, km, **more)
            await self.house.look()
            seen.append(self.on)
        return seen

    async def wait(self, **time: float) -> bool:
        self.freezer.tick(timedelta(**time))
        await self.house.look()
        return self.on


@pytest.fixture
def trip(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Trip:
    return Trip(hass, freezer)


# ---------------------------------------------------------------------- on the way home


async def test_it_ends_when_somebody_is_on_the_way_home(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    house = trip.house
    assert await trip.go(45, 30, 15) == [True, True, True], "nearer, and still far"
    assert await trip.go(4) == [False]
    assert house.off() == set() and house.auto.by is None
    assert house.sent[1:] == [
        (
            "Holiday mode ended",
            "Somebody is on the way home. Devices that are no longer on holiday: 2. Their rules decide again.",
        )
    ]
    assert house.logged("holiday_ended") == ["Somebody is on the way home"]
    # They arrive: nothing is left to do or to remember.
    trip.freezer.tick(timedelta(minutes=10))
    _person(hass, "alex", "home")
    await house.look()
    assert house.auto.expected is None and not house.auto.early_done and house.auto.away_since is None
    assert not await trip.wait(hours=3) and len(house.sent) == 2


async def test_it_is_off_unless_somebody_chose_a_distance(trip: Trip) -> None:
    await trip.begin(holiday_near=0)
    assert all(await trip.go(45, 30, 15, 4, 3, 2, 1))


async def test_without_ending_at_home_it_does_nothing(trip: Trip) -> None:
    await trip.begin(holiday_end_home=False)
    assert all(await trip.go(45, 30, 15, 4, 3, 2, 1))


async def test_one_of_them_is_enough(hass: HomeAssistant, trip: Trip) -> None:
    """As with arriving: the first one ends it, wherever the others are."""
    await trip.begin()
    _at(hass, 200, "sam")
    assert await trip.go(20, 10, 4) == [True, True, False]


async def test_only_the_persons_of_the_holiday_count(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin(holiday_persons=["person.sam"])
    assert all(await trip.go(20, 10, 4, 3, 2))
    _at(hass, 60, "sam")
    await trip.house.look()
    assert await trip.go(30, 15, 4, name="sam") == [True, True, False]


async def test_small_steps_add_up(trip: Trip) -> None:
    """Somebody on foot sends many positions, each a little nearer."""
    await trip.begin(km=7)
    steps = [6.5 - 0.1 * n for n in range(40)]
    seen = await trip.go(*steps, minutes=1)
    assert not seen[-1] and all(seen[:15]), "not before the distance"


# ---------------------------------------------------------------------- what is not that


async def test_who_stays_near_home_does_not_end_it(trip: Trip) -> None:
    """Work within the distance, or a stay with the neighbours: never outside, so never on the way."""
    await trip.begin(km=4)
    assert all(await trip.go(3, 2, 1, 4.5, 3, 1.5, 0.5))


async def test_one_wrong_position_does_not_end_it(trip: Trip) -> None:
    await trip.begin(km=60)
    # There and back at once: faster than anybody goes.
    assert all(await trip.go(60.5, 3, 60, 2.5, 60.2))
    # Slow enough to be a car, but it is one step nearer and then one away.
    assert all(await trip.go(9, minutes=40))
    assert all(await trip.go(3, 9.1, 3.2, 9))


async def test_a_wrong_position_far_away_does_not_make_a_neighbour_a_traveller(trip: Trip) -> None:
    await trip.begin(km=4)
    assert all(await trip.go(4.1, 9, 3.9, 3, 2, 1))


async def test_going_away_is_not_coming_home(trip: Trip) -> None:
    await trip.begin(km=8)
    assert all(await trip.go(7, 4.9, 6, 9, 15))


async def test_a_step_away_starts_the_count_again(trip: Trip) -> None:
    await trip.begin(km=9)
    assert all(await trip.go(8, 6, 7, 4.5))
    assert await trip.go(3.5) == [False]


@pytest.mark.parametrize(
    "more",
    [
        {"accuracy": 1500},
        {"accuracy": None},
        {"accuracy": -1},
        {"accuracy": "good"},
        {"accuracy": True},
        {"accuracy": float("nan")},
        {"latitude": None},
        {"longitude": None, "latitude": None},
        {"latitude": "10.1"},
        {"latitude": float("nan")},
        {"latitude": 0, "longitude": 0},
        {"latitude": 95.0},
    ],
)
async def test_a_position_that_says_nothing(trip: Trip, more: dict[str, Any]) -> None:
    await trip.begin()
    assert all(await trip.go(30, 15, 4, 3, 2, **more))


async def test_a_bad_position_in_between_changes_nothing(trip: Trip) -> None:
    await trip.begin()
    assert await trip.go(30, 15) == [True, True]
    assert await trip.go(0.2, accuracy=3000) == [True]
    assert await trip.go(4) == [False]


async def test_nearer_by_less_than_the_accuracy(trip: Trip) -> None:
    await trip.begin(km=8)
    assert all(await trip.go(7, 6.3, 5.6, 4.9, accuracy=450))
    assert await trip.go(4.5, accuracy=450) == [False]


async def test_the_same_position_again_is_no_news(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    assert all(await trip.go(15, 4))
    for battery in (80, 79, 78):
        assert all(await trip.go(4, battery=battery))


async def test_positions_that_are_far_apart_in_time(trip: Trip) -> None:
    await trip.begin()
    assert all(await trip.go(20, 10, 4, 3, minutes=31))


async def test_two_trackers_of_one_person_are_not_one_traveller(hass: HomeAssistant, trip: Trip) -> None:
    """The phone is in another country, and the tablet at the office around the corner."""
    await trip.begin()
    tablet = {"source": "device_tracker.alex_tablet"}
    for far, near in ((60, 4), (55, 3), (50, 2)):
        assert all(await trip.go(far))
        assert all(await trip.go(near, **tablet))


async def test_a_router_has_no_position(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    for n in range(4):
        trip.freezer.tick(timedelta(minutes=5))
        _person(hass, "alex", "not_home" if n % 2 else "Work")
        await trip.house.look()
        assert trip.on


@pytest.mark.parametrize("zone", [None, {"latitude": None}, {"latitude": 0, "longitude": 0}])
async def test_without_a_place_for_home(hass: HomeAssistant, trip: Trip, zone: dict[str, Any] | None) -> None:
    await trip.begin()
    if zone is None:
        hass.states.async_remove("zone.home")
    else:
        _zone(hass, **zone)
    assert all(await trip.go(30, 15, 4, 3))


# ---------------------------------------------------------------------- whose holiday it is


async def test_a_holiday_by_hand_is_left_alone(trip: Trip) -> None:
    await trip.begin()
    await trip.house.call("start_holiday", device_id=[trip.house.tv])
    assert all(await trip.go(30, 15, 4, 3, 2))


async def _calendar(hass: HomeAssistant, trip: Trip, **options: Any) -> Any:
    trip.freezer.move_to("2026-12-22 12:00:00+00:00")
    rota = await _rota(hass)
    _zone(hass)
    _at(hass, 60)
    await trip.house.build(holiday_calendar=ROTA, holiday_near=5, **options)
    await trip.house.look()
    return rota


async def test_a_holiday_of_the_calendar_is_left_alone(hass: HomeAssistant, trip: Trip) -> None:
    """The event says they are away until it is over. Somebody at home still ends it."""
    rota = await _calendar(hass, trip)
    rota.add("Away", dt_util.now() - timedelta(hours=1), dt_util.now() + timedelta(hours=48))
    await trip.house.look()
    assert trip.house.auto.by == "calendar"
    assert all(await trip.go(30, 15, 4, 3, 2))
    _person(hass, "alex", "home")
    await trip.house.look()
    assert not trip.on


async def test_an_event_that_runs_has_the_last_word(hass: HomeAssistant, trip: Trip) -> None:
    """Everybody was away first, and then the event began. Once it is over, the way home counts."""
    rota = await _calendar(hass, trip, holiday_away=True)
    assert await trip.wait(hours=24) and trip.house.auto.by == "away"
    rota.add("Away", dt_util.now(), dt_util.now() + timedelta(hours=2))
    assert await trip.wait(minutes=20)
    assert all(await trip.go(30, 15, 4, 3))
    assert await trip.wait(hours=3)
    assert await trip.go(20, 10, 9, 4) == [True, True, True, False]


async def test_a_calendar_that_cannot_be_read_has_it_too(hass: HomeAssistant, trip: Trip) -> None:
    await _calendar(hass, trip, holiday_away=True)
    assert await trip.wait(hours=24)
    hass.states.async_set(ROTA, "unavailable")
    assert all(await trip.go(30, 15, 4, 3))


# ---------------------------------------------------------------------- a mistake


async def test_nobody_arrives_and_the_holiday_comes_back_once(hass: HomeAssistant, trip: Trip) -> None:
    """They drove past. It comes back after an hour, and from then on only somebody at home ends it."""
    await trip.begin()
    house = trip.house
    assert await trip.go(30, 15, 4) == [True, True, False]
    assert await trip.go(2, 8, 20, 40, minutes=10) == [False] * 4
    assert not await trip.wait(minutes=19)
    assert await trip.wait(minutes=2)
    assert house.off() == {house.tv, house.radio} and house.auto.by == "away"
    assert house.logged("holiday_started")[-1] == "Nobody came home after all"
    assert house.sent[-1] == (
        "Holiday mode started",
        "Nobody came home after all. Devices that are off duty for the holiday: 2. It now ends when somebody is home.",
    )
    # The same again, all evening long.
    assert all(await trip.go(30, 15, 4, 3, 20, 10, 4, 3, minutes=10))
    assert len(house.sent) == 3
    _person(hass, "alex", "home")
    await house.look()
    assert not trip.on and house.logged("holiday_ended")[-1] == "Somebody is home"
    # The next absence is a new one.
    _at(hass, 60)
    await house.look()
    assert await trip.wait(hours=24)
    assert await trip.go(30, 15, 4) == [True, True, False]


async def test_it_does_not_come_back_while_nobody_knows(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    await trip.go(30, 15, 4)
    hass.states.async_set("person.sam", "unknown", {"device_trackers": ["device_tracker.sam_phone"]})
    assert not await trip.wait(hours=3), "she could be home"
    _person(hass, "sam", "not_home")
    assert await trip.wait(minutes=1)


async def test_it_does_not_come_back_during_a_pause(trip: Trip) -> None:
    await trip.begin()
    await trip.go(30, 15, 4)
    await trip.house.call("pause")
    assert not await trip.wait(hours=2)
    await trip.house.call("resume")
    assert await trip.wait(minutes=1)


async def test_what_somebody_did_in_the_meantime_stays(trip: Trip) -> None:
    await trip.begin()
    house = trip.house
    await trip.go(30, 15, 4)
    await house.call("wake", device_id=[house.radio])
    assert await trip.wait(minutes=61)
    assert house.manager.on_holiday == [house.tv] and house.manager.devices[house.radio].woken


async def test_a_holiday_by_hand_in_the_meantime_is_theirs(trip: Trip) -> None:
    await trip.begin()
    house = trip.house
    await trip.go(30, 15, 4)
    await house.call("start_holiday", device_id=[house.tv])
    await house.call("end_holiday")
    assert not await trip.wait(hours=3) and house.auto.expected is None


async def test_turned_off_in_the_meantime(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    await trip.go(30, 15, 4)
    od = trip.house.od
    hass.config_entries.async_update_entry(od, options={**od.options, "holiday_away": False})
    await hass.async_block_till_done()
    assert not await trip.wait(hours=3)
    assert trip.house.auto.expected is None and not trip.house.auto.early_done


async def test_other_persons_in_the_meantime_have_their_own_hours(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    await trip.go(30, 15, 4)
    od = trip.house.od
    hass.config_entries.async_update_entry(od, options={**od.options, "holiday_persons": ["person.sam"]})
    await hass.async_block_till_done()
    assert not await trip.wait(hours=3)
    assert await trip.wait(hours=22)


# ---------------------------------------------------------------------- restarts


async def _again(hass: HomeAssistant, trip: Trip) -> None:
    await hass.config_entries.async_reload(trip.house.od.entry_id)
    await hass.async_block_till_done()
    await trip.house.look()


async def test_a_restart_on_the_way(hass: HomeAssistant, trip: Trip) -> None:
    """Who is still far is followed again from there. Who is nearly home ends it by arriving."""
    await trip.begin()
    assert all(await trip.go(45, 30))
    await _again(hass, trip)
    assert await trip.go(20, 10, 4) == [True, True, False]


async def test_a_restart_close_to_home(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    assert all(await trip.go(30, 15))
    trip.freezer.tick(timedelta(minutes=5))
    trip.house.od.runtime_data.holiday._coming.forget()
    _at(hass, 4)
    await _again(hass, trip)
    assert all(await trip.go(3, 2, 1))
    _person(hass, "alex", "home")
    await trip.house.look()
    assert not trip.on


async def test_a_restart_while_somebody_is_expected(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    assert await trip.go(30, 15, 4) == [True, True, False]
    await _again(hass, trip)
    assert not await trip.wait(minutes=30)
    await _again(hass, trip)
    assert await trip.wait(minutes=31), "the hour goes on through a restart"
    await _again(hass, trip)
    assert all(await trip.go(30, 15, 4, 3)), "and it is still not done twice"


def test_a_store_that_makes_no_sense() -> None:
    from custom_components.off_duty.holidays import AutoHoliday

    for expected in ("soon", {}, {"since": "soon", "devices": ["a"]}, {"since": "2026-12-22T12:00:00+00:00"}, [1]):
        auto = AutoHoliday(None, None)  # type: ignore[arg-type]
        auto.restore({"expected": expected})
        assert auto.expected is None and auto.expected_devices == []
        assert "expected" not in auto.saved() and "early_done" not in auto.saved()


# ---------------------------------------------------------------------- private


async def test_no_place_and_no_distance_gets_anywhere(
    hass: HomeAssistant,
    trip: Trip,
    hass_storage: dict[str, Any],
    caplog: pytest.LogCaptureFixture,
    hass_admin_user: MockUser,
) -> None:
    """Not in the store, the log, the events, the snapshot, diagnostics, a state, or a line of Python at any level."""
    caplog.set_level(logging.DEBUG)
    events: list[Any] = []

    @callback
    def note(event: Event) -> None:
        if event.event_type.startswith("off_duty"):
            events.append(event.data)

    hass.bus.async_listen("*", note)
    said: list[str] = []
    house = trip.house

    async def look() -> None:
        await house.manager._save_now()
        snapshot = house.manager.snapshot()
        own = [s.as_dict() for s in hass.states.async_all() if "off_duty" in s.entity_id]
        found = [hass_storage, snapshot, for_reader(snapshot), house.manager.log, events, own]
        found += [await async_get_config_entry_diagnostics(hass, house.od), dict(house.od.options)]
        # And what somebody who puts one of these in a log line would write.
        found += [house.sent, repr(house.auto._coming), repr(house.auto._coming._tracks)]
        said.append(json.dumps(found, default=str))

    _at(hass, 200, "sam")
    await trip.begin(km=63.21)
    await look()
    # Each of these is a number that is nowhere else.
    for km in (47.31, 29.77, 13.59, 4.63, 2.87):
        await trip.go(km, accuracy=37)
        await look()
    assert not trip.on
    await trip.wait(minutes=61)
    await look()
    assert trip.on

    own_lines = [r for r in caplog.records if "off_duty" in r.name]
    assert own_lines, "there are lines to look at"
    said += [r.getMessage() + str(r.args) + (r.exc_text or "") for r in own_lines]
    text = "\n".join(said)
    for marker in ("latitude", "longitude", "gps_accuracy", *(f"{HOME[0] + km * KM:.4f}" for km in (47.31, 4.63))):
        assert marker not in text, marker
    for km in ("47.3", "29.7", "13.59", "4.63", "2.87", "4730", "2977", "1359", "4629", "4630", "2869", "2870"):
        # The ids of a registry are random and can hold any digits: a number in metres counts when it stands by itself.
        # One with a decimal point is in no id, and may go on: 47.3 is also found in 47.3123.
        pattern = rf"(?<!\d){re.escape(km)}" if "." in km else rf"(?<![A-Za-z0-9]){km}(?![A-Za-z0-9])"
        assert not re.search(pattern, text), km
    # Nor who it was, in what holiday mode by itself says or keeps.
    kept = json.dumps([house.auto.saved(), house.sent, house.logged("holiday_ended"), house.logged("holiday_started")])
    assert "alex" not in kept.replace("'", "").lower() and "sam" not in kept.lower()


def test_it_follows_nobody_without_a_home(hass: HomeAssistant) -> None:
    coming = ComingHome()
    _at(hass, 3)
    assert not coming.look(hass, hass.states.async_all("person"), 5000)
    assert not coming._tracks


async def test_nobody_is_followed_while_it_is_off_or_nothing_runs(hass: HomeAssistant, trip: Trip) -> None:
    await trip.begin()
    assert trip.house.auto._coming._tracks
    await trip.go(30, 15, 4, 3)
    assert not trip.on and not trip.house.auto._coming._tracks


# ---------------------------------------------------------------------- the setting


async def test_the_setting(hass: HomeAssistant, hass_ws_client: Any) -> None:
    house = await House(hass).build(**FIVE)
    client = await hass_ws_client(hass)

    async def save(near: Any) -> bool:
        await client.send_json_auto_id(
            {"type": "off_duty/settings", "boot_delay": 0, "missing_minutes": 5, "holiday_near": near}
        )
        return (await client.receive_json())["success"]

    for wrong in (-1, 0.5, 50.1, "near", None, "nan", "inf"):
        assert not await save(wrong), wrong
    for right in (0, 1, 8.047, 50):
        assert await save(right), right
        await hass.async_block_till_done()
        assert house.od.runtime_data.snapshot()["holiday_auto"]["near"] == right
    assert "holiday_near" in NOT_IN_A_FILE, "a file never makes Off Duty follow anybody"


async def test_it_wakes_as_at_the_end_of_any_holiday(hass: HomeAssistant, trip: Trip) -> None:
    """After the boot delay, in the start order."""
    await trip.begin(boot_delay=60)
    house = trip.house
    assert house.entries["lounge_tv"].state.value == "not_loaded"
    await trip.go(30, 15, 4)
    assert house.entries["lounge_tv"].state.value == "not_loaded"
    trip.freezer.tick(timedelta(seconds=61))
    await evaluate(hass, house.od)
    trip.freezer.tick(timedelta(seconds=61))
    await evaluate(hass, house.od)
    assert house.entries["lounge_tv"].state.value == "loaded" and house.entries["radio"].state.value == "loaded"
