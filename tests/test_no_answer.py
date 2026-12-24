"""The no_answer rule: a device is off duty once its address on the network has not answered for some minutes.

No test sends a real ping: `net` stands in for the network.
"""

from __future__ import annotations

from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from icmplib import ICMPSocketError, SocketPermissionError
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty.names import why
from custom_components.off_duty.pings import clean_host, own_network, refused_host
from custom_components.off_duty.rules import PowerTrack, combine, rule_says_off, silent_long

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
IP = "192.168.1.40"
BY_ADDRESS = {"rule": "no_answer", "host": IP, "minutes": 2}
BY_NAME = {"rule": "no_answer", "host": "office-printer.local", "minutes": 2}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


class Net:
    """A network of invented hosts: which addresses answer, and which names lead to which addresses."""

    def __init__(self) -> None:
        self.alive: set[str] = set()
        self.names: dict[str, list[str]] = {}
        self.pinged: list[str] = []
        self.looked_up: list[str] = []
        self.allowed: set[bool] = {True}
        self.error: Exception | None = None
        self.sent = True

    async def ping(self, address: str, count: int, privileged: bool = True, **_: Any) -> Any:
        if privileged not in self.allowed:
            raise SocketPermissionError(privileged)
        if not count:
            return None
        self.pinged.append(address)
        if self.error:
            raise self.error
        return SimpleNamespace(packets_sent=count if self.sent else 0, is_alive=address in self.alive)

    async def resolve(self, _hass: HomeAssistant, host: str) -> list[str]:
        self.looked_up.append(host)
        return self.names.get(host, [])


@pytest.fixture(autouse=True)
def net() -> Iterator[Net]:
    network = Net()
    with (
        patch("custom_components.off_duty.pings.async_ping", network.ping),
        patch("custom_components.off_duty.pings._resolve", network.resolve),
    ):
        yield network


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _minute(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: MockConfigEntry, minutes: int = 1) -> None:
    """Let that many minutes pass, with the ping of each one."""
    for _ in range(minutes):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        await evaluate(hass, od)


async def _printer(hass: HomeAssistant, rule: dict[str, Any], **options: Any):
    install_fake(hass)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {dev: rule}, **options)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    return printer, od, od.runtime_data.devices[dev]


# ---------------------------------------------------------------------- the pure checks


@pytest.mark.parametrize(
    "address",
    [
        "10.0.0.5",
        "172.16.0.1",
        "172.31.255.254",
        "192.168.0.1",
        "169.254.10.10",
        "100.64.0.1",
        "fd12:3456::1",
        "fe80::1",
    ],
)
def test_addresses_of_a_home_network(address: str) -> None:
    assert own_network(address)
    assert refused_host(address) is None


@pytest.mark.parametrize(
    "address",
    ["8.8.8.8", "1.1.1.1", "172.32.0.1", "192.169.0.1", "100.128.0.1", "127.0.0.1", "0.0.0.0", "224.0.0.251"]
    + ["255.255.255.255", "2001:4860:4860::8888", "::1", "::ffff:8.8.8.8", "ff02::1"],
)
def test_other_addresses_are_refused(address: str) -> None:
    assert not own_network(address)
    assert refused_host(address) == "host_outside"


@pytest.mark.parametrize(
    "name", ["printer", "office-printer.local", "nas.lan", "tv.home", "pc.home.arpa", "a.b.internal"]
)
def test_names_of_a_home_network(name: str) -> None:
    assert refused_host(name) is None


@pytest.mark.parametrize("name", ["example.com", "printer.local.example.com", "dns.google", "localx.org"])
def test_names_of_the_internet_are_refused(name: str) -> None:
    assert refused_host(name) == "host_outside"


@pytest.mark.parametrize(
    "name",
    [
        "",
        "office printer",
        "-printer",
        "printer-.local",
        "printer..local",
        "1234",
        "192.168.1",
        "a" * 64,
        "printer/x",
        "http://nas.lan",
    ],
)
def test_what_is_not_a_name_is_refused(name: str) -> None:
    assert refused_host(name) == "host_invalid"


def test_a_host_is_kept_in_small_letters() -> None:
    assert clean_host("  Office-Printer.LOCAL ") == "office-printer.local"
    assert own_network("not an address") is False


def test_silent_counts_after_the_minutes_and_ends_at_once() -> None:
    track = PowerTrack()
    assert silent_long(False, 2, track, NOW) is False
    assert silent_long(False, 2, track, NOW + timedelta(seconds=119)) is False
    assert silent_long(False, 2, track, NOW + timedelta(minutes=2)) is True
    assert silent_long(True, 2, track, NOW + timedelta(minutes=3)) is False
    assert track.below_since is None
    # Silent again starts the wait again.
    assert silent_long(False, 2, track, NOW + timedelta(minutes=4)) is False
    assert silent_long(False, 2, track, NOW + timedelta(minutes=6)) is True


def test_a_ping_that_could_not_be_sent_neither_starts_nor_ends_the_wait() -> None:
    track = PowerTrack()
    assert silent_long(None, 2, track, NOW) is False
    assert silent_long(None, 2, track, NOW + timedelta(hours=5)) is False
    assert track.below_since is None
    assert silent_long(False, 2, track, NOW) is False
    assert silent_long(None, 2, track, NOW + timedelta(minutes=1)) is False
    assert silent_long(None, 2, track, NOW + timedelta(minutes=2)) is True
    assert silent_long(None, 2, track, NOW + timedelta(hours=5)) is True


def test_the_reason_names_the_host() -> None:
    answer = {"entity_state": None, "sun_state": None, "switch_on": False, "local": NOW}
    track = PowerTrack()
    assert rule_says_off(BY_NAME, **answer, now=NOW, track=track, answers=False) == (False, "")
    later = NOW + timedelta(minutes=2)
    assert rule_says_off(BY_NAME, **answer, now=later, track=track, answers=False) == (
        True,
        "office-printer.local does not answer",
    )
    assert rule_says_off(BY_NAME, **answer, now=later, track=track, answers=True) == (False, "")
    # Without the minutes key: 2 minutes.
    short = {"rule": "no_answer", "host": IP}
    track = PowerTrack(below_since=NOW)
    assert rule_says_off(short, **answer, now=NOW + timedelta(seconds=119), track=track, answers=False)[0] is False
    assert rule_says_off(short, **answer, now=later, track=track, answers=False)[0] is True
    both = {**PLUG_OFF, "join": "and", "second": BY_NAME}
    assert combine(both, [(True, "Its plug is off (switch.plug)"), (True, "office-printer.local does not answer")])[
        1
    ] == ("Its plug is off (switch.plug) and office-printer.local does not answer")


# ---------------------------------------------------------------------- with real entries


async def test_off_duty_once_the_host_is_silent_and_back_when_it_answers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    net.alive.add(IP)
    printer, od, state = await _printer(hass, BY_ADDRESS)
    assert not state.off_duty and not state.problem and printer.state is ConfigEntryState.LOADED
    assert net.pinged == [IP], "asked at the start"

    net.alive.clear()
    await _minute(hass, freezer, od)
    assert not state.off_duty, "silent, but not for 2 minutes yet"
    await _minute(hass, freezer, od)
    assert not state.off_duty
    await _minute(hass, freezer, od)
    assert state.off_duty and state.reason == f"{IP} does not answer"
    assert printer.state is ConfigEntryState.NOT_LOADED

    # Its integration is unloaded, and the pings go on: that is how it is seen to be back.
    asked = len(net.pinged)
    await _minute(hass, freezer, od, 3)
    assert len(net.pinged) == asked + 3 and state.off_duty
    net.alive.add(IP)
    await _minute(hass, freezer, od)
    assert not state.off_duty
    assert od.runtime_data.log[-1]["reason"] == "Rule no longer applies"
    await _minute(hass, freezer, od, 2)
    assert printer.state is ConfigEntryState.LOADED


async def test_one_answer_starts_the_wait_again(hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net) -> None:
    printer, od, state = await _printer(hass, BY_ADDRESS)
    await _minute(hass, freezer, od)
    net.alive.add(IP)
    await _minute(hass, freezer, od)
    net.alive.clear()
    await _minute(hass, freezer, od, 2)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED


async def test_two_proofs_with_the_plug(hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net) -> None:
    """Silent with its plug on is a fault, not off duty."""
    hass.states.async_set("switch.plug", "on")
    printer, od, state = await _printer(hass, {**PLUG_OFF, "join": "and", "second": BY_ADDRESS})
    await _minute(hass, freezer, od, 5)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED

    hass.states.async_set("switch.plug", "off")
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert state.off_duty and state.reason == f"Its plug is off (switch.plug) and {IP} does not answer"

    net.alive.add(IP)
    await _minute(hass, freezer, od)
    assert not state.off_duty, "it answers, whatever the plug says"


async def test_a_name_that_was_never_found_unloads_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    """A typing mistake looks like a device that is off."""
    printer, od, state = await _printer(hass, BY_NAME)
    await _minute(hass, freezer, od, 10)
    assert state.problem == "ping_no_name" and not state.off_duty
    assert printer.state is ConfigEntryState.LOADED and net.pinged == []
    assert od.runtime_data.snapshot()["devices"][0]["problem"] == "ping_no_name"

    # With a second condition joined by "or", that one still works.
    hass.states.async_set("switch.plug", "off")
    both = {**BY_NAME, "join": "or", "second": PLUG_OFF}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: both}})
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    state = od.runtime_data.devices[state.device_id]
    assert state.problem == "ping_no_name" and state.off_duty


async def test_a_name_that_is_gone_is_asked_at_its_last_address(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    """A device that is off is not announced on the network any more."""
    net.names["office-printer.local"] = [IP]
    net.alive.add(IP)
    printer, od, state = await _printer(hass, BY_NAME)
    assert net.pinged == [IP] and not state.problem
    assert od.runtime_data.pings.addresses == {"office-printer.local": IP}

    net.names.clear()
    net.alive.clear()
    await _minute(hass, freezer, od, 3)
    assert state.off_duty and state.reason == "office-printer.local does not answer" and not state.problem
    assert printer.state is ConfigEntryState.NOT_LOADED
    assert net.pinged[-1] == IP

    # Back with another address.
    net.names["office-printer.local"] = ["192.168.1.77"]
    net.alive.add("192.168.1.77")
    await _minute(hass, freezer, od)
    assert not state.off_duty and od.runtime_data.pings.addresses == {"office-printer.local": "192.168.1.77"}


async def test_the_last_address_survives_a_restart(hass: HomeAssistant, hass_storage: dict[str, Any], net: Net) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    data = {"states": {}, "pings": {"office-printer.local": IP, "gone.local": "192.168.1.9"}}
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": data}
    od = await add_off_duty(hass, {dev: BY_NAME})
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert net.pinged == [IP]
    assert od.runtime_data.devices[dev].problem == ""
    # The address of a host no rule asks any more is dropped.
    assert od.runtime_data._data()["pings"] == {"office-printer.local": IP}


async def test_stored_data_from_before_the_rule_still_loads(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    hass.states.async_set("switch.plug", "on")
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {}, "log": []}}
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    assert od.state is ConfigEntryState.LOADED and od.runtime_data.pings.addresses == {}


async def test_a_name_that_leads_outside_is_never_pinged(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    net.names["office-printer.local"] = [IP]
    net.alive.add(IP)
    printer, od, state = await _printer(hass, BY_NAME)
    # Somebody points the name at the internet.
    net.names["office-printer.local"] = [IP, "8.8.8.8"]
    net.pinged.clear()
    await _minute(hass, freezer, od, 5)
    assert net.pinged == [], "not at the address it had before either"
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED, "the last answer stands"

    # From the start: the rule is shown as broken.
    net.names["tv"] = ["93.184.216.34"]
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {state.device_id: {"rule": "no_answer", "host": "tv"}}}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    state = od.runtime_data.devices[state.device_id]
    assert state.problem == "ping_outside" and not state.off_duty and net.pinged == []


async def test_an_edited_rule_with_a_public_address_is_never_pinged(hass: HomeAssistant, net: Net) -> None:
    """The check at saving can be passed by with edited storage: the ping itself checks again."""
    _printer_entry, _od, state = await _printer(hass, {"rule": "no_answer", "host": "8.8.8.8"})
    assert net.pinged == [] and state.problem == "ping_outside" and not state.off_duty


async def test_without_permission_the_rule_is_broken(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    net.allowed = set()
    printer, od, state = await _printer(hass, BY_ADDRESS)
    await _minute(hass, freezer, od, 5)
    assert state.problem == "ping_no_permission" and not state.off_duty
    assert printer.state is ConfigEntryState.LOADED and net.pinged == []


async def test_pings_without_a_raw_socket(hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net) -> None:
    """As Home Assistant's own ping integration: try with a raw socket first, then without."""
    net.allowed = {False}
    printer, od, state = await _printer(hass, BY_ADDRESS)
    await _minute(hass, freezer, od, 3)
    assert state.off_duty and not state.problem and printer.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize("broken", ["error", "not_sent"])
async def test_a_ping_that_cannot_be_sent_keeps_the_last_answer(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net, broken: str
) -> None:
    """Home Assistant itself without a network says nothing about the device."""
    net.alive.add(IP)
    printer, od, state = await _printer(hass, BY_ADDRESS)
    net.alive.clear()
    if broken == "error":
        net.error = ICMPSocketError("Network is unreachable")
    else:
        net.sent = False
    await _minute(hass, freezer, od, 10)
    assert not state.off_duty and not state.problem and printer.state is ConfigEntryState.LOADED

    net.error, net.sent = None, True
    await _minute(hass, freezer, od, 3)
    assert state.off_duty
    net.error = OSError("Network is unreachable")
    await _minute(hass, freezer, od, 10)
    assert state.off_duty and not state.problem, "and it stays off duty too"


async def test_devices_with_the_same_host_share_one_ping(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    await add_fake_entry(hass, ["scanner"])
    rules = {device_id(hass, "office_printer"): BY_ADDRESS, device_id(hass, "scanner"): {**BY_ADDRESS, "minutes": 5}}
    od = await add_off_duty(hass, rules)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert net.pinged == [IP]
    await _minute(hass, freezer, od, 3)
    assert net.pinged == [IP] * 4
    printer, scanner = od.runtime_data.devices.values()
    assert printer.off_duty and not scanner.off_duty
    await _minute(hass, freezer, od, 3)
    assert scanner.off_duty


async def test_no_pings_without_the_rule_and_none_after_unloading(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    hass.states.async_set("switch.plug", "on")
    _printer_entry, od, state = await _printer(hass, PLUG_OFF)
    await _minute(hass, freezer, od, 3)
    assert net.pinged == [] and net.looked_up == []

    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: BY_ADDRESS}})
    await hass.async_block_till_done(wait_background_tasks=True)
    assert net.pinged == [IP]
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    for _ in range(3):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
    assert net.pinged == [IP]


async def test_the_wait_and_the_answer_survive_a_reload(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    printer, od, state = await _printer(hass, BY_ADDRESS)
    await _minute(hass, freezer, od)
    since = state.checks[0].track.below_since
    assert since is not None and not state.off_duty

    # Another setting is saved: Off Duty reloads, and the wait goes on from where it was.
    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 7})
    await hass.async_block_till_done(wait_background_tasks=True)
    state = od.runtime_data.devices[state.device_id]
    assert state.checks[0].track.below_since == since
    await _minute(hass, freezer, od)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED

    lines = len(od.runtime_data.log)
    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 8})
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert od.runtime_data.devices[state.device_id].off_duty and printer.state is ConfigEntryState.NOT_LOADED
    assert len(od.runtime_data.log) == lines, "a reload is not a change"


async def test_after_a_restart_the_stored_answer_stands_until_the_first_ping(
    hass: HomeAssistant, hass_storage: dict[str, Any], net: Net
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    since = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    saved = {
        "rule": BY_ADDRESS,
        "off_duty": True,
        "reason": f"{IP} does not answer",
        "since": since,
        "checks": [{"off": True, "reason": f"{IP} does not answer", "below_since": since}],
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    od = await add_off_duty(hass, {dev: BY_ADDRESS})
    state = od.runtime_data.devices[dev]
    # No ping has come back yet.
    od.runtime_data.pings._answers.clear()
    await evaluate(hass, od)
    assert state.off_duty and state.reason == f"{IP} does not answer" and not state.problem

    await hass.async_block_till_done(wait_background_tasks=True)
    od.runtime_data.pings._due()
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert state.off_duty, "still silent, and the 3 hours count"
    net.alive.add(IP)
    od.runtime_data.pings._due()
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert not state.off_duty


async def test_no_network_after_a_restart_keeps_the_stored_answer(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory, net: Net
) -> None:
    """Home Assistant can be up before its network is."""
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    since = (datetime.now(UTC) - timedelta(hours=3)).isoformat()
    reason = f"{IP} does not answer"
    saved = {
        "rule": BY_ADDRESS,
        "off_duty": True,
        "reason": reason,
        "since": since,
        "checks": [{"off": True, "reason": reason, "below_since": since}],
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    net.sent = False
    od = await add_off_duty(hass, {dev: BY_ADDRESS})
    state = od.runtime_data.devices[dev]
    await _minute(hass, freezer, od, 3)
    assert state.off_duty and state.reason == reason and state.problem == "ping_failed"
    assert state.checks[0].track.below_since is not None

    net.sent = True
    await _minute(hass, freezer, od)
    assert state.off_duty and not state.problem, "silent, and the 3 hours count"
    net.alive.add(IP)
    await _minute(hass, freezer, od)
    assert not state.off_duty


# ---------------------------------------------------------------------- saving and the editor


async def test_saving_checks_the_host(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)

    async def refused(rule: dict[str, Any]) -> str:
        answer = await _call(client, "rule/set", device_id=dev, rule=rule)
        assert not answer["success"]
        return answer["error"]["code"]

    assert await refused({"rule": "no_answer", "host": "8.8.8.8"}) == "host_outside"
    assert await refused({"rule": "no_answer", "host": "example.com"}) == "host_outside"
    assert await refused({"rule": "no_answer", "host": "office printer"}) == "host_invalid"
    assert (
        await refused({**PLUG_OFF, "join": "and", "second": {"rule": "no_answer", "host": "1.1.1.1"}}) == "host_outside"
    )
    assert await refused({"rule": "no_answer"}) == "invalid_format"
    assert await refused({"rule": "no_answer", "host": " "}) == "invalid_format"
    assert await refused({"rule": "no_answer", "host": IP, "minutes": 0}) == "invalid_format"
    assert await refused({"rule": "no_answer", "host": IP, "minutes": 1441}) == "invalid_format"
    assert od.options["devices"] == {}

    hass.states.async_set("switch.plug", "on")
    rule = {**PLUG_OFF, "join": "and", "second": {"rule": "no_answer", "host": " Office-Printer.LOCAL ", "minutes": 3}}
    assert (await _call(client, "rule/set", device_id=dev, rule=rule))["success"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert od.options["devices"][dev]["second"] == {"rule": "no_answer", "host": "office-printer.local", "minutes": 3.0}
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "no_answer", "host": IP}))["success"]
    await hass.async_block_till_done(wait_background_tasks=True)
    assert od.options["devices"][dev] == {"rule": "no_answer", "host": IP}


async def test_the_editor_is_told_whether_a_host_answers(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory, net: Net
) -> None:
    net.names["tv"] = ["192.168.1.50"]
    net.alive.add("192.168.1.50")
    _printer_entry, od, state = await _printer(hass, BY_ADDRESS)
    await _minute(hass, freezer, od)
    client = await hass_ws_client(hass)
    net.pinged.clear()

    answer = await _call(client, "device", device_id=state.device_id, hosts=[IP, "TV"])
    pings = answer["result"]["pings"]
    # The host of a rule: its last answer, and the wait of the device's own rule.
    assert pings[IP] == {"answers": False, "problem": "", "since": state.checks[0].track.below_since.isoformat()}
    # A host no rule asks yet is asked now.
    assert pings["tv"]["answers"] is True and net.pinged == ["192.168.1.50"]
    assert od.runtime_data.pings.addresses == {}, "nothing is kept of it"

    pings = (await _call(client, "device", device_id=state.device_id, hosts=["nobody.local"]))["result"]["pings"]
    assert pings["nobody.local"]["answers"] is None and pings["nobody.local"]["problem"] == "ping_no_name"
    # Not a way to ping the internet.
    net.pinged.clear()
    answer = await _call(client, "device", device_id=state.device_id, hosts=["8.8.8.8", "example.com"])
    assert answer["result"]["pings"] == {} and net.pinged == [] and net.looked_up[-1] == "nobody.local"
    assert not (await _call(client, "device", device_id=state.device_id, hosts=[IP, *"abcdef"]))["success"]
    assert (await _call(client, "device", device_id=state.device_id))["result"]["pings"] == {}


async def test_the_options_flow_saves_a_no_answer_rule(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {})
    flow = await hass.config_entries.options.async_init(od.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"device": dev, "rule": "no_answer"})
    assert flow["step_id"] == "rule"

    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"host": "example.com", "minutes": 2})
    assert result["errors"] == {"host": "host_outside"}
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"host": "no good", "minutes": 2})
    assert result["errors"] == {"host": "host_invalid"}
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"host": " Printer.LAN", "minutes": 4})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {"rule": "no_answer", "host": "printer.lan", "minutes": 4.0}


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    assert await why(hass, [BY_NAME], None) == "office-printer.local does not answer"
