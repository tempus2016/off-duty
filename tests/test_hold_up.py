"""Off Duty under bad circumstances: integrations that hang or refuse, a stop in the middle of a pass, odd readings."""

from __future__ import annotations

import asyncio
from collections.abc import Callable
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant import config_entries
from homeassistant.config_entries import ConfigEntry, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.exceptions import ConfigEntryError
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockModule,
    MockPlatform,
    async_fire_time_changed,
    mock_integration,
    mock_platform,
)

from custom_components.off_duty import entries
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import unloaded_entries
from custom_components.off_duty.pings import refused_host
from custom_components.off_duty.rules import to_float

from .conftest import FAKE, FakeFlow, FakeSensor, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.plug"
AT_ONCE = {"rule": "plug_off", "entity": PLUG, "boot_delay": 0}


class Gate:
    """Holds up the integration that starts or stops, until it is opened."""

    def __init__(self) -> None:
        self.start = self.stop = self.refuse = self.fail = False
        self.entered, self.go = asyncio.Event(), asyncio.Event()

    async def wait(self) -> None:
        self.entered.set()
        await self.go.wait()

    def open(self) -> None:
        self.start = self.stop = False
        self.go.set()


def install_slow(hass: HomeAssistant, domain: str = FAKE) -> Gate:
    gate = Gate()

    async def setup_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        if gate.start:
            await gate.wait()
            if gate.fail:
                raise ConfigEntryError("no")
        await hass.config_entries.async_forward_entry_setups(entry, ["sensor"])
        return True

    async def unload_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
        if gate.stop:
            await gate.wait()
        return not gate.refuse and await hass.config_entries.async_unload_platforms(entry, ["sensor"])

    async def sensors(hass: HomeAssistant, entry: ConfigEntry, add_entities: Callable) -> None:
        add_entities([FakeSensor(key, domain) for key in entry.data["devices"]])

    module = MockModule(domain, async_setup_entry=setup_entry, async_unload_entry=unload_entry)
    mock_integration(hass, module, built_in=False)
    mock_platform(hass, f"{domain}.sensor", MockPlatform(async_setup_entry=sensors))
    mock_platform(hass, f"{domain}.config_flow", None)
    config_entries.HANDLERS[domain] = FakeFlow
    return gate


async def go(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: int, step: int = 5) -> None:
    for _ in range(0, seconds, step):
        freezer.tick(timedelta(seconds=step))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()


async def turns(number: int = 20) -> None:
    for _ in range(number):
        await asyncio.sleep(0)


async def look(freezer: FrozenDateTimeFactory, manager: Any) -> None:
    """One pass, with a clock that goes on while it waits for an integration."""
    running = asyncio.create_task(manager.async_evaluate())
    for _ in range(20):
        await turns()
        if running.done():
            break
        freezer.tick(timedelta(seconds=10))
    assert running.done()
    await running


# ---------------------------------------------------------------------- a plug that follows its own device


@pytest.mark.parametrize("how", ["group", "own"])
async def test_a_plug_that_follows_its_device_stays_loaded(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory, how: str
) -> None:
    """Unloaded, the plug could never say that the PC is on again, and both would stay unloaded for good."""
    install_fake(hass)
    install_fake(hass, "fake_plug")
    pc, plug = await add_fake_entry(hass, ["pc"]), await add_fake_entry(hass, ["office_plug"], "fake_plug")
    pc_id, plug_id = device_id(hass, "pc"), device_id(hass, "office_plug", "fake_plug")
    area = ar.async_get(hass).async_create("Office")
    dr.async_get(hass).async_update_device(plug_id, area_id=area.id)
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    power = {"rule": "plug_power", "entity": "sensor.office_plug", "watts": 3, "minutes": 1}
    target = {"type": "off_duty/rule/set", "device_id": plug_id}
    if how == "group":
        target = {"type": "off_duty/group/set", "area": area.id}
    for message in (
        {"type": "off_duty/rule/set", "device_id": pc_id, "rule": power},
        {**target, "rule": {"rule": "follows", "device": pc_id}},
    ):
        await client.send_json_auto_id(message)
        assert (await client.receive_json())["success"]
        await hass.async_block_till_done()
    hass.states.async_set("sensor.office_plug", "0.5")
    await go(hass, freezer, 120)
    manager = od.runtime_data
    assert pc.state is ConfigEntryState.NOT_LOADED and plug.state is ConfigEntryState.LOADED
    assert manager.devices[plug_id].off_duty
    assert manager.devices[plug_id].note == "Kept loaded because a rule reads it: marked only"
    hass.states.async_set("sensor.office_plug", "80")
    await go(hass, freezer, 120)
    assert pc.state is ConfigEntryState.LOADED and not manager.devices[plug_id].off_duty


async def test_two_devices_that_read_each_other_are_not_both_unloaded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    first, second = await add_fake_entry(hass, ["one"]), await add_fake_entry(hass, ["two"])
    one, two = device_id(hass, "one"), device_id(hass, "two")
    rules = {
        one: {"rule": "entity", "entity": "sensor.two", "state": "off", "boot_delay": 0},
        two: {"rule": "entity", "entity": "sensor.one", "state": "off", "boot_delay": 0},
    }
    od = await add_off_duty(hass, rules)
    for value, off in (("off", True), ("on", False)):
        hass.states.async_set("sensor.one", value)
        hass.states.async_set("sensor.two", value)
        await go(hass, freezer, 60)
        assert [state.off_duty for state in od.runtime_data.devices.values()] == [off, off]
        assert first.state is second.state is ConfigEntryState.LOADED


# ---------------------------------------------------------------------- stopped in the middle of a pass


@pytest.mark.parametrize("how", ["delete", "disable"])
async def test_nothing_goes_on_after_off_duty_is_gone(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any], how: str
) -> None:
    gate = install_slow(hass)
    gate.fail = True
    hass.states.async_set(PLUG, "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): AT_ONCE})
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    manager = od.runtime_data
    gate.start = True
    hass.states.async_set(PLUG, "on")
    passes = [hass.async_create_task(manager.async_evaluate()) for _ in range(2)]
    await asyncio.wait_for(gate.entered.wait(), 5)
    if how == "delete":
        ending = hass.async_create_task(hass.config_entries.async_remove(od.entry_id))
    else:
        ending = hass.async_create_task(
            hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
        )
    await turns()
    gate.open()
    await asyncio.gather(*passes, ending)
    await hass.config_entries.async_reload(tv.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set(PLUG, "off")
    await go(hass, freezer, 75)
    assert tv.state is ConfigEntryState.LOADED
    if how == "delete":
        assert DOMAIN not in hass_storage


async def test_no_issue_is_left_when_off_duty_is_deleted(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    od = await add_off_duty(hass, {device_id(hass, "freezer"): {"rule": "must_stay_on"}})

    def issues() -> list[str]:
        return [issue_id for domain, issue_id in ir.async_get(hass).issues if domain == DOMAIN]

    hass.states.async_set("sensor.freezer", "unavailable")
    await go(hass, freezer, 400, 20)
    assert issues()
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert not issues()


# ---------------------------------------------------------------------- integrations that hang or refuse


async def test_an_integration_that_hangs_holds_up_nothing_else(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    gate = install_slow(hass)
    install_fake(hass, "fake_freezer")
    hass.states.async_set(PLUG, "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["freezer"], "fake_freezer")
    freezer_id = device_id(hass, "freezer", "fake_freezer")
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): AT_ONCE, freezer_id: {"rule": "must_stay_on"}})
    manager = od.runtime_data
    await look(freezer, manager)
    gate.start = True
    hass.states.async_set(PLUG, "on")
    await look(freezer, manager)
    await look(freezer, manager)
    assert gate.entered.is_set() and tv.state is ConfigEntryState.SETUP_IN_PROGRESS
    hass.states.async_set("sensor.freezer", "unavailable")
    for _ in range(3):
        freezer.tick(timedelta(minutes=3))
        await look(freezer, manager)
    assert manager.devices[freezer_id].missing
    # Off again meanwhile: nothing piles up behind the one that hangs.
    hass.states.async_set(PLUG, "off")
    await look(freezer, manager)
    assert list(entries.busy_entries(hass)) == [tv.entry_id]
    gate.open()
    await turns()
    await hass.async_block_till_done()
    assert not entries.busy_entries(hass)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED and tv.entry_id in unloaded_entries(hass)


async def test_an_early_start_that_hangs_until_after_the_rule_ended(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(datetime(2026, 1, 12, 6, 0, tzinfo=ZoneInfo("Europe/London")))
    gate = install_slow(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    rule = {"rule": "times", "start": "23:00", "end": "07:00", "start_early": 5}
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule})
    await evaluate(hass, od)
    state = od.runtime_data.devices[device_id(hass, "lounge_tv")]
    assert tv.state is ConfigEntryState.NOT_LOADED
    gate.start = True
    freezer.tick(timedelta(minutes=56))
    await look(freezer, od.runtime_data)
    assert tv.state is ConfigEntryState.SETUP_IN_PROGRESS and state.off_duty
    assert list(entries.busy_entries(hass)) == [tv.entry_id]
    freezer.tick(timedelta(minutes=5))
    await look(freezer, od.runtime_data)
    assert not state.off_duty and tv.state is ConfigEntryState.SETUP_IN_PROGRESS
    gate.open()
    await turns()
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await go(hass, freezer, 90)
    # It started once, and was left to it.
    assert tv.state is ConfigEntryState.LOADED and not state.early_started and not state.tries
    assert [line["action"] for line in od.runtime_data.log].count("unloaded") == 1


@pytest.mark.parametrize("gone", [False, True])
async def test_an_integration_that_stops_late_is_still_set_up_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, gone: bool
) -> None:
    gate = install_slow(hass)
    hass.states.async_set(PLUG, "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): AT_ONCE})
    gate.stop = True
    hass.states.async_set(PLUG, "off")
    await look(freezer, od.runtime_data)
    assert gate.entered.is_set() and not unloaded_entries(hass)
    if gone:
        await hass.config_entries.async_remove(od.entry_id)
    gate.open()
    await turns()
    await hass.async_block_till_done()
    if not gone:
        assert tv.state is ConfigEntryState.NOT_LOADED and tv.entry_id in unloaded_entries(hass)
        hass.states.async_set(PLUG, "on")
        await go(hass, freezer, 30)
    assert tv.state is ConfigEntryState.LOADED


async def test_automations_come_back_when_the_integration_refused_to_unload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    gate = install_slow(hass)
    gate.refuse = True
    hass.states.async_set(PLUG, "on")
    config = {"alias": "x", "triggers": [{"trigger": "event", "event_type": "e"}], "actions": []}
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {**AT_ONCE, "automations": ["automation.x"]}})
    hass.states.async_set(PLUG, "off")
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.FAILED_UNLOAD and hass.states.get("automation.x").state == "off"
    hass.states.async_set(PLUG, "on")
    await go(hass, freezer, 60)
    assert hass.states.get("automation.x").state == "on"


async def test_a_wake_while_the_integration_is_unloading_skips_the_boot_delay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    gate = install_slow(hass)
    hass.states.async_set(PLUG, "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    tv_id = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {tv_id: {**AT_ONCE, "boot_delay": 900}})
    manager = od.runtime_data
    gate.stop = True
    hass.states.async_set(PLUG, "off")
    running = asyncio.create_task(manager.async_evaluate())
    await asyncio.wait_for(gate.entered.wait(), 5)
    wake = asyncio.create_task(manager.async_wake([tv_id]))
    await turns(5)
    gate.open()
    await asyncio.gather(running, wake)
    await go(hass, freezer, 30)
    assert tv.state is ConfigEntryState.LOADED


# ---------------------------------------------------------------------- the clock, a slow start, odd readings


async def test_a_clock_that_is_set_back_does_not_leave_a_device_unloaded(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): {**AT_ONCE, "boot_delay": 60}})
    await evaluate(hass, od)
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    freezer.move_to(dt_util.utcnow() - timedelta(days=1))
    for _ in range(10):
        freezer.tick(timedelta(seconds=15))
        await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED


async def test_a_slow_start_is_not_a_missing_device(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["freezer"])
    freezer_id = device_id(hass, "freezer")
    await hass.config_entries.async_unload(entry.entry_id)
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {freezer_id: {"rule": "must_stay_on"}})
    await go(hass, freezer, 600, 20)
    assert not od.runtime_data.devices[freezer_id].missing
    # From here it counts.
    hass.set_state(CoreState.running)
    hass.bus.async_fire("homeassistant_started")
    await go(hass, freezer, 240, 20)
    assert not od.runtime_data.devices[freezer_id].missing
    await go(hass, freezer, 120, 20)
    assert od.runtime_data.devices[freezer_id].missing


@pytest.mark.parametrize("reading", ["nan", "inf", "-inf"])
def test_a_reading_that_is_no_amount_says_nothing(reading: str) -> None:
    assert to_float(reading) is None


@pytest.mark.parametrize(
    ("zone", "night", "start", "end"),
    [
        ("Europe/London", (2027, 10, 31), "01:30", "06:00"),
        ("Europe/Berlin", (2027, 10, 31), "02:30", "06:00"),
        ("America/New_York", (2027, 11, 7), "01:30", "06:00"),
        ("Australia/Sydney", (2027, 4, 4), "02:30", "07:00"),
    ],
)
async def test_the_calendar_survives_the_night_the_clock_goes_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, zone: str, night: tuple[int, int, int], start: str, end: str
) -> None:
    await hass.config.async_set_time_zone(zone)
    midnight = datetime(*night, tzinfo=ZoneInfo(zone))
    freezer.move_to(midnight - timedelta(hours=1))
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_off_duty(hass, {device_id(hass, "lounge_tv"): {"rule": "times", "start": start, "end": end}})
    shown = hass.states.get("calendar.off_duty")
    assert shown.attributes["start_time"] == f"{midnight:%Y-%m-%d} {start}:00"
    answer = await hass.services.async_call(
        "calendar",
        "get_events",
        {
            "entity_id": "calendar.off_duty",
            "start_date_time": midnight - timedelta(days=3),
            "end_date_time": midnight + timedelta(days=3),
        },
        blocking=True,
        return_response=True,
    )
    assert len(answer["calendar.off_duty"]["events"]) >= 6


@pytest.mark.parametrize(
    ("host", "refused"),
    [
        ("fe80::1%eth0", None),
        ("192.168.1.1%x.example.com", "host_invalid"),
        ("fe80::1%x.example.com", "host_invalid"),
        ("192.168.1.1", None),
    ],
)
def test_nothing_hides_behind_the_zone_of_an_address(host: str, refused: str | None) -> None:
    assert refused_host(host) == refused
