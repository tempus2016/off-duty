"""The rule "its access point is down": off duty once another device has been gone for some minutes."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import EXCEPTIONS, TURNABLE
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.planned import Device, describe, stretches
from custom_components.off_duty.reached import choices, look, refused_gone, sources
from custom_components.off_duty.rules import PowerTrack, ahead, combine, follow_order, follow_problem, rule_says_off
from custom_components.off_duty.wake_lan import UNSEEN as SAYS_NOTHING
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_is_not import _version
from .test_past import connect  # noqa: F401

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
RULE = {"rule": "gone", "device": "ap", "minutes": 10.0}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
GONE = "Shed AP has been gone for 10 min"
AP = "sensor.shed_ap"


def at(minutes: float) -> datetime:
    return NOW + timedelta(minutes=minutes)


class Net:
    """A network integration with devices in it, each with one sensor that has its name."""

    def __init__(self, hass: HomeAssistant, domain: str = "mesh") -> None:
        self.hass, self.domain = hass, domain
        self.entry = MockConfigEntry(domain=domain, title=domain, state=ConfigEntryState.LOADED)
        self.entry.add_to_hass(hass)

    def device(self, name: str, via: str | None = None, sensor: bool = True, **more: Any) -> str:
        registry = dr.async_get(self.hass)
        made = registry.async_get_or_create(
            config_entry_id=self.entry.entry_id, identifiers={(self.domain, name)}, name=name, **more
        )
        if via:
            registry.async_update_device(made.id, via_device_id=via)
        if sensor:
            self.entity(made.id, f"sensor.{name.lower().replace(' ', '_')}")
        return made.id

    def entity(self, device: str | None, entity_id: str, said: str = "1", kind: str | None = None) -> str:
        domain, name = entity_id.split(".")
        made = er.async_get(self.hass).async_get_or_create(
            domain,
            self.domain,
            entity_id,
            suggested_object_id=name,
            config_entry=self.entry,
            device_id=device,
            original_device_class=kind,
        )
        assert made.entity_id == entity_id
        self.hass.states.async_set(entity_id, said)
        return entity_id


# ---------------------------------------------------------------------- what can be saved


def test_the_schema() -> None:
    assert RULE_SCHEMA({"rule": "gone", "device": "ap", "minutes": 10}) == RULE
    assert GROUP_RULE_SCHEMA(RULE)["rule"] == "gone"
    assert RULE_SCHEMA({**RULE, "join": "and", "second": PLUG_OFF, "wait": 5, "boot_delay": 0})
    assert RULE_SCHEMA({"rule": "unless", "condition": RULE, "unless": [{**PLUG_OFF, "rule": "entity", "state": "on"}]})


@pytest.mark.parametrize(
    "wrong",
    [
        {"minutes": 0.5},
        {"minutes": 241},
        {"minutes": float("nan")},
        {"minutes": None},
        {"device": ""},
        {"device": "x" * 256},
        {"device": ["ap"]},
        {"entity": AP},
        {"negate": True},
    ],
)
def test_rules_that_are_refused(wrong: dict) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({**RULE, **wrong})
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "gone", "device": "ap"})


def test_it_is_not_turned_round_and_no_exception() -> None:
    """That the access point is there is no reason to unload what is behind it."""
    assert "gone" not in TURNABLE and "gone" not in EXCEPTIONS
    for wrong in (
        {"rule": "not", "condition": RULE},
        {"rule": "unless", "condition": PLUG_OFF, "unless": [RULE]},
    ):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(wrong)


def test_an_access_point_does_not_say_that_the_device_is_on_again() -> None:
    assert "gone" in SAYS_NOTHING


def test_nobody_waits_for_each_other() -> None:
    follows = {"rule": "follows", "device": "ap"}
    # The access point goes by the television, so the television cannot go by the access point in either way.
    rules = {"ap": {**RULE, "device": "tv"}, "tv": follows}
    assert follow_problem(rules, "tv", "ap") == "follow_loop"
    assert refused_gone(None, rules, "tv", "ap") == "gone_loop"  # type: ignore[arg-type]
    assert refused_gone(None, rules, "ap", "ap") == "gone_self"  # type: ignore[arg-type]
    chain = {"ap": {"rule": "follows", "device": "lamp"}, "lamp": {**RULE, "device": "tv"}}
    assert refused_gone(None, chain, "tv", "ap") == "gone_loop"  # type: ignore[arg-type]
    # What a device waits for is worked out first, and a circle in edited storage ends.
    assert follow_order({"tv": RULE, "ap": PLUG_OFF}) == ["ap", "tv"]
    assert set(follow_order(rules)) == {"ap", "tv"}


# ---------------------------------------------------------------------- whether it is there


async def test_what_says_whether_it_is_there(hass: HomeAssistant) -> None:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["tv", "neighbour"])
    tv = device_id(hass, "tv")
    net = Net(hass)
    ap = net.device("Shed AP")
    assert refused_gone(hass, {}, tv, ap) is None and sources(hass, tv, ap) == (AP,)
    assert refused_gone(hass, {}, tv, "deleted") == "gone_device"
    # Its own integration goes away with it, so that could never say that it is back.
    assert refused_gone(hass, {}, tv, device_id(hass, "neighbour")) == "gone_own"
    silent = net.device("Shed switch", sensor=False)
    assert refused_gone(hass, {}, tv, silent) == "gone_nothing"
    er.async_get(hass).async_update_entity(AP, disabled_by=er.RegistryEntryDisabler.USER)
    assert refused_gone(hass, {}, tv, ap) == "gone_nothing"
    # For a rule of a label that has no device yet there is nothing of its own.
    assert refused_gone(hass, {}, "", device_id(hass, "neighbour")) is None
    assert entry.state is ConfigEntryState.LOADED


async def test_a_tracker_goes_first(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """As a network gives its access points: the other entities go on saying what they last knew."""
    net = Net(hass)
    ap = net.device("Shed AP")
    tracker = net.entity(ap, "device_tracker.shed_ap", "home")
    assert look(hass, "tv", ap).gone is False
    hass.states.async_set(tracker, "not_home")
    assert look(hass, "tv", ap).gone is True and look(hass, "tv", ap).entity == tracker
    # Several of them: one that sees it is enough.
    second = net.entity(ap, "device_tracker.shed_ap_2", "home")
    assert look(hass, "tv", ap).gone is False
    hass.states.async_set(second, "unknown")
    assert look(hass, "tv", ap).gone is True
    # One that has only just come up may still say it. Without an answer of a tracker the others do.
    hass.states.async_set(tracker, "unavailable")
    assert look(hass, "tv", ap).gone is None and look(hass, "tv", ap).entity == second
    freezer.tick(61)
    assert look(hass, "tv", ap).gone is False
    hass.states.async_set(AP, "unavailable")
    hass.states.async_set(second, "unavailable")
    assert look(hass, "tv", ap).gone is True


async def test_a_sensor_that_says_there_is_no_connection(hass: HomeAssistant) -> None:
    net = Net(hass)
    ap = net.device("Shed AP", sensor=False)
    status = net.entity(ap, "binary_sensor.shed_ap", "on", "connectivity")
    assert look(hass, "tv", ap).gone is False
    hass.states.async_set(status, "off")
    assert look(hass, "tv", ap).gone is True
    # With something else on it that still answers, it is there.
    net.entity(ap, "sensor.clients")
    assert look(hass, "tv", ap).gone is False


async def test_what_has_not_reported_yet_says_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """After a restart: an entity that is there and "unknown" is no sign yet that the access point is."""
    net = Net(hass)
    ap = net.device("Shed AP", sensor=False)
    status = net.entity(ap, "binary_sensor.shed_ap", "unknown", "connectivity")
    button = net.entity(ap, "button.shed_ap_restart", "unknown")
    assert look(hass, "tv", ap).gone is None
    hass.states.async_set(status, "on")
    assert look(hass, "tv", ap).gone is False
    hass.states.async_set(status, "off")
    assert look(hass, "tv", ap).gone is None and look(hass, "tv", ap).entity == button
    # One that never says anything is there all the same.
    freezer.tick(61)
    assert look(hass, "tv", ap).gone is False
    hass.states.async_set(button, "unavailable")
    assert look(hass, "tv", ap).gone is True


async def test_the_tracker_of_a_router(hass: HomeAssistant) -> None:
    """For an access point whose own integration says nothing: a router sees its network card."""
    net = Net(hass)
    mac = "02:00:00:00:00:05"
    ap = net.device("Shed AP", sensor=False, connections={(dr.CONNECTION_NETWORK_MAC, mac)})
    assert refused_gone(hass, {}, "tv", ap) == "gone_nothing"
    # One from YAML is not in the registry.
    hass.states.async_set("device_tracker.router_5", "home", {"mac": mac})
    assert refused_gone(hass, {}, "tv", ap) is None and look(hass, "tv", ap).gone is False
    hass.states.async_set("device_tracker.router_5", "not_home", {"mac": mac})
    assert look(hass, "tv", ap).gone is True
    # The router itself is not there: that says nothing about the access point.
    hass.states.async_set("device_tracker.router_5", "unavailable", {"mac": mac})
    assert look(hass, "tv", ap).gone is None


async def test_when_it_is_the_integration_nobody_can_tell(hass: HomeAssistant) -> None:
    net = Net(hass)
    ap, client = net.device("Shed AP"), "sensor.lamp"
    net.device("Lamp", via=ap)
    other = net.device("House AP")
    for entity in (AP, client):
        hass.states.async_set(entity, "unavailable")
    assert look(hass, "tv", ap).gone is True
    # Everything is gone: more likely the integration than each of them.
    hass.states.async_set("sensor.house_ap", "unavailable")
    assert look(hass, "tv", ap).gone is None
    # What is behind it says nothing: that is gone with it. And a device without entities neither.
    er.async_get(hass).async_update_entity("sensor.house_ap", disabled_by=er.RegistryEntryDisabler.USER)
    assert look(hass, "tv", ap).gone is True
    assert dr.async_get(hass).async_get(other)


async def test_a_bridge_that_is_down_says_nothing_about_what_is_behind_it(hass: HomeAssistant) -> None:
    """Many tools share the one MQTT integration, so another one that is there says nothing about this one."""
    net = Net(hass)
    bridge = net.device("Bridge", sensor=False)
    net.entity(bridge, "binary_sensor.bridge", "on", "connectivity")
    repeater, _ = net.device("Shed AP", via=bridge), net.device("Bulb", via=bridge)
    net.device("Another tool")
    hass.states.async_set(AP, "unavailable")
    assert look(hass, "tv", repeater).gone is True
    hass.states.async_set("sensor.bulb", "unavailable")
    assert look(hass, "tv", repeater).gone is True
    hass.states.async_set("binary_sensor.bridge", "off")
    assert look(hass, "tv", repeater).gone is None
    # A shed without power: the switch and the access point behind it are gone, the rest is there.
    hass.states.async_set("binary_sensor.bridge", "on")
    switch = net.device("Shed switch", via=bridge)
    dr.async_get(hass).async_update_device(repeater, via_device_id=switch)
    hass.states.async_set("sensor.shed_switch", "unavailable")
    assert look(hass, "tv", repeater).gone is True


@pytest.mark.parametrize(
    ("state", "gone"),
    [
        (ConfigEntryState.LOADED, True),
        (ConfigEntryState.SETUP_RETRY, True),
        (ConfigEntryState.SETUP_ERROR, None),
        (ConfigEntryState.NOT_LOADED, None),
    ],
)
async def test_an_integration_that_does_not_run(
    hass: HomeAssistant, state: ConfigEntryState, gone: bool | None
) -> None:
    net = Net(hass)
    ap = net.device("Shed AP")
    hass.states.async_set(AP, "unavailable")
    net.entry.mock_state(hass, state)
    assert look(hass, "tv", ap).gone is gone
    if state is ConfigEntryState.NOT_LOADED:
        resting = {net.entry.entry_id}
        assert look(hass, "tv", ap, resting).gone is None
        # By its own rule, and Off Duty unloaded it for that.
        assert look(hass, "tv", ap, resting, off_duty=True).gone is True


async def test_the_devices_to_choose_from(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["tv", "neighbour"])
    tv = device_id(hass, "tv")
    net = Net(hass)
    gateway = net.device("Gateway")
    ap = net.device("Shed AP", via=gateway)
    silent = net.device("Silent", sensor=False)
    disabled = net.device("Disabled")
    dr.async_get(hass).async_update_device(disabled, disabled_by=dr.DeviceEntryDisabler.USER)
    waits = net.device("Waits")
    dr.async_get(hass).async_update_device(tv, via_device_id=ap)
    # A circle in the registry ends.
    dr.async_get(hass).async_update_device(gateway, via_device_id=ap)
    rules = {tv: PLUG_OFF, waits: {**RULE, "device": tv}}
    found = {one["id"]: one for one in choices(hass, rules, tv)}
    assert set(found) == {gateway, ap}
    assert found[ap] == {"id": ap, "via": 0, "hub": True, "behind": 1}
    assert found[gateway] == {"id": gateway, "via": 1, "hub": True, "behind": 1}
    # For another device, the television is one to choose too, and what is of its own integration is not.
    found = {one["id"]: one for one in choices(hass, {}, waits)}
    assert set(found) == {tv, device_id(hass, "neighbour")}
    assert found[tv] == {"id": tv, "via": None, "hub": False, "behind": 0}
    assert silent not in found


# ---------------------------------------------------------------------- a device


class Shed:
    """A television in a shed with its own access point, and one in the house."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, clock
        clock.move_to("2026-03-10 09:00:00+00:00")
        install_fake(hass)
        self.net = Net(hass)
        self.ap = self.net.device("Shed AP")
        self.house = self.net.device("House AP")

    async def begin(self, rule: dict | None = None, rules: dict[str, dict] | None = None, **options: Any) -> None:
        self.entry = await add_fake_entry(self.hass, ["tv"])
        self.dev = device_id(self.hass, "tv")
        self.rule = {"boot_delay": 0, **RULE, "device": self.ap} if rule is None else rule
        self.od = await add_off_duty(self.hass, {self.dev: self.rule, **(rules or {})}, **options)
        await self.wait()

    async def wait(self, minutes: float = 0) -> None:
        self.clock.tick(timedelta(minutes=minutes))
        for _ in range(2):
            await self.manager.async_evaluate()
            await self.hass.async_block_till_done()

    async def say(self, state: str, minutes: float = 0, entity: str = AP) -> None:
        self.hass.states.async_set(entity, state)
        await self.wait()
        await self.wait(minutes)

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def state(self) -> Any:
        return self.manager.devices[self.dev]

    @property
    def off(self) -> bool:
        assert self.state.off_duty is (self.entry.state is ConfigEntryState.NOT_LOADED)
        return self.state.off_duty

    @property
    def why(self) -> dict[str, Any]:
        return WhyNot(self.hass, self.dev).answer(self.manager)["items"][0]["conditions"][0]


@pytest.fixture
def shed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Shed:
    return Shed(hass, freezer)


async def test_an_access_point_that_goes_and_comes_back(shed: Shed) -> None:
    await shed.begin()
    await shed.wait(60)
    assert not shed.off
    await shed.say("unavailable", 9)
    assert not shed.off
    await shed.wait(1)
    assert shed.off and shed.state.reason == GONE and shed.state.health == []
    await shed.say("1")
    assert not shed.off


async def test_a_short_break_does_not_count(shed: Shed) -> None:
    await shed.begin()
    await shed.say("unavailable", 9)
    await shed.say("1")
    await shed.say("unavailable", 9)
    assert not shed.off


async def test_a_change_is_looked_at_at_once(shed: Shed) -> None:
    """Not only every 15 seconds: what says whether it is there is listened to, also when that is another entity now."""
    await shed.begin()
    assert AP in shed.manager._room_sensors
    shed.net.entity(shed.ap, "device_tracker.shed_ap", "home")
    await shed.wait()
    assert "device_tracker.shed_ap" in shed.manager._room_sensors


async def test_what_nobody_can_tell_leaves_the_last_answer(shed: Shed) -> None:
    await shed.begin()
    await shed.say("unavailable", 5)
    # The whole integration is gone. It may have been back in between, so the minutes begin again.
    await shed.say("unavailable", 60, entity="sensor.house_ap")
    assert not shed.off and shed.state.checks[0].how == "stands"
    await shed.say("1", 9, entity="sensor.house_ap")
    assert not shed.off
    await shed.wait(1)
    assert shed.off
    await shed.say("unavailable", 60, entity="sensor.house_ap")
    assert shed.off and shed.why["how"] == "stands" and shed.why["now"]["gone"] is None
    shed.net.entry.mock_state(shed.hass, ConfigEntryState.SETUP_ERROR)
    await shed.wait(60)
    assert shed.off
    shed.net.entry.mock_state(shed.hass, ConfigEntryState.LOADED)
    await shed.say("1")
    assert not shed.off


async def test_a_tracker_that_is_late_after_a_restart(shed: Shed) -> None:
    """The other entities are back before it: the device does not go on duty for that moment."""
    tracker = shed.net.entity(shed.ap, "device_tracker.shed_ap", "not_home")
    await shed.begin()
    await shed.wait(11)
    assert shed.off
    shed.hass.states.async_remove(tracker)
    await shed.say("unknown", entity=tracker)
    assert shed.off and shed.state.checks[0].how == "stands"
    await shed.say("not_home", entity=tracker)
    assert shed.off
    await shed.say("home", entity=tracker)
    assert not shed.off


async def test_a_start_of_home_assistant(shed: Shed) -> None:
    """While it starts everything is unavailable. That says nothing, and does not count either."""
    shed.hass.set_state(CoreState.starting)
    shed.hass.states.async_set(AP, "unavailable")
    await shed.begin()
    await shed.wait(100)
    assert not shed.off and shed.state.health == []
    shed.hass.set_state(CoreState.running)
    shed.manager._started_cb(shed.hass)
    await shed.wait()
    await shed.wait(9)
    assert not shed.off
    await shed.wait(1)
    assert shed.off


async def test_a_reload_goes_on_with_the_count(shed: Shed) -> None:
    await shed.begin()
    await shed.say("unavailable", 6)
    await shed.hass.config_entries.async_reload(shed.od.entry_id)
    await shed.wait(3)
    assert not shed.off
    await shed.wait(1)
    assert shed.off
    await shed.hass.config_entries.async_reload(shed.od.entry_id)
    await shed.wait()
    assert shed.off


async def test_an_access_point_that_is_deleted_leaves_the_device_on_duty(shed: Shed) -> None:
    await shed.begin()
    await shed.say("unavailable", 10)
    assert shed.off
    dr.async_get(shed.hass).async_remove_device(shed.ap)
    await shed.wait()
    await shed.wait(4)
    # It may be for a moment.
    assert shed.off and shed.state.health == []
    await shed.wait(2)
    assert not shed.off and [p.key for p in shed.state.health] == ["gone_device"]
    assert shed.why["how"] == "broken" and shed.why["now"] is None
    assert ir.async_get(shed.hass).async_get_issue("off_duty", f"rule_{shed.dev}").translation_key == "rule_broken"


async def test_an_access_point_that_nothing_tells_about_any_more(shed: Shed) -> None:
    await shed.begin()
    await shed.say("unavailable", 10)
    er.async_get(shed.hass).async_update_entity(AP, disabled_by=er.RegistryEntryDisabler.USER)
    await shed.wait()
    await shed.wait(6)
    assert not shed.off and [p.key for p in shed.state.health] == ["gone_nothing"]
    er.async_get(shed.hass).async_update_entity(AP, disabled_by=None)
    await shed.wait(1)
    assert shed.state.health == [] and not shed.off


async def test_with_others_in_a_rule(shed: Shed) -> None:
    shed.hass.states.async_set("switch.plug", "off")
    await shed.begin({"boot_delay": 0, **PLUG_OFF, "join": "and", "second": {**RULE, "device": shed.ap}})
    await shed.say("unavailable", 10)
    # The name of the access point keeps its capital.
    assert shed.off and shed.state.reason == f"Its plug is off (switch.plug) and {GONE}"


async def test_an_access_point_with_a_rule_of_its_own(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Off Duty unloads its integration by that rule, so nothing says any more whether it is there."""
    shed = Shed(hass, freezer)
    install_fake(hass, "fake_ap")
    ap_entry = await add_fake_entry(hass, ["shed"], "fake_ap")
    ap = device_id(hass, "shed", "fake_ap")
    hass.states.async_set("switch.plug", "on")
    await shed.begin({"boot_delay": 0, **RULE, "device": ap}, {ap: {"boot_delay": 0, **PLUG_OFF}})
    await shed.say("off", 9, entity="switch.plug")
    assert ap_entry.state is ConfigEntryState.NOT_LOADED and not shed.off
    await shed.wait(1)
    assert shed.off and shed.state.reason == "Shed has been gone for 10 min"
    await shed.say("on", entity="switch.plug")
    await shed.wait()
    assert ap_entry.state is ConfigEntryState.LOADED and not shed.off


async def test_an_access_point_that_must_stay_on(shed: Shed) -> None:
    await shed.begin(rules={shed.ap: {"rule": "must_stay_on"}})
    await shed.say("unavailable", 10)
    assert shed.off and shed.manager.devices[shed.ap].missing


async def test_two_integrations_that_only_see_each_other_stay_loaded(shed: Shed) -> None:
    """The other one is unloaded by a rule that reads this one. Nobody would see either of them come back."""
    install_fake(shed.hass, "fake_ap")
    ap_entry = await add_fake_entry(shed.hass, ["shed", "lamp"], "fake_ap")
    ap, lamp = (device_id(shed.hass, name, "fake_ap") for name in ("shed", "lamp"))
    entry = await add_fake_entry(shed.hass, ["radio"])
    of_radio = {"rule": "entity", "entity": "sensor.radio", "state": "unavailable", "boot_delay": 0}
    assert shed.hass.states.get("sensor.radio")
    rules = {ap: {**of_radio, "state": "42"}, lamp: {**of_radio, "state": "42"}}
    shed.entry, shed.dev = entry, device_id(shed.hass, "radio")
    shed.od = await add_off_duty(shed.hass, {shed.dev: {"boot_delay": 0, **RULE, "device": ap}, **rules})
    await shed.wait(1)
    shed.hass.states.async_set("sensor.shed", "unavailable")
    shed.hass.states.async_set("sensor.lamp", "unavailable")
    await shed.wait(20)
    assert ConfigEntryState.LOADED in (entry.state, ap_entry.state)
    assert not (shed.manager.may_unload(entry.entry_id) and shed.manager.may_unload(ap_entry.entry_id))


async def test_a_rule_for_a_room(shed: Shed) -> None:
    """Everything in the shed. The access point there cannot wait for itself."""
    ar.async_get(shed.hass).async_create("Shed")
    shed.entry = await add_fake_entry(shed.hass, ["tv"])
    shed.dev = device_id(shed.hass, "tv")
    dr.async_get(shed.hass).async_update_device(shed.dev, area_id="shed")
    shed.od = await add_off_duty(shed.hass, {}, groups=[{"area": "shed", "boot_delay": 0, **RULE, "device": shed.ap}])
    await shed.say("unavailable", 10)
    assert shed.off and shed.state.reason == GONE
    # It joins later: its rule does not work for it, and for the others it does.
    dr.async_get(shed.hass).async_update_device(shed.ap, area_id="shed")
    await shed.hass.async_block_till_done()
    await shed.wait(1)
    assert shed.off and shed.manager.devices[shed.ap].problem == "gone_self"
    assert not shed.manager.devices[shed.ap].off_duty


# ---------------------------------------------------------------------- the panel


async def test_what_the_editor_gets(shed: Shed, connect: Any) -> None:  # noqa: F811
    await shed.begin()
    dr.async_get(shed.hass).async_update_device(shed.dev, via_device_id=shed.ap)
    client = await connect()

    async def ask(**more: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/device", "device_id": shed.dev, **more})
        return (await client.receive_json())["result"]

    info = await ask()
    assert [(one["id"], one["via"], one["behind"]) for one in info["reached"] if one["via"] is not None] == [
        (shed.ap, 0, 1)
    ]
    assert info["others_now"] == {}
    there = {"gone": False, "entity": AP, "problem": "", "since": None}
    assert (await ask(others=[shed.ap, "deleted"]))["others_now"] == {
        shed.ap: there,
        "deleted": {"gone": None, "entity": None, "problem": "gone_device", "since": None},
    }
    await shed.say("unavailable", 3)
    since = shed.state.checks[0].track.below_since
    assert (await ask(others=[shed.ap]))["others_now"][shed.ap]["since"] == since.isoformat()
    # Of one that is in no rule yet, what Home Assistant knows.
    await shed.say("unavailable", 0, entity="sensor.house_ap")
    shed.net.device("Third")
    now = (await ask(others=[shed.house]))["others_now"][shed.house]
    assert now["gone"] is True and now["since"] is not None

    async def save(rule: dict, **more: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": shed.dev, "rule": rule, **more})
        return (await client.receive_json()).get("error") or {}

    assert (await save({**RULE, "device": shed.dev}))["code"] == "gone_self"
    assert (await save({**RULE, "device": "deleted"}))["code"] == "gone_device"
    # For other devices too: the access point itself is not one of them.
    refused = await save({**RULE, "device": shed.ap}, also=[shed.ap])
    assert refused["code"] == "gone_self" and refused["translation_placeholders"] == {"name": "Shed AP"}
    assert not await save({**RULE, "device": shed.house})


async def test_why_not(shed: Shed) -> None:
    await shed.begin()
    assert shed.why["now"] == {"reached": shed.ap, "gone": False, "since": None, "entity": AP}
    await shed.say("unavailable", 4)
    said, since = shed.why, shed.state.checks[0].track.below_since
    assert said["now"] == {"reached": shed.ap, "gone": True, "since": since.isoformat(), "entity": AP}
    assert said["counts_until"] == (since + timedelta(minutes=10)).isoformat() and said["how"] == "answered"


# ---------------------------------------------------------------------- who sees what


def test_nothing_is_known_ahead() -> None:
    assert ahead(RULE, NOW, UTC) is None
    assert stretches([Device("dev", "TV", RULE)], NOW, at(2880), UTC, ([], []), {}, {}) == []


async def test_who_sees_what(shed: Shed) -> None:
    await shed.begin()
    await shed.say("unavailable", 10)
    # As the device of a rule that follows: an id says nothing, anything else is not told.
    assert redacted_rule(RULE, Aliases(shed.hass)) == {**RULE, "device": "device_1"}
    seen = for_reader({"devices": [{"id": "a", "rule": RULE, "reason": shed.state.reason}]})["devices"][0]
    assert seen["rule"] == RULE and seen["reason"] == GONE
    assert await why(shed.hass, [{**RULE, "device": shed.ap}], None) == "Shed AP is gone"
    assert describe(RULE, {"ap": "Shed AP"}) == f"Off duty {GONE}."
    assert describe(RULE, {}) == "Off duty its access point has been gone for 10 min."


async def test_the_options_flow(shed: Shed) -> None:
    hass = shed.hass
    await add_fake_entry(hass, ["tv"])
    dev = device_id(hass, "tv")
    dr.async_get(hass).async_update_device(dev, via_device_id=shed.ap)
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def fill(**typed: Any) -> dict[str, Any]:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "gone"})
        offered = next(key for key in flow["data_schema"].schema if key == "reached")
        assert offered.description == {"suggested_value": shed.ap}
        return await options.async_configure(flow["flow_id"], typed)

    assert (await fill(reached=dev, minutes=10))["errors"] == {"reached": "gone_self"}
    assert (await fill(reached=shed.ap, minutes=10))["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {**RULE, "device": shed.ap}


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("state", ["off", "on", "unavailable", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=state if condition["rule"] == "gone" else "on",
                sun_state=None,
                switch_on=False,
                local=NOW,
                now=NOW,
                track=old.PowerTrack(at(-900)),
                followed_off=(True, "Shed AP"),
                answers=False,
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    mixed = [PLUG_OFF, {"join": "or", "conditions": [RULE, RULE]}]
    for rule in (RULE, {**PLUG_OFF, "join": "or", "second": RULE}, {**RULE, "join": "or", "second": PLUG_OFF}):
        assert answer(rule) is False, rule
    assert answer({"rule": "combined", "join": "or", "conditions": mixed}) is False


def test_the_answer() -> None:
    def says(since: datetime | None, there: bool, name: str = "") -> tuple[bool, str]:
        more = {"entity_state": None, "sun_state": None, "switch_on": False, "local": NOW, "now": NOW}
        return rule_says_off(RULE, **more, track=PowerTrack(since), answers=there, gone_name=name)

    assert says(None, False) == (False, "") == says(at(-9.9), False) == says(at(-99), True)
    assert says(at(-10), False, "Shed AP") == (True, GONE)
    assert combine({**PLUG_OFF, "join": "and", "second": RULE}, [(True, "A"), (True, GONE)])[1] == f"A and {GONE}"
