"""The boot delay can end when the device answers on the network (`boot_answer`): never later, and never on an old answer.

No test sends a real ping: `net` stands in for the network.
"""

from __future__ import annotations

import asyncio
import json
from collections.abc import Iterator
from datetime import timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from icmplib import ICMPSocketError, SocketPermissionError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import unloaded_entries
from custom_components.off_duty.rules import conditions, parts
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.plug"
IP = "192.168.77.40"
PLUG_OFF = {"rule": "plug_off", "entity": PLUG}
RULE = {**PLUG_OFF, "boot_answer": True}
FAIL = f"{FAKE}_fail"
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


class Net:
    """The address of the device: whether it answers, and every ping that was sent."""

    def __init__(self) -> None:
        self.alive = False
        self.pinged: list[str] = []
        self.error: Exception | None = None
        self.allowed = True
        self.sent = True
        self.names: dict[str, list[str]] = {}
        # A ping that waits until the test lets it go on, and how many were ever sent at the same time.
        self.hold: asyncio.Event | None = None
        self.now = self.most = 0

    async def ping(self, address: str, count: int, **_: Any) -> Any:
        if not self.allowed:
            raise SocketPermissionError(True)
        if not count:
            return None
        self.pinged.append(address)
        alive = self.alive
        self.now += 1
        self.most = max(self.most, self.now)
        try:
            if self.hold:
                await self.hold.wait()
        finally:
            self.now -= 1
        if self.error:
            raise self.error
        return SimpleNamespace(packets_sent=count if self.sent else 0, is_alive=alive)

    async def resolve(self, _hass: HomeAssistant, host: str) -> list[str]:
        return self.names.get(host, [])


@pytest.fixture(autouse=True)
def net() -> Iterator[Net]:
    network = Net()
    with (
        patch("custom_components.off_duty.pings.async_ping", network.ping),
        patch("custom_components.off_duty.pings._resolve", network.resolve),
    ):
        yield network


class House:
    """One fake integration with an address, and a clock."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net) -> None:
        self.hass, self.freezer, self.net = hass, freezer, net

    async def start(self, rule: dict, host: str | None = IP, more: dict[str, dict] | None = None, **options: Any):
        """The device is off duty, and its plug is off."""
        install_fake(self.hass)
        self.hass.states.async_set(PLUG, "off")
        rules = {"printer": rule, **(more or {})}
        self.tv = await add_fake_entry(self.hass, list(rules))
        if host:
            self.hass.config_entries.async_update_entry(self.tv, data={**self.tv.data, "host": host})
        self.od = await add_off_duty(self.hass, {device_id(self.hass, k): r for k, r in rules.items()}, **options)
        await evaluate(self.hass, self.od)
        assert self.tv.state is NOT_LOADED and not self.net.pinged
        self.seen = len(self.manager.log)
        self.state = self.manager.devices[device_id(self.hass, "printer")]
        return self

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    async def plug(self, to: str) -> None:
        self.hass.states.async_set(PLUG, to)
        await self.settle()

    async def settle(self) -> None:
        await self.hass.async_block_till_done()
        if not self.net.hold:
            await self.hass.async_block_till_done(wait_background_tasks=True)
        await evaluate(self.hass, self.od)

    async def go(self, seconds: int) -> None:
        for _ in range(seconds):
            self.freezer.tick(timedelta(seconds=1))
            async_fire_time_changed(self.hass)
            await self.settle()

    def log(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.manager.log[self.seen :]]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net) -> House:
    return House(hass, freezer, net)


# ---------------------------------------------------------------------- the point of it


async def test_the_integration_is_set_up_when_the_device_answers(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    assert house.manager.waits_answer(house.state)
    await house.go(9)
    assert house.tv.state is NOT_LOADED and set(net.pinged) == {IP}
    net.alive = True
    # The next ping is at 10 s, and three seconds later it still answers.
    await house.go(2)
    assert house.tv.state is NOT_LOADED
    await house.go(4)
    assert house.tv.state is LOADED
    assert house.log() == [
        ("on_duty", "Rule no longer applies"),
        ("set_up", "It answered after 10 s, 47 s sooner"),
    ]
    assert not house.manager.waits_answer(house.state) and not house.manager.pings.arrivals
    # Nobody is asked after that, and nothing happens at the end of the boot delay.
    count = len(net.pinged)
    await house.go(120)
    assert len(net.pinged) == count and len(house.log()) == 2
    # Ready within that wait, for the boot delay it seems to need.
    assert [(s["seconds"], s["measured"]) for s in house.state.starts] == [(13, False)]


async def test_a_ping_every_five_seconds_and_never_two_at_once(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    await house.go(59)
    assert house.tv.state is NOT_LOADED and len(net.pinged) == 12
    await house.go(3)
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "Back on duty")
    await house.go(30)
    assert len(net.pinged) == 12


async def test_a_ping_that_takes_long_holds_up_the_next_one_and_nothing_else(house: House, net: Net) -> None:
    await house.start(RULE)
    net.hold = asyncio.Event()
    await house.plug("on")
    await house.go(59)
    assert len(net.pinged) == 1 and net.most == 1
    await house.go(3)
    # The boot delay is the longest it waits. The ping is not waited for, and its answer counts for nothing.
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "Back on duty")
    net.hold.set()
    net.hold = None
    await house.go(20)
    assert len(net.pinged) == 1 and len(house.log()) == 2


@pytest.mark.parametrize("rule", [PLUG_OFF, {**RULE, "boot_answer": False}, {**RULE, "boot_delay": 0}])
async def test_without_it_nobody_is_asked(house: House, net: Net, rule: dict) -> None:
    await house.start(rule)
    net.alive = True
    await house.plug("on")
    await house.go(30)
    assert not net.pinged and (house.tv.state is LOADED) == (rule.get("boot_delay") == 0)


# ---------------------------------------------------------------------- an answer that says nothing


async def test_a_device_that_was_never_silent_gets_the_whole_boot_delay(house: House, net: Net) -> None:
    await house.start(RULE)
    net.alive = True
    await house.plug("on")
    await house.go(59)
    assert house.tv.state is NOT_LOADED and not house.manager.waits_answer(house.state)
    await house.go(3)
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "Back on duty")


async def test_a_device_that_still_shuts_down_is_waited_for(house: House, net: Net) -> None:
    """It answers for some seconds, is gone while it restarts, and only what comes after that counts."""
    await house.start(RULE)
    net.alive = True
    await house.plug("on")
    await house.go(12)
    net.alive = False
    await house.go(12)
    assert house.tv.state is NOT_LOADED
    net.alive = True
    await house.go(9)
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "It answered after 25 s, 32 s sooner")


async def test_one_answer_is_not_enough(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    await house.go(4)
    net.alive = True
    await house.go(2)
    net.alive = False
    await house.go(50)
    assert house.tv.state is NOT_LOADED
    await house.go(6)
    assert house.log()[-1] == ("set_up", "Back on duty")


async def test_an_answer_for_an_earlier_boot_delay_counts_for_nothing(house: House, net: Net) -> None:
    """The plug goes on, off and on again while a ping is on its way."""
    await house.start(RULE)
    await house.plug("on")
    net.alive = True
    net.hold = asyncio.Event()
    await house.go(6)
    assert len(net.pinged) == 2
    hold = net.hold
    await house.plug("off")
    assert not house.manager.pings.arrivals
    net.alive, net.hold = False, None
    hold.set()
    await house.go(2)
    assert house.state.off_duty and house.tv.state is NOT_LOADED
    await house.plug("on")
    await house.go(40)
    assert house.tv.state is NOT_LOADED and not house.state.off_duty
    await house.go(22)
    assert house.tv.state is LOADED


async def test_an_answer_after_the_rule_holds_again_sets_nothing_up(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    boot = unloaded_entries(house.hass)[house.tv.entry_id]["boot"]
    await house.plug("off")
    house.manager._arrived(house.tv.entry_id, boot, house.state.device_id, dt_util.utcnow())
    await house.go(5)
    assert house.tv.state is NOT_LOADED and unloaded_entries(house.hass)[house.tv.entry_id]["setup_at"] is None


# ---------------------------------------------------------------------- when no ping can be sent


@pytest.mark.parametrize("why", ["error", "nothing sent", "permission", "no address", "outside"])
async def test_without_a_ping_everything_goes_as_ever(house: House, net: Net, why: str) -> None:
    net.alive = True
    host: str | None = IP
    if why == "error":
        net.error = ICMPSocketError()
    elif why == "nothing sent":
        net.sent = False
    elif why == "permission":
        net.allowed = False
    elif why == "no address":
        host = None
    else:
        host = "printer.local"
        net.names[host] = ["8.8.8.8"]
    await house.start(RULE, host)
    await house.plug("on")
    assert not house.manager.waits_answer(house.state)
    await house.go(59)
    assert house.tv.state is NOT_LOADED
    assert why in ("error", "nothing sent") or not net.pinged
    await house.go(3)
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "Back on duty")


async def test_a_name_that_leads_nowhere_until_the_device_is_there(house: House, net: Net) -> None:
    await house.start(RULE, "printer.local")
    await house.plug("on")
    assert house.manager.waits_answer(house.state) and not net.pinged
    await house.go(9)
    net.names["printer.local"], net.alive = [IP], True
    await house.go(6)
    assert house.tv.state is LOADED and net.pinged == [IP, IP]
    # The address it had is not kept.
    assert not house.manager.pings.addresses


# ---------------------------------------------------------------------- it answers, and is not ready


@pytest.mark.parametrize("fail", [True, "error"], ids=["tried again by Home Assistant", "not tried again"])
async def test_an_integration_that_does_not_start_yet_gets_its_whole_boot_delay(
    house: House, net: Net, fail: Any
) -> None:
    await house.start({**RULE, "tries": 1})
    house.hass.data[FAIL] = fail
    await house.plug("on")
    net.alive = True
    await house.go(9)
    assert house.log()[-1] == ("not_started", "Tried again when its boot delay is over")
    # As if nobody had tried: it is unloaded, and that was no try of its own.
    assert house.tv.state is NOT_LOADED and house.state.unloaded and not house.state.tries
    count = len(net.pinged)
    house.hass.data[FAIL] = False
    await house.go(50)
    assert house.tv.state is NOT_LOADED and len(net.pinged) == count
    await house.go(3)
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "Back on duty")
    assert not house.state.not_back


async def test_one_that_never_starts_fails_when_it_would_without(house: House, net: Net) -> None:
    await house.start({**RULE, "tries": 1})
    house.hass.data[FAIL] = "error"
    await house.plug("on")
    net.alive = True
    await house.go(62)
    assert [action for action, _ in house.log()] == ["on_duty", "not_started", "set_up_failed"]


async def test_one_that_asks_to_sign_in_is_not_tried_twice(house: House, net: Net) -> None:
    await house.start(RULE)
    house.hass.data[FAIL] = "auth"
    await house.plug("on")
    net.alive = True
    await house.go(80)
    assert house.log()[1:] == [("set_up_failed", "It asks to sign in again")]


# ---------------------------------------------------------------------- more devices, a wake, a pause


@pytest.mark.parametrize(
    ("other", "after"),
    [
        # A device that is not asked waits its own boot delay, and the integration with it.
        ({**PLUG_OFF, "boot_delay": 30}, 30),
        ({**PLUG_OFF, "boot_delay": 60}, 60),
        ({**RULE, "boot_delay": 60}, 8),
    ],
)
async def test_devices_that_share_an_integration(house: House, net: Net, other: dict, after: int) -> None:
    with patch("custom_components.off_duty.manager.find_host", return_value=IP):
        await house.start(RULE, more={"scanner": other})
        await house.plug("on")
        net.alive = True
        await house.go(after - 1)
        assert house.tv.state is NOT_LOADED
        # Not asked when its answer changes nothing.
        assert bool(net.pinged) == (after != 60)
        await house.go(3)
    assert house.tv.state is LOADED
    said = {reason for action, reason in house.log() if action == "set_up"}
    if after == 60:
        assert said == {"Back on duty"}
    elif after == 30:
        assert said == {"It answered after 5 s, 30 s sooner", "Together with Printer"}
    else:
        assert said == {"It answered after 5 s, 52 s sooner"}


async def test_a_wake_skips_it_all(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    await house.go(3)
    await house.hass.services.async_call(DOMAIN, "wake", {"device_id": [house.state.device_id]}, blocking=True)
    await house.settle()
    assert house.tv.state is LOADED and not house.manager.pings.arrivals
    assert house.log()[-1] == ("set_up", "Back on duty")


async def test_a_wake_that_turns_the_plug_on_waits_for_the_answer(house: House, net: Net) -> None:
    assert await async_setup_component(house.hass, "switch", {})

    async def turn_on(call: Any) -> None:
        house.hass.states.async_set(call.data["entity_id"], "on")

    house.hass.services.async_register("switch", "turn_on", turn_on)
    await house.start({**RULE, "wake_switch": PLUG})
    await house.hass.services.async_call(DOMAIN, "wake", {"device_id": [house.state.device_id]}, blocking=True)
    await house.settle()
    assert house.tv.state is NOT_LOADED and net.pinged
    net.alive = True
    await house.go(9)
    assert house.tv.state is LOADED and house.log()[-1] == ("set_up", "It answered after 5 s, 52 s sooner")


async def test_a_pause_does_not_wait_for_an_answer(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    await house.manager.async_pause()
    await house.settle()
    assert house.tv.state is LOADED and not house.manager.pings.arrivals


# ---------------------------------------------------------------------- a reload, a stop


async def test_a_reload_of_off_duty_goes_on_where_it_was(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    await house.go(7)
    old = house.manager
    setup_at = unloaded_entries(house.hass)[house.tv.entry_id]["setup_at"]
    # The device comes up during the reload: that it was silent before is still known.
    net.alive = True
    assert await house.hass.config_entries.async_reload(house.od.entry_id)
    await house.settle()
    assert house.manager is not old and not old.pings.arrivals
    assert unloaded_entries(house.hass)[house.tv.entry_id]["setup_at"] == setup_at
    assert house.tv.state is NOT_LOADED
    await house.go(5)
    assert house.tv.state is LOADED and house.log()[-1][1].startswith("It answered after 7 s")


async def test_the_setting_goes_during_the_boot_delay(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    options = {**house.od.options, "devices": {house.state.device_id: PLUG_OFF}}
    house.hass.config_entries.async_update_entry(house.od, options=options)
    await house.settle()
    net.alive = True
    count = len(net.pinged)
    await house.go(50)
    assert len(net.pinged) == count and house.tv.state is NOT_LOADED
    await house.go(20)
    assert house.tv.state is LOADED


async def test_off_duty_that_is_turned_off_asks_nobody(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    net.hold = asyncio.Event()
    await house.go(6)
    old = house.manager
    boot = unloaded_entries(house.hass)[house.tv.entry_id]["boot"]
    assert await house.hass.config_entries.async_unload(house.od.entry_id)
    await house.hass.async_block_till_done()
    count = len(net.pinged)
    net.hold.set()
    house.freezer.tick(timedelta(seconds=30))
    async_fire_time_changed(house.hass)
    await house.hass.async_block_till_done(wait_background_tasks=True)
    assert len(net.pinged) == count and not old.pings.arrivals
    # And an answer that is still on its way finds nothing to do.
    old._arrived(house.tv.entry_id, boot, house.state.device_id, dt_util.utcnow())
    assert house.tv.state is not LOADED or not unloaded_entries(house.hass)


async def test_nobody_is_asked_once_home_assistant_stops(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    assert house.manager.pings.arrivals
    house.manager._stop_cb(None)
    await house.go(20)
    assert not house.manager.pings.arrivals and len(net.pinged) == 1


async def test_a_restart_in_the_boot_delay_starts_everything_as_ever(house: House, net: Net) -> None:
    """Nothing about the delay is in the store: Home Assistant sets every integration up when it starts."""
    await house.start(RULE)
    await house.plug("on")
    assert "192.168" not in json.dumps(house.manager._data(), default=str)
    assert "boot" not in house.manager.devices[house.state.device_id].saved()


# ---------------------------------------------------------------------- the rule that asks by itself


async def test_a_rule_that_asks_the_same_address_knows_it_was_silent(house: House, net: Net) -> None:
    install_fake(house.hass)
    house.tv = await add_fake_entry(house.hass, ["printer"])
    house.hass.config_entries.async_update_entry(house.tv, data={**house.tv.data, "host": IP})
    dev = device_id(house.hass, "printer")
    rule = {"rule": "no_answer", "host": IP, "minutes": 1, "boot_answer": True}
    house.od = await add_off_duty(house.hass, {dev: rule})
    await house.go(130)
    house.state, house.seen = house.manager.devices[dev], len(house.manager.log)
    assert house.state.off_duty and house.tv.state is NOT_LOADED
    net.alive = True
    await house.go(75)
    # It answered the ping of the rule. That is what ends the rule, so it was silent until then.
    assert house.tv.state is LOADED
    assert house.log()[-1] == ("set_up", "It answered after 0 s, 57 s sooner")


# ---------------------------------------------------------------------- the key itself


def test_what_a_rule_may_say() -> None:
    assert RULE_SCHEMA(RULE)["boot_answer"] is True
    # Off is no key at all.
    assert "boot_answer" not in RULE_SCHEMA({**RULE, "boot_answer": False})
    assert RULE_SCHEMA({"rule": "manual", "boot_answer": True})["boot_answer"]
    assert conditions(RULE) == conditions(PLUG_OFF) and parts(RULE) == parts(PLUG_OFF)
    for schema, rule in (
        (RULE_SCHEMA, {"rule": "must_stay_on", "boot_answer": True}),
        (GROUP_RULE_SCHEMA, {**RULE, "label": "seasonal"}),
        (RULE_SCHEMA, {**RULE, "boot_answer": "192.168.77.40"}),
    ):
        with pytest.raises(vol.Invalid):
            schema(rule)


def test_a_copy_for_another_device_has_its_own() -> None:
    assert "boot_answer" not in _copied_rule(RULE, {})
    assert _copied_rule(PLUG_OFF, RULE)["boot_answer"] is True


async def test_the_address_is_for_administrators_only(house: House, net: Net) -> None:
    await house.start(RULE)
    await house.plug("on")
    snapshot = house.manager.snapshot()
    assert snapshot["devices"][0]["waits_answer"] is True
    shown = for_reader(snapshot)
    assert shown["devices"][0]["waits_answer"] is True and "boot_answer" not in shown["devices"][0]["rule"]
    diagnostics = await async_get_config_entry_diagnostics(house.hass, house.od)
    assert diagnostics["devices"][0]["rule"]["boot_answer"] is True
    assert diagnostics["devices"][0]["waits_answer"] is True
    net.alive = True
    await house.go(9)
    attributes = house.manager.attributes(house.state)
    for said in (snapshot, shown, diagnostics, attributes, house.manager.log, log_for_reader(house.manager.log)):
        assert IP not in json.dumps(said, default=str)


async def test_the_options_flow_only_offers_it_with_an_address(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "on")
    tv = await add_fake_entry(hass, ["printer"])
    dev = device_id(hass, "printer")
    od: MockConfigEntry = await add_off_duty(hass, {})
    for host in (None, IP):
        if host:
            hass.config_entries.async_update_entry(tv, data={**tv.data, "host": host})
        options = hass.config_entries.options
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "plug_off"})
        assert ("boot_answer" in flow["data_schema"].schema) is bool(host)
        if host:
            await options.async_configure(flow["flow_id"], {"entity": PLUG, "boot_answer": True})
            assert od.options["devices"][dev]["boot_answer"] is True

    # The address is gone for now: a rule that is changed here keeps the setting, and it can be turned off.
    hass.config_entries.async_update_entry(tv, data={k: v for k, v in tv.data.items() if k != "host"})
    for typed, kept in (({}, True), ({"boot_answer": False}, None)):
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "plug_off"})
        await options.async_configure(flow["flow_id"], {"entity": PLUG, **typed})
        assert od.options["devices"][dev].get("boot_answer") is kept
