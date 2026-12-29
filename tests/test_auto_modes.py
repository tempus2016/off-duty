"""Modes that start and end by themselves: a second home while nobody is there, or during a calendar (auto_modes.py)."""

from __future__ import annotations

import json
import logging
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import modes
from custom_components.off_duty.auto_modes import MODE_ZONE_GONE
from custom_components.off_duty.by_itself import nobody_there
from custom_components.off_duty.const import STORAGE_KEY
from custom_components.off_duty.dependencies import gather
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.websocket import _REFUSED

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_calendar import ROTA, _rota, settle
from .test_calendar import remove_the_calendars as remove_the_calendars  # the fixture, for this file too
from .test_readers import _call

PHONE = "notify.mobile_app_pixel"
MANUAL = {"rule": "manual"}
COTTAGE, SWITCH = "zone.cottage", "switch.off_duty_mode_seaside"
AWAY = {"away": True, "hours": 24, "zone": COTTAGE}


def zone(hass: HomeAssistant, name: str = "Cottage", entity_id: str = COTTAGE) -> None:
    hass.states.async_set(entity_id, "0", {"friendly_name": name, "latitude": 57.1, "longitude": -4.7, "radius": 100})


def person(hass: HomeAssistant, name: str, state: str, *zones: str, by: str = "gps") -> None:
    phone = f"device_tracker.{name}_phone"
    hass.states.async_set(phone, state, {"source_type": by})
    more = {"device_trackers": [phone], "source": phone, "in_zones": list(zones)}
    hass.states.async_set(f"person.{name}", state, {"friendly_name": name.title(), **more})


class Cottage:
    """A heater and a radio in a cottage, and a pump there that must stay on. Alex and Sam live somewhere else."""

    async def build(self, hass: HomeAssistant, auto: dict[str, Any], does: str = "off_duty", **options: Any) -> Cottage:
        self.hass, self.sent = hass, []

        async def record(call: ServiceCall) -> None:
            self.sent.append((call.data["title"], call.data["message"]))

        hass.services.async_register("notify", "mobile_app_pixel", record)
        install_fake(hass)
        self.entry = await add_fake_entry(hass, ["heater"])
        await add_fake_entry(hass, ["radio"])
        await add_fake_entry(hass, ["pump"])
        self.heater, self.radio, self.pump = (device_id(hass, key) for key in ("heater", "radio", "pump"))
        rules = {self.heater: MANUAL, self.radio: MANUAL, self.pump: {"rule": "must_stay_on"}}
        mode = {"id": "sea", "name": "Seaside", "icon": "mdi:home", "does": does, "devices": [self.heater, self.pump]}
        made = {"modes": [{**mode, "auto": auto}], "notify": [PHONE], "boot_delay": 0, "not_back_minutes": 0}
        self.od = await add_off_duty(hass, rules, **{**made, **options})
        await self.look()
        return self

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def auto(self) -> Any:
        return self.manager.auto_modes.all["sea"]

    @property
    def on(self) -> bool:
        assert (self.hass.states.get(SWITCH).state == "on") == ("sea" in self.manager.modes.on)
        assert not self.manager.devices[self.radio].off_duty and not self.manager.devices[self.pump].off_duty
        return self.hass.states.get(SWITCH).state == "on"

    async def look(self) -> None:
        await settle(self.hass, self.od)

    async def pass_(self, clock: FrozenDateTimeFactory, **time: float) -> None:
        clock.tick(timedelta(**time))
        await self.look()

    async def turn(self, on: bool) -> None:
        service = "turn_on" if on else "turn_off"
        await self.hass.services.async_call("switch", service, {"entity_id": SWITCH}, blocking=True)
        await self.hass.async_block_till_done()

    def lines(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.manager.log if line["action"].startswith("mode_")]


@pytest.fixture(autouse=True)
def somewhere(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-22 12:00:00.5+00:00")
    zone(hass)
    zone(hass, "Home", "zone.home")
    person(hass, "alex", "home", "zone.home")
    person(hass, "sam", "not_home")


# ---------------------------------------------------------------------- when it starts and ends


async def test_a_second_home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Off duty while nobody is there, wherever they are, and on duty as soon as the first one arrives."""
    cottage = await Cottage().build(hass, AWAY)
    assert not cottage.on
    await cottage.pass_(freezer, hours=23, minutes=59)
    assert not cottage.on and cottage.sent == []
    await cottage.pass_(freezer, minutes=1)
    assert cottage.on and cottage.manager.devices[cottage.heater].off_duty
    assert cottage.entry.state is ConfigEntryState.NOT_LOADED
    # At home or on the road makes no difference to the cottage.
    person(hass, "alex", "not_home")
    person(hass, "sam", "home", "zone.home")
    await cottage.look()
    assert cottage.on
    person(hass, "sam", "Cottage", COTTAGE)
    await cottage.look()
    assert not cottage.on and not cottage.manager.devices[cottage.heater].off_duty
    assert cottage.entry.state is ConfigEntryState.LOADED
    assert cottage.lines() == [("mode_started", "Seaside"), ("mode_ended", "Seaside")]
    wrong = "Turn it off in Off Duty if that is wrong."
    assert cottage.sent == [
        ("Mode started: Seaside", f"It started by itself. Devices in this mode: 1. {wrong}"),
        ("Mode ended: Seaside", "It ended by itself. Devices in this mode: 1. Their rules decide again."),
    ]


async def test_it_can_be_quiet_and_can_wait_for_the_switch(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1, "tell": False, "end_home": False})
    await cottage.pass_(freezer, hours=1)
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    assert cottage.on and cottage.sent == []
    await cottage.turn(False)
    assert not cottage.on


async def test_what_somebody_turned_on_is_theirs(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1})
    await cottage.turn(True)
    await cottage.pass_(freezer, hours=2)
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    assert cottage.on and cottage.auto.by is None and cottage.sent == []


async def test_turned_off_it_waits_for_the_next_absence(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1})
    await cottage.pass_(freezer, hours=1)
    assert cottage.on
    await cottage.turn(False)
    await cottage.pass_(freezer, hours=9)
    assert not cottage.on
    # Also after a reload.
    await hass.config_entries.async_reload(cottage.od.entry_id)
    await cottage.pass_(freezer, hours=9)
    assert not cottage.on
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    person(hass, "alex", "home", "zone.home")
    await cottage.look()
    await cottage.pass_(freezer, minutes=59)
    assert not cottage.on
    await cottage.pass_(freezer, minutes=1)
    assert cottage.on


async def test_it_can_keep_devices_on_duty_during_events(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    rota = await _rota(hass)
    now = dt_util.now()
    rota.add("Dentist", now + timedelta(hours=1), now + timedelta(hours=2))
    rota.add("Visit of Robin", now + timedelta(hours=3), now + timedelta(hours=5))
    cottage = await Cottage().build(hass, {"calendar": ROTA, "word": "visit"}, "on_duty")
    await cottage.manager.async_set([cottage.heater], None, False)
    await cottage.pass_(freezer, hours=1, minutes=30)
    assert not cottage.on
    await cottage.pass_(freezer, hours=2)
    # By hand goes before a mode.
    assert cottage.on and cottage.manager.devices[cottage.heater].off_duty
    # Ended by hand: not again for this event.
    await cottage.turn(False)
    await cottage.look()
    assert not cottage.on
    rota.add("Visit of Kim", now + timedelta(hours=6), now + timedelta(hours=7))
    await cottage.pass_(freezer, hours=3)
    assert cottage.on
    await cottage.pass_(freezer, minutes=30)
    assert not cottage.on
    assert "Robin" not in str(cottage.manager.log) + str(cottage.manager._data()) + str(cottage.sent)


async def test_a_calendar_that_cannot_be_read_ends_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    rota = await _rota(hass)
    now = dt_util.now()
    rota.add("Closed", now - timedelta(hours=1), now + timedelta(hours=1))
    cottage = await Cottage().build(hass, {"calendar": ROTA})
    assert cottage.on
    rota._attr_available = False
    rota.async_write_ha_state()
    await cottage.pass_(freezer, hours=2)
    assert hass.states.get(ROTA).state == "unavailable"
    assert cottage.on
    hass.states.async_remove(ROTA)
    await cottage.look()
    assert cottage.on


@pytest.mark.parametrize("gone", ["removed", "unavailable", "person"])
async def test_what_is_gone_starts_nothing_and_ends_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, gone: str
) -> None:
    def go() -> None:
        if gone == "removed":
            hass.states.async_remove(COTTAGE)
        elif gone == "unavailable":
            hass.states.async_set(COTTAGE, "unavailable")
        else:
            hass.states.async_remove("person.alex")

    go()
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1, "persons": ["person.alex"]})
    await cottage.pass_(freezer, hours=9)
    assert not cottage.on
    zone(hass)
    person(hass, "alex", "home", "zone.home")
    await cottage.look()
    await cottage.pass_(freezer, hours=1)
    assert cottage.on
    go()
    if gone != "person":
        person(hass, "alex", "Cottage", COTTAGE)
    await cottage.pass_(freezer, hours=9)
    assert cottage.on


async def test_nothing_starts_during_a_pause(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1})
    await cottage.manager.async_pause()
    await cottage.pass_(freezer, hours=3)
    assert not cottage.on
    await cottage.manager.async_resume()
    await cottage.look()
    assert cottage.on


async def test_a_mode_without_devices_does_not_start(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1})
    hass.config_entries.async_update_entry(
        cottage.od, options={**cottage.od.options, "devices": {cottage.radio: MANUAL, cottage.pump: MANUAL}}
    )
    await hass.async_block_till_done()
    cottage.manager.watched  # noqa: B018 - loaded again
    hass.config_entries.async_update_entry(
        cottage.od,
        options={**cottage.od.options, "devices": {cottage.radio: MANUAL, cottage.pump: {"rule": "must_stay_on"}}},
    )
    await hass.async_block_till_done()
    await cottage.pass_(freezer, hours=3)
    assert not cottage.on and cottage.sent == []


async def test_another_zone_is_another_absence(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    zone(hass, "Workshop", "zone.workshop")
    cottage = await Cottage().build(hass, {**AWAY, "hours": 2})
    await cottage.pass_(freezer, hours=1, minutes=30)
    changed = [{**cottage.od.options["modes"][0], "auto": {**AWAY, "hours": 2, "zone": "zone.workshop"}}]
    hass.config_entries.async_update_entry(cottage.od, options={**cottage.od.options, "modes": changed})
    await hass.async_block_till_done()
    await cottage.pass_(freezer, hours=1)
    assert not cottage.on
    await cottage.pass_(freezer, hours=1)
    assert cottage.on


async def test_holiday_mode_beside_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """One counts from home and the other from the cottage, and neither ends the other."""
    person(hass, "alex", "not_home")
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1}, holiday_away=True, holiday_hours=2)
    await cottage.pass_(freezer, hours=1)
    assert cottage.hass.states.get(SWITCH).state == "on" and not cottage.manager.on_holiday
    await cottage.pass_(freezer, hours=1)
    assert set(cottage.manager.on_holiday) == {cottage.heater, cottage.radio}
    person(hass, "alex", "home", "zone.home")
    await cottage.look()
    assert not cottage.manager.on_holiday and cottage.on


# ---------------------------------------------------------------------- where somebody is


@pytest.mark.parametrize(
    ("state", "zones", "by", "away"),
    [
        ("Cottage", [COTTAGE], "gps", False),
        # The smallest zone gives the state: a shed on the land of the cottage.
        ("Shed", ["zone.shed", COTTAGE], "gps", False),
        # From an integration that only gives the name.
        ("Cottage", [], "gps", False),
        # The id the zone had before.
        ("Cottage", ["zone.before"], "gps", False),
        # A namesake is another place.
        ("Cottage", ["zone.other"], "gps", True),
        ("not_home", [], "gps", True),
        ("home", ["zone.home"], "gps", True),
        ("home", [], "router", True),
        # A router only knows that they are not at home.
        ("not_home", [], "router", None),
        ("unknown", [], "gps", None),
        ("unavailable", [], "gps", None),
    ],
)
def test_who_is_there(hass: HomeAssistant, state: str, zones: list[str], by: str, away: bool | None) -> None:
    for name, entity_id in (("Shed", "zone.shed"), ("Cottage", "zone.other"), ("Home", "zone.home")):
        zone(hass, name, entity_id)
    person(hass, "alex", state, *zones, by=by)
    assert nobody_there(hass, [hass.states.get("person.alex")], COTTAGE) is away
    # One who is there is enough, whatever is known about the others.
    person(hass, "sam", "Cottage", COTTAGE)
    assert nobody_there(hass, [hass.states.get("person.alex"), hass.states.get("person.sam")], COTTAGE) is False


def test_home_is_what_the_state_says(hass: HomeAssistant) -> None:
    hass.states.async_remove("zone.home")
    assert nobody_there(hass, [hass.states.get("person.alex")], "zone.home") is False
    person(hass, "alex", "Cottage", COTTAGE)
    assert nobody_there(hass, [hass.states.get("person.alex")], "zone.home") is True
    assert nobody_there(hass, [None], "zone.home") is None and nobody_there(hass, [], COTTAGE) is None


# ---------------------------------------------------------------------- what is kept


async def test_the_hours_and_who_started_it_outlive_a_restart(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    cottage = await Cottage().build(hass, {**AWAY, "hours": 4})
    for _ in range(2):
        await cottage.pass_(freezer, hours=2)
        assert await hass.config_entries.async_unload(cottage.od.entry_id)
        await hass.async_block_till_done()
        assert list(hass_storage[STORAGE_KEY]["data"]["modes_auto"]) == ["sea"]
        assert await hass.config_entries.async_setup(cottage.od.entry_id)
        await hass.async_block_till_done()
        await cottage.look()
    assert cottage.on and cottage.auto.by == "away" and len(cottage.sent) == 1
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    assert not cottage.on


async def test_a_store_with_anything_in_it(hass: HomeAssistant) -> None:
    cottage = await Cottage().build(hass, AWAY)
    for stored in (None, [], "x", {"sea": 5}, {"other": {}}, {"sea": {"by": "me", "events_done": 5, "away_who": "x"}}):
        cottage.manager.auto_modes.restore(stored)
        assert cottage.auto.by is None


@pytest.mark.parametrize(
    "auto", [None, 5, {"hours": 0}, {"persons": ["light.x"]}, {"zone": "x"}, {"calendar": "sun.sun"}, {"other": 1}]
)
def test_a_mode_whose_way_to_start_is_broken_keeps_its_switch(auto: Any) -> None:
    mode = {"id": "a", "name": "A", "does": "off_duty", "devices": ["tv"], "auto": auto}
    (found,) = modes.saved({"modes": [mode]})
    assert found["id"] == "a" and "auto" not in found


def test_no_mode_shows_where_somebody_is_in_a_text() -> None:
    auto = {"away": True, "persons": ["person.alex"], "calendar": "calendar.private"}
    (mode,) = modes.Modes(
        {"modes": [{"id": "a", "name": "A", "does": "off_duty", "devices": ["tv"], "auto": auto}]}
    ).all
    assert mode.auto and "alex" not in repr(mode) and "private" not in repr(mode)


async def test_an_entity_with_another_id_is_followed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    registry = er.async_get(hass)
    # An entity that is there already would give the one in the registry another id.
    for entity_id in (COTTAGE, "person.alex"):
        hass.states.async_remove(entity_id)
    found = {
        domain: registry.async_get_or_create(domain, "test", name, suggested_object_id=name).entity_id
        for domain, name in (("zone", "cottage"), ("person", "alex"), ("calendar", "rota"))
    }
    hass.states.async_set("calendar.rota", "off")
    zone(hass)
    person(hass, "alex", "home", "zone.home")
    auto = {**AWAY, "hours": 3, "persons": ["person.alex"], "calendar": "calendar.rota"}
    cottage = await Cottage().build(hass, auto)
    since = cottage.auto.away_since
    await cottage.pass_(freezer, hours=2)
    for old in found.values():
        registry.async_update_entity(old, new_entity_id=f"{old}_new")
    zone(hass, entity_id=f"{COTTAGE}_new")
    person(hass, "alex_new", "home", "zone.home")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()
    now = cottage.od.options["modes"][0]["auto"]
    assert (now["zone"], now["persons"], now["calendar"]) == (
        "zone.cottage_new", ["person.alex_new"], "calendar.rota_new",
    )  # fmt: skip
    # It is the same person and the same zone: the hours go on.
    assert cottage.auto.away_since == since
    await cottage.pass_(freezer, hours=1)
    assert cottage.on


async def test_what_tells_that_somebody_is_there_stays_loaded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Without the integration of the phone nobody would be seen to arrive, and the mode would never end."""
    hass.states.async_remove("device_tracker.alex_phone")
    tracker = er.async_get(hass).async_get_or_create("device_tracker", "test", "x", suggested_object_id="alex_phone")
    person(hass, "alex", "home", "zone.home")
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1})
    er.async_get(hass).async_update_entity(tracker.entity_id, config_entry_id=cottage.entry.entry_id)
    await cottage.pass_(freezer, hours=1)
    heater = cottage.manager.devices[cottage.heater]
    assert cottage.on and heater.off_duty and cottage.entry.state is ConfigEntryState.LOADED
    assert heater.note == "Kept loaded because a rule reads it: marked only"


async def test_do_not_disturb(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("UTC")
    night = {"do_not_disturb": True, "do_not_disturb_from": "12:30", "do_not_disturb_to": "18:00"}
    cottage = await Cottage().build(hass, {**AWAY, "hours": 1}, **night)
    await cottage.pass_(freezer, hours=1)
    assert cottage.on and cottage.sent == [] and cottage.manager.alerts.modes_held == {"sea": True}
    # Over before anybody heard of it: nothing to tell.
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    assert not cottage.on and cottage.manager.alerts.modes_held == {}
    person(hass, "alex", "home", "zone.home")
    await cottage.look()
    await cottage.pass_(freezer, hours=1)
    assert cottage.on
    await hass.config_entries.async_reload(cottage.od.entry_id)
    await hass.async_block_till_done()
    await cottage.pass_(freezer, hours=4)
    assert cottage.sent == [("Off Duty: what waited until now", "Mode started: Seaside")]


# ---------------------------------------------------------------------- the panel


async def _save(cottage: Cottage, client: Any, **about: Any) -> dict[str, Any]:
    mode = {"mode": "sea", "name": "Seaside", "icon": "mdi:home", "does": "off_duty", "devices": [cottage.heater]}
    answer = await _call(client, "mode/save", **{**mode, **about})
    await cottage.hass.async_block_till_done()
    return answer


async def test_saving_it(hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory) -> None:
    cottage, client = await Cottage().build(hass, {**AWAY, "hours": 1}), await hass_ws_client(hass)
    await cottage.pass_(freezer, hours=1)
    # Without the key it stays as it is, and so does who started it.
    assert (await _save(cottage, client, name="Sea"))["success"]
    await cottage.look()
    assert cottage.auto.by == "away" and cottage.od.options["modes"][0]["auto"]["zone"] == COTTAGE
    (shown,) = cottage.manager.snapshot()["modes"]
    assert shown["auto"] == {
        "away": True, "hours": 1.0, "persons": [], "zone": COTTAGE, "calendar": "", "word": "", "end_home": True,
        "tell": True, "by": "away", "since": "2026-12-22T12:00:00.500000+00:00",
    }  # fmt: skip
    # Turned off while it runs: it stays on, and is from then on as if somebody had turned it on.
    for nothing in (None, {}, {"persons": ["person.alex"], "word": "x"}):
        assert (await _save(cottage, client, auto=nothing))["success"]
        assert "auto" not in cottage.od.options["modes"][0]
        assert "auto" not in cottage.manager.snapshot()["modes"][0]
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    assert "sea" in cottage.manager.modes.on


async def test_what_is_refused(hass: HomeAssistant, hass_ws_client: Any) -> None:
    cottage, client = await Cottage().build(hass, AWAY), await hass_ws_client(hass)
    for auto, why in (
        ({"away": True, "zone": "zone.gone"}, MODE_ZONE_GONE),
        ({"away": True, "persons": ["person.gone"]}, "holiday_person_gone"),
        ({"calendar": "calendar.gone"}, "holiday_calendar_gone"),
        ({"calendar": "calendar.off_duty"}, "holiday_calendar_own"),
    ):
        error = (await _save(cottage, client, auto=auto))["error"]
        assert error["code"] == why and error["message"] == _REFUSED[why]
    for wrong in (
        {"hours": 0}, {"hours": 721}, {"hours": "x"}, {"persons": ["light.x"]}, {"persons": ["person.a"] * 51},
        {"persons": ["person.a", "person.a"]}, {"zone": ""}, {"zone": "sun.sun"}, {"calendar": "sun.sun"},
        {"word": "x" * 101}, {"away": 1}, {"tell": "yes"}, {"by": "away"}, [], "x",
    ):  # fmt: skip
        assert (await _save(cottage, client, auto=wrong))["error"]["code"] == "invalid_format", wrong
    assert cottage.od.options["modes"][0]["auto"] == AWAY


async def test_deleted_and_undone_it_is_still_not_theirs(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    cottage, client = await Cottage().build(hass, {**AWAY, "hours": 1}), await hass_ws_client(hass)
    await cottage.pass_(freezer, hours=1)
    answer = await _call(client, "mode/remove", mode="sea")
    await hass.async_block_till_done()
    assert cottage.manager.auto_modes.all == {}
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["success"]
    await hass.async_block_till_done()
    await cottage.look()
    assert cottage.on and cottage.auto.by == "away"
    person(hass, "alex", "Cottage", COTTAGE)
    await cottage.look()
    assert not cottage.on


async def test_what_the_modes_need(hass: HomeAssistant) -> None:
    hass.states.async_set("calendar.rota", "off")
    cottage = await Cottage().build(hass, {**AWAY, "calendar": "calendar.rota"})
    needed = {
        (thing["id"], use["for"], use["id"], use["use"])
        for thing in gather(hass, cottage.manager)["things"]
        for use in thing["uses"]
        if use["for"] == "mode"
    }
    assert needed == {
        (COTTAGE, "mode", "sea", "zone"),
        ("person.alex", "mode", "sea", "persons"),
        ("person.sam", "mode", "sea", "persons"),
        ("calendar.rota", "mode", "sea", "calendar"),
    }


# ---------------------------------------------------------------------- a file, and who sees what


async def test_a_file_only_says_that_it_starts_by_itself(hass: HomeAssistant, hass_ws_client: Any) -> None:
    hass.states.async_set("calendar.private", "off")
    auto = {**AWAY, "persons": ["person.alex"], "calendar": "calendar.private", "word": "secretword"}
    cottage, client = await Cottage().build(hass, auto), await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    text = json.dumps(file)
    assert file["modes"][0]["by_itself"] is True and "auto" not in file["modes"][0]
    assert not any(word in text for word in ("alex", "private", "secretword", "cottage"))

    async def look() -> dict[str, Any]:
        found = (await _call(client, "import/check", text=text))["result"]["items"]
        return next(item for item in found if item["kind"] == "mode")

    assert (await look())["status"] == "same"
    # Replaced here: it keeps the way it starts here.
    other = [{**cottage.od.options["modes"][0], "does": "on_duty"}]
    hass.config_entries.async_update_entry(cottage.od, options={**cottage.od.options, "modes": other})
    await hass.async_block_till_done()
    item = await look()
    assert item["status"] == "replace" and "by_hand" not in item["mode"]
    assert (await _call(client, "import/apply", text=text, modes=[0]))["success"]
    await hass.async_block_till_done()
    now = cottage.od.options["modes"][0]
    assert now["does"] == "off_duty" and now["auto"]["zone"] == COTTAGE and now["auto"]["word"] == "secretword"
    # New here: that it does not start by itself is said.
    hass.config_entries.async_update_entry(cottage.od, options={**cottage.od.options, "modes": []})
    await hass.async_block_till_done()
    assert (await look())["mode"]["by_hand"] is True
    assert (await _call(client, "import/apply", text=text, modes=[0]))["success"]
    await hass.async_block_till_done()
    assert "auto" not in cottage.od.options["modes"][0]


async def test_who_is_where_gets_nowhere(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    """Nothing but the panel of an administrator says why it is on. A new output of Off Duty belongs in `found`."""
    caplog.set_level(logging.INFO, logger="custom_components.off_duty")
    zone(hass, "Privateplace", "zone.privateplace")
    hass.states.async_set("calendar.privaterota", "off")
    events: list[Any] = []
    hass.bus.async_listen("*", lambda event: events.append(event) if event.event_type.startswith("off_duty") else None)
    auto = {**AWAY, "hours": 1, "zone": "zone.privateplace", "persons": ["person.alex"]}
    more = {"calendar": "calendar.privaterota", "word": "privateword"}
    cottage = await Cottage().build(hass, {**auto, **more}, show_reason=True)
    for state in ("home", "Privateplace"):
        await cottage.pass_(freezer, hours=1)
        diagnostics = await async_get_config_entry_diagnostics(hass, cottage.od)
        found = [
            dict(hass.states.get(SWITCH).attributes),
            [dict(state.attributes) for state in hass.states.async_all() if "off_duty" in state.entity_id],
            [event.data for event in events],
            cottage.manager.log,
            cottage.sent,
            cottage.entry.title,
            diagnostics,
            [record.getMessage() for record in caplog.records if record.name.startswith("custom_components.off_duty")],
        ]
        text = json.dumps(found, default=str).casefold()
        for private in ("alex", "privateplace", "privaterota", "privateword", '"by": "away"', "everybody"):
            assert private not in text, private
        person(hass, "alex", state, "zone.privateplace" if state != "home" else "zone.home")
    settings = diagnostics["settings"]["modes"][0]["auto"]
    assert settings == {
        "away": True, "hours": 1.0, "persons": 1, "other_zone": True, "calendar": True, "word": True,
        "end_home": True, "tell": True,
    }  # fmt: skip
    assert diagnostics["modes_by_themselves"] == {"on": 1, "done": 1}
    assert len(cottage.sent) == 1 and cottage.lines() == [("mode_started", "Seaside")]
