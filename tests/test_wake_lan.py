"""A device that is started over the network (`wake_lan`): when, in which order, and that its address stays private."""

from __future__ import annotations

import asyncio
import json
import logging
from collections.abc import Iterator
from datetime import timedelta
from ipaddress import IPv4Address
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, patch

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import wake_lan
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import CONF_DEVICES, DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import unloaded_entries
from custom_components.off_duty.rules import conditions
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version
from .test_wake_switch import PLUG, Plugs, plugs  # noqa: F401

LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
# Invented, and marked as such: the second lowest bit of the first byte says that nobody was given it.
MAC, OTHER = "02:00:5e:00:53:01", "02:00:5e:00:53:02"
RAW = bytes.fromhex("02005e005301")
# Holds until 22:00 every day. `NOON` is in the middle.
DAY = {"rule": "times", "start": "08:00", "end": "22:00", "wake_lan": True}
OWN = {"rule": "plug_off", "entity": PLUG, "wake_lan": True}


class Air:
    """What would go over the network. Nothing in these tests opens a real socket."""

    def __init__(self) -> None:
        self.sent: list[tuple[bytes, tuple[str, int]]] = []
        self.waits: list[float] = []
        self.error: OSError | None = None
        self.opens: OSError | None = None

    def __enter__(self) -> Air:
        return self

    def __exit__(self, *_: object) -> None:
        pass

    def open(self) -> Air:
        if self.opens:
            raise self.opens
        return self

    def sendto(self, data: bytes, to: tuple[str, int]) -> int:
        if self.error:
            raise self.error
        self.sent.append((data, to))
        return len(data)

    @property
    def calls(self) -> int:
        """How often a device was called, with three signals each."""
        assert len(self.sent) % wake_lan.SIGNALS == 0
        return len(self.sent) // wake_lan.SIGNALS


@pytest.fixture(autouse=True)
def air() -> Iterator[Air]:
    air = Air()

    async def sleep(seconds: float) -> None:
        air.waits.append(seconds)
        await asyncio.sleep(0)

    with (
        patch.object(wake_lan, "_socket", air.open),
        patch.object(wake_lan, "sleep", sleep),
        patch.object(
            wake_lan.network, "async_get_ipv4_broadcast_addresses", AsyncMock(return_value={IPv4Address("192.0.2.255")})
        ),
    ):
        yield air


def _give(hass: HomeAssistant, key: str, *macs: str, domain: str = "fake_integration") -> str:
    found = device_id(hass, key) if domain == "fake_integration" else device_id(hass, key, domain)
    connections = {(dr.CONNECTION_NETWORK_MAC, mac) for mac in macs}
    dr.async_get(hass).async_update_device(found, new_connections=connections)
    return found


async def _settle(hass: HomeAssistant) -> None:
    await hass.async_block_till_done(wait_background_tasks=True)


async def _pc(hass: HomeAssistant, rule: dict, *macs: str, plug: str = "off", **options: Any) -> tuple[Any, Any, Any]:
    install_fake(hass)
    hass.states.async_set(PLUG, plug)
    entry = await add_fake_entry(hass, ["office_pc"])
    found = _give(hass, "office_pc", *(macs or (MAC,)))
    od = await add_off_duty(hass, {found: rule}, **options)
    await evaluate(hass, od)
    await _settle(hass)
    return entry, od, od.runtime_data.devices[found]


async def _wake(hass: HomeAssistant, device: str, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [device], **data}, blocking=True)
    await _settle(hass)


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await _settle(hass)


async def _at(hass: HomeAssistant, freezer: FrozenDateTimeFactory, clock: str, od: Any = None) -> None:
    """The next time the clock at home says so."""
    hour, minute = map(int, clock.split(":"))
    now = dt_util.now()
    at = now.replace(hour=hour, minute=minute, second=1, microsecond=0)
    freezer.move_to(at if at > now else at + timedelta(days=1))
    async_fire_time_changed(hass)
    await _settle(hass)
    if od:
        await evaluate(hass, od)
        await _settle(hass)


def _signals(od: Any) -> list[tuple[str, str]]:
    return [(x["action"], x["reason"]) for x in od.runtime_data.log if x["action"].startswith("signal")]


# ---------------------------------------------------------------------- the signal


def test_what_is_sent() -> None:
    assert wake_lan.signal(RAW) == b"\xff" * 6 + RAW * 16 and len(wake_lan.signal(RAW)) == 102


async def test_three_signals_to_every_network(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, _od, state = await _pc(hass, DAY)
    networks = {IPv4Address("192.0.2.255"), IPv4Address("255.255.255.255")}
    with patch.object(wake_lan.network, "async_get_ipv4_broadcast_addresses", AsyncMock(return_value=networks)):
        await _wake(hass, state.device_id)
    assert [data for data, _ in air.sent] == [wake_lan.signal(RAW)] * 6
    assert sorted({to for _, to in air.sent}) == [("192.0.2.255", 9), ("255.255.255.255", 9)]
    assert air.waits == [1, 1]


@pytest.mark.parametrize(
    ("macs", "count"),
    [
        ((MAC,), 1),
        ((MAC, OTHER), 2),
        (("02-00-5E-00-53-01",), 1),
        (("00:00:00:00:00:00",), 0),
        (("ff:ff:ff:ff:ff:ff",), 0),
        (("01:00:5e:00:00:01",), 0),
        (("not an address",), 0),
        (("02:00:5e:00:53",), 0),
        (tuple(f"02:00:5e:00:54:0{n}" for n in range(5)), 0),
        ((), 0),
    ],
)
async def test_which_addresses(hass: HomeAssistant, macs: tuple[str, ...], count: int) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_pc"])
    found = _give(hass, "office_pc", *macs)
    assert len(wake_lan.addresses(hass, found)) == count
    assert wake_lan.addresses(hass, "nobody") == []


# ---------------------------------------------------------------------- a wake


async def test_a_wake_sends_it_and_waits_the_boot_delay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, od, state = await _pc(hass, DAY)
    assert state.off_duty and entry.state is NOT_LOADED and air.sent == []
    await _wake(hass, state.device_id)
    assert air.calls == 1 and not state.off_duty and entry.state is NOT_LOADED
    setup_at = od.runtime_data.attributes(state)["setup_at"]
    assert setup_at == (dt_util.utcnow() + timedelta(seconds=60)).isoformat()
    await _pass(hass, freezer, 30)
    await evaluate(hass, od)
    assert entry.state is NOT_LOADED and od.runtime_data.attributes(state)["setup_at"] == setup_at
    await _pass(hass, freezer, 31)
    assert entry.state is LOADED and air.calls == 1
    assert _signals(od) == [("signal_sent", "Woken by hand")]


async def test_somebody_who_does_not_want_to_wait(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, _od, state = await _pc(hass, DAY)
    await _wake(hass, state.device_id)
    await _pass(hass, freezer, 5)
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and air.calls == 1


async def test_without_the_key_nothing_changes(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, _od, state = await _pc(hass, {k: v for k, v in DAY.items() if k != "wake_lan"})
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and air.sent == []


async def test_a_device_without_an_address_is_woken_as_ever(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, od, state = await _pc(hass, DAY, "ff:ff:ff:ff:ff:ff")
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and air.sent == []
    assert _signals(od) == [("signal_failed", wake_lan.NO_ADDRESS)]


@pytest.mark.parametrize("where", ["error", "opens"])
async def test_a_network_error_does_not_stop_the_wake(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    air: Air,
    where: str,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.DEBUG)
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, od, state = await _pc(hass, DAY)
    setattr(air, where, OSError(101, "Network is unreachable"))
    await _wake(hass, state.device_id)
    assert not state.off_duty and _signals(od) == [("signal_failed", wake_lan.NOT_TAKEN)]
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED
    assert "Network is unreachable" in caplog.text


async def test_the_wake_does_not_wait_for_the_network(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, od, state = await _pc(hass, DAY)
    go_on = asyncio.Event()

    async def hangs(_hass: HomeAssistant) -> set[IPv4Address]:
        await go_on.wait()
        return {IPv4Address("192.0.2.255")}

    with patch.object(wake_lan.network, "async_get_ipv4_broadcast_addresses", hangs):
        await hass.services.async_call(DOMAIN, "wake", {"device_id": [state.device_id]}, blocking=True)
        assert not state.off_duty and air.sent == []
        # A second wake meanwhile does not send it twice.
        await hass.services.async_call(DOMAIN, "wake", {"device_id": [state.device_id]}, blocking=True)
        go_on.set()
        await _settle(hass)
    assert air.calls == 1 and len(_signals(od)) == 1


async def test_the_signal_outlives_a_reload(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, od, state = await _pc(hass, DAY)
    go_on = asyncio.Event()

    async def hangs(_hass: HomeAssistant) -> set[IPv4Address]:
        await go_on.wait()
        return {IPv4Address("192.0.2.255")}

    with patch.object(wake_lan.network, "async_get_ipv4_broadcast_addresses", hangs):
        await hass.services.async_call(DOMAIN, "wake", {"device_id": [state.device_id]}, blocking=True)
        assert await hass.config_entries.async_reload(od.entry_id)
        assert air.sent == []
        go_on.set()
        await _settle(hass)
    assert air.calls == 1 and _signals(od) == [("signal_sent", "Woken by hand")]
    assert hass.data[DOMAIN]["calls"] == {}


async def test_the_plug_first(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    air: Air,
    plugs: Plugs,  # noqa: F811
) -> None:
    entry, od, state = await _pc(hass, {**OWN, "wake_switch": PLUG})
    plugs.how = "hangs"
    call = hass.async_create_task(
        hass.services.async_call(DOMAIN, "wake", {"device_id": [state.device_id]}, blocking=True)
    )
    for _ in range(500):
        await asyncio.sleep(0)
    asked, sent = list(plugs.on), list(air.sent)
    plugs.go_on.set()
    await call
    assert asked == [PLUG] and sent == []
    await _settle(hass)
    assert air.calls == 1 and air.waits[0] == wake_lan.POWER_SECONDS
    actions = [x["action"] for x in od.runtime_data.log]
    assert actions[-2:] == ["turned_on", "signal_sent"] and entry.state is NOT_LOADED
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED and air.calls == 1


async def test_a_short_boot_delay_and_the_plug(
    hass: HomeAssistant,
    air: Air,
    plugs: Plugs,  # noqa: F811
) -> None:
    _entry, _od, state = await _pc(hass, {**OWN, "wake_switch": PLUG, "boot_delay": 6})
    await _wake(hass, state.device_id)
    assert air.calls == 1 and air.waits[0] == 3


async def test_a_plug_that_fails_gives_no_power(
    hass: HomeAssistant,
    air: Air,
    plugs: Plugs,  # noqa: F811
) -> None:
    entry, od, state = await _pc(hass, {**OWN, "wake_switch": PLUG})
    plugs.how = "fails"
    await _wake(hass, state.device_id)
    assert air.sent == [] and _signals(od) == [] and entry.state is LOADED


async def test_a_plug_that_is_on_already(
    hass: HomeAssistant,
    air: Air,
    plugs: Plugs,  # noqa: F811
) -> None:
    _entry, _od, state = await _pc(hass, {"rule": "manual", "wake_switch": PLUG, "wake_lan": True}, plug="on")
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await _wake(hass, state.device_id)
    assert plugs.on == [] and air.calls == 1 and air.waits == [1, 1]


async def test_a_device_that_is_only_marked(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, _od, state = await _pc(hass, {**DAY, "mark_only": True})
    assert state.off_duty and entry.state is LOADED
    await _wake(hass, state.device_id)
    assert air.calls == 1 and not state.off_duty


async def test_a_rule_on_trial_sends_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    until = (dt_util.utcnow() + timedelta(days=3)).isoformat()
    _entry, od, state = await _pc(hass, {**DAY, "trial_until": until})
    await _wake(hass, state.device_id)
    await _at(hass, freezer, "22:00", od)
    assert air.sent == []


# ---------------------------------------------------------------------- back by itself


async def test_a_time_that_ends(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, od, state = await _pc(hass, DAY)
    await _at(hass, freezer, "22:00")
    assert not state.off_duty and entry.state is NOT_LOADED
    assert air.calls == 1 and _signals(od) == [("signal_sent", "Back on duty")]
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED and air.calls == 1
    # And the next day again.
    await _at(hass, freezer, "08:00")
    assert state.off_duty
    await _at(hass, freezer, "22:00")
    assert air.calls == 2


async def test_a_plug_that_comes_on_needs_no_signal(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    entry, od, state = await _pc(hass, OWN)
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    await _settle(hass)
    assert not state.off_duty
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED and air.sent == []


async def test_a_rule_that_reads_a_plug_as_well_needs_none(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    rule = {**DAY, "join": "or", "second": {"rule": "plug_off", "entity": PLUG}}
    _entry, od, state = await _pc(hass, rule, plug="on")
    await _at(hass, freezer, "22:00", od)
    assert not state.off_duty and air.sent == []


async def test_what_was_set_by_hand_ends(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    """Whatever the rule reads: somebody said when, and nothing says that the device is on."""
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, od, state = await _pc(hass, OWN, plug="on")
    today = dt_util.now().date().isoformat()
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id], "until": today}, blocking=True)
    assert state.off_duty
    await _at(hass, freezer, "00:00", od)
    assert not state.off_duty and air.calls == 1


async def test_a_planned_time_ends(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, od, state = await _pc(hass, OWN, plug="on")
    now = dt_util.utcnow()
    await od.runtime_data.async_plan([state.device_id], now + timedelta(minutes=5), now + timedelta(minutes=30))
    await _pass(hass, freezer, 301)
    assert state.off_duty and air.sent == []
    await _pass(hass, freezer, 1500)
    assert not state.off_duty and air.calls == 1


async def test_a_holiday_ends(hass: HomeAssistant, air: Air) -> None:
    _entry, od, state = await _pc(hass, OWN, plug="on")
    await od.runtime_data.async_start_holiday([state.device_id], None)
    await _settle(hass)
    assert state.off_duty
    await od.runtime_data.async_end_holiday()
    await _settle(hass)
    assert not state.off_duty and air.calls == 1


async def test_a_device_that_was_seen_is_on(hass: HomeAssistant, air: Air) -> None:
    _entry, od, state = await _pc(hass, {**OWN, "mark_only": True}, plug="on")
    hass.states.async_set("sensor.office_pc", "unavailable")
    await od.runtime_data.async_set([state.device_id], None, True)
    assert state.off_duty
    hass.states.async_set("sensor.office_pc", "42")
    await evaluate(hass, od)
    await _settle(hass)
    assert not state.off_duty and air.sent == []


async def test_a_pause_wakes_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, od, state = await _pc(hass, DAY)
    await od.runtime_data.async_pause()
    await _settle(hass)
    assert entry.state is LOADED and not state.off_duty and air.sent == []
    await od.runtime_data.async_resume()
    await _settle(hass)
    assert state.off_duty and air.sent == []


async def test_an_exception_by_the_clock_wakes_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    rule = {
        "rule": "unless",
        "condition": {"rule": "plug_off", "entity": PLUG},
        "unless": [
            {"rule": "times", "start": "18:00", "end": "19:00"},
            {"rule": "entity", "entity": "switch.x", "state": "on"},
        ],
        "wake_lan": True,
    }
    hass.states.async_set("switch.x", "off")
    _entry, od, state = await _pc(hass, rule)
    assert state.off_duty
    await _at(hass, freezer, "18:00", od)
    assert not state.off_duty and air.calls == 1
    await _at(hass, freezer, "19:00", od)
    assert state.off_duty
    # One that reads an entity: something came on, so nothing is sent.
    hass.states.async_set("switch.x", "on")
    await evaluate(hass, od)
    await _settle(hass)
    assert not state.off_duty and air.calls == 1


async def test_an_early_start_wakes_it_then_and_not_twice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, od, state = await _pc(hass, {**DAY, "start_early": 10})
    await _at(hass, freezer, "21:50", od)
    assert state.off_duty and _signals(od) == [("signal_sent", "Its rule ends soon")]
    await _at(hass, freezer, "22:00", od)
    assert not state.off_duty and air.calls == 1


async def test_a_reload_wakes_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    freezer.move_to("2026-12-28 12:00:00-08:00")
    _entry, od, state = await _pc(hass, DAY)
    assert await hass.config_entries.async_reload(od.entry_id)
    await evaluate(hass, od)
    await _settle(hass)
    assert od.runtime_data.devices[state.device_id].off_duty and air.sent == []
    # And in the boot delay of a device that was woken.
    await _wake(hass, state.device_id)
    assert await hass.config_entries.async_reload(od.entry_id)
    await evaluate(hass, od)
    await _settle(hass)
    assert air.calls == 1


async def test_a_rule_that_ended_while_home_assistant_was_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    """What had it off duty is stored, so a plug that came on meanwhile sends nothing and a time does."""
    freezer.move_to("2026-12-28 12:00:00-08:00")
    entry, od, state = await _pc(hass, DAY)
    await od.runtime_data._save_now()
    assert await hass.config_entries.async_unload(od.entry_id)
    await _settle(hass)
    unloaded_entries(hass).clear()
    freezer.move_to("2026-12-28 23:00:00-08:00")
    hass.set_state(CoreState.starting)
    assert await hass.config_entries.async_setup(od.entry_id)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await _settle(hass)
    await evaluate(hass, od)
    await _settle(hass)
    assert not od.runtime_data.devices[state.device_id].off_duty and air.calls == 1
    assert entry.state in (LOADED, NOT_LOADED)


# ---------------------------------------------------------------------- with the start order


async def test_with_a_device_that_has_to_be_back_first(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air
) -> None:
    """By itself: sent at once, and again when the network switch it waited for is back. By hand: once, at once."""
    freezer.move_to("2026-12-28 12:00:00-08:00")
    ids = {}
    entries = {}
    for key in ("router", "nas"):
        install_fake(hass, f"fake_{key}")
        entries[key] = await add_fake_entry(hass, [key], f"fake_{key}")
        ids[key] = _give(hass, key, MAC if key == "nas" else OTHER, domain=f"fake_{key}")
    router = {"rule": "times", "start": "08:00", "end": "22:00", "boot_delay": 40}
    nas = {**DAY, "boot_delay": 10, "start_after": [ids["router"]]}
    od = await add_off_duty(hass, {ids["router"]: router, ids["nas"]: nas})
    await evaluate(hass, od)
    await _at(hass, freezer, "22:00", od)
    assert air.calls == 1
    for _ in range(12):
        await _pass(hass, freezer, 5)
    assert [entries[k].state for k in ("router", "nas")] == [LOADED, LOADED]
    assert air.calls == 2 and {data for data, _ in air.sent} == {wake_lan.signal(RAW)}

    await _at(hass, freezer, "08:00", od)
    await _at(hass, freezer, "12:00", od)
    air.sent.clear()
    await _wake(hass, ids["nas"])
    assert air.calls == 1 and entries["nas"].state is NOT_LOADED
    await _pass(hass, freezer, 11)
    # Its own boot delay, and nobody else's.
    assert entries["nas"].state is LOADED and entries["router"].state is NOT_LOADED and air.calls == 1


# ---------------------------------------------------------------------- a label


async def test_a_rule_for_a_label(hass: HomeAssistant, freezer: FrozenDateTimeFactory, air: Air) -> None:
    """Each device gets its own signal. One without a network card is woken as ever, and the log says nothing of it."""
    freezer.move_to("2026-12-28 12:00:00-08:00")
    label = lr.async_get(hass).async_create("Office").label_id
    ids, entries = {}, {}
    for key, macs in {"pc": (MAC,), "screen": (), "laptop": (OTHER,)}.items():
        install_fake(hass, f"fake_{key}")
        entries[key] = await add_fake_entry(hass, [key], f"fake_{key}")
        ids[key] = _give(hass, key, *macs, domain=f"fake_{key}")
        dr.async_get(hass).async_update_device(ids[key], labels={label})
    od = await add_off_duty(hass, {}, groups=[{"label": label, **DAY}])
    await evaluate(hass, od)
    manager = od.runtime_data
    assert all(manager.devices[i].off_duty and manager.devices[i].source for i in ids.values())
    shown = {d["id"]: d["wake_lan"] for d in manager.snapshot()["devices"]}
    assert [shown[ids[k]] for k in ("pc", "screen", "laptop")] == [True, False, True]

    await _wake(hass, ids["screen"])
    assert entries["screen"].state is LOADED and air.sent == [] and _signals(od) == []
    await _wake(hass, ids["pc"])
    assert entries["pc"].state is NOT_LOADED and {data for data, _ in air.sent} == {wake_lan.signal(RAW)}
    air.sent.clear()
    await _pass(hass, freezer, 61)
    await _at(hass, freezer, "22:00", od)
    # Only the one that was still off duty comes back now.
    assert {data for data, _ in air.sent} == {wake_lan.signal(bytes.fromhex(OTHER.replace(":", "")))}
    assert [action for action, _ in _signals(od)] == ["signal_sent", "signal_sent"]


async def test_the_tidy_up_advice_takes_it_along(hass: HomeAssistant) -> None:
    """Four devices with the same rule could have one for their room, with the signal in it."""
    room = ar.async_get(hass).async_create("Office").id
    rules = {}
    for n in range(4):
        install_fake(hass, f"fake_{n}")
        await add_fake_entry(hass, [f"pc_{n}"], f"fake_{n}")
        found = _give(hass, f"pc_{n}", f"02:00:5e:00:55:0{n}", domain=f"fake_{n}")
        dr.async_get(hass).async_update_device(found, area_id=room)
        rules[found] = dict(DAY)
    od = await add_off_duty(hass, rules)
    (one,) = od.runtime_data.snapshot()["suggestions"]["tidy"]
    assert one["rule"]["wake_lan"] is True


# ---------------------------------------------------------------------- the rule


def test_what_a_rule_may_have() -> None:
    assert RULE_SCHEMA(dict(DAY)) == DAY
    assert "wake_lan" not in RULE_SCHEMA({**DAY, "wake_lan": False})
    for bad in ({**DAY, "wake_lan": MAC}, {"rule": "must_stay_on", "wake_lan": True}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(bad)
    # For a label or a room as well: each device has its own network card.
    assert GROUP_RULE_SCHEMA(dict(DAY)) == DAY


def test_a_copy_for_another_device_has_its_own() -> None:
    assert "wake_lan" not in _copied_rule(DAY, {"rule": "manual"})
    assert _copied_rule({"rule": "manual"}, DAY)["wake_lan"] is True


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    old = _version("v1.0.1", tmp_path)
    assert [c["rule"] for c in old.conditions(DAY)] == [c["rule"] for c in conditions(DAY)] == ["times"]


async def test_the_address_is_private(
    hass: HomeAssistant, hass_ws_client: Any, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG, "custom_components.off_duty")
    _entry, od, state = await _pc(hass, {"rule": "manual", "wake_lan": True})
    await od.runtime_data.async_set([state.device_id], None, False)
    await _wake(hass, state.device_id)
    manager = od.runtime_data
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/device", "device_id": state.device_id})
    info = (await client.receive_json())["result"]
    assert info["wake_lan"] is True
    await client.send_json_auto_id({"type": "off_duty/export"})
    export = (await client.receive_json())["result"]
    assert export["rules"][0]["rule"]["wake_lan"] is True
    snapshot = manager.snapshot()
    said = {
        "editor": info,
        "export": export,
        "snapshot": snapshot,
        "log": manager.log,
        "attributes": [s.attributes for s in hass.states.async_all() if "off_duty" in s.entity_id],
        "diagnostics": await async_get_config_entry_diagnostics(hass, od),
        "options": dict(od.options),
        "reader": for_reader(snapshot),
        "reader's log": log_for_reader(manager.log),
        "system log": [r.getMessage() for r in caplog.records if r.name.startswith("custom_components.off_duty")],
    }
    for where, what in said.items():
        text = json.dumps(what, default=str).lower().replace("-", "").replace(":", "")
        assert MAC.replace(":", "") not in text, where
    assert "wake_lan" not in json.dumps(for_reader(snapshot))
    assert snapshot["devices"][0]["wake_lan"] is True
    assert said["diagnostics"] and any(line["action"] == "signal_sent" for line in log_for_reader(manager.log))


async def test_an_import_says_that_it_would_start_the_device(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _entry, od, state = await _pc(hass, {"rule": "manual"})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/export"})
    file = (await client.receive_json())["result"]
    file["rules"][0]["rule"]["wake_lan"] = True
    await client.send_json_auto_id({"type": "off_duty/import/check", "text": json.dumps(file)})
    answer = await client.receive_json()
    assert answer["success"], answer
    assert [act["what"] for item in answer["result"]["items"] for act in item.get("acts") or []] == ["wake_lan"]
    assert od.options[CONF_DEVICES][state.device_id] == {"rule": "manual"}


@pytest.mark.parametrize("known", [True, False])
async def test_the_options_flow(hass: HomeAssistant, known: bool) -> None:
    """The choice is there for a device with an address, and for a rule that has it already."""
    _entry, od, state = await _pc(hass, {"rule": "manual"}, MAC if known else "ff:ff:ff:ff:ff:ff")

    options = hass.config_entries.options

    async def form() -> Any:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        return await options.async_configure(flow["flow_id"], {"device": state.device_id, "rule": "manual"})

    flow = await form()
    assert ("wake_lan" in flow["data_schema"].schema) is known
    if not known:
        options.async_abort(flow["flow_id"])
        return
    flow = await options.async_configure(flow["flow_id"], {"wake_lan": True})
    assert flow["type"] == "create_entry"
    await _settle(hass)
    assert od.options[CONF_DEVICES][state.device_id] == {"rule": "manual", "wake_lan": True}
    # Its address is not there at the moment: a rule that is changed here keeps the choice.
    _give(hass, "office_pc")
    flow = await form()
    assert "wake_lan" in flow["data_schema"].schema
    flow = await options.async_configure(flow["flow_id"], {})
    assert flow["type"] == "create_entry"
    assert od.options[CONF_DEVICES][state.device_id]["wake_lan"] is True
