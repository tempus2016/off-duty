"""The first time guide: who gets it, that it stays away once seen, and how it saves what somebody ticked."""

from __future__ import annotations

from pathlib import Path
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr

from custom_components.off_duty.const import DOMAIN, MAX_ACCEPTED, NOT_SUGGESTED, SUGGESTION_LABEL
from custom_components.off_duty.suggestions import rule_for
from custom_components.off_duty.websocket import _REFUSED, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_migrate import _setup, _v1_1

PANEL = (Path(__file__).parents[1] / "custom_components/off_duty/www/off-duty-panel.js").read_text()
KEYS = ("lounge_tv", "printer", "speakers", "heater")


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


def _plug(dev: str, entity: str = "switch.plug") -> dict[str, Any]:
    return {"device_id": dev, "kind": "plug", "entity": entity, "matched": 6, "total": 6, "seconds": 10, "days": 10}


def _power(dev: str) -> dict[str, Any]:
    return {"device_id": dev, "kind": "power", "entity": "sensor.plug_power", "watts": 3.5, "matched": 5, "total": 5}


def _times(dev: str) -> dict[str, Any]:
    return {"device_id": dev, "kind": "times", "start": "23:00", "end": "07:00", "weekdays": None, "matched": 9}


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    """Four devices, each with its own integration, and a plug with a power meter."""
    install_fake(hass)
    for key in KEYS:
        await add_fake_entry(hass, [key])
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("sensor.plug_power", "40", {"device_class": "power", "unit_of_measurement": "W"})
    return {key: device_id(hass, key) for key in KEYS}


class Saves:
    """Each time the rules of Off Duty were saved."""

    def __init__(self, hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
        self.rules: list[dict[str, Any]] = []
        update = hass.config_entries.async_update_entry

        def saved(entry: Any, **changes: Any) -> bool:
            if "options" in changes:
                self.rules.append(dict(changes["options"]["devices"]))
            return update(entry, **changes)

        monkeypatch.setattr(hass.config_entries, "async_update_entry", saved)


# ---------------------------------------------------------------------- who gets the guide


async def test_a_new_installation_gets_the_guide_until_somebody_saw_it(
    hass: HomeAssistant, hass_ws_client: Any, hass_storage: dict[str, Any], home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {})
    assert od.runtime_data.snapshot()["guide"] is True
    client = await hass_ws_client(hass)
    assert (await _call(client, "guide/seen"))["success"]
    assert od.runtime_data.snapshot()["guide"] is False
    # Seen is for the installation, so it is still seen after a reload and after a restart.
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["guide_seen"] is True
    assert od.runtime_data.snapshot()["guide"] is False
    # Said twice: nothing happens.
    assert (await _call(client, "guide/seen"))["success"]


async def test_an_update_tells_the_panel_that_the_guide_was_seen(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["guide"] is True
    await client.send_json_auto_id({"type": "off_duty/guide/seen"})
    # Another screen that has the panel open does not open the guide later.
    messages = [await client.receive_json(), await client.receive_json()]
    assert [m["event"]["guide"] for m in messages if m["type"] == "event"] == [False]


async def test_v0_3_0_data_never_gets_the_guide(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    """Somebody who has rules is not here for the first time: an update must not bring the guide."""
    stored, entry = await _v1_1(hass, hass_storage)
    assert "guide_seen" not in stored["data"]
    await _setup(hass, entry)
    assert entry.state is ConfigEntryState.LOADED
    assert entry.runtime_data.snapshot()["guide"] is False
    await hass.config_entries.async_unload(entry.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["guide_seen"] is True


async def test_whoever_has_a_rule_never_gets_the_guide(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    od = await add_off_duty(hass, {home["lounge_tv"]: {"rule": "manual"}})
    assert od.runtime_data.snapshot()["guide"] is False
    # Not when the last rule is deleted either.
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/remove", device_id=home["lounge_tv"]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {}
    assert od.runtime_data.snapshot()["guide"] is False


async def test_a_rule_for_a_label_counts_as_a_rule(hass: HomeAssistant, home: dict[str, str]) -> None:
    label = lr.async_get(hass).async_create("Seasonal")
    od = await add_off_duty(hass, {}, groups=[{"label": label.label_id, "rule": "manual"}])
    assert od.runtime_data.snapshot()["guide"] is False


async def test_stored_data_without_rules_from_before_the_guide_gets_it(
    hass: HomeAssistant, hass_storage: dict[str, Any], home: dict[str, str]
) -> None:
    """Installed and never used: the guide is as new to them as to anybody."""
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"log": [], "states": {}}}
    od = await add_off_duty(hass, {})
    assert od.runtime_data.snapshot()["guide"] is True


async def test_the_guide_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "guide/seen"))["error"]["code"] == "unauthorized"
    assert (await _call(client, "suggestions/accept", device_id=["x"]))["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------- the rule of a suggestion


def test_only_what_goes_off_with_a_plug_comes_with_a_rule() -> None:
    assert rule_for(_plug("a")) == {"rule": "plug_off", "entity": "switch.plug"}
    assert rule_for(_power("a")) == {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3.5, "minutes": 2}
    # A time of day is never taken over without a look: a daily fault would get hidden.
    assert rule_for(_times("a")) is None
    for kind in ("label", "offline", "failing", "watch", "unused", "boot"):
        assert rule_for({"device_id": "a", "kind": kind, "start": "23:00", "end": "07:00"}) is None
    assert rule_for({"device_id": "a", "kind": "plug"}) is None


def test_the_rule_of_a_suggestion_is_the_one_the_editor_fills_in() -> None:
    """The panel has the same two rules for its editor: change both."""
    assert 'power: { rule: "plug_power", entity: suggestion?.entity, watts: suggestion?.watts, minutes: 2 }' in PANEL
    assert 'plug: { rule: "plug_off", entity: suggestion?.entity }' in PANEL


# ---------------------------------------------------------------------- saving what was ticked


async def test_accepting_saves_every_rule_in_one_go(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    tv, printer, speakers = home["lounge_tv"], home["printer"], home["speakers"]
    od = await add_off_duty(hass, {})
    od.runtime_data.scanner.items = [_plug(tv), _power(printer), _plug(speakers)]
    client = await hass_ws_client(hass)
    saves = Saves(hass, monkeypatch)
    reloads: list[str] = []
    reload = hass.config_entries.async_reload

    async def reloaded(entry_id: str) -> bool:
        reloads.append(entry_id)
        return await reload(entry_id)

    monkeypatch.setattr(hass.config_entries, "async_reload", reloaded)

    assert (await _call(client, "suggestions/accept", device_id=[tv, printer, tv]))["result"] == {"accepted": 2}
    await hass.async_block_till_done()
    rules = {
        tv: {"rule": "plug_off", "entity": "switch.plug"},
        printer: {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3.5, "minutes": 2},
    }
    assert saves.rules == [rules]
    assert reloads == [od.entry_id]
    assert od.state is ConfigEntryState.LOADED
    assert od.runtime_data.devices[tv].rule == rules[tv]
    # The one that was not ticked is still suggested, and whoever has a rule now has seen the guide.
    assert [item["id"] for item in od.runtime_data.scanner.snapshot()["items"]] == [speakers]
    assert od.runtime_data.snapshot()["guide"] is False


async def test_an_accepted_rule_is_the_rule_the_editor_saves(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    """Through the guide or through Review and Save in the overview: the same rule is stored."""
    tv, printer, speakers, heater = (home[key] for key in KEYS)
    od = await add_off_duty(hass, {})
    items = [_plug(tv), _plug(printer), _power(speakers), _power(heater)]
    od.runtime_data.scanner.items = items
    client = await hass_ws_client(hass)
    assert (await _call(client, "suggestions/accept", device_id=[tv, speakers]))["success"]
    await hass.async_block_till_done()
    for dev, item in ((printer, items[1]), (heater, items[3])):
        assert (await _call(client, "rule/set", device_id=dev, rule=rule_for(item)))["success"]
        await hass.async_block_till_done()
    saved = od.options["devices"]
    assert saved[tv] == saved[printer] == RULE_SCHEMA(rule_for(items[0]))
    assert saved[speakers] == saved[heater] == RULE_SCHEMA(rule_for(items[2]))
    # Nothing is put on trial, unloaded as a whole integration or given a delay of its own behind somebody's back.
    assert set(saved[tv]) == {"rule", "entity"}
    assert set(saved[speakers]) == {"rule", "entity", "watts", "minutes"}


async def test_only_what_is_suggested_with_a_rule_right_now_is_accepted(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    tv, printer, speakers, heater = (home[key] for key in KEYS)
    # A device with the label is suggested, but with no rule: that one is for the editor.
    label = lr.async_get(hass).async_create(SUGGESTION_LABEL)
    dr.async_get(hass).async_update_device(speakers, labels={label.label_id})
    od = await add_off_duty(hass, {heater: {"rule": "manual"}})
    od.runtime_data.scanner.items = [_plug(tv), _times(printer), _plug(heater)]
    client = await hass_ws_client(hass)
    saves = Saves(hass, monkeypatch)

    # A time of day, one with only the label, one that has a rule already, one that is not there: none is saved,
    # and neither is the good one of the same list. The error names the device.
    for dev, name in ((printer, "Printer"), (speakers, "Speakers"), (heater, "Heater"), ("gone", "gone")):
        error = (await _call(client, "suggestions/accept", device_id=[tv, dev]))["error"]
        assert error["code"] == NOT_SUGGESTED
        assert error["message"] == _REFUSED[NOT_SUGGESTED]
        assert error["translation_placeholders"] == {"name": name}
    assert not (await _call(client, "suggestions/accept", device_id=[]))["success"]
    assert not (await _call(client, "suggestions/accept", device_id=[tv] * (MAX_ACCEPTED + 1)))["success"]
    assert saves.rules == []
    assert od.options["devices"] == {heater: {"rule": "manual"}}

    # With suggestions turned off there is nothing to accept.
    assert (await _call(client, "settings", boot_delay=60, missing_minutes=5, suggestions=False))["success"]
    await hass.async_block_till_done()
    od.runtime_data.scanner.items = [_plug(tv)]
    assert (await _call(client, "suggestions/accept", device_id=[tv]))["error"]["code"] == NOT_SUGGESTED


async def test_a_rule_the_editor_would_refuse_is_refused_here(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], monkeypatch: pytest.MonkeyPatch
) -> None:
    """A stored suggestion can be older than a change in the house: the checks of the editor decide."""
    tv, printer = home["lounge_tv"], home["printer"]
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    client = await hass_ws_client(hass)
    saves = Saves(hass, monkeypatch)

    # Not an entity at all: the schema of the editor says no.
    scanner.items = [_plug(printer), _plug(tv, "no entity")]
    error = (await _call(client, "suggestions/accept", device_id=[printer, tv]))["error"]
    assert error["code"] == "invalid_format"
    assert error["message"].startswith("Lounge Tv: ")

    # The TV's own sensor could never bring it back: the same refusal as from the editor, with the name.
    own = er.async_entries_for_device(er.async_get(hass), tv)[0].entity_id
    scanner.items = [_plug(printer), _power(tv) | {"entity": own}]
    error = (await _call(client, "suggestions/accept", device_id=[printer, tv]))["error"]
    assert error["code"] == "own_entity"
    assert error["message"] == _REFUSED["own_entity"]
    assert error["translation_placeholders"] == {"name": "Lounge Tv"}
    edited = (await _call(client, "rule/set", device_id=tv, rule=rule_for(scanner.items[1])))["error"]
    assert edited["code"] == "own_entity"

    assert saves.rules == []
    assert od.options["devices"] == {}


# ---------------------------------------------------------------------- the panel


def test_the_panel_knows_why_a_suggestion_is_not_accepted() -> None:
    assert f'N("{_REFUSED[NOT_SUGGESTED]}")' in PANEL


def test_the_guide_uses_the_commands_of_this_file() -> None:
    assert 'type: "off_duty/suggestions/accept"' in PANEL
    assert 'type: "off_duty/guide/seen"' in PANEL
