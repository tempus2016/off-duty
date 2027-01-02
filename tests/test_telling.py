"""Which entities tell whether a device is there, when somebody else added entities to the same device.

A second tool can add entities to a device over MQTT discovery (same integration, same device), and a
helper or another integration can be linked to a device. Those entities stay available when the device
itself is dead, so they must not vouch for it.
"""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_mqtt_message

from custom_components.off_duty.const import DOMAIN

from .conftest import FakeSensor, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

RECORDED = json.loads((Path(__file__).parent / "fixtures" / "zigbee_with_second_source.json").read_text("utf-8"))
IDENTIFIER = ("mqtt", "zigbee2mqtt_0xf00dcafe0000000d")
OF_ZIGBEE = "sensor.sim_leak_bathroom_battery"
OF_TRACKER = "binary_sensor.sim_leak_bathroom_needs_attention"
DEVICE_TOPIC = "zigbee2mqtt/Sim Leak Bathroom/availability"
MISSING = "binary_sensor.off_duty_sim_leak_bathroom_missing"


def _telling(hass: HomeAssistant, dev: str) -> set[str]:
    from custom_components.off_duty.devices import telling_entities

    return {e.entity_id for e in telling_entities(hass, dev)}


class Zigbee:
    """The recorded device on a real MQTT integration, and Off Duty watching it."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, freezer
        self.od: MockConfigEntry | None = None

    async def discover(self, change: Any = None) -> None:
        """Announce the entities as they were recorded. `change` may alter a message, or drop it with None."""
        for message in RECORDED["discovery"]:
            payload = json.loads(json.dumps(message["payload"]))
            if change is not None:
                payload = change(payload)
            if payload is not None:
                async_fire_mqtt_message(self.hass, message["topic"], json.dumps(payload))
        await self.hass.async_block_till_done()
        for message in RECORDED["states"]:
            async_fire_mqtt_message(self.hass, message["topic"], message["payload"])
        await self.hass.async_block_till_done()
        self.dev = dr.async_get(self.hass).async_get_devices(identifiers={IDENTIFIER})[0].id

    async def watch(self, **rule: Any) -> None:
        self.od = await add_off_duty(self.hass, {self.dev: {"rule": "must_stay_on", **rule}})
        await self.wait()

    async def publish(self, topic: str, payload: str, seconds: float = 0) -> None:
        async_fire_mqtt_message(self.hass, topic, payload)
        await self.hass.async_block_till_done()
        await self.wait(seconds)

    async def device(self, state: str, seconds: float = 0) -> None:
        await self.publish(DEVICE_TOPIC, json.dumps({"state": state}), seconds)

    async def wait(self, seconds: float = 0) -> None:
        self.clock.tick(timedelta(seconds=seconds))
        if self.od is not None:
            await evaluate(self.hass, self.od)
            await evaluate(self.hass, self.od)

    def state(self, entity_id: str) -> str:
        return self.hass.states.get(entity_id).state

    @property
    def issue(self) -> bool:
        return ir.async_get(self.hass).async_get_issue(DOMAIN, f"missing_{self.dev}") is not None


@pytest.fixture
def expected_lingering_timers() -> bool:
    """The real MQTT integration leaves its housekeeping timer behind when the clock of a test stands still."""
    return True


@pytest.fixture
async def zigbee(hass: HomeAssistant, freezer: FrozenDateTimeFactory, mqtt_mock: Any) -> Zigbee:
    return Zigbee(hass, freezer)


# ---------------------------------------------------------------------- the shape, as recorded


async def test_the_recorded_device_is_one_device_of_one_integration(hass: HomeAssistant, zigbee: Zigbee) -> None:
    """Neither the platform nor the config entry tells the two sources apart: only the announcements do."""
    await zigbee.discover()
    device = dr.async_get(hass).async_get(zigbee.dev)
    entities = er.async_entries_for_device(er.async_get(hass), zigbee.dev, include_disabled_entities=True)
    assert {e.platform for e in entities} == {"mqtt"}
    assert {e.config_entry_id for e in entities} == {device.config_entry_id}
    found = sorted([e.unique_id, e.domain, e.entity_category, e.disabled_by] for e in entities)
    assert json.loads(json.dumps(found)) == sorted(RECORDED["registry"])
    # The second source is as "primary" as the first: a category cannot be the signal either.
    assert er.async_get(hass).async_get(OF_TRACKER).entity_category is None
    assert er.async_get(hass).async_get(OF_ZIGBEE).entity_category == "diagnostic"


async def test_only_the_source_that_describes_the_device_tells(hass: HomeAssistant, zigbee: Zigbee) -> None:
    await zigbee.discover()
    assert _telling(hass, zigbee.dev) == {OF_ZIGBEE}


# ---------------------------------------------------------------------- must stay on: towards the alert


async def test_a_dead_zigbee_device_is_missing_although_the_second_source_answers(zigbee: Zigbee) -> None:
    """The reproduction: before the fix no alert came, because the tracker's entities stayed available."""
    await zigbee.discover()
    await zigbee.watch()
    assert zigbee.state(MISSING) == "off"
    await zigbee.device("offline", 1)
    assert zigbee.state(OF_ZIGBEE) == "unavailable"
    assert zigbee.state(OF_TRACKER) == "off"
    await zigbee.wait(290)
    assert zigbee.state(MISSING) == "off" and not zigbee.issue
    await zigbee.wait(20)
    assert zigbee.state(MISSING) == "on" and zigbee.issue
    # Back: the alert ends, whatever the second source says meanwhile.
    await zigbee.device("online", 1)
    assert zigbee.state(MISSING) == "off" and not zigbee.issue


async def test_a_stopped_second_source_is_not_a_missing_device(zigbee: Zigbee) -> None:
    await zigbee.discover()
    await zigbee.watch()
    await zigbee.publish("z2m_tracker/status", "offline", 1)
    assert zigbee.state(OF_TRACKER) == "unavailable"
    assert zigbee.state(OF_ZIGBEE) == "55"
    await zigbee.wait(900)
    assert zigbee.state(MISSING) == "off" and not zigbee.issue


async def test_a_stopped_bridge_is_a_missing_device(zigbee: Zigbee) -> None:
    await zigbee.discover()
    await zigbee.watch()
    await zigbee.publish("zigbee2mqtt/bridge/state", json.dumps({"state": "offline"}), 1)
    await zigbee.wait(310)
    assert zigbee.state(OF_TRACKER) == "off"
    assert zigbee.state(MISSING) == "on" and zigbee.issue


async def test_the_shared_cause_judges_the_same_entities(hass: HomeAssistant, zigbee: Zigbee) -> None:
    from custom_components.off_duty.causes import is_gone

    await zigbee.discover()
    await zigbee.watch()
    assert not is_gone(hass, zigbee.dev)
    await zigbee.device("offline")
    assert is_gone(hass, zigbee.dev)


# ---------------------------------------------------------------------- when the announcements say nothing


async def test_two_sources_that_both_describe_the_device_both_tell(hass: HomeAssistant, zigbee: Zigbee) -> None:
    """Nothing says which one is the device: every entity has to be gone, as before."""

    def described(payload: dict) -> dict:
        payload["device"]["manufacturer"] = "SimSense"
        return payload

    await zigbee.discover(described)
    assert {OF_ZIGBEE, OF_TRACKER} < _telling(hass, zigbee.dev)
    await zigbee.watch()
    await zigbee.device("offline", 1)
    await zigbee.wait(900)
    assert zigbee.state(MISSING) == "off"


async def test_a_device_nobody_describes_is_judged_by_all_it_has(hass: HomeAssistant, zigbee: Zigbee) -> None:
    """Zigbee2MQTT with its Home Assistant discovery off: the second source's entities are all there is."""
    await zigbee.discover(lambda payload: payload if payload["origin"]["name"] == "Shepherd" else None)
    assert OF_TRACKER in _telling(hass, zigbee.dev)
    assert len(_telling(hass, zigbee.dev)) == 4


async def test_details_given_once_count_for_the_whole_source(hass: HomeAssistant, zigbee: Zigbee) -> None:
    """A source may describe the device in one message and only name it in the others."""

    def once(payload: dict) -> dict:
        if payload["unique_id"].endswith("linkquality_zigbee2mqtt"):
            payload["device"] = {"identifiers": payload["device"]["identifiers"]}
            payload["enabled_by_default"] = True
        return payload

    await zigbee.discover(once)
    assert _telling(hass, zigbee.dev) == {OF_ZIGBEE, "sensor.sim_leak_bathroom_linkquality"}


async def test_an_entity_home_assistant_knows_nothing_about_tells(hass: HomeAssistant, zigbee: Zigbee) -> None:
    """One that was not announced since the start, or that came from YAML: left in, towards the alert."""
    await zigbee.discover()
    entry = hass.config_entries.async_entries("mqtt")[0]
    er.async_get(hass).async_get_or_create(
        "sensor", "mqtt", "left_over", suggested_object_id="left_over", config_entry=entry, device_id=zigbee.dev
    )
    assert _telling(hass, zigbee.dev) == {OF_ZIGBEE, "sensor.left_over"}


@pytest.mark.parametrize("broken", [None, object(), {"sensor.sim_leak_bathroom_battery": "odd"}, {OF_ZIGBEE: {}}])
async def test_without_what_mqtt_remembers_every_entity_tells(hass: HomeAssistant, zigbee: Zigbee, broken: Any) -> None:
    """Home Assistant keeps the announcements for its own debug page. If that ever changes: as before the fix."""
    from custom_components.off_duty.devices import _of_describing_sources

    await zigbee.discover()
    every = list(er.async_entries_for_device(er.async_get(hass), zigbee.dev))
    assert len(_of_describing_sources(hass, every)) == 1
    odd = SimpleNamespace(data={} if broken is None else {"mqtt": SimpleNamespace(debug_info_entities=broken)})
    assert _of_describing_sources(odd, every) == every
    assert _of_describing_sources(SimpleNamespace(data={"mqtt": object()}), every) == every


# ---------------------------------------------------------------------- another integration on the device


class Helped:
    """A device of the fake integration with one more entity from another integration: a helper, a ping."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, freezer

    async def start(self, rule: dict[str, Any], key: str = "freezer") -> None:
        install_fake(self.hass)
        install_fake(self.hass, "other")
        self.entry = await add_fake_entry(self.hass, [key])
        self.dev = device_id(self.hass, key)
        self.own = er.async_entries_for_device(er.async_get(self.hass), self.dev)[0].entity_id
        self.other = await add_fake_entry(self.hass, ["helper"], "other")
        er.async_get(self.hass).async_get_or_create(
            "sensor", "other", "linked", suggested_object_id="linked", config_entry=self.other, device_id=self.dev
        )
        self.linked = "sensor.linked"
        self.hass.states.async_set(self.linked, "1")
        self.od = await add_off_duty(self.hass, {self.dev: rule} if rule else {})
        await self.wait()

    async def set(self, entity_id: str, state: str, seconds: float = 0) -> None:
        self.hass.states.async_set(entity_id, state)
        await self.wait(seconds)

    async def wait(self, seconds: float = 0) -> None:
        self.clock.tick(timedelta(seconds=seconds))
        await evaluate(self.hass, self.od)
        await evaluate(self.hass, self.od)

    @property
    def missing(self) -> str:
        return next(s.state for s in self.hass.states.async_all("binary_sensor") if s.entity_id.endswith("missing"))

    @property
    def actions(self) -> list[str]:
        return [line["action"] for line in self.od.runtime_data.log]


@pytest.fixture
def helped(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Helped:
    return Helped(hass, freezer)


async def test_an_entity_of_another_integration_does_not_vouch_for_the_device(helped: Helped) -> None:
    await helped.start({"rule": "must_stay_on"})
    assert _telling(helped.hass, helped.dev) == {helped.own}
    await helped.set(helped.own, "unavailable", 1)
    await helped.wait(310)
    assert helped.hass.states.get(helped.linked).state == "1"
    assert helped.missing == "on"
    await helped.set(helped.own, "42")
    assert helped.missing == "off"


async def test_the_other_integration_gone_is_not_a_missing_device(helped: Helped) -> None:
    await helped.start({"rule": "must_stay_on"})
    await helped.set(helped.linked, "unavailable", 1)
    await helped.wait(900)
    assert helped.missing == "off"


async def test_a_device_with_only_entities_of_others_is_judged_by_those(hass: HomeAssistant, helped: Helped) -> None:
    await helped.start({"rule": "must_stay_on"})
    er.async_get(hass).async_remove(helped.own)
    assert _telling(hass, helped.dev) == {helped.linked}
    await helped.set(helped.linked, "unavailable", 1)
    await helped.wait(310)
    assert helped.missing == "on"


async def test_disabled_entities_and_off_dutys_own_never_tell(hass: HomeAssistant, helped: Helped) -> None:
    await helped.start({"rule": "must_stay_on"})
    registry = er.async_get(hass)
    registry.async_get_or_create(
        "sensor",
        "fake_tv",
        "unused",
        config_entry=helped.entry,
        device_id=helped.dev,
        disabled_by=er.RegistryEntryDisabler.USER,
    )
    registry.async_get_or_create("sensor", DOMAIN, "mine", config_entry=helped.od, device_id=helped.dev)
    assert _telling(hass, helped.dev) == {helped.own}
    assert _telling(hass, "no such device") == set()


# ---------------------------------------------------------------------- off duty: towards not waking


async def test_until_seen_again_waits_for_the_device_itself(hass: HomeAssistant, helped: Helped) -> None:
    """A helper that has a state is not the device seen again: that would end "off duty" at once."""
    await helped.start({"rule": "manual"})
    await helped.set(helped.own, "unavailable")
    await hass.services.async_call(DOMAIN, "set", {"device_id": helped.dev, "until_seen": True}, blocking=True)
    await helped.wait(30)
    await helped.set(helped.linked, "2", 30)
    assert helped.od.runtime_data.devices[helped.dev].off_duty
    assert "seen_again" not in helped.actions
    await helped.set(helped.own, "42")
    assert not helped.od.runtime_data.devices[helped.dev].off_duty
    assert "seen_again" in helped.actions


async def test_not_back_is_told_although_a_helper_answers(
    hass: HomeAssistant, helped: Helped, monkeypatch: pytest.MonkeyPatch
) -> None:
    """The integration runs again but the device does not answer: the helper must not hide that."""
    hass.states.async_set("switch.plug", "off")
    await helped.start({"rule": "plug_off", "entity": "switch.plug"}, key="lounge_tv")
    assert helped.entry.state is ConfigEntryState.NOT_LOADED
    monkeypatch.setattr(FakeSensor, "available", False)
    await helped.set("switch.plug", "on", 1)
    await helped.wait(61)
    assert helped.entry.state is ConfigEntryState.LOADED
    assert hass.states.get(helped.own).state == "unavailable"
    assert hass.states.get(helped.linked).state == "1"
    await helped.wait(660)
    assert ir.async_get(hass).async_get_issue(DOMAIN, f"not_back_{helped.dev}") is not None
    assert "not_back" in helped.actions


async def test_the_start_is_timed_by_the_device_itself(
    hass: HomeAssistant, helped: Helped, monkeypatch: pytest.MonkeyPatch
) -> None:
    hass.states.async_set("switch.plug", "off")
    await helped.start({"rule": "plug_off", "entity": "switch.plug"}, key="lounge_tv")
    state = helped.od.runtime_data.devices[helped.dev]
    monkeypatch.setattr(FakeSensor, "available", False)
    await helped.set("switch.plug", "on", 1)
    await helped.wait(61)
    await helped.wait(20)
    # The helper has answered all along: no start is noted until the device does.
    assert state.starts == []


# ---------------------------------------------------------------------- suggestions: towards not suggesting


async def test_suggestions_judge_the_device_by_its_own_entities(hass: HomeAssistant, helped: Helped) -> None:
    await helped.start({})
    scanner = helped.od.runtime_data.scanner
    judged = scanner.judged_by(helped.dev)
    assert set(judged) == {helped.own}
    # Gone only when what tells is gone: the helper alone going away says nothing about the device.
    await helped.set(helped.linked, "unavailable")
    assert scanner.judged_by(helped.dev) == {helped.own: None}
    await helped.set(helped.own, "unavailable")
    assert scanner.judged_by(helped.dev)[helped.own] is not None


# ---------------------------------------------------------------------- what somebody can see of it


async def test_the_editor_is_told_which_entities_are_judged(hass: HomeAssistant, zigbee: Zigbee) -> None:
    await zigbee.discover()
    await zigbee.watch()
    info = zigbee.od.runtime_data.device_info(zigbee.dev)
    assert info["judged"] == [OF_ZIGBEE]
    # Only the ones in use: a disabled entity is no news to anybody.
    assert info["not_judged"] == [
        OF_TRACKER,
        "button.sim_leak_bathroom_battery_replaced",
        "button.sim_leak_bathroom_reconfigure",
        "sensor.sim_leak_bathroom_battery_last_replaced",
    ]
    assert zigbee.od.runtime_data.device_info("no such device")["judged"] == []


async def test_the_download_counts_the_judged_entities(hass: HomeAssistant, helped: Helped) -> None:
    from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics

    await helped.start({"rule": "must_stay_on"})
    found = (await async_get_config_entry_diagnostics(hass, helped.od))["devices"][0]
    assert (found["entities"], found["entities_judged"]) == (2, 1)


# ---------------------------------------------------------------------- the tracker of a router


@pytest.mark.parametrize(
    ("tracker", "source", "clients", "gone"),
    [
        ("home", "router", "4", False),
        ("not_home", "router", "unavailable", True),
        # Nobody is connected to it, or it does not say: it is there.
        ("not_home", "router", "0", False),
        ("not_home", "router", "unknown", False),
        # On a cable: no figures about Wi-Fi, and there all the same.
        ("home", "router", "unavailable", False),
        ("unavailable", "router", "unavailable", True),
        # A car that is somewhere else is not gone.
        ("not_home", "gps", "unavailable", False),
    ],
)
async def test_an_extender_without_power_is_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tracker: str, source: str, clients: str, gone: bool
) -> None:
    """A router integration keeps the tracker of a unit that is gone at "not_home". It must not vouch for the unit."""
    entry = MockConfigEntry(domain="boxes", title="Router")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("boxes", "loft")}, name="Loft"
    )
    of = {"config_entry": entry, "device_id": device.id}
    ent_reg = er.async_get(hass)
    unit = ent_reg.async_get_or_create("device_tracker", "boxes", "loft", **of).entity_id
    count = ent_reg.async_get_or_create("sensor", "boxes", "loft_clients", **of).entity_id
    hass.states.async_set(unit, "home", {"source_type": source})
    hass.states.async_set(count, "4")
    od = await add_off_duty(hass, {device.id: {"rule": "must_stay_on"}})
    await evaluate(hass, od)
    hass.states.async_set(unit, tracker, {"source_type": source})
    hass.states.async_set(count, clients)
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    state = od.runtime_data.devices[device.id]
    assert (state.missing, od.runtime_data.is_down(state)) == (gone, gone)
    # And back.
    hass.states.async_set(unit, "home", {"source_type": source})
    hass.states.async_set(count, "4")
    await evaluate(hass, od)
    assert state.missing is False


async def test_a_phone_that_left_the_house_is_not_missing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    entry = MockConfigEntry(domain="boxes", title="Router")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(
        config_entry_id=entry.entry_id, identifiers={("boxes", "phone")}, name="Phone"
    )
    phone = er.async_get(hass).async_get_or_create(
        "device_tracker", "boxes", "phone", config_entry=entry, device_id=device.id
    )
    hass.states.async_set(phone.entity_id, "not_home", {"source_type": "router"})
    od = await add_off_duty(hass, {device.id: {"rule": "must_stay_on"}})
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert od.runtime_data.devices[device.id].missing is False


async def test_the_history_of_an_extender_is_not_that_of_its_tracker(hass: HomeAssistant) -> None:
    """The tracker never gets unavailable: judged by it, every extender was "never offline"."""
    entry = MockConfigEntry(domain="boxes", title="Router")
    entry.add_to_hass(hass)
    device = dr.async_get(hass).async_get_or_create(config_entry_id=entry.entry_id, identifiers={("boxes", "loft")})
    of = {"config_entry": entry, "device_id": device.id}
    unit = er.async_get(hass).async_get_or_create("device_tracker", "boxes", "loft", **of).entity_id
    hass.states.async_set(unit, "home", {"source_type": "router"})
    scanner = (await add_off_duty(hass, {})).runtime_data.scanner
    assert list(scanner.judged_by(device.id, network=True)) == [unit]
    count = er.async_get(hass).async_get_or_create("sensor", "boxes", "loft_clients", **of).entity_id
    hass.states.async_set(count, "4")
    assert list(scanner.judged_by(device.id, network=True)) == [count]
    assert list(scanner.judged_by(device.id)) == [unit, count]
