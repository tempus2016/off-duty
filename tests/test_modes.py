"""Modes: named switches that have devices off duty, or keep them on duty, whatever their rules say (modes.py)."""

from __future__ import annotations

import importlib
import json
import subprocess
import sys
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.off_duty import api, modes
from custom_components.off_duty.coming import NEVER, Device
from custom_components.off_duty.const import STORAGE_KEY, UNDO_GONE
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.modes import MAX_MODES, MAX_NAME, MODE_NAME, MODE_NO_DEVICES, MODE_TOO_MANY
from custom_components.off_duty.silence import silent_devices
from custom_components.off_duty.websocket import _REFUSED

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_coming import told
from .test_readers import _call, _connect, _user
from .test_start_early import NIGHT
from .test_what_if import MANUAL, said, utc

PLUG = {"rule": "plug_off", "entity": "switch.plug"}
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
CLOSED, GUESTS = "switch.off_duty_mode_workshop_closed", "switch.off_duty_mode_guests"


class Home:
    """A TV and a radio with a rule for their plug, and a freezer that must stay on. The plug is on."""

    async def build(self, hass: HomeAssistant, rule: dict | None = None, **options: Any) -> Home:
        self.hass = hass
        install_fake(hass)
        hass.states.async_set("switch.plug", "on")
        self.tv_entry = await add_fake_entry(hass, ["lounge_tv"])
        await add_fake_entry(hass, ["radio"])
        await add_fake_entry(hass, ["freezer"])
        self.tv, self.radio, self.freezer = (device_id(hass, key) for key in ("lounge_tv", "radio", "freezer"))
        rules = {self.tv: rule or PLUG, self.radio: PLUG, self.freezer: {"rule": "must_stay_on"}}
        both = [self.tv, self.freezer]
        found = [
            {"id": "closed", "name": "Workshop closed", "icon": "mdi:hammer", "does": "off_duty", "devices": both},
            {"id": "guests", "name": "Guests", "icon": "mdi:sofa", "does": "on_duty", "devices": both},
        ]
        self.od = await add_off_duty(hass, rules, **{"modes": found, **options})
        await self.look()
        return self

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def state(self) -> Any:
        return self.manager.devices[self.tv]

    @property
    def off(self) -> bool:
        assert (self.tv_entry.state is NOT_LOADED) or not self.state.off_duty
        return self.state.off_duty

    async def look(self) -> None:
        await evaluate(self.hass, self.od)

    async def turn(self, switch: str, on: bool = True) -> None:
        service = "turn_on" if on else "turn_off"
        await self.hass.services.async_call("switch", service, {"entity_id": switch}, blocking=True)
        await self.hass.async_block_till_done()

    async def plug(self, state: str) -> None:
        self.hass.states.async_set("switch.plug", state)
        await self.look()

    def lines(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.manager.log]


@pytest.fixture
async def home(hass: HomeAssistant) -> Home:
    return await Home().build(hass)


# ---------------------------------------------------------------------- what a mode does


async def test_a_mode_has_its_devices_off_duty_until_it_is_off(home: Home) -> None:
    assert not home.off
    await home.turn(CLOSED)
    assert home.off and home.state.reason == "The mode Workshop closed is on"
    assert not home.manager.devices[home.radio].off_duty
    # Must stay on, whatever the options of the mode say.
    freezer = home.manager.devices[home.freezer]
    assert not freezer.off_duty and not freezer.maintenance
    assert home.hass.states.get(CLOSED).attributes["devices"] == [home.tv]
    assert api.why(home.hass, home.tv) == "mode" and silent_devices(home.manager) == [home.tv]
    # It is not by hand: that switch stays off, and *Back to its rule* has nothing to do with it.
    assert home.hass.states.get("switch.off_duty_lounge_tv_manual").state == "off"
    await home.manager.async_clear([home.tv])
    assert home.off
    await home.turn(CLOSED, False)
    assert not home.off
    assert ("mode_on", "Workshop closed") in home.lines() and ("mode_off", "Workshop closed") in home.lines()
    assert ("on_duty", "Its mode is off") in home.lines()


async def test_a_mode_keeps_its_devices_on_duty(home: Home) -> None:
    await home.plug("off")
    assert home.off
    await home.turn(GUESTS)
    assert not home.off and home.manager.devices[home.radio].off_duty
    assert ("on_duty", "The mode Guests is on") in home.lines()
    # Its rule decides again at once, without its wait: it held all the time.
    await home.turn(GUESTS, False)
    assert home.off and home.state.reason == "Its plug is off (switch.plug)"


async def test_its_rule_does_not_wait_again_after_a_mode(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    home = await Home().build(hass, {**PLUG, "wait": 10})
    await home.turn(GUESTS)
    await home.plug("off")
    freezer.tick(timedelta(minutes=11))
    await home.look()
    assert not home.off and home.state.waiting_until is None
    await home.turn(GUESTS, False)
    assert home.off
    # A mode does not wait either, and a wait that is not over goes on after it.
    await home.plug("on")
    freezer.tick(timedelta(minutes=2))
    await home.look()
    assert home.tv_entry.state is LOADED
    await home.plug("off")
    assert not home.off and home.state.waiting_until
    await home.turn(CLOSED)
    assert home.off
    freezer.tick(timedelta(minutes=2))
    await home.turn(CLOSED, False)
    assert home.off and home.state.reason == "Its plug is off (switch.plug)"


async def test_on_duty_wins_when_two_disagree(home: Home) -> None:
    await home.turn(CLOSED)
    assert home.off
    await home.turn(GUESTS)
    assert not home.off
    await home.turn(CLOSED, False)
    assert not home.off
    await home.turn(CLOSED)
    await home.turn(GUESTS, False)
    assert home.off


async def test_what_was_set_by_hand_and_a_holiday_go_first(home: Home) -> None:
    await home.turn(GUESTS)
    await home.manager.async_set([home.tv], None, False)
    assert home.off and home.state.reason == "Set by hand"
    await home.manager.async_clear([home.tv])
    assert not home.off
    await home.manager.async_start_holiday([home.tv], date.today() + timedelta(days=3))
    assert home.off and home.state.reason.startswith("On holiday")
    await home.manager.async_end_holiday()
    assert not home.off
    # A mode takes over at the end of a holiday, and the device never comes back in between.
    await home.turn(GUESTS, False)
    await home.manager.async_start_holiday([home.tv], None)
    await home.turn(CLOSED)
    assert home.state.reason == "On holiday"
    await home.manager.async_end_holiday()
    assert home.off and home.state.reason == "The mode Workshop closed is on"


async def test_a_planned_time_goes_before_a_mode(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    home = await Home().build(hass, {**PLUG, "start_early": 10})
    await home.turn(GUESTS)
    now = dt_util.utcnow().replace(microsecond=0)
    await home.manager.async_plan([home.tv], now, now + timedelta(hours=1))
    assert home.off and home.state.reason.startswith("Planned until")
    # With a mode that has it off duty as well, its integration has no early start at the end of that time.
    await home.turn(GUESTS, False)
    await home.turn(CLOSED)
    freezer.tick(timedelta(minutes=55))
    await home.look()
    assert home.off and home.state.early_until is None
    freezer.tick(timedelta(minutes=6))
    await home.look()
    assert home.off and home.state.reason == "The mode Workshop closed is on"


async def test_an_exception_does_not_end_a_mode(hass: HomeAssistant) -> None:
    hass.states.async_set("input_boolean.work", "on")
    exception = {"rule": "entity", "entity": "input_boolean.work", "state": "on"}
    home = await Home().build(hass, {"rule": "unless", "condition": PLUG, "unless": [exception]})
    await home.plug("off")
    assert not home.off
    await home.turn(CLOSED)
    assert home.off


async def test_a_wake_goes_before_a_mode(home: Home, freezer: FrozenDateTimeFactory) -> None:
    await home.turn(CLOSED)
    await home.manager.async_wake([home.tv])
    assert not home.off and home.manager._held_awake(home.state)  # noqa: SLF001
    # The mode stays on, and looking again changes nothing.
    await home.look()
    assert not home.off and home.hass.states.get(CLOSED).state == "on"
    # A mode that is turned on after the wake was asked for later.
    await home.turn(CLOSED, False)
    assert not home.state.woken
    await home.turn(CLOSED)
    assert home.off
    # A wake for a while goes on when a mode is turned on, and then the mode decides again.
    await home.turn(CLOSED, False)
    await home.plug("off")
    await home.manager.async_wake([home.tv], dt_util.utcnow() + timedelta(minutes=30))
    await home.turn(CLOSED)
    assert not home.off and home.state.woken
    freezer.tick(timedelta(minutes=31))
    await home.look()
    assert home.off


async def test_turning_a_mode_on_ends_a_wake_without_an_end(home: Home) -> None:
    await home.plug("off")
    await home.manager.async_wake([home.tv])
    assert not home.off
    await home.turn(CLOSED)
    assert home.off
    # One that keeps the device on duty has nothing to end.
    await home.manager.async_wake([home.tv])
    await home.turn(GUESTS)
    assert not home.off
    await home.turn(CLOSED, False)
    assert not home.off
    await home.turn(GUESTS, False)
    assert home.off


async def test_a_pause_and_a_trial(hass: HomeAssistant) -> None:
    until = (dt_util.utcnow() + timedelta(days=3)).isoformat()
    home = await Home().build(hass, {**PLUG, "trial_until": until})
    await home.plug("off")
    assert not home.off
    # A mode was asked for now: it is not what is being tried out.
    await home.turn(CLOSED)
    assert home.off
    await home.manager.async_pause()
    assert not home.off and home.state.paused_off
    await home.manager.async_resume()
    assert home.off
    await home.turn(CLOSED, False)
    assert not home.off


async def test_a_device_that_must_stay_on_later_leaves_the_mode_alone(home: Home) -> None:
    await home.turn(CLOSED)
    options = home.od.options
    rules = {**options["devices"], home.tv: {"rule": "must_stay_on"}}
    home.hass.config_entries.async_update_entry(home.od, options={**options, "devices": rules})
    await home.hass.async_block_till_done()
    await home.look()
    assert not home.off and home.hass.states.get(CLOSED).attributes["devices"] == []


# ---------------------------------------------------------------------- the switch


async def test_the_switches(home: Home) -> None:
    registry = er.async_get(home.hass)
    entity = registry.async_get(CLOSED)
    # With a category Home Assistant does not expose it to voice assistants by itself.
    assert entity.entity_category is EntityCategory.CONFIG
    state = home.hass.states.get(CLOSED)
    assert state.state == "off" and state.attributes["icon"] == "mdi:hammer"
    assert state.attributes["friendly_name"].endswith("Workshop closed")
    assert state.attributes["does"] == "off_duty" and state.attributes["since"] is None
    # On while it is on: nothing to do, and no second line in the log.
    await home.turn(CLOSED)
    count = len(home.manager.log)
    await home.turn(CLOSED)
    assert len(home.manager.log) == count
    assert home.hass.states.get(CLOSED).attributes["since"]


async def test_a_mode_survives_a_reload_and_a_restart(home: Home, hass_storage: dict[str, Any]) -> None:
    await home.turn(CLOSED)
    hass = home.hass
    hass.config_entries.async_update_entry(home.od, options={**home.od.options, "missing_minutes": 9})
    await hass.async_block_till_done()
    await home.look()
    assert home.off and hass.states.get(CLOSED).state == "on"
    assert await hass.config_entries.async_unload(home.od.entry_id)
    await hass.async_block_till_done()
    assert list(hass_storage[STORAGE_KEY]["data"]["modes"]) == ["closed"]
    assert await hass.config_entries.async_setup(home.od.entry_id)
    await hass.async_block_till_done()
    await home.look()
    assert home.off
    # Off again: the store has no key for it.
    await home.turn(CLOSED, False)
    await hass.config_entries.async_unload(home.od.entry_id)
    assert "modes" not in hass_storage[STORAGE_KEY]["data"]


@pytest.mark.parametrize("stored", [None, [], "x", {"closed": 5}, {"closed": "never"}, {"other": "x"}, {5: None}])
def test_a_store_with_anything_in_it(stored: Any) -> None:
    found = modes.Modes({"modes": [{"id": "closed", "name": "A", "does": "off_duty", "devices": ["tv"]}]})
    found.restore(stored)
    assert set(found.on) == ({"closed"} if isinstance(stored, dict) and "closed" in stored else set())


@pytest.mark.parametrize(
    "stored",
    [
        None,
        5,
        {},
        ["x"],
        [{}],
        [{"id": "a", "name": "", "does": "off_duty", "devices": []}],
        [{"id": "a", "name": "A"}],
    ],
)
def test_options_with_anything_in_them(stored: Any) -> None:
    assert modes.saved({"modes": stored}) == [] and modes.Modes({"modes": stored}).of("tv") is None


# ---------------------------------------------------------------------- making, changing and deleting one


async def _save(client: Any, **about: Any) -> dict[str, Any]:
    mode = {"name": "Night", "icon": "mdi:weather-night", "does": "off_duty", **about}
    return await _call(client, "mode/save", **mode)


async def test_make_change_and_delete(home: Home, hass_ws_client: Any) -> None:
    hass, client = home.hass, await hass_ws_client(home.hass)
    answer = await _save(client, name="  Night   time ", devices=[home.radio, home.freezer, "gone", home.radio])
    await hass.async_block_till_done()
    made = answer["result"]["mode"]
    # Without the one that must stay on, the one that is not there, and the same one twice.
    assert home.od.options["modes"][-1] == {
        "id": made, "name": "Night time", "icon": "mdi:weather-night", "does": "off_duty", "devices": [home.radio],
    }  # fmt: skip
    switch = "switch.off_duty_mode_night_time"
    assert hass.states.get(switch).state == "off"
    assert (await _call(client, "mode/turn", mode=made, on=True))["success"]
    await hass.async_block_till_done()
    assert home.manager.devices[home.radio].off_duty

    # Another name and another device while it is on: it stays on, and the first device goes back to its rule.
    assert (await _save(client, mode=made, name="Late", devices=[home.tv]))["success"]
    await hass.async_block_till_done()
    await home.look()
    assert hass.states.get(switch).state == "on" and home.off
    assert home.state.reason == "The mode Late is on"
    assert not home.manager.devices[home.radio].off_duty

    answer = await _call(client, "mode/remove", mode=made)
    await hass.async_block_till_done()
    await home.look()
    assert not home.off and hass.states.get(switch) is None
    assert er.async_get(hass).async_get(switch) is None
    assert ("mode_off", "Late") in home.lines()

    # Undone: it is there again, in its place, and on.
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["success"]
    await hass.async_block_till_done()
    await home.look()
    assert home.od.options["modes"][-1]["id"] == made and home.off
    assert hass.states.get(switch).state == "on"
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["error"]["code"] == UNDO_GONE


async def test_the_last_one_leaves_nothing_in_the_options(home: Home, hass_ws_client: Any) -> None:
    client = await hass_ws_client(home.hass)
    for mode in ("closed", "guests"):
        assert (await _call(client, "mode/remove", mode=mode))["success"]
        await home.hass.async_block_till_done()
    assert "modes" not in home.od.options
    assert (await _call(client, "mode/remove", mode="closed"))["result"] == {"undo": None}


async def test_what_is_refused(home: Home, hass_ws_client: Any) -> None:
    client = await hass_ws_client(home.hass)

    async def refused(**about: Any) -> str:
        return (await _save(client, **{"devices": [home.tv], **about}))["error"]["code"]

    assert await refused(name="GUESTS") == MODE_NAME
    assert await refused(devices=[]) == await refused(devices=[home.freezer]) == MODE_NO_DEVICES
    assert await refused(mode="other") == "not_found"
    bad = [
        {"name": "  "}, {"name": "x" * (MAX_NAME + 1)}, {"does": "wake"}, {"icon": "beach"}, {"icon": '"><b>:x'},
        {"icon": "mdi:" + "x" * 90}, {"devices": ["x"] * 5001}, {"devices": [""]}, {"devices": "tv"}, {"persons": []},
    ]  # fmt: skip
    for about in bad:
        assert await refused(**about) == "invalid_format", about
    assert (await _call(client, "mode/turn", mode="other", on=True))["error"]["code"] == "not_found"
    # Its own name is no other one's.
    assert (await _save(client, mode="guests", name="guests", devices=[home.tv]))["success"]
    await home.hass.async_block_till_done()
    for number in range(MAX_MODES - 2):
        assert (await _save(client, name=f"Mode {number}", devices=[home.tv]))["success"]
        await home.hass.async_block_till_done()
    assert await refused(name="One more") == MODE_TOO_MANY
    assert {MODE_NAME, MODE_NO_DEVICES, MODE_TOO_MANY} <= set(_REFUSED)


async def test_a_deleted_rule_that_is_undone_is_in_its_mode_again(home: Home, hass_ws_client: Any) -> None:
    client = await hass_ws_client(home.hass)
    await home.turn(CLOSED)
    answer = await _call(client, "rule/remove", device_id=home.tv)
    await home.hass.async_block_till_done()
    assert home.tv not in home.manager.devices and home.tv_entry.state is LOADED
    assert home.hass.states.get(CLOSED).attributes["devices"] == []
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["success"]
    await home.hass.async_block_till_done()
    await home.look()
    assert home.off and home.state.reason == "The mode Workshop closed is on"


# ---------------------------------------------------------------------- who sees what


async def test_a_reader_sees_the_modes_and_changes_none(hass: HomeAssistant, hass_ws_client: Any) -> None:
    await hass.auth.async_create_user("Owner", group_ids=["system-admin"])
    user = await _user(hass, "Reader")
    home = await Home().build(hass, readers=[user.id])
    await home.turn(CLOSED)
    client = await _connect(hass, hass_ws_client, user)
    assert (await _call(client, "subscribe"))["success"]
    seen = (await client.receive_json())["event"]
    assert [(mode["name"], mode["on"], mode["devices"]) for mode in seen["modes"]] == [
        ("Workshop closed", True, [home.tv]),
        ("Guests", False, [home.tv]),
    ]
    tv = next(device for device in seen["devices"] if device["id"] == home.tv)
    assert tv["mode"] == "closed" and not tv["by_hand"] and tv["reason"] == "The mode Workshop closed is on"
    for command, about in {
        "mode/turn": {"mode": "closed", "on": False},
        "mode/remove": {"mode": "closed"},
        "mode/save": {"name": "X", "does": "off_duty", "devices": [home.tv]},
    }.items():
        assert (await _call(client, command, **about))["error"]["code"] == "unauthorized"
    assert home.off


async def test_diagnostics_has_no_name(hass: HomeAssistant) -> None:
    home = await Home().build(hass)
    await home.turn(CLOSED)
    data = await async_get_config_entry_diagnostics(hass, home.od)
    text = json.dumps(data, default=str)
    assert "Workshop" not in text and "Guests" not in text
    first = data["settings"]["modes"][0]
    assert first["does"] == "off_duty" and first["name"] == {"length": 15}
    assert list(data["modes_on"]) == [first["id"]]
    assert {device.get("mode") for device in data["devices"]} == {first["id"], None}


async def test_the_reason_in_the_name_of_its_integration(hass: HomeAssistant) -> None:
    home = await Home().build(hass, show_reason=True)
    await home.turn(CLOSED)
    assert home.tv_entry.title == "lounge_tv (off duty: Workshop closed)"
    await home.turn(CLOSED, False)
    assert home.tv_entry.title == "lounge_tv"


async def test_why(home: Home, hass_ws_client: Any) -> None:
    client = await hass_ws_client(home.hass)
    await home.turn(CLOSED)
    assert (await _call(client, "why", device_id=home.tv))["success"]
    answer = (await client.receive_json())["event"]
    assert {"key": "mode", "name": "Workshop closed", "does": "off_duty"} in answer["besides"]


# ---------------------------------------------------------------------- what is known ahead: nobody knows its end


def test_coming_up_only_says_what_is_certain() -> None:
    # Off duty by a mode: nobody knows when it is back, also not at the end of the hours of its rule.
    assert told(NIGHT, off=True, mode=True) == []
    assert told(MANUAL, off=True, mode=True, hours=NEVER) == []
    # Kept on duty: nobody knows whether it goes off duty tonight.
    assert told(NIGHT, mode=False) == []


def test_the_what_if_clock() -> None:
    now = utc("12:00")
    assert said(NIGHT, now, off=True, mode=True) == (True, "mode", [])
    # Its rule says the same then: certain either way. When it says something else it hangs on the mode.
    assert said(NIGHT, utc("23:30"), off=True, mode=True) == (True, "rule", [])
    assert said(NIGHT, utc("12:00", 13), off=True, mode=True) == (None, "mode", [])
    assert said(NIGHT, now, mode=False) == (False, "rule", []) or said(NIGHT, now, mode=False) == (False, "mode", [])
    assert said(NIGHT, utc("23:30"), mode=False) == (None, "mode", [])
    assert said(NIGHT, utc("12:00", 13), mode=False) == (False, "rule", [])
    # The same for a rule that does not change in between: found on a test house, where it said for certain.
    all_winter = {"rule": "dates", "start": "01-01", "end": "12-31"}
    assert said(all_winter, utc("23:30"), mode=False) == (None, "mode", [])
    assert said(all_winter, utc("23:30"), off=True, mode=True) == (True, "rule", [])
    assert said(MANUAL, utc("23:30"), off=True, mode=True) == (None, "mode", [])
    # By hand goes first, and so does a wake.
    assert said(NIGHT, now, off=True, mode=True, by_hand=True) == (True, "hand", [])
    assert said(NIGHT, now, mode=True, woken=True, woken_base=True) == (False, "woken", [])
    assert Device("tv", NIGHT).mode is None


# ---------------------------------------------------------------------- in a file


async def test_export_and_import(home: Home, hass_ws_client: Any) -> None:
    hass, client = home.hass, await hass_ws_client(home.hass)
    await home.turn(CLOSED)
    file = (await _call(client, "export"))["result"]
    assert [mode["name"] for mode in file["modes"]] == ["Workshop closed", "Guests"]
    # Its devices as those of the rules, and nothing of whether it is on.
    assert set(file["modes"][0]) == {"name", "icon", "does", "devices"}
    assert [device["id"] for device in file["modes"][0]["devices"]] == [home.tv]
    text = json.dumps(file)
    shown = (await _call(client, "import/check", text=text))["result"]["items"]
    assert {item["status"] for item in shown if item["kind"] == "mode"} == {"same"}

    # Another house: one of them is there with other devices, the other is not.
    changed = [{**home.od.options["modes"][0], "devices": [home.radio]}]
    hass.config_entries.async_update_entry(home.od, options={**home.od.options, "modes": changed})
    await hass.async_block_till_done()
    before = dict(home.od.options)
    items = [i for i in (await _call(client, "import/check", text=text))["result"]["items"] if i["kind"] == "mode"]
    assert [(item["name"], item["status"]) for item in items] == [("Workshop closed", "replace"), ("Guests", "new")]
    assert items[1]["mode"] == {"does": "on_duty", "devices": 1, "without": 0}
    answer = await _call(client, "import/apply", text=text, modes=[0, 1])
    assert answer["success"], answer
    await hass.async_block_till_done()
    await home.look()
    first, second = home.od.options["modes"]
    # The same one, so the same switch, and it is still on. A new one is off.
    assert first["id"] == "closed" and first["devices"] == [home.tv] and home.off
    assert second["name"] == "Guests" and second["id"] not in home.manager.modes.on
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["success"]
    await hass.async_block_till_done()
    assert dict(home.od.options) == before


async def test_a_file_that_does_not_fit(home: Home, hass_ws_client: Any) -> None:
    client = await hass_ws_client(home.hass)
    file = (await _call(client, "export"))["result"]

    async def shown(*found: Any) -> list[dict[str, Any]]:
        answer = await _call(client, "import/check", text=json.dumps({**file, "modes": list(found)}))
        return [i for i in answer["result"]["items"] if i["kind"] == "mode"] if answer["success"] else []

    guests = file["modes"][1]
    freezer = {"id": home.freezer}
    # With a device that must stay on here, one that is not here, and none that fits.
    item = (await shown({**guests, "name": "New", "devices": [{"id": home.tv}, freezer, {"id": "gone"}]}))[0]
    assert item["status"] == "new" and item["mode"] == {"does": "on_duty", "devices": 1, "without": 2}
    item = (await shown({**guests, "name": "New", "devices": [freezer]}))[0]
    assert item["status"] == "refused" and item["problem"] == MODE_NO_DEVICES
    # Twice the same name, and more than there can be.
    many = [{**guests, "name": f"New {number}"} for number in range(MAX_MODES)]
    assert [item["status"] for item in await shown(many[0], many[0])] == ["new", "several"]
    assert [item["status"] for item in await shown(*many)] == ["new"] * 6 + ["refused"] * 2
    for wrong in (
        [*many, guests],
        [{**guests, "extra": 1}],
        [{**guests, "icon": "x"}],
        ["x"],
        [{**guests, "name": ""}],
    ):
        assert await shown(*wrong) == []
    # One that cannot be imported is refused when it is asked for all the same, and nothing is saved.
    before = dict(home.od.options)
    text = json.dumps({**file, "modes": [{**guests, "name": "New", "devices": [freezer]}]})
    for asked in ({"modes": [0]}, {"modes": [1]}):
        assert not (await _call(client, "import/apply", text=text, **asked))["success"]
    assert not (await _call(client, "import/apply", text=json.dumps(file), modes=[0]))["success"]
    assert dict(home.od.options) == before


# ---------------------------------------------------------------------- an older Off Duty


async def test_version_1_0_1_leaves_its_devices_to_their_rules(
    home: Home, hass_storage: dict[str, Any], tmp_path: Path
) -> None:
    """The real manager of 1.0.1, with the options and the store this one wrote. In CI there is no tag, so no 1.0.1."""
    package = tmp_path / "old_modes"
    package.mkdir()
    asked = ["git", "archive", "v1.0.1", "custom_components/off_duty"]
    found = subprocess.run(asked, cwd=Path(__file__).parent.parent, capture_output=True, check=False)
    if found.returncode:
        pytest.skip("v1.0.1 is not in this copy of the repository")
    subprocess.run(["tar", "-x", "--strip-components=2", "-C", str(package)], input=found.stdout, check=True)
    sys.path.insert(0, str(tmp_path))
    try:
        old = importlib.import_module("old_modes.manager")
    finally:
        sys.path.remove(str(tmp_path))
    hass = home.hass
    # Also with modes that can start by themselves.
    options = home.od.options
    modes = [{**mode, "auto": {"away": True}} for mode in options["modes"]]
    hass.config_entries.async_update_entry(home.od, options={**options, "modes": modes})
    await hass.async_block_till_done()
    await home.turn(CLOSED)
    assert home.off and home.od.runtime_data.auto_modes.all
    assert await hass.config_entries.async_unload(home.od.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[STORAGE_KEY]["data"]["modes"] and not hass_storage[STORAGE_KEY]["data"]["overrides"]
    manager = old.OffDutyManager(hass, home.od)
    await manager.async_start()
    try:
        await manager.async_evaluate()
        await hass.async_block_till_done()
        assert not manager.devices[home.tv].off_duty and not manager.overrides
        hass.states.async_set("switch.plug", "off")
        await manager.async_evaluate()
        # By its rule, and by nothing else.
        assert manager.devices[home.tv].off_duty and "switch.plug" in manager.devices[home.tv].reason
    finally:
        await manager.async_stop(restore=False)
