"""One device takes the place of another: its rule, its history and Off Duty's own entities go along."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EntityCategory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.daily import daily

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


def _switch(hass: HomeAssistant, key: str, name: str = "", **more: Any) -> str:
    """A switch of the device `key`, as a plug has it, and one for its child lock."""
    dev = dr.async_get(hass).async_get(device_id(hass, key))
    entry = hass.config_entries.async_get_entry(dev.config_entry_id)
    entity = er.async_get(hass).async_get_or_create(
        "switch", "fake_tv", f"{key}{name}", device_id=dev.id, config_entry=entry, original_name=name or None, **more
    )
    hass.states.async_set(entity.entity_id, "on")
    return entity.entity_id


@pytest.fixture
async def plugs(hass: HomeAssistant) -> dict[str, str]:
    """An old plug, a new one that is the same, and a printer behind the old one."""
    install_fake(hass)
    for key in ("old_plug", "new_plug", "printer"):
        await add_fake_entry(hass, [key])
    found = {key: device_id(hass, key) for key in ("old_plug", "new_plug", "printer")}
    for key in ("old_plug", "new_plug"):
        found[f"{key}_switch"] = _switch(hass, key)
        found[f"{key}_lock"] = _switch(hass, key, "Child lock", entity_category=EntityCategory.CONFIG)
    return found


async def _pass(hass: HomeAssistant, od: Any, freezer: FrozenDateTimeFactory, minutes: int) -> None:
    for _ in range(minutes):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    await evaluate(hass, od)


async def test_everything_about_its_place_goes_along(
    hass: HomeAssistant, hass_ws_client: Any, plugs: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    old, new, printer = plugs["old_plug"], plugs["new_plug"], plugs["printer"]
    before, after = plugs["old_plug_switch"], plugs["new_plug_switch"]
    stay = {"rule": "must_stay_on", "entity": before, "turn_on": "always", "value_entity": "sensor.elsewhere"}
    hass.states.async_set("sensor.elsewhere", "4")
    od = await add_off_duty(
        hass,
        {old: {**stay, "value_above": 8.0}, printer: {"rule": "plug_off", "entity": before}},
        modes=[{"id": "m1", "name": "Party", "icon": "mdi:party-popper", "does": "off", "devices": [printer]}],
    )
    await evaluate(hass, od)
    registry = er.async_get(hass)
    missing = registry.async_get_entity_id("binary_sensor", "off_duty", f"{old}_missing")
    uptime = registry.async_get_entity_id("sensor", "off_duty", f"{old}_uptime")
    assert missing and uptime
    # The old one breaks.
    hass.states.async_set("sensor.old_plug", "unavailable")
    hass.states.async_set(before, "unavailable")
    hass.states.async_set(plugs["old_plug_lock"], "unavailable")
    await _pass(hass, od, freezer, 20)
    state = od.runtime_data.devices[old]
    assert state.missing and state.diary.now
    tally = state.uptime.saved()["days"]
    counted = sum(day.known for day in daily(hass).days(old).values())
    assert counted > 900
    versions = od.runtime_data.history.of(old)

    client = await hass_ws_client(hass)
    answer = await _call(client, "replace/look", device_id=old, new=new)
    line = answer["result"]["entities"]
    # Its child lock is offered as well, and is not what is suggested. An entity of something else stays.
    assert line == [{"old": before, "new": after, "choices": sorted([after, plugs["new_plug_lock"]])}]

    answer = await _call(client, "replace", device_id=old, new=new, entities={before: after})
    assert answer["success"], answer
    await hass.async_block_till_done()
    await evaluate(hass, od)
    # The rule of the printer reads the new plug as well.
    assert od.options["devices"] == {
        new: {**stay, "entity": after, "value_above": 8.0},
        printer: {"rule": "plug_off", "entity": after},
    }
    state = od.runtime_data.devices[new]
    assert not state.missing and state.diary.now is None
    assert len(state.diary.outages) == 1 and state.diary.outages[0].end
    assert {day: numbers[1:3] for day, numbers in state.uptime.saved()["days"].items()} == {
        day: numbers[1:3] for day, numbers in tally.items()
    }
    assert sum(day.known for day in daily(hass).days(new).values()) >= counted
    assert daily(hass).days(old) == {}
    # The same entities, so a dashboard goes on.
    assert registry.async_get_entity_id("binary_sensor", "off_duty", f"{new}_missing") == missing
    assert registry.async_get_entity_id("sensor", "off_duty", f"{new}_uptime") == uptime
    assert hass.states.get(missing).state == "off"
    assert hass.states.get(missing).attributes["device_id"] == new
    # Its lines in the log, and no other version of the rule.
    log = od.runtime_data.log
    assert old not in {entry["device_id"] for entry in log}
    assert (log[-1]["action"], log[-1]["reason"]) == ("found", "Back online") or any(
        entry["reason"] == "It took the place of Old Plug" for entry in log
    )
    assert len(od.runtime_data.history.of(new)) == len(versions)
    assert od.runtime_data.history.of(old) == []


async def test_an_old_device_that_is_gone(
    hass: HomeAssistant, hass_ws_client: Any, plugs: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    """Paired anew: the device and its entities are not there any more. Nobody knows what they were, but the ids."""
    old, new = plugs["old_plug"], plugs["new_plug"]
    before, after = plugs["old_plug_switch"], plugs["new_plug_switch"]
    od = await add_off_duty(
        hass,
        {
            old: {"rule": "must_stay_on", "entity": before},
            plugs["printer"]: {"rule": "plug_off", "entity": before},
        },
    )
    entry = hass.config_entries.async_get_entry(dr.async_get(hass).async_get(old).config_entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    await hass.async_block_till_done()
    hass.states.async_remove(before)
    assert dr.async_get(hass).async_get(old) is None
    client = await hass_ws_client(hass)
    answer = await _call(client, "replace/look", device_id=old, new=new)
    assert [(line["old"], line["new"]) for line in answer["result"]["entities"]] == [(before, after)]
    assert (await _call(client, "replace", device_id=old, new=new, entities={before: after}))["success"]
    await hass.async_block_till_done()
    assert {rule["entity"] for rule in od.options["devices"].values()} == {after}


async def test_the_new_one_has_the_same_entity_ids(
    hass: HomeAssistant, hass_ws_client: Any, plugs: dict[str, str]
) -> None:
    """The old one was deleted, and the new one got its name: there is nothing to choose."""
    old, new = plugs["old_plug"], plugs["new_plug"]
    before, after = plugs["old_plug_switch"], plugs["new_plug_switch"]
    od = await add_off_duty(hass, {old: {"rule": "must_stay_on", "entity": before}})
    entry = hass.config_entries.async_get_entry(dr.async_get(hass).async_get(old).config_entry_id)
    await hass.config_entries.async_remove(entry.entry_id)
    hass.states.async_remove(before)
    hass.states.async_remove(after)
    er.async_get(hass).async_update_entity(after, new_entity_id=before)
    hass.states.async_set(before, "on")
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    assert (await _call(client, "replace/look", device_id=old, new=new))["result"] == {"entities": []}
    assert (await _call(client, "replace", device_id=old, new=new))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {new: {"rule": "must_stay_on", "entity": before}}


async def test_other_rules_modes_and_tags_name_the_new_one(
    hass: HomeAssistant, hass_ws_client: Any, plugs: dict[str, str]
) -> None:
    old, new, printer = plugs["old_plug"], plugs["new_plug"], plugs["printer"]
    hass.states.async_set("switch.wall", "off")
    od = await add_off_duty(
        hass,
        {old: {"rule": "plug_off", "entity": "switch.wall"}, printer: {"rule": "follows", "device": old}},
        modes=[{"id": "m1", "name": "Party", "icon": "mdi:star", "does": "off", "devices": [old, printer]}],
        tags=[{"tag": "t1", "device": old, "does": "wake"}],
    )
    await evaluate(hass, od)
    entries = {key: dr.async_get(hass).async_get(plugs[key]).config_entry_id for key in ("old_plug", "new_plug")}
    state = lambda key: hass.config_entries.async_get_entry(entries[key]).state  # noqa: E731
    assert state("old_plug") is ConfigEntryState.NOT_LOADED
    client = await hass_ws_client(hass)
    assert (await _call(client, "replace", device_id=old, new=new))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.options["devices"][printer] == {"rule": "follows", "device": new}
    assert od.options["modes"][0]["devices"] == [new, printer]
    assert od.options["tags"] == [{"tag": "t1", "device": new, "does": "wake"}]
    # The old one is nobody's business any more, so it runs again. The new one has the rule.
    assert state("old_plug") is ConfigEntryState.LOADED
    assert state("new_plug") is ConfigEntryState.NOT_LOADED


async def test_what_is_refused(hass: HomeAssistant, hass_ws_client: Any, plugs: dict[str, str]) -> None:
    old, new, printer = plugs["old_plug"], plugs["new_plug"], plugs["printer"]
    before = plugs["old_plug_switch"]
    rules = {old: {"rule": "must_stay_on", "entity": before}, printer: {"rule": "manual"}}
    od = await add_off_duty(hass, rules)
    client = await hass_ws_client(hass)

    async def refused(command: str = "replace", **data: Any) -> str:
        answer = await _call(client, command, **data)
        assert not answer["success"]
        return answer["error"]["code"]

    assert await refused("replace/look", device_id=new, new=printer) == "several_not_watched"
    assert await refused(device_id=old, new="nobody") == "undo_device_gone"
    # One that has a rule keeps it.
    assert await refused(device_id=old, new=printer) == "undo_other_rule"
    assert await refused(device_id=old, new=old) == "undo_other_rule"
    # Every entity has to have one that takes its place, and one of the new device.
    assert await refused(device_id=old, new=new) == "saved_changed"
    assert await refused(device_id=old, new=new, entities={before: "switch.other"}) == "saved_changed"
    assert await refused(device_id=old, new=new, entities={before: "sensor.new_plug"}) == "saved_changed"
    assert od.options["devices"] == rules
