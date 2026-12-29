"""Updates of watched devices: what waits for one that is loaded, and an integration that is left alone while one is being installed."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import NOTE_INSTALLING
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.update_guard import LIMIT, SILENT
from custom_components.off_duty.why_not import _loaded

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_reload_plug import Kitchen
from .test_scripts import House as Scripts
from .test_visits import MINUTE, UPDATES, Night

PLUG = "switch.tv_plug"
RULE = {"rule": "plug_off", "entity": PLUG}
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


class Home:
    """A TV on a plug, with an entity for its updates."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer

    async def start(self, rule: dict = RULE, devices: tuple[str, ...] = ("lounge_tv",), **options: Any) -> None:
        install_fake(self.hass)
        self.hass.states.async_set(PLUG, "on")
        self.entry = await add_fake_entry(self.hass, list(devices))
        self.ids = [device_id(self.hass, key) for key in devices]
        self.update = self.add("fw", self.ids[-1])
        self.od = await add_off_duty(self.hass, {self.ids[0]: rule}, **options)
        await self.look()

    def add(self, key: str, device: str) -> str:
        registry = er.async_get(self.hass)
        entity = registry.async_get_or_create(
            "update", "fake_tv", key, config_entry=self.entry, device_id=device
        ).entity_id
        self.say("off", entity=entity)
        return entity

    def say(self, state: str, entity: str | None = None, **attributes: Any) -> None:
        said = {} if state == "unavailable" else {"latest_version": "8.1", "in_progress": False, **attributes}
        self.hass.states.async_set(entity or self.update, state, said)

    def installs(self) -> None:
        self.say("on", in_progress=True)

    async def look(self, time: timedelta | None = None) -> None:
        if time:
            self.freezer.tick(time)
        for _ in range(2):
            await evaluate(self.hass, self.od)

    async def plug(self, on: bool) -> None:
        self.hass.states.async_set(PLUG, "on" if on else "off")
        await self.look()

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def shown(self) -> dict[str, Any]:
        return self.manager.snapshot()["devices"][0]


@pytest.fixture
def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Home:
    return Home(hass, freezer)


# ------------------------------------------------------------------------------ while one is being installed


async def test_an_integration_is_not_unloaded_in_the_middle(home: Home, hass: HomeAssistant) -> None:
    await home.start()
    home.installs()
    await home.plug(False)
    # Off duty as always. Only its integration waits, and the panel says why.
    assert home.shown["off_duty"] and not home.shown["unloaded"] and home.shown["note"] == NOTE_INSTALLING
    assert home.entry.state is LOADED
    assert _loaded(hass, home.manager, home.manager.devices[home.ids[0]])["note"] == NOTE_INSTALLING
    await home.look(timedelta(minutes=30))
    assert home.entry.state is LOADED
    home.say("off")
    await home.look()
    assert home.entry.state is NOT_LOADED and home.shown["note"] == "Integration unloaded"


@pytest.mark.parametrize("how", ["by hand", "holiday", "shared"])
async def test_whatever_sets_it_off_duty(home: Home, hass: HomeAssistant, how: str) -> None:
    if how == "shared":
        # The update is of a device without a rule, that goes with the other one.
        await home.start({**RULE, "whole_integration": True}, ("printer", "tray"))
    else:
        await home.start()
    home.installs()
    if how == "shared":
        await home.plug(False)
    elif how == "by hand":
        await hass.services.async_call("off_duty", "set", {"device_id": home.ids}, blocking=True)
    else:
        await hass.services.async_call("off_duty", "start_holiday", {"device_id": home.ids}, blocking=True)
    await home.look()
    assert home.shown["off_duty"] and home.entry.state is LOADED
    home.say("off")
    await home.look()
    assert home.entry.state is NOT_LOADED


async def test_a_value_that_hangs_does_not_hold_it_for_ever(home: Home, hass: HomeAssistant) -> None:
    await home.start()
    home.installs()
    await home.look()
    await home.plug(False)
    await home.look(LIMIT - timedelta(minutes=1))
    assert home.entry.state is LOADED
    # Another start of Off Duty does not begin the count again.
    await hass.config_entries.async_reload(home.od.entry_id)
    await home.look()
    assert home.entry.state is LOADED
    await home.look(timedelta(minutes=1))
    assert home.entry.state is NOT_LOADED


async def test_a_device_that_restarts_in_the_middle(home: Home) -> None:
    await home.start()
    home.installs()
    await home.look()
    # Its plug draws nothing and it does not answer: that is part of the installation.
    home.say("unavailable")
    await home.plug(False)
    assert home.entry.state is LOADED
    home.installs()
    await home.look(SILENT - timedelta(seconds=1))
    home.say("unavailable")
    await home.look(SILENT - timedelta(seconds=1))
    assert home.entry.state is LOADED
    await home.look(timedelta(seconds=1))
    assert home.entry.state is NOT_LOADED


async def test_one_that_never_installed_holds_nothing(home: Home) -> None:
    await home.start()
    for state in ("on", "unavailable", "unknown"):
        home.say(state)
        await home.plug(False)
        assert home.entry.state is NOT_LOADED, state
        await home.plug(True)
        await home.look(timedelta(seconds=61))
        assert home.entry.state is LOADED


async def test_on_duty_again_before_it_is_done(home: Home) -> None:
    await home.start()
    home.installs()
    await home.plug(False)
    await home.plug(True)
    assert not home.shown["off_duty"] and home.entry.state is LOADED and home.shown["note"] == ""
    home.say("off")
    await home.look()
    # A next one is counted from its own beginning.
    await home.look(LIMIT)
    home.installs()
    await home.plug(False)
    assert home.entry.state is LOADED


async def test_its_script_waits_as_well(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    house = Scripts(hass, freezer)
    await house.start()
    entity = er.async_get(hass).async_get_or_create(
        "update", "fake_tv", "fw", config_entry=house.entry, device_id=house.ids[0]
    )
    hass.states.async_set(entity.entity_id, "on", {"in_progress": True})
    await house.off()
    assert house.names == [] and house.entry.state is LOADED
    # Back in time: there was nothing to do before, so there is nothing to do after.
    await house.on()
    assert house.names == []
    await house.off()
    hass.states.async_set(entity.entity_id, "off", {"in_progress": False})
    await house.look()
    assert house.ran == [("sim_before", LOADED)] and house.entry.state is NOT_LOADED


async def test_a_switch_that_installs_is_not_reloaded(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    kitchen = Kitchen(hass, freezer)
    await kitchen.start()
    entity = er.async_get(hass).async_get_or_create("update", "fake_plugs", "fw", config_entry=kitchen.plugs)
    hass.states.async_set(entity.entity_id, "on", {"in_progress": True})
    await kitchen.fail()
    assert kitchen.reloads == []
    hass.states.async_set(entity.entity_id, "off", {"in_progress": False})
    with patch.object(hass.config_entries, "async_reload", side_effect=kitchen.reload):
        await kitchen.wait(30)
    assert kitchen.reloads == [kitchen.plugs.entry_id]


async def test_try_again_leaves_it_alone(home: Home) -> None:
    await home.start()
    home.installs()
    home.manager.devices[home.ids[0]].not_back = True
    with patch.object(home.hass.config_entries, "async_unload") as unload:
        assert await home.manager.async_start_again(home.ids[0]) == "no_answer"
    assert not unload.called


async def test_a_visit_at_night_waits_for_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    night = Night(hass, freezer)
    await night.start(UPDATES)
    update = night.add_update()
    await night.night(1)
    hass.states.async_set(update, "on", {"latest_version": "2.1.0", "in_progress": True})
    await night.look()
    for _ in range(3):
        await night.tick(MINUTE)
        assert night.entry.state is LOADED and night.manager.visits.now
        # Looked at again later, and not right away.
        assert night.manager.visits.look_at > night.manager.visits.now.began
    # It was noted once.
    assert [action for action, _ in night.said] == ["updates_read"]
    hass.states.async_set(update, "off", {"in_progress": False})
    await night.tick(MINUTE)
    assert night.entry.state is NOT_LOADED and night.manager.visits.now is None and night.state.off_duty


# ------------------------------------------------------------------------------ what waits


async def test_what_waits_is_what_its_entities_say_now(home: Home) -> None:
    await home.start()
    assert home.shown["updates_now"] == []
    home.say("on")
    await home.look()
    assert home.shown["updates_now"] == [{"entity": home.update, "version": "8.1"}]
    # Not one that is being installed, was skipped or says nothing.
    for state, progress in (("on", True), ("off", False), ("unavailable", False), ("unknown", False)):
        home.say(state, in_progress=progress)
        await home.look()
        assert home.shown["updates_now"] == [], state
    home.say("on", latest_version="x" * 90)
    for n in range(6):
        home.say("on", home.add(f"more{n}", home.ids[0]))
    await home.look()
    assert len(home.shown["updates_now"]) == 5 and max(len(u["version"]) for u in home.shown["updates_now"]) == 40
    # Unloaded, nobody knows.
    await home.plug(False)
    assert home.entry.state is NOT_LOADED and home.shown["updates_now"] == []


async def test_one_that_is_only_marked(home: Home) -> None:
    await home.start({**RULE, "mark_only": True})
    home.say("on")
    await home.plug(False)
    assert home.shown["off_duty"] and home.shown["updates_now"] == [{"entity": home.update, "version": "8.1"}]


async def test_one_that_must_stay_on_has_no_line(home: Home) -> None:
    await home.start({"rule": "must_stay_on"})
    home.say("on")
    await home.look()
    assert home.shown["updates_now"] == []


async def test_what_was_found_before_has_its_day(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    night = Night(hass, freezer)
    await night.start(UPDATES)
    night.add_update()
    assert night.shown["updates_at"] is None
    await night.night(1)
    await night.tick(MINUTE)
    assert night.shown["updates"] == ["2.1.0"] and night.shown["updates_at"] == night.state.visited.looked.isoformat()
    # Loaded, only its entity counts: an old answer is not shown beside it.
    await night.do("wake", device_id=night.ids[0])
    assert night.shown["updates"] == [] and night.shown["updates_at"] is None
    assert [one["version"] for one in night.shown["updates_now"]] == ["2.1.0"]


async def test_who_sees_it(home: Home, hass: HomeAssistant) -> None:
    await home.start()
    home.say("on", latest_version="MARKER-9")
    await home.look()
    device = for_reader(home.manager.snapshot())["devices"][0]
    assert device["updates_now"] == [] and device["updates_at"] is None
    report = json.dumps(await async_get_config_entry_diagnostics(hass, home.od), default=str)
    assert "MARKER-9" not in report and '"updates_now": 1' in report
    home.installs()
    await home.plug(False)
    assert home.shown["note"] == NOTE_INSTALLING
    assert for_reader(home.manager.snapshot())["devices"][0]["note"] == ""
