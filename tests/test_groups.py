"""Rules for a label or a room: every device with the label, or in the room, gets the rule."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.groups import Source, choices, members, with_group

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
DATES = {"rule": "dates", "start": "11-01", "end": "03-31"}
# A plug Home Assistant does not know: its rule says nothing, so the device stays on duty.
OTHER = {"rule": "plug_off", "entity": "switch.other"}
SEASONAL = {"label": "seasonal", **PLUG_OFF}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


def _label(hass: HomeAssistant, name: str = "Seasonal") -> str:
    return lr.async_get(hass).async_create(name).label_id


def _room(hass: HomeAssistant, name: str = "Guest room") -> str:
    return ar.async_get(hass).async_create(name).id


def _tag(hass: HomeAssistant, dev: str, *labels: str) -> None:
    dr.async_get(hass).async_update_device(dev, labels=set(labels))


def _move(hass: HomeAssistant, dev: str, area: str | None) -> None:
    dr.async_get(hass).async_update_device(dev, area_id=area)


def _sensor(hass: HomeAssistant, dev: str) -> str | None:
    return er.async_get(hass).async_get_entity_id("binary_sensor", DOMAIN, f"{dev}_off_duty")


def _log(od: MockConfigEntry) -> list[tuple[str, str, str]]:
    return [(line["name"], line["action"], line["reason"]) for line in od.runtime_data.log]


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    """Three devices, each with an integration of its own, and a plug that is off."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    for key in ("lounge_tv", "patio_lights", "fountain"):
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in ("lounge_tv", "patio_lights", "fountain")}


# ---------------------------------------------------------------------- which rule a device gets


async def test_own_rule_first_then_the_first_label_then_the_room(hass: HomeAssistant, home: dict[str, str]) -> None:
    tv, lights, fountain = home.values()
    seasonal, summer, room = _label(hass), _label(hass, "Summer"), _room(hass)
    _tag(hass, tv, seasonal, summer)
    _tag(hass, lights, summer, seasonal)
    _tag(hass, fountain, seasonal)
    for dev in (tv, lights, fountain):
        _move(hass, dev, room)
    in_room = {"area": room, "rule": "sun_down"}
    # The room is first in the list, and a label still goes before it.
    groups = [in_room, {"label": summer, **DATES}, SEASONAL]

    found = members(hass, {fountain: {"rule": "must_stay_on"}}, groups)
    assert found == {
        tv: (DATES, Source("label", summer, "Summer")),
        lights: (DATES, Source("label", summer, "Summer")),
    }
    # Without the first label rule, the second one. Without any, the room.
    assert members(hass, {}, groups[::2])[tv] == (PLUG_OFF, Source("label", seasonal, "Seasonal"))
    assert members(hass, {}, [in_room])[tv] == ({"rule": "sun_down"}, Source("area", room, "Guest room"))
    # A rule that is saved again keeps its place, a new one goes last.
    assert with_group(groups, {"label": summer, **PLUG_OFF})[1] == {"label": summer, **PLUG_OFF}
    assert with_group(groups, {"label": "new", **DATES})[-1] == {"label": "new", **DATES}

    # What the editor shows: who gets the rule of each label and room, and who is left out and why.
    said = {(c["kind"], c["id"]): c for c in choices(hass, {fountain: {"rule": "must_stay_on"}}, groups)}
    assert [d["name"] for d in said["label", summer]["devices"]] == ["Lounge Tv", "Patio Lights"]
    assert said["label", seasonal]["devices"] == []
    assert said["label", seasonal]["left_out"] == [
        {"id": fountain, "name": "Fountain", "why": "must_stay_on"},
        {"id": tv, "name": "Lounge Tv", "why": "other_group", "kind": "label", "group": "Summer"},
        {"id": lights, "name": "Patio Lights", "why": "other_group", "kind": "label", "group": "Summer"},
    ]
    assert [d["why"] for d in said["area", room]["left_out"]] == ["must_stay_on", "other_group", "other_group"]


async def test_service_devices_and_disabled_devices_are_never_members(
    hass: HomeAssistant, home: dict[str, str]
) -> None:
    tv, lights, _ = home.values()
    seasonal = _label(hass)
    od = await add_off_duty(hass, {}, groups=[SEASONAL])
    own = dr.async_get(hass).async_get_devices(identifiers={(DOMAIN, od.entry_id)})[0]
    _tag(hass, own.id, seasonal)
    _tag(hass, tv, seasonal)
    dr.async_get(hass).async_update_device(lights, labels={seasonal}, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    assert list(od.runtime_data.devices) == [tv]


# ---------------------------------------------------------------------- joining and leaving


async def test_a_device_joins_when_it_gets_the_label_and_leaves_when_it_loses_it(
    hass: HomeAssistant, home: dict[str, str]
) -> None:
    tv, lights, fountain = home.values()
    seasonal = _label(hass)
    _tag(hass, tv, seasonal)
    od = await add_off_duty(hass, {fountain: PLUG_OFF}, groups=[SEASONAL])
    await evaluate(hass, od)
    first = od.runtime_data
    assert set(first.devices) == {tv, fountain}
    since = {dev: first.devices[dev].since for dev in (tv, fountain)}
    assert all(since.values())
    assert first.attributes(first.devices[tv])["from"] == "label:seasonal"
    assert first.attributes(first.devices[fountain])["from"] is None
    assert _sensor(hass, lights) is None
    lines = len(first.log)

    _tag(hass, lights, seasonal)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    manager = od.runtime_data
    assert manager is not first
    assert set(manager.devices) == {tv, lights, fountain}
    assert manager.devices[lights].off_duty
    assert manager.devices[lights].rule == PLUG_OFF
    assert _sensor(hass, lights)
    assert hass.states.get(_sensor(hass, lights)).attributes["rule"] == "plug_off"
    assert hass.config_entries.async_entries("fake_tv")[1].state is ConfigEntryState.NOT_LOADED
    # The others carried on: not off duty "since now", and nothing new in the log about them.
    assert {dev: manager.devices[dev].since for dev in (tv, fountain)} == since
    assert _log(od)[lines:] == [
        ("Patio Lights", "rule_added", "It got the label Seasonal"),
        ("Patio Lights", "off_duty", "Its plug is off (switch.plug)"),
        ("Patio Lights", "unloaded", "Its plug is off (switch.plug)"),
    ]
    snapshot = manager.snapshot()
    assert snapshot["groups"] == [
        {
            "kind": "label",
            "id": seasonal,
            "name": "Seasonal",
            "rule": PLUG_OFF,
            "health": [],
            "devices": [tv, lights],
            "earlier": 0,
        }
    ]
    assert next(d for d in snapshot["devices"] if d["id"] == lights)["from"] == {
        "kind": "label",
        "id": seasonal,
        "name": "Seasonal",
    }

    lines = len(manager.log)
    _tag(hass, lights)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert set(od.runtime_data.devices) == {tv, fountain}
    assert _sensor(hass, lights) is None
    assert hass.config_entries.async_entries("fake_tv")[1].state is ConfigEntryState.LOADED
    assert _log(od)[lines:] == [
        ("Patio Lights", "rule_removed", "It lost the label Seasonal"),
        # Under the name of its integration: the device has no rule any more.
        ("patio_lights", "set_up", "No longer watched"),
    ]
    assert {dev: od.runtime_data.devices[dev].since for dev in (tv, fountain)} == since


async def test_a_room_works_the_same_and_other_changes_of_a_device_do_nothing(
    hass: HomeAssistant, home: dict[str, str]
) -> None:
    tv, lights, _ = home.values()
    room, attic = _room(hass), _room(hass, "Attic")
    hass.states.async_set("switch.plug", "on")
    od = await add_off_duty(hass, {}, groups=[{"area": room, **PLUG_OFF}])
    first = od.runtime_data
    dr.async_get(hass).async_update_device(tv, name_by_user="Telly")
    _move(hass, lights, attic)
    await hass.async_block_till_done()
    assert od.runtime_data is first

    _move(hass, tv, room)
    await hass.async_block_till_done()
    assert list(od.runtime_data.devices) == [tv]
    _move(hass, tv, attic)
    await hass.async_block_till_done()
    assert od.runtime_data.devices == {}
    assert _log(od) == [
        ("Telly", "rule_added", "It is in the room Guest room"),
        ("Telly", "rule_removed", "It left the room Guest room"),
    ]

    # A device that is removed from Home Assistant, or disabled, is gone from the rule too.
    _move(hass, tv, room)
    _move(hass, lights, room)
    await hass.async_block_till_done()
    assert set(od.runtime_data.devices) == {tv, lights}
    dr.async_get(hass).async_update_device(lights, disabled_by=dr.DeviceEntryDisabler.USER)
    await hass.async_block_till_done()
    dr.async_get(hass).async_remove_device(tv)
    await hass.async_block_till_done()
    assert od.runtime_data.devices == {}
    assert _log(od)[-2:] == [
        ("Patio Lights", "rule_removed", "It was disabled in Home Assistant"),
        ("Telly", "rule_removed", "It was removed from Home Assistant"),
    ]


async def test_from_one_label_to_the_next_is_one_line(hass: HomeAssistant, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    seasonal, room = _label(hass), _room(hass)
    _move(hass, tv, room)
    hass.states.async_set("switch.plug", "on")
    od = await add_off_duty(hass, {}, groups=[SEASONAL, {"area": room, **OTHER}])
    assert od.runtime_data.devices[tv].rule == OTHER
    _tag(hass, tv, seasonal)
    await hass.async_block_till_done()
    assert od.runtime_data.devices[tv].rule == PLUG_OFF
    assert _log(od) == [("Lounge Tv", "rule_changed", "It got the label Seasonal")]


async def test_a_label_with_another_name_is_the_same_label(hass: HomeAssistant, home: dict[str, str]) -> None:
    tv, lights, _ = home.values()
    seasonal = _label(hass)
    _tag(hass, tv, seasonal)
    hass.states.async_set("switch.plug", "on")
    od = await add_off_duty(hass, {}, groups=[SEASONAL])
    lr.async_get(hass).async_update(seasonal, name="Winter")
    assert od.runtime_data.snapshot()["groups"][0]["name"] == "Winter"
    assert od.runtime_data.snapshot()["devices"][0]["from"]["name"] == "Winter"
    _tag(hass, lights, seasonal)
    await hass.async_block_till_done()
    assert _log(od) == [("Patio Lights", "rule_added", "It got the label Winter")]


async def test_member_state_survives_a_reload(hass: HomeAssistant, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    _tag(hass, tv, _label(hass))
    od = await add_off_duty(hass, {}, groups=[SEASONAL])
    await evaluate(hass, od)
    before = od.runtime_data.devices[tv]
    assert before.off_duty and before.unloaded
    lines = _log(od)

    await hass.config_entries.async_reload(od.entry_id)
    await evaluate(hass, od)
    after = od.runtime_data.devices[tv]
    assert after is not before
    assert (after.off_duty, after.since, after.reason, after.unloaded) == (True, before.since, before.reason, True)
    assert after.source == Source("label", "seasonal", "Seasonal")
    assert _log(od) == lines
    assert hass.config_entries.async_entries("fake_tv")[0].state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- exceptions and safety


async def test_a_rule_of_its_own_makes_a_device_an_exception(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv, lights, _ = home.values()
    seasonal = _label(hass)
    _tag(hass, tv, seasonal)
    _tag(hass, lights, seasonal)
    od = await add_off_duty(hass, {lights: {"rule": "must_stay_on"}}, groups=[SEASONAL])
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert devices[lights].must_stay_on and devices[lights].source is None
    assert devices[tv].off_duty
    assert all(entry.state is ConfigEntryState.LOADED for entry in hass.config_entries.async_entries("fake_tv")[1:])

    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=tv, rule=DATES))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {lights: {"rule": "must_stay_on"}, tv: DATES}
    assert od.options["groups"] == [SEASONAL]
    assert od.runtime_data.devices[tv].source is None
    assert od.runtime_data.snapshot()["groups"][0]["devices"] == []

    # Without its own rule, it has the one of its label again.
    assert (await _call(client, "rule/remove", device_id=tv))["success"]
    await hass.async_block_till_done()
    assert od.runtime_data.devices[tv].rule == PLUG_OFF
    assert od.options["devices"] == {lights: {"rule": "must_stay_on"}}


async def test_an_integration_with_a_device_outside_the_label_stays_loaded(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    both = await add_fake_entry(hass, ["printer", "spool"])
    printer, spool = device_id(hass, "printer"), device_id(hass, "spool")
    seasonal = _label(hass)
    _tag(hass, printer, seasonal)
    od = await add_off_duty(hass, {}, groups=[SEASONAL])
    await evaluate(hass, od)
    state = od.runtime_data.devices[printer]
    assert state.off_duty and not state.unloaded
    assert state.note == "Shares its integration with other devices: marked only"
    assert both.state is ConfigEntryState.LOADED

    # With the label on both, it is unloaded.
    _tag(hass, spool, seasonal)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert both.state is ConfigEntryState.NOT_LOADED


async def test_a_hub_is_marked_only(hass: HomeAssistant) -> None:
    install_fake(hass, "mqtt")
    hass.states.async_set("switch.plug", "off")
    hub = await add_fake_entry(hass, ["bulb"], domain="mqtt")
    _tag(hass, device_id(hass, "bulb", "mqtt"), _label(hass))
    od = await add_off_duty(hass, {}, groups=[SEASONAL])
    await evaluate(hass, od)
    state = od.runtime_data.devices[device_id(hass, "bulb", "mqtt")]
    assert state.off_duty and not state.unloaded
    assert hub.state is ConfigEntryState.LOADED


async def test_a_rule_that_reads_a_members_own_entity(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv, lights, _ = home.values()
    seasonal = _label(hass)
    _tag(hass, lights, seasonal)
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    rule = {"rule": "entity", "entity": "sensor.lounge_tv", "state": "42"}
    assert (await _call(client, "group/set", label=seasonal, rule=rule))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices[lights].off_duty

    # The TV joins later: the rule would wait for the TV's own sensor, so the TV stays on duty.
    _tag(hass, tv, seasonal)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await evaluate(hass, od)
    state = od.runtime_data.devices[tv]
    assert (state.off_duty, state.problem, state.unloaded) == (False, "own_entity", False)
    assert hass.config_entries.async_entries("fake_tv")[0].state is ConfigEntryState.LOADED
    assert od.runtime_data.devices[lights].off_duty
    assert next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == tv)["problem"] == "own_entity"

    # Saved again with the TV in it, the rule is refused, and the device is named.
    error = (await _call(client, "group/set", label=seasonal, rule=rule))["error"]
    assert (error["code"], error["translation_placeholders"]) == ("own_entity", {"name": "Lounge Tv"})
    # Also when it is only one of the conditions, with Or: no other condition may unload it either.
    either = {**DATES, "start": "01-01", "end": "12-31", "join": "or", "second": rule}
    error = (await _call(client, "group/set", label=seasonal, rule=either))["error"]
    assert error["code"] == "own_entity"


async def test_a_member_with_a_broken_rule_is_never_unloaded_by_another_condition(
    hass: HomeAssistant, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    always = {"rule": "dates", "start": "01-01", "end": "12-31"}
    rule = {**always, "join": "or", "second": {"rule": "entity", "entity": "sensor.lounge_tv", "state": "42"}}
    _tag(hass, tv, _label(hass))
    od = await add_off_duty(hass, {}, groups=[{"label": "seasonal", **rule}])
    await evaluate(hass, od)
    state = od.runtime_data.devices[tv]
    assert (state.off_duty, state.problem) == (False, "own_entity")


async def test_a_member_cannot_follow_itself(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    tv, lights, fountain = home.values()
    seasonal = _label(hass)
    _tag(hass, lights, seasonal)
    od = await add_off_duty(hass, {tv: PLUG_OFF, fountain: {"rule": "must_stay_on"}})
    client = await hass_ws_client(hass)
    for followed, code in ((fountain, "follow_must_stay_on"), ("gone", "follow_gone")):
        rule = {"rule": "follows", "device": followed}
        assert (await _call(client, "group/set", label=seasonal, rule=rule))["error"]["code"] == code
    rule = {"rule": "follows", "device": tv}
    assert (await _call(client, "group/set", label=seasonal, rule=rule))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices[lights].off_duty
    assert od.runtime_data.devices[lights].reason == "Lounge Tv is off duty"

    # A rule of its own that follows a member is fine: a member is watched like any other device.
    follows_lights = {"rule": "follows", "device": lights}
    assert (await _call(client, "rule/set", device_id=fountain, rule=follows_lights))["success"]
    await hass.async_block_till_done()

    # The TV loses its own rule and gets the label: it would follow itself.
    assert (await _call(client, "rule/remove", device_id=tv))["success"]
    await hass.async_block_till_done()
    _tag(hass, tv, seasonal)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[tv]
    assert (state.off_duty, state.problem) == (False, "follow_self")
    error = (await _call(client, "group/set", label=seasonal, rule=rule))["error"]
    assert (error["code"], error["translation_placeholders"]) == ("follow_self", {"name": "Lounge Tv"})


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "must_stay_on"},
        {"rule": "switch"},
        {"rule": "manual"},
        {**PLUG_OFF, "whole_integration": True},
        {**PLUG_OFF, "join": "or", "second": {"rule": "switch"}},
        {"rule": "dates", "start": "13-01", "end": "03-31"},
        {"rule": "nonsense"},
    ],
)
async def test_what_a_label_cannot_have_as_a_rule(hass: HomeAssistant, hass_ws_client: Any, rule: dict) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    error = (await _call(client, "group/set", label=_label(hass), rule=rule))["error"]
    assert error["code"] == "invalid_format"
    assert "groups" not in od.options


async def test_saving_and_removing_in_the_panel(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    tv, lights, _ = home.values()
    seasonal, room = _label(hass), _room(hass)
    _tag(hass, tv, seasonal)
    _move(hass, lights, room)
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    assert (await _call(client, "group/set", label="nope", rule=PLUG_OFF))["error"]["code"] == "not_found"
    assert (await _call(client, "group/set", rule=PLUG_OFF))["error"]["code"] == "not_found"
    both = await _call(client, "group/set", label=seasonal, area=room, rule=PLUG_OFF)
    assert both["error"]["code"] == "invalid_format"

    # The boot delay is one setting for all of them.
    slow = {**PLUG_OFF, "boot_delay": 300}
    assert (await _call(client, "group/set", label=seasonal, rule=slow))["success"]
    await hass.async_block_till_done()
    assert (await _call(client, "group/set", area=room, rule=OTHER))["success"]
    await hass.async_block_till_done()
    assert od.options["groups"] == [{"label": seasonal, **slow}, {"area": room, **OTHER}]
    assert od.options["devices"] == {}
    manager = od.runtime_data
    assert manager.devices[tv].rule == slow and manager.devices[lights].rule == OTHER
    assert manager._delay(manager.devices[tv]) == 300

    # The editor of a label or a room asks about templates and hosts under a name that is no device.
    asked = await _call(
        client, "device", device_id=f"label:{seasonal}", templates=["{{ is_state('switch.plug', 'off') }}"]
    )
    assert asked["result"]["templates"]["{{ is_state('switch.plug', 'off') }}"]["true"] is True

    listed = (await _call(client, "groups"))["result"]
    assert [(c["kind"], c["name"], [d["id"] for d in c["devices"]]) for c in listed] == [
        ("label", "Seasonal", [tv]),
        ("area", "Guest room", [lights]),
    ]

    # Set by hand, on holiday and woken, like any watched device.
    await evaluate(hass, od)
    assert manager.devices[tv].off_duty
    await hass.services.async_call(DOMAIN, "wake", {"device_id": [tv]}, blocking=True)
    assert not manager.devices[tv].off_duty
    await hass.services.async_call(DOMAIN, "set", {"device_id": [lights]}, blocking=True)
    assert manager.devices[lights].reason == "Set by hand"
    await hass.services.async_call(DOMAIN, "start_holiday", {"device_id": [tv, lights]}, blocking=True)
    assert manager.devices[tv].reason == "On holiday"
    await hass.services.async_call(DOMAIN, "end_holiday", {}, blocking=True)

    # The same kind of rule again keeps what was set by hand; another kind ends it.
    assert (await _call(client, "group/set", area=room, rule={**OTHER, "boot_delay": 5}))["success"]
    await hass.async_block_till_done()
    assert lights in od.runtime_data.overrides
    assert (await _call(client, "group/set", area=room, rule=DATES))["success"]
    await hass.async_block_till_done()
    assert lights not in od.runtime_data.overrides
    assert od.options["groups"][1] == {"area": room, **DATES}

    assert (await _call(client, "group/remove", label=seasonal))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.options["groups"] == [{"area": room, **DATES}]
    assert list(od.runtime_data.devices) == [lights]
    assert _sensor(hass, tv) is None
    assert hass.config_entries.async_entries("fake_tv")[0].state is ConfigEntryState.LOADED


async def test_commands_are_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    for command, data in {
        "groups": {},
        "group/set": {"label": "x", "rule": PLUG_OFF},
        "group/remove": {"label": "x"},
    }.items():
        assert (await _call(client, command, **data))["error"]["code"] == "unauthorized", command


# ---------------------------------------------------------------------- deleted labels and old data


async def test_a_deleted_label_leaves_a_rule_that_matches_nothing(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv = home["lounge_tv"]
    seasonal, room = _label(hass), _room(hass)
    _tag(hass, tv, seasonal)
    od = await add_off_duty(hass, {}, groups=[SEASONAL, {"area": room, **DATES}])
    await evaluate(hass, od)
    assert hass.config_entries.async_entries("fake_tv")[0].state is ConfigEntryState.NOT_LOADED

    lr.async_get(hass).async_delete(seasonal)
    ar.async_get(hass).async_delete(room)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.runtime_data.devices == {}
    assert hass.config_entries.async_entries("fake_tv")[0].state is ConfigEntryState.LOADED
    assert od.options["groups"] == [SEASONAL, {"area": room, **DATES}]
    assert [(g["kind"], g["name"], g["devices"]) for g in od.runtime_data.snapshot()["groups"]] == [
        ("label", None, []),
        ("area", None, []),
    ]
    assert ("Lounge Tv", "rule_removed", "It lost the label Seasonal") in _log(od)

    # It still loads after a restart, and can be removed.
    await hass.config_entries.async_reload(od.entry_id)
    assert od.state is ConfigEntryState.LOADED
    client = await hass_ws_client(hass)
    assert (await _call(client, "groups"))["result"] == []
    assert (await _call(client, "group/set", label=seasonal, rule=PLUG_OFF))["error"]["code"] == "not_found"
    assert (await _call(client, "group/remove", label=seasonal))["success"]
    assert (await _call(client, "group/remove", area=room))["success"]
    await hass.async_block_till_done()
    # With the last one gone, the options are as they were before the first one.
    assert "groups" not in od.options


async def test_options_from_before_load_unchanged(hass: HomeAssistant, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    _tag(hass, tv, _label(hass))
    od = await add_off_duty(hass, {tv: DATES})
    assert "groups" not in od.options
    manager = od.runtime_data
    assert manager.groups == []
    assert manager.snapshot()["groups"] == []
    assert manager.devices[tv].source is None
    # Without a rule for a label or a room, nothing listens to the device registry.
    _tag(hass, home["fountain"], "seasonal")
    await hass.async_block_till_done()
    assert od.runtime_data is manager


async def test_the_options_flow_keeps_the_rules_of_labels(hass: HomeAssistant, home: dict[str, str]) -> None:
    tv, lights, _ = home.values()
    _tag(hass, tv, _label(hass))
    od = await add_off_duty(hass, {lights: PLUG_OFF}, groups=[SEASONAL])
    flow = await hass.config_entries.options.async_init(od.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "remove_device"})
    await hass.config_entries.options.async_configure(flow["flow_id"], {"devices": [lights]})
    await hass.async_block_till_done()
    assert od.options["devices"] == {}
    assert od.options["groups"] == [SEASONAL]
    assert list(od.runtime_data.devices) == [tv]
