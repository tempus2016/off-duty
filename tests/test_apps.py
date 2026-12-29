"""The app a rule stops: which one may be stopped, once for each time off duty, and that it always runs again."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from aiohasupervisor import SupervisorNotFoundError
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed, mock_component

from custom_components.off_duty import apps
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.apps import APP_NEEDED, APP_SYSTEM, APP_UNKNOWN, Judge, Stopped
from custom_components.off_duty.const import DOMAIN, STORAGE_KEY
from custom_components.off_duty.copy_yaml import ACTS, automation
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake
from .test_is_not import _version
from .test_transfer import _file

LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
SLICER = "abcd1234_sim_slicer"
PLUG = {"rule": "plug_off", "entity": "switch.lounge_tv", "boot_delay": 0}
RULE = {**PLUG, "stop_app": SLICER}


def app(slug: str = SLICER, **about: Any) -> SimpleNamespace:
    """An installed app that nothing speaks against, as the Supervisor describes it."""
    harmless = {
        "name": "Sim Slicer",
        "repository": slug.split("_")[0],
        "state": "started",
        "startup": "application",
        "system_managed": False,
        "system_managed_config_entry": None,
        "discovery": [],
        "services": [],
        "supervisor_role": "default",
        "homeassistant_api": False,
        "auth_api": False,
        "docker_api": False,
        "full_access": False,
        "host_pid": False,
        "host_dbus": False,
        "host_network": False,
        "kernel_modules": False,
        "privileged": [],
        "uart": False,
        "gpio": False,
        "network": {"8080/tcp": 18080},
        "options": {},
        "hostname": slug.replace("_", "-"),
        "ip_address": "172.30.33.9",
    }
    return SimpleNamespace(slug=slug, **{**harmless, **about})


class House:
    """A TV and a printer, each on a plug, and a Supervisor with some apps. `did` is what happened, in order."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.apps = {SLICER: app()}
        self.did: list[tuple[str, Any]] = []
        # What goes wrong: an exception for "info", "start" or "stop". And what a call waits for.
        self.wrong: dict[str, Exception] = {}
        self.gate: dict[str, asyncio.Event] = {}
        mock_component(hass, "hassio")
        hass.services.async_register("hassio", "app_stop", self._stop)
        hass.services.async_register("hassio", "app_start", self._start)

    async def _info(self, slug: str) -> Any:
        if "info" in self.wrong:
            raise self.wrong["info"]
        if slug not in self.apps:
            raise SupervisorNotFoundError("not here")
        return self.apps[slug]

    async def _step(self, what: str, slug: str) -> None:
        self.did.append((what, self.entry.state))
        if what in self.gate:
            await self.gate[what].wait()
        if what in self.wrong:
            raise self.wrong[what]
        self.apps[slug].state = "stopped" if what == "stop" else "started"

    async def _stop(self, call: ServiceCall) -> None:
        await self._step("stop", call.data["app"])

    async def _start(self, call: ServiceCall) -> None:
        await self._step("start", call.data["app"])

    def client(self, _hass: HomeAssistant) -> Any:
        async def every() -> list[Any]:
            if "info" in self.wrong:
                raise self.wrong["info"]
            return list(self.apps.values())

        return SimpleNamespace(addons=SimpleNamespace(addon_info=self._info, list=every))

    def known(self, _hass: HomeAssistant) -> list[dict[str, Any]]:
        return [{"slug": slug, "state": one.state} for slug, one in self.apps.items()]

    async def start(self, *rules: dict, **options: Any) -> None:
        rules = rules or (RULE,)
        keys = ("lounge_tv", "sim_printer")[: len(rules)]
        install_fake(self.hass)
        self.entries = []
        for key in keys:
            self.plug(True, key)
            self.entries.append(await add_fake_entry(self.hass, [key]))
        self.entry = self.entries[0]
        self.ids = [device_id(self.hass, key) for key in keys]
        rules = {one: {**rule, "entity": f"switch.{key}"} for one, key, rule in zip(self.ids, keys, rules, strict=True)}
        self.od = await add_off_duty(self.hass, rules, **options)
        await self.look()

    def plug(self, on: bool, key: str = "lounge_tv") -> None:
        self.hass.states.async_set(f"switch.{key}", "on" if on else "off")

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def what(self) -> list[str]:
        return [what for what, _ in self.did]

    @property
    def record(self) -> Stopped | None:
        return self.manager.apps.records.get(SLICER)

    async def turns(self) -> None:
        for _ in range(60):
            await asyncio.sleep(0)

    async def look(self) -> None:
        for _ in range(3):
            await self.manager.async_evaluate()
            await self.turns()

    async def later(self, seconds: float) -> None:
        self.freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(self.hass)
        await self.turns()
        await self.look()

    async def off(self, key: str = "lounge_tv") -> None:
        self.plug(False, key)
        await self.look()

    async def on(self, key: str = "lounge_tv") -> None:
        self.plug(True, key)
        await self.look()
        await self.later(1)

    async def set(self, rules: dict[str, dict]) -> None:
        self.hass.config_entries.async_update_entry(self.od, options={**self.od.options, "devices": rules})
        await self.turns()
        await self.hass.async_block_till_done()
        await self.look()

    def lines(self) -> list[tuple[str, str]]:
        return [(x["action"], x["reason"]) for x in self.manager.log if x["action"].startswith("app_")]

    def judge(self, about: SimpleNamespace, rule: dict = RULE) -> str | None:
        found = {**self.apps, about.slug: about}
        return Judge(self.hass, self.manager, found).refused(about.slug, {self.ids[0]: rule})


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Any:
    house = House(hass, freezer)
    with (
        patch("homeassistant.components.hassio.get_supervisor_client", house.client),
        patch("homeassistant.components.hassio.get_apps_list", house.known),
    ):
        yield house


# ---------------------------------------------------------------------- in the right order, once


async def test_stopped_after_the_unload_and_started_before_the_setup(house: House) -> None:
    await house.start()
    assert house.did == []
    for _ in range(2):
        house.did.clear()
        await house.off()
        assert house.did == [("stop", NOT_LOADED)] and house.record.seen
        await house.later(3600)
        assert house.what == ["stop"]
        await house.on()
        assert house.did == [("stop", NOT_LOADED), ("start", NOT_LOADED)]
        assert house.entry.state is LOADED and house.record is None
    assert house.lines()[:2] == [("app_stopped", "Sim Slicer"), ("app_started", "Sim Slicer")]


async def test_its_integration_waits_for_the_app_but_not_for_ever(house: House) -> None:
    await house.start()
    await house.off()
    house.gate["start"] = asyncio.Event()
    await house.on()
    await house.later(60)
    assert house.what == ["stop", "start"] and house.entry.state is NOT_LOADED
    await house.later(40)
    assert house.entry.state is LOADED
    house.gate["start"].set()
    await house.look()
    assert house.record is None and house.what == ["stop", "start"]


async def test_the_devices_without_an_app_do_not_wait(house: House) -> None:
    await house.start(RULE, PLUG)
    await house.off()
    await house.off("sim_printer")
    house.gate["start"] = asyncio.Event()
    house.plug(True)
    await house.on("sim_printer")
    assert [entry.state for entry in house.entries] == [NOT_LOADED, LOADED]
    house.gate["start"].set()


async def test_a_shared_app_stops_when_the_last_one_is_off_duty(house: House) -> None:
    await house.start(RULE, RULE)
    await house.off()
    assert house.did == []
    await house.off("sim_printer")
    assert house.what == ["stop"]
    await house.on("sim_printer")
    assert house.what == ["stop", "start"] and [e.state for e in house.entries] == [NOT_LOADED, LOADED]
    # And again: a new time that all of them are off duty.
    await house.off("sim_printer")
    assert house.what == ["stop", "start", "stop"]


@pytest.mark.parametrize("way", ["wake", "pause", "holiday", "by_hand"])
async def test_every_way_goes_and_comes_back_the_same(hass: HomeAssistant, house: House, way: str) -> None:
    await house.start()
    device = {"device_id": [house.ids[0]]}
    if way in ("wake", "pause"):
        await house.off()
    elif way == "holiday":
        await hass.services.async_call(DOMAIN, "start_holiday", device, blocking=True)
    else:
        await hass.services.async_call(DOMAIN, "set", device, blocking=True)
    await house.look()
    assert house.what == ["stop"]
    if way == "pause":
        await house.manager.async_pause()
    elif way == "holiday":
        await hass.services.async_call(DOMAIN, "end_holiday", {}, blocking=True)
    else:
        await house.manager.async_wake([house.ids[0]])
    await house.look()
    await house.later(1)
    assert house.did[-1] == ("start", NOT_LOADED) and house.entry.state is LOADED


async def test_a_rule_on_trial_stops_nothing(house: House) -> None:
    await house.start({**RULE, "trial_until": (dt_util.utcnow() + timedelta(days=3)).isoformat()})
    await house.off()
    assert house.did == []


async def test_without_a_supervisor_nothing_happens(hass: HomeAssistant, house: House, hass_ws_client: Any) -> None:
    hass.config.components.remove("hassio")
    await house.start()
    await house.off()
    assert house.did == [] and house.entry.state is NOT_LOADED and house.record is None
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/apps", "device_id": house.ids[0]})
    assert (await client.receive_json())["result"] == {"apps": None}
    await client.send_json_auto_id(
        {"type": "off_duty/rule/set", "device_id": house.ids[0], "rule": {**RULE, "stop_app": "x_other"}}
    )
    assert (await client.receive_json())["error"]["code"] == APP_UNKNOWN


# ---------------------------------------------------------------------- an app is never left stopped


async def test_it_is_written_down_before_it_is_stopped(house: House, hass_storage: dict[str, Any]) -> None:
    await house.start()
    house.gate["stop"] = asyncio.Event()
    await house.off()
    assert house.what == ["stop"] and house.apps[SLICER].state == "started"
    assert hass_storage[STORAGE_KEY]["data"]["apps"][SLICER]["ours"] is True
    house.gate["stop"].set()
    await house.look()


async def _start_with(
    hass: HomeAssistant, house: House, hass_storage: Any, on: bool, rule: dict, **record: Any
) -> None:
    """Home Assistant starts, and the store says that the app was stopped."""
    now = dt_util.utcnow().isoformat()
    saved = {SLICER: {"name": "Sim Slicer", "since": now, "ours": True, "entries": [], "seen": True, "tries": 0}}
    saved[SLICER] |= record
    hass_storage[STORAGE_KEY] = {"version": 1, "minor_version": 1, "key": STORAGE_KEY, "data": {"apps": saved}}
    install_fake(hass)
    house.plug(on)
    house.entries = [await add_fake_entry(hass, ["lounge_tv"])]
    house.entry = house.entries[0]
    house.ids = [device_id(hass, "lounge_tv")]
    house.od = await add_off_duty(hass, {house.ids[0]: {**rule, "entity": "switch.lounge_tv"}} if rule else {})
    await house.look()


@pytest.mark.parametrize(("on", "rule"), [(True, RULE), (False, PLUG), (True, PLUG), (True, {})])
async def test_after_a_restart_it_is_started_when_nobody_wants_it_stopped(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any], on: bool, rule: dict
) -> None:
    house.apps[SLICER].state = "stopped"
    await _start_with(hass, house, hass_storage, on, rule)
    assert house.what == ["start"] and house.record is None
    assert "apps" not in hass_storage[STORAGE_KEY]["data"] or not house.manager._data().get("apps")


async def test_after_a_restart_it_stays_stopped_while_the_device_is_off_duty(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    house.apps[SLICER].state = "stopped"
    await _start_with(hass, house, hass_storage, False, RULE)
    assert house.did == [] and house.record.ours
    await house.on()
    assert house.what == ["start"]


async def test_a_note_about_an_app_that_was_never_stopped_costs_nothing(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    """A crash just before the stop."""
    await _start_with(hass, house, hass_storage, True, RULE, seen=False)
    assert house.did == [] and house.record is None and house.lines() == []


@pytest.mark.parametrize("way", ["key", "rule", "disabled", "removed"])
async def test_it_runs_again_when_off_duty_lets_go(hass: HomeAssistant, house: House, way: str) -> None:
    await house.start()
    await house.off()
    assert house.apps[SLICER].state == "stopped"
    if way in ("key", "rule"):
        await house.set({house.ids[0]: {**PLUG, "entity": "switch.lounge_tv"}} if way == "key" else {})
    elif way == "disabled":
        await hass.config_entries.async_set_disabled_by(house.od.entry_id, ConfigEntryDisabler.USER)
    else:
        await hass.config_entries.async_remove(house.od.entry_id)
    await house.turns()
    assert house.did[-1] == ("start", NOT_LOADED) and house.apps[SLICER].state == "started"
    assert hass.data[DOMAIN]["apps"] == {}
    assert house.entry.state is (NOT_LOADED if way == "key" else LOADED)


async def test_removed_while_it_was_disabled_with_a_note_in_the_store(
    hass: HomeAssistant, house: House, hass_storage: dict[str, Any]
) -> None:
    house.apps[SLICER].state = "stopped"
    await _start_with(hass, house, hass_storage, False, RULE)
    # As after a start of Home Assistant at which Off Duty could not be set up.
    await hass.config_entries.async_unload(house.od.entry_id)
    del hass.data[DOMAIN]["apps"]
    await hass.config_entries.async_remove(house.od.entry_id)
    assert house.what == ["start"]


async def test_off_duty_says_so_when_it_cannot_start_it_at_the_end(
    hass: HomeAssistant, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    await house.start()
    await house.off()
    house.wrong["start"] = HomeAssistantError("busy")
    await hass.config_entries.async_remove(house.od.entry_id)
    assert "Could not start the app Sim Slicer that Off Duty stopped. Start it yourself" in caplog.text


async def test_removed_in_the_middle_of_the_stop(hass: HomeAssistant, house: House) -> None:
    await house.start()
    house.gate["stop"] = asyncio.Event()
    await house.off()
    removing = hass.async_create_task(hass.config_entries.async_remove(house.od.entry_id))
    await house.turns()
    assert house.what == ["stop"]
    house.gate["stop"].set()
    await removing
    assert house.what == ["stop", "start"] and house.apps[SLICER].state == "started"


async def test_a_reload_of_off_duty_stops_and_starts_nothing(hass: HomeAssistant, house: House) -> None:
    await house.start()
    await house.off()
    await hass.config_entries.async_reload(house.od.entry_id)
    await house.look()
    assert house.what == ["stop"] and house.record.ours
    await house.on()
    assert house.what == ["stop", "start"]


async def test_a_reload_in_the_middle_of_the_stop(hass: HomeAssistant, house: House) -> None:
    await house.start()
    house.gate["stop"] = asyncio.Event()
    await house.off()
    await hass.config_entries.async_reload(house.od.entry_id)
    # And the device comes back meanwhile. The start has to come after the stop.
    await house.on()
    assert house.what == ["stop"]
    house.gate["stop"].set()
    await house.look()
    assert house.what == ["stop", "start"] and house.apps[SLICER].state == "started"
    await house.later(1)
    assert house.entry.state is LOADED


# ---------------------------------------------------------------------- what somebody does by hand


async def test_one_that_was_stopped_before_is_left_alone(house: House) -> None:
    house.apps[SLICER].state = "stopped"
    await house.start()
    await house.off()
    await house.later(3600)
    await house.on()
    assert house.did == [] and house.lines() == [] and house.record is None


async def test_one_that_somebody_started_is_theirs(house: House) -> None:
    await house.start()
    await house.off()
    house.apps[SLICER].state = "started"
    await house.later(120)
    assert house.what == ["stop"] and house.record.ours is False
    # And stopped it again: then it stays so when the device is back.
    house.apps[SLICER].state = "stopped"
    await house.later(120)
    await house.on()
    assert house.what == ["stop"] and house.entry.state is LOADED
    # The next time everything begins anew.
    house.apps[SLICER].state = "started"
    await house.off()
    assert house.what == ["stop", "stop"]


async def test_one_that_was_removed(house: House) -> None:
    await house.start()
    await house.off()
    del house.apps[SLICER]
    await house.on()
    assert house.what == ["stop"] and house.record is None and house.entry.state is LOADED
    await house.off()
    assert house.lines()[-1] == ("app_kept", f"Not stopped, it is not there: {SLICER}")


# ---------------------------------------------------------------------- when it goes wrong


async def test_a_failed_stop_is_told_once_and_not_tried_again(house: House, caplog: pytest.LogCaptureFixture) -> None:
    await house.start()
    house.wrong["stop"] = HomeAssistantError("no")
    await house.off()
    for _ in range(5):
        await house.later(600)
    assert house.what == ["stop"] and house.lines() == [("app_failed", "Could not stop Sim Slicer")]
    assert caplog.text.count("Could not stop the app") == 1
    await house.on()
    assert house.what == ["stop"] and house.record is None and house.entry.state is LOADED


async def test_a_stop_that_took_longer_than_the_answer(house: House) -> None:
    """The Supervisor gave no answer in time, and stopped it all the same: it has to be started again."""
    await house.start()
    house.wrong["stop"] = TimeoutError()
    await house.off()
    house.apps[SLICER].state = "stopped"
    await house.later(120)
    assert house.record.seen and house.record.ours
    house.wrong.clear()
    await house.on()
    assert house.what == ["stop", "start"] and house.apps[SLICER].state == "started"


async def test_a_failed_start_is_tried_again_later_and_later(house: House, caplog: pytest.LogCaptureFixture) -> None:
    await house.start()
    await house.off()
    house.wrong["start"] = HomeAssistantError("port in use")
    await house.on()
    # Its integration does not wait for the next try.
    assert house.what == ["stop", "start"] and house.entry.state is LOADED
    tries = []
    for minute in range(200):
        before = len(house.did)
        await house.later(60)
        if len(house.did) > before:
            tries.append(minute + 1)
    assert tries[:3] == [1, 6, 21] and len(tries) == 5
    assert caplog.text.count("Could not start the app") == 1
    assert [line for line in house.lines() if line[0] == "app_failed"] == [("app_failed", "Could not start Sim Slicer")]
    house.wrong.clear()
    await house.later(3700)
    assert house.record is None and house.apps[SLICER].state == "started"


async def test_a_supervisor_that_does_not_answer(house: House, caplog: pytest.LogCaptureFixture) -> None:
    await house.start()
    house.wrong["info"] = HomeAssistantError("down")
    await house.off()
    assert house.did == [] and house.record is None and house.entry.state is NOT_LOADED
    assert "Could not" not in caplog.text
    house.wrong.clear()
    await house.later(400)
    assert house.what == ["stop"]


async def test_not_while_the_app_or_the_device_installs_an_update(hass: HomeAssistant, house: House) -> None:
    await house.start()
    hassio = MockConfigEntry(domain="hassio")
    hassio.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hassio.entry_id, identifiers={("hassio", SLICER)}, name="Sim Slicer"
    )
    update = er.async_get(hass).async_get_or_create("update", "hassio", "x", device_id=device.id, config_entry=hassio)
    hass.states.async_set(update.entity_id, "on", {"in_progress": True})
    await house.off()
    await house.later(120)
    assert house.did == [] and house.record is None
    hass.states.async_set(update.entity_id, "off", {"in_progress": False})
    await house.later(120)
    assert house.what == ["stop"]


async def test_not_while_a_device_that_is_only_marked_installs_an_update(hass: HomeAssistant, house: House) -> None:
    await house.start({**RULE, "mark_only": True})
    device = dr.async_get(hass).async_get(house.ids[0])
    update = er.async_get(hass).async_get_or_create("update", FAKE, "x", device_id=device.id, config_entry=house.entry)
    hass.states.async_set(update.entity_id, "on", {"in_progress": True})
    await house.off()
    await house.later(120)
    assert house.did == []
    hass.states.async_set(update.entity_id, "off", {"in_progress": False})
    await house.later(120)
    assert house.did == [("stop", LOADED)]


async def test_one_that_is_only_just_starting_is_looked_at_again(house: House) -> None:
    await house.start()
    house.apps[SLICER].state = "startup"
    await house.off()
    assert house.did == [] and house.record is None
    house.apps[SLICER].state = "started"
    await house.later(120)
    assert house.what == ["stop"]


async def test_not_while_its_integration_runs_for_another_device(hass: HomeAssistant, house: House) -> None:
    install_fake(hass)
    house.plug(True)
    house.plug(True, "sim_printer")
    house.entry = await add_fake_entry(hass, ["lounge_tv", "sim_printer"])
    house.ids = [device_id(hass, "lounge_tv"), device_id(hass, "sim_printer")]
    house.od = await add_off_duty(
        hass,
        {house.ids[0]: RULE | {"entity": "switch.lounge_tv"}, house.ids[1]: PLUG | {"entity": "switch.sim_printer"}},
    )
    await house.off()
    await house.later(120)
    assert house.did == [] and house.entry.state is LOADED
    await house.off("sim_printer")
    assert house.did == [("stop", NOT_LOADED)]


async def test_the_device_is_back_before_the_supervisor_said_anything(house: House) -> None:
    await house.start()
    slow = asyncio.Event()

    async def wait(hass: HomeAssistant) -> dict[str, Any]:
        await slow.wait()
        return dict(house.apps)

    with patch.object(apps, "_infos", wait):
        await house.off()
        await house.on()
        slow.set()
        await house.look()
    assert house.did == [] and house.record is None and house.entry.state is LOADED


# ---------------------------------------------------------------------- which app


@pytest.mark.parametrize(
    "about",
    [
        {"repository": "core"},
        {"system_managed": True},
        {"startup": "services"},
        {"startup": "system"},
        {"startup": "initialize"},
        {"startup": "once"},
        {"discovery": ["octoprint"]},
        {"services": ["mysql:provide"]},
        {"services": ["mqtt:want"]},
        {"services": ["mysql:need"]},
        {"supervisor_role": "manager"},
        {"homeassistant_api": True},
        {"auth_api": True},
        {"docker_api": True},
        {"full_access": True},
        {"host_dbus": True},
        {"privileged": ["NET_ADMIN"]},
        {"uart": True},
        {"network": {"8443/tcp": 443}},
        *({"name": name} for name in ("Zigbee2MQTT", "Z-Wave JS UI", "MariaDB", "Studio Code Server", "Samba share")),
        *({"name": name} for name in ("Nginx Proxy Manager", "File editor", "Terminal & SSH", "Home Assistant Backup")),
        {"slug": "abcd1234_matter_server"},
    ],
)
async def test_what_belongs_to_the_system_is_never_stopped(house: House, about: dict[str, Any]) -> None:
    await house.start()
    assert house.judge(app(**{"slug": "abcd1234_other", **about})) == APP_SYSTEM


@pytest.mark.parametrize("name", ["Bambu Studio", "OrcaSlicer", "Printer server", "CUPS", "Jellyfin", "PrusaSlicer"])
async def test_an_app_nothing_speaks_against(house: House, name: str) -> None:
    await house.start()
    assert house.judge(app(name=name, services=["mysql:want"], network={"80/tcp": 8090, "1/udp": None})) is None


async def test_what_cannot_be_read_is_a_no(house: House) -> None:
    await house.start()
    half = app()
    del half.docker_api
    assert house.judge(half) == APP_UNKNOWN
    assert Judge(house.hass, house.manager, {}).refused(SLICER, {}) == APP_UNKNOWN


@pytest.mark.parametrize(
    ("data", "about", "needed"),
    [
        ({"host": "abcd1234-sim-slicer"}, {}, True),
        ({"url": "http://abcd1234-sim-slicer.local.hass.io:8080/api"}, {}, True),
        ({"nested": [{"url": "http://172.30.33.9:8080"}]}, {}, True),
        ({"addon": SLICER}, {}, True),
        ({"host": "172.30.33.91"}, {}, False),
        ({"host": "abcd1234-sim-slicer-two"}, {}, False),
        ({"host": "localhost", "port": 18080}, {}, True),
        ({"host": "127.0.0.1", "port": "18080"}, {}, True),
        ({"url": "http://homeassistant.local:18080/x"}, {}, True),
        ({"url": "http://192.0.2.7:18080"}, {}, True),
        # Another port of this machine, and the same port of another one.
        ({"host": "localhost", "port": 1883}, {}, False),
        ({"host": "192.0.2.80", "port": 18080}, {}, False),
        # Nobody knows its ports.
        ({"host": "localhost", "port": 1883}, {"host_network": True}, True),
        ({"host": "192.0.2.80", "port": 18080}, {"host_network": True}, False),
    ],
)
async def test_an_integration_that_points_at_it(
    hass: HomeAssistant, house: House, data: dict, about: dict, needed: bool
) -> None:
    hass.config.internal_url = "http://192.0.2.7:8123"
    await house.start()
    other = MockConfigEntry(domain="sim_other", data=data)
    other.add_to_hass(hass)
    assert house.judge(app(**about)) == (APP_NEEDED if needed else None)
    # One that is ignored or disabled needs nothing.
    for change in ({"source": SOURCE_IGNORE}, {"disabled_by": ConfigEntryDisabler.USER}):
        await hass.config_entries.async_remove(other.entry_id)
        other = MockConfigEntry(domain="sim_other", data=data, **change)
        other.add_to_hass(hass)
        assert house.judge(app(**about)) is None


async def test_its_own_integration_may_point_at_it_when_it_rests_too(hass: HomeAssistant, house: House) -> None:
    await house.start()
    hass.config_entries.async_update_entry(house.entry, options={"host": "abcd1234-sim-slicer"})
    assert house.judge(app()) is None
    assert house.judge(app(), {**RULE, "mark_only": True}) == APP_NEEDED


async def test_a_hub_is_never_unloaded_so_it_goes_on_needing_it(hass: HomeAssistant, house: House) -> None:
    await house.start()
    hub = MockConfigEntry(domain="zha", data={"device": {"path": "socket://abcd1234-sim-slicer:6638"}})
    hub.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=hub.entry_id, identifiers={("zha", "x")})
    judge = Judge(hass, house.manager, house.apps)
    assert judge.refused(SLICER, {device.id: RULE}) == APP_NEEDED


async def test_another_app_that_points_at_it(house: House) -> None:
    await house.start()
    house.apps["other"] = app("ffff_other", options={"server": {"url": "http://abcd1234-sim-slicer:80"}})
    assert house.judge(app()) == APP_NEEDED


async def test_a_rule_that_reads_the_app_or_wants_it_on(hass: HomeAssistant, house: House) -> None:
    await house.start()
    hassio = MockConfigEntry(domain="hassio")
    hassio.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hassio.entry_id, identifiers={("hassio", SLICER)}, name="Sim Slicer"
    )
    entity = er.async_get(hass).async_get_or_create("switch", "hassio", "x", device_id=device.id, config_entry=hassio)
    assert house.judge(app()) is None
    assert house.judge(app(), {**RULE, "entity": entity.entity_id}) == APP_NEEDED
    await house.set({**house.od.options["devices"], device.id: {"rule": "must_stay_on"}})
    assert house.judge(app()) == APP_NEEDED


async def test_nothing_deprecated_is_asked_of_the_device_registry(
    hass: HomeAssistant, house: House, monkeypatch: pytest.MonkeyPatch
) -> None:
    """Home Assistant reports it once for each place in the code, so the log of a test may not show it."""
    await house.start()
    hassio = MockConfigEntry(domain="hassio")
    hassio.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=hassio.entry_id, identifiers={("hassio", SLICER)}, name="Sim Slicer"
    )
    reported: list[str] = []
    monkeypatch.setattr(dr, "report_usage", lambda what, **_: reported.append(what))
    assert house.judge(app()) is None
    await house.set({**house.od.options["devices"], device.id: {"rule": "must_stay_on"}})
    assert house.judge(app()) == APP_NEEDED
    assert not reported


async def test_it_is_looked_at_again_just_before_the_stop(hass: HomeAssistant, house: House) -> None:
    await house.start()
    MockConfigEntry(domain="sim_other", data={"host": "abcd1234-sim-slicer"}).add_to_hass(hass)
    await house.off()
    await house.later(3600)
    assert house.did == [] and house.lines() == [("app_kept", "Not stopped, it is needed: Sim Slicer")]


# ---------------------------------------------------------------------- the rule and who may see it


def test_only_in_the_rule_of_one_device_that_can_go_off_duty() -> None:
    assert RULE_SCHEMA(RULE) == RULE
    for wrong in ({"rule": "must_stay_on", "stop_app": SLICER}, {**RULE, "stop_app": "a b"}, {**RULE, "stop_app": ""}):
        with pytest.raises(Exception, match=r"."):
            RULE_SCHEMA(wrong)
    with pytest.raises(Exception, match=r"."):
        GROUP_RULE_SCHEMA(RULE)
    # Never copied to another device, and one it has itself stays.
    assert "stop_app" not in _copied_rule(RULE, {})
    assert _copied_rule(PLUG, {**PLUG, "stop_app": "own"})["stop_app"] == "own"


async def test_choosing_one(
    hass: HomeAssistant, house: House, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    house.apps |= {"ab_broker": app("ab_broker", name="Broker"), "ab_cups": app("ab_cups", name="A printer server")}
    await house.start(PLUG)
    client = await hass_ws_client(hass)

    async def ask(kind: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": f"off_duty/{kind}", "device_id": house.ids[0], **data})
        return await client.receive_json()

    rule = {**PLUG, "stop_app": SLICER}
    assert [a["name"] for a in (await ask("apps"))["result"]["apps"]] == ["A printer server", "Sim Slicer"]
    assert (await ask("rule/set", rule={**rule, "stop_app": "ab_broker"}))["error"]["code"] == APP_SYSTEM
    assert (await ask("rule/set", rule={**rule, "stop_app": "gone"}))["error"]["code"] == APP_UNKNOWN
    assert (await ask("rule/set", rule=rule))["success"]
    await hass.async_block_till_done()
    # What it has already does not stand in the way of another change.
    house.apps[SLICER].uart = True
    assert (await ask("rule/set", rule={**rule, "boot_delay": 5}))["success"]
    await hass.async_block_till_done()
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    await reader.send_json_auto_id({"type": "off_duty/apps", "device_id": house.ids[0]})
    assert (await reader.receive_json())["error"]["code"] == "unauthorized"


async def test_the_options_dialog(hass: HomeAssistant, house: House) -> None:
    await house.start()
    options = hass.config_entries.options
    for app_now, kept in ((SLICER, SLICER), (None, None)):
        flow = (await options.async_init(house.od.entry_id))["flow_id"]
        await options.async_configure(flow, {"next_step_id": "add_device"})
        form = await options.async_configure(flow, {"device": house.ids[0], "rule": "plug_off"})
        fields = {str(key): key for key in form["data_schema"].schema}
        assert fields["stop_app"].description == {"suggested_value": SLICER}
        data = {"entity": "switch.lounge_tv"} | ({"stop_app": app_now} if app_now else {})
        done = await options.async_configure(flow, data)
        assert done["type"] is FlowResultType.CREATE_ENTRY
        await hass.async_block_till_done()
        assert house.od.options["devices"][house.ids[0]].get("stop_app") == kept


async def test_readers_and_diagnostics_do_not_name_it(hass: HomeAssistant, house: House) -> None:
    house.apps[SLICER].options = {"password": "MARKER-1"}
    await house.start()
    await house.off()
    snapshot = house.manager.snapshot()
    assert snapshot["devices"][0]["app"] == {"slug": SLICER, "name": "Sim Slicer", "stopped": True}
    seen = json.dumps([for_reader(snapshot), log_for_reader(house.manager.log)], default=str)
    assert "app_stopped" in seen
    told = json.dumps(await async_get_config_entry_diagnostics(hass, house.od), default=str)
    assert '"stop_app": "app_1"' in told and '"ours": true' in told
    for text in (seen, told):
        assert SLICER not in text and "MARKER-1" not in text
    assert "Sim Slicer" not in seen


async def test_an_import_shows_it_and_the_yaml_leaves_it_out(
    hass: HomeAssistant, house: House, hass_ws_client: Any
) -> None:
    await house.start(PLUG)
    client = await hass_ws_client(hass)
    device = {"id": house.ids[0], "name": "Lounge Tv", "integration": FAKE}
    text = json.dumps(_file([(device, RULE)]))
    await client.send_json_auto_id({"type": "off_duty/import/check", "text": text})
    found = (await client.receive_json())["result"]["items"][0]
    assert found["acts"] == [{"what": "stop_app", "app": SLICER}]
    assert ACTS in automation(hass, RULE, "Lounge TV", "input_boolean.x")[1]


async def test_no_visit_at_night_without_the_app(house: House) -> None:
    await house.start()
    await house.off()
    assert house.manager.apps.stopped_for(house.entry.entry_id)
    with patch.object(house.manager.visits, "_rests", return_value=True):
        assert not house.manager.visits._may(house.entry.entry_id, [], dt_util.utcnow())


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 takes the key for a part of the condition, and goes by the plug as before."""
    old = _version("v1.0.1", tmp_path)
    now = dt_util.utcnow()
    for plug, off in (("on", False), ("off", True)):
        (condition,) = old.conditions(RULE)
        said = old.rule_says_off(
            condition,
            entity_state=plug,
            sun_state=None,
            switch_on=False,
            local=now,
            now=now,
            track=old.PowerTrack(),
        )
        assert old.combine(RULE, [said])[0] is off


async def test_a_note_that_makes_no_sense_is_left_out() -> None:
    assert Stopped.restored("x") is None
    one = Stopped.restored({"since": "never", "entries": [1, "a"], "tries": "x"})
    assert one.ours and one.entries == ["a"] and one.tries == 0 and one.since.tzinfo
