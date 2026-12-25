"""A watched device gets another name in Home Assistant: the names of Off Duty's entities follow."""

from __future__ import annotations

from datetime import timedelta
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.renames import WAIT

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.plug"
PLUG_OFF = {"rule": "plug_off", "entity": PLUG}


def _rename(hass: HomeAssistant, dev: str, name: str | None) -> None:
    dr.async_get(hass).async_update_device(dev, name_by_user=name)


async def _written(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    freezer.tick(timedelta(seconds=WAIT + 0.1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _ours(hass: HomeAssistant, od: str) -> dict[str, str]:
    """The friendly names of Off Duty's entities for a device, by entity id."""
    entities = er.async_entries_for_config_entry(er.async_get(hass), od)
    return {e.entity_id: hass.states.get(e.entity_id).name for e in entities if hass.states.get(e.entity_id)}


@pytest.fixture
async def tv(hass: HomeAssistant) -> str:
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    await add_fake_entry(hass, ["lounge_tv"])
    return device_id(hass, "lounge_tv")


@pytest.mark.parametrize("rule", [PLUG_OFF, {"rule": "must_stay_on"}])
async def test_the_names_follow_and_the_ids_stay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str, rule: dict
) -> None:
    od = await add_off_duty(hass, {tv: rule})
    old = od.runtime_data.devices[tv].name
    before = _ours(hass, od.entry_id)
    named = {entity_id for entity_id, name in before.items() if old in name}
    assert named

    _rename(hass, tv, "Cinema")
    await _written(hass, freezer)
    after = _ours(hass, od.entry_id)
    assert set(after) == set(before)
    assert {entity_id for entity_id, name in after.items() if "Cinema" in name} == named
    assert not [name for name in after.values() if old in name]


async def test_the_device_stays_as_it_was(hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str) -> None:
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    await evaluate(hass, od)
    entry = hass.config_entries.async_get_entry(dr.async_get(hass).async_get(tv).config_entry_id)
    since, lines = od.runtime_data.devices[tv].since, len(od.runtime_data.log)
    assert entry.state is ConfigEntryState.NOT_LOADED
    with patch.object(hass.config_entries, "async_setup", wraps=hass.config_entries.async_setup) as setup:
        _rename(hass, tv, "Cinema")
        await _written(hass, freezer)
    assert entry.entry_id not in [call.args[0] for call in setup.call_args_list]
    state = od.runtime_data.devices[tv]
    assert (state.name, state.off_duty, state.since) == ("Cinema", True, since)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert len(od.runtime_data.log) == lines


async def test_a_name_somebody_gave_the_entity_is_kept(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str
) -> None:
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    ent_reg = er.async_get(hass)
    entity_id = ent_reg.async_get_entity_id("binary_sensor", "off_duty", f"{tv}_off_duty")
    ent_reg.async_update_entity(entity_id, name="My own name")
    _rename(hass, tv, "Cinema")
    await _written(hass, freezer)
    assert "My own name" in _ours(hass, od.entry_id)[entity_id]


async def test_only_a_new_name_of_a_watched_device_starts_off_duty_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str
) -> None:
    await add_fake_entry(hass, ["fountain"])
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    first = od.runtime_data
    # Another device, something else about this one, and a name that is put back at once.
    _rename(hass, device_id(hass, "fountain"), "Pond")
    dr.async_get(hass).async_update_device(tv, sw_version="2")
    _rename(hass, tv, "Cinema")
    _rename(hass, tv, None)
    await _written(hass, freezer)
    assert od.runtime_data is first


async def test_renamed_together_with_its_plug_is_one_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str
) -> None:
    ent_reg = er.async_get(hass)
    plug = ent_reg.async_get_or_create("switch", "demo", "p", suggested_object_id="tv_plug").entity_id
    hass.states.async_set(plug, "on")
    od = await add_off_duty(hass, {tv: {"rule": "plug_off", "entity": plug}})
    with patch.object(hass.config_entries, "async_reload", wraps=hass.config_entries.async_reload) as reload:
        _rename(hass, tv, "Cinema")
        hass.states.async_remove(plug)
        ent_reg.async_update_entity(plug, new_entity_id="switch.cinema_plug")
        await _written(hass, freezer)
        await _written(hass, freezer)
    assert reload.call_count == 1
    assert od.options["devices"][tv]["entity"] == "switch.cinema_plug"
    assert od.runtime_data.devices[tv].name == "Cinema"
    assert any("Cinema" in name for name in _ours(hass, od.entry_id).values())


async def test_while_home_assistant_starts_it_waits(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str
) -> None:
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    first = od.runtime_data
    hass.set_state(CoreState.starting)
    _rename(hass, tv, "Cinema")
    await _written(hass, freezer)
    assert od.runtime_data is first
    hass.set_state(CoreState.running)
    await _written(hass, freezer)
    assert od.runtime_data is not first
    assert any("Cinema" in name for name in _ours(hass, od.entry_id).values())


async def test_a_rename_while_off_duty_is_disabled_does_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str
) -> None:
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    _rename(hass, tv, "Cinema")
    await _written(hass, freezer)
    assert od.state is ConfigEntryState.NOT_LOADED
    await hass.config_entries.async_set_disabled_by(od.entry_id, None)
    await hass.async_block_till_done()
    assert any("Cinema" in name for name in _ours(hass, od.entry_id).values())
