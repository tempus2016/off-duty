"""Holiday mode by itself: it starts when everybody has been away for hours or during a calendar event, and ends."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.holidays import AutoHoliday

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_calendar import ROTA, _rota, settle
from .test_calendar import remove_the_calendars as remove_the_calendars  # the fixture, for this file too

PHONE = "notify.mobile_app_pixel"
AWAY = {"holiday_away": True}
MANUAL = {"rule": "manual"}


def _person(hass: HomeAssistant, name: str, state: str) -> None:
    attributes = {"friendly_name": name.title(), "device_trackers": [f"device_tracker.{name}_phone"]}
    hass.states.async_set(f"person.{name}", state, attributes)


def _everybody(hass: HomeAssistant, state: str) -> None:
    _person(hass, "alex", state)
    _person(hass, "sam", state)


class House:
    """A TV and a radio that may go on holiday, a freezer that must stay on, and a phone that gets the alerts."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.sent: list[tuple[str, str]] = []
        self.od: Any = None
        self.tv = self.radio = self.freezer = ""
        self.entries: dict[str, Any] = {}

    async def build(self, stored: dict[str, Any] | None = None, **options: Any) -> House:
        hass = self.hass

        async def record(call: ServiceCall) -> None:
            # Only what holiday mode tells: a device that is slow to come back has its own alert.
            if call.data["title"].startswith("Holiday mode"):
                self.sent.append((call.data["title"], call.data["message"]))

        hass.services.async_register("notify", "mobile_app_pixel", record)
        install_fake(hass)
        for key in ("lounge_tv", "radio", "freezer"):
            self.entries[key] = await add_fake_entry(hass, [key])
        self.tv, self.radio, self.freezer = (device_id(hass, key) for key in ("lounge_tv", "radio", "freezer"))
        rules = {self.tv: MANUAL, self.radio: MANUAL, self.freezer: {"rule": "must_stay_on"}}
        self.od = await add_off_duty(hass, rules, **{"notify": [PHONE], "boot_delay": 0, **options})
        return self

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def auto(self) -> AutoHoliday:
        return self.manager.holiday

    def off(self) -> set[str]:
        return {d.device_id for d in self.manager.devices.values() if d.off_duty}

    async def look(self) -> None:
        await settle(self.hass, self.od)

    async def call(self, name: str, **data: Any) -> None:
        await self.hass.services.async_call("off_duty", name, data, blocking=True)
        await self.hass.async_block_till_done()

    def logged(self, action: str) -> list[str]:
        return [line["reason"] for line in self.manager.log if line["action"] == action]


async def _away_house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, **options: Any) -> House:
    """Everybody left a moment ago, and holiday mode starts by itself after 24 hours."""
    freezer.move_to("2026-12-22 12:00:00+00:00")
    _everybody(hass, "not_home")
    house = await House(hass).build(**{**AWAY, **options})
    await house.look()
    return house


# ---------------------------------------------------------------------- off by default, old data


async def test_it_is_off_unless_somebody_turns_it_on(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-22 12:00:00+00:00")
    _everybody(hass, "not_home")
    house = await House(hass).build()
    await house.look()
    freezer.tick(timedelta(hours=72))
    await house.look()
    assert house.off() == set() and house.sent == []
    assert house.auto.away_since is None, "nothing is counted while it is off"
    assert house.manager.snapshot()["holiday_auto"] == {
        "away": False,
        "hours": 24.0,
        "persons": [],
        "calendar": "",
        "word": "",
        "end_home": True,
        "near": 0.0,
        "by": None,
        "since": None,
    }


async def test_a_store_from_before_loads(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Options without the keys, and a store without `holiday_auto`: a holiday by hand goes on as it was."""
    freezer.move_to("2026-12-22 12:00:00+00:00")
    _everybody(hass, "not_home")
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    old = {"overrides": {tv: {"until": None, "until_seen": False, "holiday": True}}, "holiday_devices": [tv]}
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": old}
    od = await add_off_duty(hass, {tv: MANUAL})
    await evaluate(hass, od)
    manager = od.runtime_data
    assert manager.devices[tv].off_duty and manager.devices[tv].reason == "On holiday"
    assert manager.holiday.by is None and not manager.holiday.enabled
    _everybody(hass, "home")
    await evaluate(hass, od)
    assert manager.devices[tv].off_duty, "started by hand: nothing ends it by itself"


async def test_what_is_stored_is_read_with_care(hass: HomeAssistant) -> None:
    house = await House(hass).build()
    auto = AutoHoliday(hass, house.manager)
    for broken in (None, [], "x", {"by": "somebody", "since": 5, "events_done": "no"}, {"events_done": [[1], "x"]}):
        auto.restore(broken)
        assert auto.by is None and auto.since is None and auto.events_done == []
    auto.restore({"by": "away", "since": "2026-12-22T12:00:00+00:00", "left": 1, "away_done": 1})
    assert auto.by == "away" and auto.since == datetime(2026, 12, 22, 12, tzinfo=UTC) and auto.left and auto.away_done


# ---------------------------------------------------------------------- everybody away


async def test_it_starts_after_everybody_was_away_for_the_hours(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=23, minutes=59))
    await house.look()
    assert house.off() == set() and house.sent == []
    freezer.tick(timedelta(minutes=1))
    await house.look()
    # Rule 6: the freezer must stay on, on holiday as well.
    assert house.off() == {house.tv, house.radio}
    assert house.manager.devices[house.tv].reason == "On holiday"
    assert house.freezer not in house.manager.overrides
    assert house.entries["freezer"].state is ConfigEntryState.LOADED
    assert house.manager.holiday_devices is None, "nobody chose devices: the next holiday is for all there are then"
    assert house.entries["lounge_tv"].state is ConfigEntryState.NOT_LOADED
    # Rule 5: told, and in the log with the cause.
    assert house.sent == [
        (
            "Holiday mode started",
            "Everybody has been away for 24 h. Devices that are off duty for the holiday: 2. "
            "End it in Off Duty if that is wrong.",
        )
    ]
    assert house.logged("holiday_started") == ["Everybody away for 24 h"]
    about = house.manager.snapshot()["holiday_auto"]
    assert about["by"] == "away" and about["since"] == "2026-12-22T12:00:00+00:00"


async def test_the_first_person_home_ends_it_at_once(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=30))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    # A change of a person is listened to: no waiting for the next look.
    _person(hass, "sam", "home")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert house.off() == set()
    await house.look()
    assert house.entries["lounge_tv"].state is ConfigEntryState.LOADED
    assert house.sent[-1] == (
        "Holiday mode ended",
        "Somebody is home. Devices that are no longer on holiday: 2. Their rules decide again.",
    )
    assert house.logged("holiday_ended") == ["Somebody is home"]
    assert house.auto.by is None and house.auto.away_since is None
    # The next absence is counted from its own start.
    _person(hass, "sam", "not_home")
    await house.look()
    freezer.tick(timedelta(hours=23))
    await house.look()
    assert house.off() == set()
    freezer.tick(timedelta(hours=1))
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_without_end_when_home_somebody_ends_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer, holiday_end_home=False)
    freezer.tick(timedelta(hours=24))
    await house.look()
    _everybody(hass, "home")
    await house.look()
    assert house.off() == {house.tv, house.radio}
    await house.call("end_holiday")
    assert house.off() == set()


async def test_only_the_chosen_persons_count(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer, holiday_persons=["person.alex"])
    _person(hass, "sam", "home")
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.tv, house.radio}, "Sam is the house sitter"
    _person(hass, "sam", "not_home")
    _person(hass, "sam", "home")
    await house.look()
    assert house.off() == {house.tv, house.radio}
    _person(hass, "alex", "home")
    await house.look()
    assert house.off() == set()


async def test_other_persons_are_counted_from_the_start(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Alex has been away for a day, Sam left an hour ago. From "only Alex" to "everybody" is a new count."""
    house = await _away_house(hass, freezer, holiday_persons=["person.alex"])
    _person(hass, "sam", "home")
    freezer.tick(timedelta(hours=23))
    await house.look()
    _person(hass, "sam", "not_home")
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "holiday_persons": []})
    await hass.async_block_till_done()
    await house.look()
    freezer.tick(timedelta(hours=1))
    await house.look()
    assert house.off() == set(), "Sam has been away for an hour"
    assert house.auto.away_since == datetime(2026, 12, 23, 11, tzinfo=UTC)
    freezer.tick(timedelta(hours=23))
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_a_chosen_person_who_is_gone_starts_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer, holiday_persons=["person.alex", "person.gone"])
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == set() and house.auto.away_since is None


async def test_only_the_devices_that_were_chosen(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)
    house.manager.remember_holiday_devices([house.radio, house.freezer, "gone"])
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.radio}
    assert house.sent[-1][1].startswith(
        "Everybody has been away for 24 h. Devices that are off duty for the holiday: 1."
    )


async def test_no_place_for_alerts_no_notification(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer, notify=[])
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.tv, house.radio} and house.sent == []
    assert house.logged("holiday_started") == ["Everybody away for 24 h"]


async def test_a_notifier_that_fails_stops_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)

    async def broken(call: ServiceCall) -> None:
        raise RuntimeError("no connection")

    hass.services.async_register("notify", "mobile_app_pixel", broken)
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    assert house.logged("notify_failed") == [f"{PHONE}: no connection"]


# ---------------------------------------------------------------------- rule 2: unknown is not away


async def test_somebody_unknown_is_not_away(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-22 12:00:00+00:00")
    _person(hass, "alex", "not_home")
    _person(hass, "sam", "unknown")
    house = await House(hass).build(**AWAY)
    await house.look()
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == set() and house.auto.away_since is None, "Sam could be at home"
    # From the moment both are seen to be away.
    _person(hass, "sam", "not_home")
    await house.look()
    freezer.tick(timedelta(hours=10))
    _person(hass, "sam", "unavailable")
    await house.look()
    assert house.auto.away_since == datetime(2026, 12, 24, 12, tzinfo=UTC), "a phone that drops out keeps the count"
    freezer.tick(timedelta(hours=20))
    await house.look()
    assert house.off() == set(), "but nothing starts while it cannot be told"
    _person(hass, "sam", "not_home")
    await house.look()
    assert house.off() == {house.tv, house.radio}
    # And a holiday that runs is not ended by somebody who cannot be located.
    _everybody(hass, "unavailable")
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_nobody_who_can_be_located_starts_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-22 12:00:00+00:00")
    hass.states.async_set("person.guest", "not_home", {"device_trackers": []})
    house = await House(hass).build(**AWAY)
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == set()


def _stored(hours_away: float, **more: Any) -> dict[str, Any]:
    since = (datetime.now(UTC) - timedelta(hours=hours_away)).isoformat()
    about = {"by": None, "since": None, "left": False, "away_since": since, "away_done": False, "away_who": [], **more}
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"holiday_auto": about}}


async def test_a_restart_in_the_middle_of_the_hours(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """The hours are counted from the store: a restart resets `last_changed` of every person."""
    freezer.move_to("2026-12-22 12:00:00+00:00")
    hass_storage["off_duty"] = _stored(23)
    hass.set_state(CoreState.starting)
    house = await House(hass).build(**AWAY)
    await house.look()
    # While Home Assistant starts nothing is looked at, whatever the persons say.
    freezer.tick(timedelta(hours=2))
    _everybody(hass, "not_home")
    await house.look()
    assert house.off() == set()
    # Started, and nobody has a state yet.
    _everybody(hass, "unknown")
    hass.set_state(CoreState.running)
    house.manager._started_cb(hass)
    await house.look()
    freezer.tick(timedelta(hours=5))
    await house.look()
    assert house.off() == set(), "every person unknown after a restart is not an empty house"
    assert house.auto.away_since == datetime(2026, 12, 21, 13, tzinfo=UTC)
    _everybody(hass, "not_home")
    await house.look()
    assert house.off() == {house.tv, house.radio}, "23 hours before the restart and more after it"
    assert house.manager.snapshot()["holiday_auto"]["since"] == "2026-12-21T13:00:00+00:00"


async def test_after_a_restart_somebody_is_home(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-22 12:00:00+00:00")
    hass_storage["off_duty"] = _stored(30)
    _person(hass, "alex", "home")
    _person(hass, "sam", "unknown")
    house = await House(hass).build(**AWAY)
    await house.look()
    assert house.off() == set() and house.auto.away_since is None


async def test_a_holiday_by_itself_outlives_a_reload_and_a_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=12))
    await house.look()
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    assert house.auto.away_since == datetime(2026, 12, 22, 12, tzinfo=UTC), "a reload keeps the count"
    freezer.tick(timedelta(hours=12))
    await house.look()
    assert house.off() == {house.tv, house.radio} and len(house.sent) == 1
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    await house.look()
    assert house.auto.by == "away" and house.auto.left and len(house.sent) == 1, "who started it is kept"
    assert house.off() == {house.tv, house.radio}
    _person(hass, "alex", "home")
    await house.look()
    assert house.off() == set() and house.sent[-1][0] == "Holiday mode ended"


# ---------------------------------------------------------------------- rule 1: by hand is by hand


async def test_a_holiday_by_hand_is_never_ended_by_itself(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)
    await house.call("start_holiday", device_id=[house.tv])
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == {house.tv} and house.auto.by is None and house.sent == []
    _everybody(hass, "home")
    await house.look()
    freezer.tick(timedelta(hours=1))
    await house.look()
    assert house.off() == {house.tv}, "somebody started it: somebody ends it"
    assert house.sent == []


async def test_after_a_holiday_by_hand_none_starts_for_the_same_absence(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    await house.call("start_holiday", device_id=[house.tv])
    freezer.tick(timedelta(hours=48))
    await house.look()
    await house.call("end_holiday")
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == set() and house.sent == []
    # Home once, and the next absence counts again.
    _everybody(hass, "home")
    await house.look()
    _everybody(hass, "not_home")
    await house.look()
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.tv}, "the devices of the last holiday"


async def test_ended_by_hand_it_does_not_start_again_at_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    await house.call("end_holiday")
    assert house.off() == set()
    freezer.tick(timedelta(hours=72))
    await house.look()
    assert house.off() == set() and len(house.sent) == 1, "the same absence"
    # Also over a reload: the latch is in the store.
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    freezer.tick(timedelta(hours=72))
    await house.look()
    assert house.off() == set()
    _person(hass, "alex", "home")
    await house.look()
    _person(hass, "alex", "not_home")
    await house.look()
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_changed_by_hand_it_becomes_a_holiday_by_hand(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=24))
    await house.look()
    await house.call("start_holiday", device_id=[house.tv], until="2026-12-30")
    assert house.auto.by is None
    _everybody(hass, "home")
    await house.look()
    assert house.off() == {house.tv}


async def test_every_device_woken_ends_it_as_by_hand(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=24))
    await house.look()
    await house.call("wake", device_id=[house.tv, house.radio])
    await house.look()
    assert house.off() == set() and house.auto.by is None and house.auto.away_done
    freezer.tick(timedelta(hours=48))
    await house.look()
    assert house.off() == set() and len(house.sent) == 1


async def test_turned_off_while_it_runs_it_becomes_a_holiday_by_hand(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house = await _away_house(hass, freezer)
    freezer.tick(timedelta(hours=24))
    await house.look()
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "holiday_away": False})
    await hass.async_block_till_done()
    await house.look()
    assert house.off() == {house.tv, house.radio} and house.auto.by is None
    _everybody(hass, "home")
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_nothing_starts_while_off_duty_is_paused(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)
    await house.call("pause")
    freezer.tick(timedelta(hours=30))
    await house.look()
    assert house.manager.on_holiday == [] and house.sent == []
    await house.call("resume")
    await house.look()
    assert house.off() == {house.tv, house.radio} and len(house.sent) == 1


async def test_devices_set_by_hand_are_no_holiday(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = await _away_house(hass, freezer)
    await house.call("set", device_id=[house.tv, house.radio])
    freezer.tick(timedelta(hours=30))
    await house.look()
    assert house.auto.by is None and house.sent == []
    assert house.manager.devices[house.tv].reason == "Set by hand"


# ---------------------------------------------------------------------- the calendar


async def _calendar_house(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory | None, **options: Any
) -> tuple[House, Any]:
    # Not for a test with a websocket: its token is of the real today.
    if freezer is not None:
        freezer.move_to("2026-12-22 12:00:00+00:00")
    _everybody(hass, "not_home")
    rota = await _rota(hass)
    house = await House(hass).build(**{"holiday_calendar": ROTA, **options})
    await house.look()
    return house, rota


async def test_it_starts_with_an_event_and_ends_with_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house, rota = await _calendar_house(hass, freezer)
    now = dt_util.now()
    rota.add("Skiing in Austria", now + timedelta(hours=1), now + timedelta(hours=5))
    await house.look()
    assert house.off() == set()
    freezer.tick(timedelta(hours=1))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    assert house.freezer not in house.manager.overrides
    assert house.sent == [
        (
            "Holiday mode started",
            "An event of your holiday calendar began. Devices that are off duty for the holiday: 2. "
            "End it in Off Duty if that is wrong.",
        )
    ]
    assert house.logged("holiday_started") == ["An event of the calendar began"]
    about = house.manager.snapshot()["holiday_auto"]
    assert about["by"] == "calendar" and about["since"] == "2026-12-22T13:00:00+00:00"
    # The name of an event is nobody's business: not in the log, not in what is stored.
    assert "Skiing" not in str(house.manager.log) + str(house.manager._data()["holiday_auto"]) + str(house.sent)
    freezer.tick(timedelta(hours=3, minutes=59))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    freezer.tick(timedelta(minutes=1))
    await house.look()
    assert house.off() == set()
    assert house.sent[-1] == (
        "Holiday mode ended",
        "The event of your holiday calendar is over. Devices that are no longer on holiday: 2. "
        "Their rules decide again.",
    )
    assert house.logged("holiday_ended") == ["The event of the calendar is over"]


async def test_only_events_with_the_word(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house, rota = await _calendar_house(hass, freezer, holiday_word="holiday")
    now = dt_util.now()
    rota.add("Dentist", now - timedelta(hours=1), now + timedelta(hours=5))
    await house.look()
    assert house.off() == set()
    rota.add("Summer HOLIDAY", now - timedelta(hours=1), now + timedelta(hours=2))
    # The calendar still shows the dentist, so nothing says that it changed: it is read again after 5 minutes.
    freezer.tick(timedelta(minutes=5))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    freezer.tick(timedelta(hours=1, minutes=55))
    await house.look()
    assert house.off() == set(), "the dentist is still going on, and is no holiday"


async def test_coming_home_ends_it_and_the_same_event_does_not_start_it_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Rule 3."""
    house, rota = await _calendar_house(hass, freezer)
    now = dt_util.now()
    rota.add("Away", now - timedelta(hours=1), now + timedelta(hours=48))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    _person(hass, "alex", "home")
    await house.look()
    assert house.off() == set(), "at once, also while the event still runs"
    assert house.sent[-1][0] == "Holiday mode ended"
    freezer.tick(timedelta(hours=1))
    await house.look()
    _person(hass, "alex", "not_home")
    await house.look()
    freezer.tick(timedelta(hours=10))
    await house.look()
    assert house.off() == set() and len(house.sent) == 2, "not again for this event"
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    await house.look()
    assert house.off() == set(), "nor after a reload"
    # The next event is another one.
    later = dt_util.now()
    rota.add("Away again", later + timedelta(hours=48), later + timedelta(hours=60))
    freezer.tick(timedelta(hours=49))
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_somebody_still_at_home_when_the_event_begins(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The event began at midnight and the family leaves in the morning: nobody has come home yet."""
    house, rota = await _calendar_house(hass, freezer)
    _everybody(hass, "home")
    now = dt_util.now()
    rota.add("Away", now - timedelta(minutes=1), now + timedelta(hours=48))
    await house.look()
    assert house.off() == {house.tv, house.radio} and not house.auto.left
    freezer.tick(timedelta(hours=2))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    _everybody(hass, "not_home")
    await house.look()
    assert house.auto.left
    _person(hass, "sam", "home")
    await house.look()
    assert house.off() == set()


async def test_ended_by_hand_the_same_event_does_not_start_it_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house, rota = await _calendar_house(hass, freezer)
    now = dt_util.now()
    rota.add("Away", now - timedelta(hours=1), now + timedelta(hours=48))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    await house.call("end_holiday")
    freezer.tick(timedelta(hours=1))
    await house.look()
    assert house.off() == set() and len(house.sent) == 1


async def test_a_holiday_by_hand_is_not_ended_by_the_end_of_an_event(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house, rota = await _calendar_house(hass, freezer)
    now = dt_util.now()
    await house.call("start_holiday", device_id=[house.tv])
    rota.add("Away", now + timedelta(hours=1), now + timedelta(hours=2))
    freezer.tick(timedelta(hours=1, minutes=30))
    await house.look()
    assert house.off() == {house.tv} and house.auto.by is None
    freezer.tick(timedelta(hours=1))
    await house.look()
    assert house.off() == {house.tv} and house.sent == []
    await house.call("end_holiday")
    rota.add("Next", dt_util.now() - timedelta(minutes=1), dt_util.now() + timedelta(hours=2))
    await house.look()
    assert house.off() == {house.tv}, "a new event after it starts one, for the devices of the last holiday"


async def test_a_calendar_that_cannot_be_read(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Rule 4: the last answer stands for a holiday that runs, and starts none after a restart."""
    house, rota = await _calendar_house(hass, freezer)
    now = dt_util.now()
    rota.add("Away", now - timedelta(hours=1), now + timedelta(hours=4))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    rota.fail = True
    # Far past what was read: nothing is known about now.
    freezer.tick(timedelta(hours=30))
    await house.look()
    assert house.manager.calendars.events(ROTA, dt_util.utcnow()) is None
    assert house.off() == {house.tv, house.radio}, "it goes on"
    await house.call("end_holiday")
    # A new manager knows no events, and the calendar still does not answer, while its state says "on".
    rota.add("Next", dt_util.now() - timedelta(minutes=1), dt_util.now() + timedelta(hours=4))
    assert hass.states.get(ROTA).state == "on"
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    await house.look()
    freezer.tick(timedelta(minutes=30))
    await house.look()
    assert house.off() == set() and len(house.sent) == 1, "nothing starts on an answer that is not of now"
    # Ended by hand while the calendar could not be read: the event that was going on then is done.
    rota.fail = False
    freezer.tick(timedelta(minutes=10))
    await house.look()
    assert house.off() == set() and not house.auto.event_next_done
    freezer.tick(timedelta(hours=5))
    rota.add("Later", dt_util.now() - timedelta(minutes=1), dt_util.now() + timedelta(hours=4))
    await house.look()
    assert house.off() == {house.tv, house.radio}


async def test_a_calendar_that_is_unavailable_starts_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Its events were read before, and one of them would be going on now. That is not an answer of now."""
    house, rota = await _calendar_house(hass, freezer)
    now = dt_util.now()
    rota.add("Away", now + timedelta(hours=1), now + timedelta(hours=4))
    await house.look()
    rota.fail = True
    freezer.tick(timedelta(hours=2))
    rota._attr_available = False
    rota.async_write_ha_state()
    await house.look()
    assert hass.states.get(ROTA).state == "unavailable"
    assert house.manager.calendars.events(ROTA, dt_util.utcnow()), "the events from before are still kept"
    assert house.off() == set() and house.sent == []
    rota.fail = False
    rota._attr_available = True
    rota.async_write_ha_state()
    await house.look()
    assert house.off() == {house.tv, house.radio}
    # And a holiday that runs goes on while the calendar is unavailable, also past the end that was read.
    rota._attr_available = False
    rota.async_write_ha_state()
    freezer.tick(timedelta(hours=3))
    await house.look()
    assert house.off() == {house.tv, house.radio}
    rota._attr_available = True
    rota.async_write_ha_state()
    await house.look()
    assert house.off() == set()


async def test_after_the_event_the_holiday_goes_on_when_everybody_is_still_away(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    house, rota = await _calendar_house(hass, freezer, **AWAY)
    now = dt_util.now()
    rota.add("Away", now + timedelta(hours=1), now + timedelta(hours=30))
    freezer.tick(timedelta(hours=2))
    await house.look()
    assert house.auto.by == "calendar"
    freezer.tick(timedelta(hours=29))
    await house.look()
    assert house.off() == {house.tv, house.radio} and house.auto.by == "away" and len(house.sent) == 1
    assert house.logged("holiday_started")[-1] == "Everybody is still away"
    _person(hass, "alex", "home")
    await house.look()
    assert house.off() == set()


async def test_home_during_an_event_ends_one_that_absence_started(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Both ways to start are on. Coming home ends it, and the event that runs does not start another."""
    house, rota = await _calendar_house(hass, freezer, **AWAY)
    freezer.tick(timedelta(hours=24))
    await house.look()
    assert house.auto.by == "away"
    now = dt_util.now()
    rota.add("Away", now - timedelta(hours=1), now + timedelta(hours=48))
    await house.look()
    _person(hass, "alex", "home")
    await house.look()
    freezer.tick(timedelta(minutes=10))
    await house.look()
    assert house.off() == set() and len(house.sent) == 2


# ---------------------------------------------------------------------- settings


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_the_settings_are_checked(hass: HomeAssistant, hass_ws_client: Any) -> None:
    house, _rota_ = await _calendar_house(hass, None, holiday_calendar="")
    client = await hass_ws_client(hass)
    base = {"boot_delay": 0, "missing_minutes": 5}
    for wrong in (
        {"holiday_hours": 0},
        {"holiday_hours": 0.5},
        {"holiday_hours": 721},
        {"holiday_hours": "soon"},
        {"holiday_away": "perhaps"},
        {"holiday_persons": ["light.alex"]},
        {"holiday_persons": ["person.alex", "person.alex"]},
        {"holiday_persons": [f"person.p{n}" for n in range(51)]},
        {"holiday_calendar": "switch.plug"},
        {"holiday_word": "x" * 101},
        {"holiday_devices": "all"},
    ):
        answer = await _call(client, "settings", **base, **wrong)
        assert not answer["success"] and answer["error"]["code"] == "invalid_format", wrong
    answer = await _call(client, "settings", **base, holiday_calendar="calendar.nowhere")
    assert answer["error"]["code"] == "holiday_calendar_gone"
    answer = await _call(client, "settings", **base, holiday_persons=["person.alex", "person.nobody"])
    assert answer["error"]["code"] == "holiday_person_gone"
    own = er.async_get(hass).async_get_entity_id("calendar", "off_duty", f"{house.od.entry_id}_calendar")
    answer = await _call(client, "settings", **base, holiday_calendar=own)
    assert answer["error"]["code"] == "holiday_calendar_own"
    assert "holiday_away" not in house.od.options

    good = {
        "holiday_away": True,
        "holiday_hours": 36,
        "holiday_persons": ["person.alex"],
        "holiday_calendar": ROTA,
        "holiday_word": "holiday",
        "holiday_end_home": False,
        "holiday_devices": [house.radio, house.freezer, "gone"],
    }
    answer = await _call(client, "settings", **base, **good)
    assert answer["success"]
    await hass.async_block_till_done()
    assert house.manager.snapshot()["holiday_auto"] == {
        "away": True,
        "hours": 36.0,
        "persons": ["person.alex"],
        "calendar": ROTA,
        "word": "holiday",
        "end_home": False,
        "near": 0.0,
        "by": None,
        "since": None,
    }
    assert "holiday_devices" not in house.od.options
    assert house.manager.holiday_devices == [house.radio], "kept over the reload, never one that must stay on"
    assert house.off() == set(), "saving starts nothing"
    assert house.manager._word_calendars == {ROTA}


async def test_a_file_of_rules_carries_no_names_of_this_house(hass: HomeAssistant, hass_ws_client: Any) -> None:
    house, _rota_ = await _calendar_house(
        hass, None, **AWAY, holiday_hours=36, holiday_persons=["person.alex"], holiday_word="holiday"
    )
    client = await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    settings = file["settings"]
    assert settings["holiday_hours"] == 36
    assert not {"holiday_away", "holiday_calendar", "holiday_persons", "holiday_word", "notify"} & set(settings)
    assert house.od.options["holiday_calendar"] == ROTA
    # What a file would change is shown before anything is saved.
    wanted = {**file, "settings": {"holiday_hours": 48, "holiday_end_home": False}}
    hass.config_entries.async_update_entry(house.od, options={"devices": house.od.options["devices"]})
    await hass.async_block_till_done()
    shown = (await _call(client, "import/check", text=json.dumps(wanted)))["result"]["settings"]
    assert shown == [
        {"key": "holiday_end_home", "old": True, "new": False},
        {"key": "holiday_hours", "old": 24, "new": 48},
    ]
    # And a file that turns it on, or names a calendar or persons, is not one Off Duty wrote: turning it on unloads a house.
    for key, value in (
        ("holiday_away", True),
        ("holiday_calendar", ROTA),
        ("holiday_persons", ["person.alex"]),
        ("holiday_word", "x"),
    ):
        answer = await _call(client, "import/check", text=json.dumps({**file, "settings": {key: value}}))
        assert not answer["success"], key


async def test_a_calendar_or_person_that_gets_another_id_is_followed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-22 12:00:00+00:00")
    registry = er.async_get(hass)
    calendar = registry.async_get_or_create("calendar", "rota", "one", suggested_object_id="holidays")
    person = registry.async_get_or_create("person", "person", "alex", suggested_object_id="alex")
    hass.states.async_set(calendar.entity_id, "off")
    _person(hass, "alex", "home")
    house = await House(hass).build(
        holiday_calendar=calendar.entity_id, holiday_persons=[person.entity_id, "person.sam"]
    )
    registry.async_update_entity(calendar.entity_id, new_entity_id="calendar.trips")
    registry.async_update_entity(person.entity_id, new_entity_id="person.alexander")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()
    assert house.od.options["holiday_calendar"] == "calendar.trips"
    assert house.od.options["holiday_persons"] == ["person.alexander", "person.sam"]
