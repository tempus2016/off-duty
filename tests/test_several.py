"""Several devices at once: their boot delay, or their rules deleted, in one save and so one reload."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty.const import (
    SEVERAL_GROUP_RULE,
    SEVERAL_NO_BOOT_DELAY,
    SEVERAL_NOT_WATCHED,
    UNDO_DEVICE_GONE,
    UNDO_OTHER_RULE,
)
from custom_components.off_duty.websocket import _REFUSED

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PANEL = (Path(__file__).parents[1] / "custom_components/off_duty/www/off-duty-panel.js").read_text()

# With keys the panel shows nowhere: they stay, and they come back.
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 30, "tries": 2, "from_later": {"a": [1, 2]}}
OTHER = {"rule": "plug_off", "entity": "switch.other"}
WHOLE = {"rule": "plug_off", "entity": "switch.plug", "whole_integration": True}
MUST = {"rule": "must_stay_on"}
KEYS = ("lounge_tv", "patio_lights", "fountain", "freezer")


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


def _known(od: MockConfigEntry, dev: str) -> dict[str, Any]:
    """What Off Duty knows about a device. Without when its rule last had it off duty: that is now, on every pass."""
    saved = od.runtime_data.devices[dev].saved()
    return {key: value for key, value in saved.items() if key != "used_at"} | {"used": saved.get("used_at") is not None}


class Count:
    """How often the options of Off Duty were saved with a change, and how often it was reloaded for it."""

    def __init__(self, hass: HomeAssistant, od: MockConfigEntry) -> None:
        self.saves = 0
        self.reloads = 0
        update, reload = hass.config_entries.async_update_entry, hass.config_entries.async_reload

        def saved(entry: Any, **changes: Any) -> bool:
            changed = update(entry, **changes)
            self.saves += changed and entry is od
            return changed

        async def reloaded(entry_id: str) -> bool:
            self.reloads += entry_id == od.entry_id
            return await reload(entry_id)

        self._patches = [
            patch.object(hass.config_entries, "async_update_entry", saved),
            patch.object(hass.config_entries, "async_reload", reloaded),
        ]
        for patched in self._patches:
            patched.start()

    def stop(self) -> tuple[int, int]:
        for patched in self._patches:
            patched.stop()
        return self.saves, self.reloads


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    """Four devices, each with an integration of its own, and a plug that is off."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.other", "on")
    for key in KEYS:
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in KEYS}


# ---------------------------------------------------------------------- the boot delay of several


async def test_the_boot_delay_of_several_in_one_save(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, fountain, freezer = home.values()
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: OTHER, fountain: WHOLE, freezer: MUST})
    client = await hass_ws_client(hass)
    count = Count(hass, od)

    answer = await _call(client, "rules/boot_delay", device_id=[tv, lights, fountain, tv], boot_delay=120)
    await hass.async_block_till_done()
    assert answer["success"] and answer["result"] == {"changed": 3}
    assert count.stop() == (1, 1)
    # Only the boot delay: every other key of each rule is as it was, and nobody else is touched.
    assert od.options["devices"] == {
        tv: {**PLUG_OFF, "boot_delay": 120},
        lights: {**OTHER, "boot_delay": 120},
        fountain: {**WHOLE, "boot_delay": 120},
        freezer: MUST,
    }
    assert od.runtime_data.devices[lights].rule["boot_delay"] == 120


async def test_without_a_number_they_get_the_default_again(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, *_ = home.values()
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: OTHER})
    client = await hass_ws_client(hass)

    answer = await _call(client, "rules/boot_delay", device_id=[tv, lights])
    await hass.async_block_till_done()
    assert answer["result"] == {"changed": 1}
    assert od.options["devices"] == {tv: {k: v for k, v in PLUG_OFF.items() if k != "boot_delay"}, lights: OTHER}


async def test_what_was_known_stays_when_the_boot_delay_changes(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, *_ = home.values()
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: {**PLUG_OFF, "boot_delay": 5}})
    await evaluate(hass, od)
    entry = hass.config_entries.async_entries("fake_tv")[0]
    assert entry.state is ConfigEntryState.NOT_LOADED
    before = {dev: _known(od, dev) for dev in (tv, lights)}
    assert before[tv]["off_duty"] and before[tv]["since"]
    client = await hass_ws_client(hass)

    assert (await _call(client, "rules/boot_delay", device_id=[tv, lights], boot_delay=0))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    # All of it but the rule, which has the new boot delay.
    changed = {dev: before[dev] | {"rule": {**PLUG_OFF, "boot_delay": 0}} for dev in before}
    assert {dev: _known(od, dev) for dev in (tv, lights)} == changed
    # Nothing was set up for it: the devices are as off duty as before.
    assert entry.state is ConfigEntryState.NOT_LOADED


async def test_no_boot_delay_for_any_when_one_cannot_have_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, fountain, freezer = home.values()
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(lights, labels={label})
    devices = {tv: PLUG_OFF, freezer: MUST}
    od = await add_off_duty(hass, devices, groups=[{"label": label, **OTHER}])
    assert lights in od.runtime_data.devices
    client = await hass_ws_client(hass)
    count = Count(hass, od)

    # A device that must stay on is never set up again by Off Duty: it has no boot delay.
    error = (await _call(client, "rules/boot_delay", device_id=[tv, freezer], boot_delay=10))["error"]
    assert error["code"] == SEVERAL_NO_BOOT_DELAY
    assert error["message"] == _REFUSED[SEVERAL_NO_BOOT_DELAY]
    assert error["translation_placeholders"] == {"name": "Freezer"}
    # One that has the rule of its label has no rule of its own to change.
    error = (await _call(client, "rules/boot_delay", device_id=[tv, lights], boot_delay=10))["error"]
    assert error["code"] == SEVERAL_GROUP_RULE
    assert error["translation_placeholders"] == {"name": "Patio Lights"}
    # One without a rule, and one that is not there at all.
    error = (await _call(client, "rules/boot_delay", device_id=[tv, fountain], boot_delay=10))["error"]
    assert error["code"] == SEVERAL_NOT_WATCHED
    assert error["translation_placeholders"] == {"name": "Fountain"}
    error = (await _call(client, "rules/boot_delay", device_id=[tv, "nothing"], boot_delay=10))["error"]
    assert error["code"] == SEVERAL_NOT_WATCHED
    assert error["translation_placeholders"] == {"name": "nothing"}
    # Not a boot delay, and no device at all.
    for wrong in ({"device_id": [tv], "boot_delay": 901}, {"device_id": [tv], "boot_delay": -1}, {"device_id": []}):
        assert (await _call(client, "rules/boot_delay", **wrong))["error"]["code"] == "invalid_format"

    await hass.async_block_till_done()
    assert count.stop() == (0, 0)
    assert od.options["devices"] == devices
    assert "label" in od.options["groups"][0] and "boot_delay" not in od.options["groups"][0]


# ---------------------------------------------------------------------- the rules of several deleted


async def test_several_rules_are_deleted_in_one_save(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, fountain, freezer = home.values()
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: OTHER, fountain: WHOLE, freezer: MUST})
    await evaluate(hass, od)
    entries = {entry.title: entry for entry in hass.config_entries.async_entries("fake_tv")}
    assert entries["lounge_tv"].state is ConfigEntryState.NOT_LOADED
    assert entries["fountain"].state is ConfigEntryState.NOT_LOADED
    client = await hass_ws_client(hass)
    count = Count(hass, od)

    answer = await _call(client, "rules/remove", device_id=[tv, fountain, freezer, tv])
    await hass.async_block_till_done()
    assert answer["success"] and answer["result"]["removed"] == 3 and answer["result"]["undo"]
    assert count.stop() == (1, 1)
    assert od.options["devices"] == {lights: OTHER}
    await evaluate(hass, od)
    # What was unloaded for them is set up again: that is what deleting a rule does.
    assert entries["lounge_tv"].state is ConfigEntryState.LOADED
    assert entries["fountain"].state is ConfigEntryState.LOADED


async def test_no_rule_is_deleted_when_one_has_none_of_its_own(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, fountain, _ = home.values()
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(lights, labels={label})
    groups = [{"label": label, **OTHER}]
    od = await add_off_duty(hass, {tv: PLUG_OFF}, groups=groups)
    client = await hass_ws_client(hass)
    count = Count(hass, od)

    error = (await _call(client, "rules/remove", device_id=[tv, lights]))["error"]
    assert error["code"] == SEVERAL_GROUP_RULE
    assert error["message"] == _REFUSED[SEVERAL_GROUP_RULE]
    assert error["translation_placeholders"] == {"name": "Patio Lights"}
    error = (await _call(client, "rules/remove", device_id=[tv, fountain]))["error"]
    assert error["code"] == SEVERAL_NOT_WATCHED
    assert error["message"] == _REFUSED[SEVERAL_NOT_WATCHED]
    assert error["translation_placeholders"] == {"name": "Fountain"}
    assert (await _call(client, "rules/remove", device_id=[]))["error"]["code"] == "invalid_format"

    await hass.async_block_till_done()
    assert count.stop() == (0, 0)
    assert od.options["devices"] == {tv: PLUG_OFF}
    assert od.options["groups"] == groups
    # Nothing was kept to undo either.
    assert hass.data["off_duty"].get("undo", {}) == {}


async def test_one_undo_puts_all_of_them_back_with_what_was_known(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    tv, lights, fountain, cold = home.values()
    rules = {tv: PLUG_OFF, lights: OTHER, fountain: {"rule": "switch"}, cold: MUST}
    od = await add_off_duty(hass, rules)
    await od.runtime_data.async_set([lights], date(2099, 1, 2), False)
    await od.runtime_data.async_set_switch(fountain, True)
    await od.runtime_data.async_start_maintenance([cold])
    await evaluate(hass, od)
    client = await hass_ws_client(hass)
    # Some time goes by: what was counted is older than the delete.
    freezer.tick(timedelta(hours=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    before = {dev: _known(od, dev) for dev in rules}
    override = dict(od.runtime_data.overrides[lights])
    assert before[tv]["off_duty"] and before[tv]["since"] and before[cold]["maintenance"]["since"]
    entry = hass.config_entries.async_entries("fake_tv")[0]
    assert entry.state is ConfigEntryState.NOT_LOADED

    answer = await _call(client, "rules/remove", device_id=list(rules))
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.options["devices"] == {}
    assert od.runtime_data.devices == {} and od.runtime_data.overrides == {}
    assert entry.state is ConfigEntryState.LOADED

    count = Count(hass, od)
    undone = await _call(client, "undo", undo=answer["result"]["undo"])
    await hass.async_block_till_done()
    assert undone["success"]
    assert count.stop() == (1, 1)
    assert od.options["devices"] == rules
    # As they were, before anything is judged again.
    assert {dev: _known(od, dev) for dev in rules} == before
    assert od.runtime_data.overrides == {lights: override}
    assert od.runtime_data.devices[fountain].switch_on
    assert od.runtime_data.devices[cold].maintenance
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert {dev: _known(od, dev) for dev in rules} == before
    # Only once.
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["error"]["code"] == "undo_gone"


async def test_the_undo_is_for_all_or_for_none(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv, lights, fountain, _ = home.values()
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: OTHER, fountain: OTHER})
    client = await hass_ws_client(hass)
    first = (await _call(client, "rules/remove", device_id=[tv, lights]))["result"]["undo"]
    await hass.async_block_till_done()
    # One of them got another rule meanwhile.
    assert (await _call(client, "rule/set", device_id=lights, rule={"rule": "manual"}))["success"]
    await hass.async_block_till_done()

    error = (await _call(client, "undo", undo=first))["error"]
    assert error["code"] == UNDO_OTHER_RULE
    assert od.options["devices"] == {fountain: OTHER, lights: {"rule": "manual"}}

    # And one of them is gone from Home Assistant.
    second = (await _call(client, "rules/remove", device_id=[fountain, lights]))["result"]["undo"]
    await hass.async_block_till_done()
    dr.async_get(hass).async_remove_device(fountain)
    await hass.async_block_till_done()
    error = (await _call(client, "undo", undo=second))["error"]
    assert error["code"] == UNDO_DEVICE_GONE
    assert od.options["devices"] == {}


async def test_a_device_falls_back_on_its_label_and_gets_its_own_rule_again(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, *_ = home.values()
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(tv, labels={label})
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: PLUG_OFF}, groups=[{"label": label, **OTHER}])
    await evaluate(hass, od)
    before = {dev: _known(od, dev) for dev in (tv, lights)}
    client = await hass_ws_client(hass)

    answer = await _call(client, "rules/remove", device_id=[tv, lights])
    await hass.async_block_till_done()
    await evaluate(hass, od)
    # The rule of its label now, and that one says on duty. The other one is not watched any more.
    assert od.runtime_data.devices[tv].rule == OTHER
    assert set(od.runtime_data.devices) == {tv}
    assert (await _call(client, "undo", undo=answer["result"]["undo"]))["success"]
    await hass.async_block_till_done()
    assert {dev: _known(od, dev) for dev in (tv, lights)} == before


async def test_several_at_once_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "rules/remove", device_id=["x"]))["error"]["code"] == "unauthorized"
    assert (await _call(client, "rules/boot_delay", device_id=["x"]))["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------- the panel


def test_the_panel_knows_why_several_are_refused() -> None:
    for key in (SEVERAL_NOT_WATCHED, SEVERAL_GROUP_RULE, SEVERAL_NO_BOOT_DELAY):
        assert f'N("{_REFUSED[key]}")' in PANEL
