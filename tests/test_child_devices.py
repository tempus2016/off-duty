"""Child devices: a part of another device, such as a channel of a relay, with a rule of its own."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.devices import above, hardware
from custom_components.off_duty.hosts import find_host
from custom_components.off_duty.known_devices import hints
from custom_components.off_duty.transfer import _described
from custom_components.off_duty.wake_lan import addresses
from custom_components.off_duty.weak_spots import ties

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
STAYS_ON = {"rule": "plug_off", "entity": "switch.other"}
MUST_STAY_ON = {"rule": "must_stay_on"}
WHOLE = {**PLUG_OFF, "whole_integration": True}


@pytest.fixture(autouse=True)
def nothing_that_stops_working(caplog: pytest.LogCaptureFixture) -> Any:
    """Asking a child for what only its parent has is an error from Home Assistant 2027.9 on."""
    yield
    assert "accesses ChildDeviceEntry" not in "".join(r.getMessage() for r in caplog.get_records("call"))


@pytest.fixture
async def relay(hass: HomeAssistant) -> tuple[MockConfigEntry, str, str]:
    """A relay with one channel as its child: the entry, the relay and the channel."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.other", "on")
    entry = await add_fake_entry(hass, ["relay"])
    parent = device_id(hass, "relay")
    registry = dr.async_get(hass)
    registry.async_update_device(
        parent,
        manufacturer="Acme",
        model="Relay 2",
        new_connections={(dr.CONNECTION_NETWORK_MAC, "02:00:00:00:00:01")},
    )
    child = registry.async_get_or_create_child(
        config_entry_id=entry.entry_id, identifiers={(FAKE, "channel_1")}, parent_device_id=parent, name="Channel 1"
    )
    return entry, parent, child.id


@pytest.mark.parametrize(
    ("of_parent", "of_child", "unloaded"),
    [
        # The relay is off duty, but its channel must stay on, or is in use.
        (PLUG_OFF, MUST_STAY_ON, False),
        (WHOLE, MUST_STAY_ON, False),
        (PLUG_OFF, STAYS_ON, False),
        # The other way round.
        (MUST_STAY_ON, PLUG_OFF, False),
        (MUST_STAY_ON, WHOLE, False),
        (PLUG_OFF, PLUG_OFF, True),
        # A channel without a rule goes with its relay, as before.
        (PLUG_OFF, None, True),
        # The relay itself has no rule: only a rule for the whole integration speaks for it.
        (None, PLUG_OFF, False),
        (None, WHOLE, True),
    ],
)
async def test_when_the_integration_is_unloaded(
    hass: HomeAssistant, relay: tuple, of_parent: dict | None, of_child: dict | None, unloaded: bool
) -> None:
    entry, parent, child = relay
    od = await add_off_duty(hass, {k: v for k, v in ((parent, of_parent), (child, of_child)) if v})
    await evaluate(hass, od)
    assert entry.state is (ConfigEntryState.NOT_LOADED if unloaded else ConfigEntryState.LOADED)
    manager = od.runtime_data
    assert bool(manager.in_use(entry.entry_id)) is not unloaded
    assert bool(manager.may_unload(entry.entry_id)) is (unloaded or STAYS_ON in (of_parent, of_child))
    if not unloaded:
        off = [s for s in manager.devices.values() if s.off_duty]
        assert [s.note for s in off] == ["Shares its integration with other devices: marked only"]


async def test_a_rule_for_a_room(hass: HomeAssistant, relay: tuple) -> None:
    """A channel is in the room of its relay unless it has its own, and gets the rule of the room too."""
    entry, parent, child = relay
    room = ar.async_get(hass).async_create("Shed").id
    dr.async_get(hass).async_update_device(parent, area_id=room)
    od = await add_off_duty(hass, {}, groups=[{"area": room, **PLUG_OFF}])
    await evaluate(hass, od)
    assert set(od.runtime_data.devices) == {parent, child}
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_what_only_the_parent_knows(hass: HomeAssistant, relay: tuple) -> None:
    entry, parent, child = relay
    hass.config_entries.async_update_entry(entry, data={**entry.data, "host": "10.0.0.7"})
    od = await add_off_duty(hass, {child: MUST_STAY_ON})
    registry = dr.async_get(hass)
    channel = registry.async_get(child)
    assert hardware(registry, channel).id == parent
    assert above(channel) == parent
    assert addresses(hass, child) == addresses(hass, parent) != []
    assert find_host(hass, child) == find_host(hass, parent) == "10.0.0.7"
    assert {parent, (dr.CONNECTION_NETWORK_MAC, "02:00:00:00:00:01")} <= ties(hass, child, MUST_STAY_ON)
    said = _described(hass, child)
    assert (said["name"], said["manufacturer"], said["model"]) == ("Channel 1", "Acme", "Relay 2")
    assert hints(hass, child, {}) == {}
    info = od.runtime_data.device_info(child)
    assert (info["devices"], info["wake_lan"]) == (2, True)


async def test_a_channel_goes_missing_with_its_relay(hass: HomeAssistant, relay: tuple, freezer: Any) -> None:
    """Looking for the cause of an alert goes from the channel to its relay."""
    from homeassistant.helpers import entity_registry as er

    entry, parent, child = relay
    mine = er.async_get(hass).async_get_or_create(
        "switch", FAKE, "channel_1", config_entry=entry, device_id=child, original_name="Channel 1"
    )
    hass.states.async_set(mine.entity_id, "on")
    od = await add_off_duty(hass, {child: MUST_STAY_ON})
    of_relay = [e.entity_id for e in er.async_entries_for_device(er.async_get(hass), parent)]
    for entity_id in (mine.entity_id, *of_relay):
        hass.states.async_set(entity_id, "unavailable")
    await evaluate(hass, od)
    freezer.tick(301)
    await evaluate(hass, od)
    state = od.runtime_data.devices[child]
    assert state.missing
    assert od.runtime_data.cause_of(state)["name"] == "Relay"
