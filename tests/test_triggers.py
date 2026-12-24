"""Triggers and conditions for the automation editor.

- Five triggers, each fired by the event Off Duty fires anyway: went off duty, came back on duty, did not come
  back, went missing, was switched off. Nothing is read from states.
- The target is the device's Off Duty sensor (what the editor offers), the "Off Duty" device for every watched
  device, or in YAML the watched device, one of its entities, its area or a label.
- The automation gets `device_id`, `name`, `reason`, `rule`, `since` and `entity_id`.
- Nothing fires for a device that simply still is off duty when Off Duty is reloaded or starts, and a pause
  fires once for each device.
- Two conditions: is off duty, is on duty, for any or for all of the devices.
- The events themselves are as they were.
"""

from __future__ import annotations

from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import condition as condition_helper
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.helpers import trigger as trigger_helper
from homeassistant.helpers.trigger import async_validate_trigger_config
from homeassistant.setup import async_setup_component
from homeassistant.util.yaml import load_yaml_dict
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.off_duty.const import (
    DOMAIN,
    EVENT_CHANGED,
    EVENT_MISSING,
    EVENT_NOT_BACK,
    EVENT_SWITCHED_OFF,
)

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

ROOT = Path(__file__).parent.parent / "custom_components/off_duty"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
TV = "binary_sensor.off_duty_lounge_tv"
RADIO = "binary_sensor.off_duty_kitchen_radio"
FREEZER = "binary_sensor.off_duty_freezer_missing"
TRIGGERS = ["went_off_duty", "came_back", "did_not_come_back", "went_missing", "was_switched_off"]
CONDITIONS = ["is_off_duty", "is_on_duty"]
# What the action of every test automation sends back.
TOLD = {
    "kind": "{{ trigger.platform }}",
    "id": "{{ trigger.id }}",
    "device_id": "{{ trigger.device_id }}",
    "name": "{{ trigger.name }}",
    "reason": "{{ trigger.reason }}",
    "rule": "{{ trigger.rule }}",
    "since": "{{ trigger.since }}",
    "entity_id": "{{ trigger.entity_id }}",
    "description": "{{ trigger.description }}",
}


async def _house(hass: HomeAssistant, plug: str = "on", **options: Any):
    """A TV and a radio, each on its own plug, and a freezer that must stay on."""
    for domain in (FAKE, "fake_radio", "fake_freezer"):
        install_fake(hass, domain)
    hass.states.async_set("switch.plug", plug)
    hass.states.async_set("switch.radio_plug", "on")
    hass.states.async_set("switch.freezer_plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["kitchen_radio"], "fake_radio")
    await add_fake_entry(hass, ["freezer"], "fake_freezer")
    ids = {
        "tv": device_id(hass, "lounge_tv"),
        "radio": device_id(hass, "kitchen_radio", "fake_radio"),
        "freezer": device_id(hass, "freezer", "fake_freezer"),
    }
    od = await add_off_duty(
        hass,
        {
            ids["tv"]: PLUG_OFF,
            ids["radio"]: {"rule": "plug_off", "entity": "switch.radio_plug"},
            ids["freezer"]: {"rule": "must_stay_on", "entity": "switch.freezer_plug"},
        },
        **options,
    )
    await evaluate(hass, od)
    return tv, od, ids


async def _automations(hass: HomeAssistant, *triggers: dict[str, Any], conditions: list | None = None) -> list:
    """One automation with these triggers, as the editor stores them. Returns what its runs told."""
    config = {
        "alias": "Told",
        "triggers": list(triggers),
        "conditions": conditions or [],
        "actions": [{"event": "told", "event_data": TOLD}],
    }
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    assert hass.states.get("automation.told") is not None
    return async_capture_events(hass, "told")


def _on(kind: str, **target: Any) -> dict[str, Any]:
    return {"trigger": f"off_duty.{kind}", "target": target, "options": {}}


async def _plug(hass: HomeAssistant, od: Any, state: str, entity: str = "switch.plug") -> None:
    hass.states.async_set(entity, state)
    await evaluate(hass, od)


def _kinds(told: list) -> list[tuple[str, str]]:
    return [(e.data["kind"], e.data["name"]) for e in told]


# ---------------------------------------------------------------------- what the editor is given


def test_the_files_describe_every_trigger_and_condition() -> None:
    import json

    triggers, conditions = load_yaml_dict(str(ROOT / "triggers.yaml")), load_yaml_dict(str(ROOT / "conditions.yaml"))
    strings, icons = json.loads((ROOT / "strings.json").read_text()), json.loads((ROOT / "icons.json").read_text())
    assert sorted(triggers) == sorted(strings["triggers"]) == sorted(icons["triggers"]) == sorted(TRIGGERS)
    assert sorted(conditions) == sorted(strings["conditions"]) == sorted(icons["conditions"]) == sorted(CONDITIONS)
    # The words John approved.
    assert [strings["triggers"][key]["name"] for key in TRIGGERS] == [
        "Went off duty",
        "Came back on duty",
        "Did not come back",
        "Went missing (must stay on)",
        "Was switched off (must stay on)",
    ]
    assert [strings["conditions"][key]["name"] for key in CONDITIONS] == ["Is off duty", "Is on duty"]
    for described in (*triggers.values(), *conditions.values()):
        # Only Off Duty's own sensors are offered: with no filter these would be listed for every entity there is.
        assert all(f["integration"] == DOMAIN and f["domain"] == "binary_sensor" for f in described["target"]["entity"])
    for key in ("went_missing", "was_switched_off"):
        assert triggers[key]["target"]["entity"][0]["device_class"] == "problem"
    for key in CONDITIONS:
        assert sorted(strings["conditions"][key]["fields"]) == sorted(conditions[key]["fields"]) == ["behavior"]


async def test_home_assistant_lists_them_with_their_target(hass: HomeAssistant) -> None:
    await _house(hass)
    listed = await trigger_helper.async_get_all_descriptions(hass)
    for key in TRIGGERS:
        assert listed[f"off_duty.{key}"]["target"]["entity"][0]["integration"] == DOMAIN
        assert listed[f"off_duty.{key}"]["fields"] == {}
    conditions = await condition_helper.async_get_all_descriptions(hass)
    for key in CONDITIONS:
        assert conditions[f"off_duty.{key}"]["target"]["entity"][0]["integration"] == DOMAIN
        assert list(conditions[f"off_duty.{key}"]["fields"]) == ["behavior"]


async def test_the_editor_offers_them_for_an_off_duty_sensor_only(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _tv, _od, ids = await _house(hass)
    client = await hass_ws_client(hass)

    async def offered(what: str, **target: Any) -> set[str]:
        await client.send_json_auto_id({"type": f"get_{what}_for_target", "target": target})
        answer = await client.receive_json()
        assert answer["success"], answer
        return {key for key in answer["result"] if key.startswith("off_duty.")}

    duty = {"off_duty.went_off_duty", "off_duty.came_back", "off_duty.did_not_come_back"}
    stay_on = {"off_duty.went_missing", "off_duty.was_switched_off"}
    assert await offered("triggers", entity_id=[TV]) == duty
    assert await offered("triggers", entity_id=[FREEZER]) == duty | stay_on
    assert await offered("conditions", entity_id=[TV]) == {"off_duty.is_off_duty", "off_duty.is_on_duty"}
    # The device all Off Duty's entities sit on: every watched device at once.
    service = er.async_get(hass).async_get(TV).device_id
    assert await offered("triggers", device_id=[service]) == duty | stay_on
    # Not for the TV itself: Home Assistant only asks about the entities a device has, and Off Duty has none on it.
    assert await offered("triggers", device_id=[ids["tv"]]) == set()
    assert await offered("triggers", entity_id=["sensor.lounge_tv"]) == set()


# ---------------------------------------------------------------------- going off duty and coming back


async def test_went_off_duty_and_came_back_fire_with_the_event(hass: HomeAssistant) -> None:
    _tv, od, ids = await _house(hass)
    told = await _automations(
        hass, {**_on("went_off_duty", entity_id=[TV]), "id": "gone"}, _on("came_back", entity_id=[TV])
    )
    events = async_capture_events(hass, EVENT_CHANGED)

    await _plug(hass, od, "off")
    assert len(events) == 1 and len(told) == 1
    since = hass.states.get(TV).attributes["since"]
    assert told[0].data == {
        "kind": "off_duty.went_off_duty",
        "id": "gone",
        "device_id": ids["tv"],
        "name": "Lounge Tv",
        "reason": "Its plug is off (switch.plug)",
        "rule": "plug_off",
        "since": since,
        "entity_id": TV,
        "description": "Lounge Tv went off duty",
    }
    # The run belongs to what made the event.
    assert told[0].context.parent_id == events[0].context.id or told[0].context.id == events[0].context.id

    # Looked at again, and again: one change, one run.
    for _ in range(3):
        await evaluate(hass, od)
    assert len(told) == 1

    await _plug(hass, od, "on")
    assert len(events) == 2 and len(told) == 2
    assert told[1].data["kind"] == "off_duty.came_back" and told[1].data["id"] == 1
    assert told[1].data["reason"] is None and told[1].data["rule"] == "plug_off"
    assert told[1].data["since"] == hass.states.get(TV).attributes["since"]
    assert told[1].data["description"] == "Lounge Tv came back on duty"
    # The events are what they were.
    assert [e.data for e in events] == [
        {
            "device_id": ids["tv"],
            "name": "Lounge Tv",
            "off_duty": True,
            "reason": "Its plug is off (switch.plug)",
        },
        {"device_id": ids["tv"], "name": "Lounge Tv", "off_duty": False, "reason": ""},
    ]


async def test_only_the_devices_of_the_target(hass: HomeAssistant) -> None:
    _tv, od, _ids = await _house(hass)
    told = await _automations(hass, _on("went_off_duty", entity_id=[TV]))

    await _plug(hass, od, "off", "switch.radio_plug")
    assert told == []
    await _plug(hass, od, "off")
    assert _kinds(told) == [("off_duty.went_off_duty", "Lounge Tv")]


async def test_the_off_duty_device_means_every_watched_device(hass: HomeAssistant) -> None:
    _tv, od, _ids = await _house(hass)
    service = er.async_get(hass).async_get(TV).device_id
    told = await _automations(hass, _on("went_off_duty", device_id=[service]))

    await _plug(hass, od, "off", "switch.radio_plug")
    await _plug(hass, od, "off")
    assert _kinds(told) == [
        ("off_duty.went_off_duty", "Kitchen Radio"),
        ("off_duty.went_off_duty", "Lounge Tv"),
    ]


@pytest.mark.parametrize("how", ["device", "entity", "area", "label", "label_on_sensor"])
async def test_in_yaml_the_watched_device_itself_can_be_the_target(hass: HomeAssistant, how: str) -> None:
    _tv, od, ids = await _house(hass)
    devices, entities = dr.async_get(hass), er.async_get(hass)
    if how == "device":
        target = {"device_id": ids["tv"]}
    elif how == "entity":
        target = {"entity_id": "sensor.lounge_tv"}
    elif how == "area":
        area = ar.async_get(hass).async_create("Lounge")
        devices.async_update_device(ids["tv"], area_id=area.id)
        target = {"area_id": area.id}
    elif how == "label":
        label = lr.async_get(hass).async_create("Screens")
        devices.async_update_device(ids["tv"], labels={label.label_id})
        target = {"label_id": label.label_id}
    else:
        label = lr.async_get(hass).async_create("Screens")
        entities.async_update_entity(TV, labels={label.label_id})
        target = {"label_id": label.label_id}
    await hass.async_block_till_done()
    await evaluate(hass, od)
    told = await _automations(hass, {"trigger": "off_duty.went_off_duty", "target": target})

    await _plug(hass, od, "off", "switch.radio_plug")
    assert told == []
    await _plug(hass, od, "off")
    assert _kinds(told) == [("off_duty.went_off_duty", "Lounge Tv")]


async def test_only_the_sensor_of_a_device_names_it(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Not its wake button or its switch, and each trigger its own one of the two sensors.

    So a device whose sensor is left out of a target is out of it, whatever else Off Duty has for it.
    """
    _tv, od, _ids = await _house(hass)
    told = await _automations(
        hass,
        _on("went_off_duty", entity_id=["button.off_duty_lounge_tv_wake", "switch.off_duty_lounge_tv_manual"]),
        _on("went_missing", entity_id=["binary_sensor.off_duty_freezer", "sensor.off_duty_freezer_uptime"]),
    )
    await _plug(hass, od, "off")
    assert await hass.config_entries.async_unload(hass.config_entries.async_entries("fake_freezer")[0].entry_id)
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert hass.states.get(TV).state == "on" and hass.states.get(FREEZER).state == "on"
    assert told == []


async def test_a_target_that_is_left_out_of_it(hass: HomeAssistant) -> None:
    """Home Assistant 2026.12 has `exclude` in a target; older ones refuse it when the automation is saved."""
    _tv, od, _ids = await _house(hass)
    service = er.async_get(hass).async_get(TV).device_id
    config = {
        "trigger": "off_duty.went_off_duty",
        "target": {"device_id": [service], "exclude": {"entity_id": [RADIO]}},
    }
    try:
        await async_validate_trigger_config(hass, [config])
    except Exception:  # noqa: BLE001
        pytest.skip("this Home Assistant has no exclude in a target")
    told = await _automations(hass, config)
    await _plug(hass, od, "off", "switch.radio_plug")
    await _plug(hass, od, "off")
    assert _kinds(told) == [("off_duty.went_off_duty", "Lounge Tv")]


async def test_a_device_that_is_watched_later_is_in_the_target_at_once(hass: HomeAssistant) -> None:
    """The target is read when the event comes, not when the automation starts."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {})
    told = await _automations(hass, {"trigger": "off_duty.went_off_duty", "target": {"entity_id": [TV]}})

    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {device_id(hass, "lounge_tv"): PLUG_OFF}}
    )
    await hass.async_block_till_done()
    await _plug(hass, od, "off")
    assert _kinds(told) == [("off_duty.went_off_duty", "Lounge Tv")]


# ---------------------------------------------------------------------- not for what simply still is so


async def test_a_reload_of_off_duty_fires_nothing_and_the_trigger_lives_on(hass: HomeAssistant) -> None:
    tv, od, _ids = await _house(hass, plug="off")
    assert tv.state is ConfigEntryState.NOT_LOADED
    service = er.async_get(hass).async_get(TV).device_id
    told = await _automations(hass, _on("went_off_duty", device_id=[service]), _on("came_back", device_id=[service]))

    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 10})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.state is ConfigEntryState.LOADED and tv.state is ConfigEntryState.NOT_LOADED
    assert told == []

    # The automation was not touched, and Off Duty has a new manager: it still hears it.
    await _plug(hass, od, "on")
    assert _kinds(told) == [("off_duty.came_back", "Lounge Tv")]


async def test_a_start_with_a_device_that_is_still_off_duty_fires_nothing(hass: HomeAssistant) -> None:
    tv, od, _ids = await _house(hass, plug="off")
    service = er.async_get(hass).async_get(TV).device_id
    told = await _automations(hass, _on("went_off_duty", device_id=[service]), _on("came_back", device_id=[service]))
    since = hass.states.get(TV).attributes["since"]

    # Off Duty stops and starts, as it does when Home Assistant restarts: what it knew is in its store.
    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    assert await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert hass.states.get(TV).state == "on" and hass.states.get(TV).attributes["since"] == since
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert told == []


async def test_a_pause_fires_once_for_each_device(hass: HomeAssistant) -> None:
    _tv, od, _ids = await _house(hass, plug="off")
    await _plug(hass, od, "off", "switch.radio_plug")
    service = er.async_get(hass).async_get(TV).device_id
    told = await _automations(hass, _on("went_off_duty", device_id=[service]), _on("came_back", device_id=[service]))

    await hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await hass.async_block_till_done()
    for _ in range(3):
        await evaluate(hass, od)
    assert sorted(_kinds(told)) == [("off_duty.came_back", "Kitchen Radio"), ("off_duty.came_back", "Lounge Tv")]

    told.clear()
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await hass.async_block_till_done()
    for _ in range(3):
        await evaluate(hass, od)
    assert sorted(_kinds(told)) == [
        ("off_duty.went_off_duty", "Kitchen Radio"),
        ("off_duty.went_off_duty", "Lounge Tv"),
    ]


async def test_holiday_mode_fires_once_for_each_device(hass: HomeAssistant) -> None:
    _tv, od, ids = await _house(hass)
    service = er.async_get(hass).async_get(TV).device_id
    told = await _automations(hass, _on("went_off_duty", device_id=[service]), _on("came_back", device_id=[service]))

    await hass.services.async_call(DOMAIN, "start_holiday", {"device_id": [ids["tv"], ids["radio"]]}, blocking=True)
    await hass.async_block_till_done()
    for _ in range(3):
        await evaluate(hass, od)
    assert sorted(_kinds(told)) == [
        ("off_duty.went_off_duty", "Kitchen Radio"),
        ("off_duty.went_off_duty", "Lounge Tv"),
    ]
    assert {e.data["reason"] for e in told} == {"On holiday"}


# ---------------------------------------------------------------------- the three alerts


async def test_did_not_come_back(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, ids = await _house(hass, plug="off", not_back_minutes=5)
    told = await _automations(
        hass, _on("did_not_come_back", entity_id=[TV]), _on("did_not_come_back", entity_id=[RADIO])
    )
    events = async_capture_events(hass, EVENT_NOT_BACK)

    # The plug is on again, but the TV does not start.
    hass.data[f"{FAKE}_fail"] = True
    await _plug(hass, od, "on")
    for _ in range(80):
        freezer.tick(timedelta(seconds=15))
        await evaluate(hass, od)
        if events:
            break
    assert [e.data["not_back"] for e in events] == [True]
    assert len(told) == 1
    assert told[0].data["kind"] == "off_duty.did_not_come_back" and told[0].data["device_id"] == ids["tv"]
    assert told[0].data["rule"] == "plug_off" and told[0].data["entity_id"] == TV
    assert told[0].data["description"] == "Lounge Tv did not come back"

    # The end of the alert is an event too, but not this trigger.
    await _plug(hass, od, "off")
    assert [e.data["not_back"] for e in events] == [True, False]
    assert len(told) == 1


async def test_went_missing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, ids = await _house(hass)
    told = await _automations(hass, _on("went_missing", entity_id=[FREEZER]), _on("went_missing", entity_id=[TV]))
    events = async_capture_events(hass, EVENT_MISSING)

    freezer_entry = hass.config_entries.async_entries("fake_freezer")[0]
    assert await hass.config_entries.async_unload(freezer_entry.entry_id)
    await evaluate(hass, od)
    assert told == []
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert [e.data["missing"] for e in events] == [True]
    assert len(told) == 1
    state = od.runtime_data.devices[ids["freezer"]]
    assert told[0].data == {
        "kind": "off_duty.went_missing",
        "id": 0,
        "device_id": ids["freezer"],
        "name": "Freezer",
        "reason": None,
        "rule": "must_stay_on",
        "since": state.unavailable_since.isoformat(),
        "entity_id": FREEZER,
        "description": "Freezer went missing",
    }

    # Back: the event with false, and no run.
    assert await hass.config_entries.async_setup(freezer_entry.entry_id)
    await evaluate(hass, od)
    assert [e.data["missing"] for e in events] == [True, False]
    assert len(told) == 1


async def test_was_switched_off(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, ids = await _house(hass)
    told = await _automations(hass, _on("was_switched_off", entity_id=[FREEZER]))
    events = async_capture_events(hass, EVENT_SWITCHED_OFF)

    hass.states.async_set("switch.freezer_plug", "off")
    for _ in range(40):
        freezer.tick(timedelta(seconds=15))
        await evaluate(hass, od)
        if events:
            break
    assert [e.data["switched_off"] for e in events] == [True]
    assert len(told) == 1
    assert told[0].data["kind"] == "off_duty.was_switched_off" and told[0].data["device_id"] == ids["freezer"]
    assert told[0].data["rule"] == "must_stay_on" and told[0].data["entity_id"] == FREEZER
    assert told[0].data["since"] == od.runtime_data.devices[ids["freezer"]].off_since.isoformat()
    assert told[0].data["description"] == "Freezer was switched off"

    await _plug(hass, od, "on", "switch.freezer_plug")
    assert [e.data["switched_off"] for e in events] == [True, False]
    assert len(told) == 1


# ---------------------------------------------------------------------- what is refused


@pytest.mark.parametrize(
    "config",
    [
        {"trigger": "off_duty.went_off_duty"},
        {"trigger": "off_duty.went_off_duty", "target": {"entity_id": [TV]}, "options": {"for": 5}},
        {"trigger": "off_duty.went_off_duty", "target": {"entity_id": [TV]}, "entity_id": TV},
        {"trigger": "off_duty.went_off_duty", "target": {"host": "tv"}},
        {"trigger": "off_duty.went_home", "target": {"entity_id": [TV]}},
    ],
    ids=["no target", "an option", "an old-style key", "not a target", "no such trigger"],
)
async def test_a_trigger_that_is_refused(hass: HomeAssistant, config: dict[str, Any]) -> None:
    import probatio

    await _house(hass)
    with pytest.raises(probatio.Invalid):
        await async_validate_trigger_config(hass, [{"platform": config["trigger"], **config}])


async def test_what_is_kept_of_a_trigger(hass: HomeAssistant) -> None:
    await _house(hass)
    for kind in TRIGGERS:
        given = {"platform": f"off_duty.{kind}", "target": {"entity_id": TV}, "id": "mine"}
        (kept,) = await async_validate_trigger_config(hass, [given])
        assert kept["target"] == {"entity_id": [TV]} and kept["options"] == {} and kept["id"] == "mine"


async def test_the_event_of_a_device_that_is_not_watched_runs_nothing(hass: HomeAssistant) -> None:
    """Anybody can fire an event with this name. One without a watched device is not Off Duty's."""
    await _house(hass)
    service = er.async_get(hass).async_get(TV).device_id
    told = await _automations(hass, _on("went_off_duty", device_id=[service]))
    for data in ({}, {"off_duty": True}, {"off_duty": True, "device_id": "nobody"}, {"off_duty": True, "device_id": 5}):
        hass.bus.async_fire(EVENT_CHANGED, data)
    await hass.async_block_till_done()
    assert told == []


# ---------------------------------------------------------------------- the conditions


async def test_is_off_duty_and_is_on_duty(hass: HomeAssistant) -> None:
    _tv, od, _ids = await _house(hass)
    service = er.async_get(hass).async_get(TV).device_id

    async def holds(kind: str, behavior: str | None = None, **target: Any) -> bool:
        config = {"condition": f"off_duty.{kind}", "target": target}
        if behavior:
            config["options"] = {"behavior": behavior}
        config = await condition_helper.async_validate_condition_config(hass, config)
        check = await condition_helper.async_from_config(hass, config)
        return bool(check(hass, {}))

    assert not await holds("is_off_duty", entity_id=[TV])
    assert await holds("is_on_duty", entity_id=[TV])

    await _plug(hass, od, "off")
    assert await holds("is_off_duty", entity_id=[TV])
    assert not await holds("is_on_duty", entity_id=[TV])
    assert not await holds("is_off_duty", entity_id=[RADIO])
    # Of two devices: one is enough, unless all are asked for.
    assert await holds("is_off_duty", entity_id=[TV, RADIO])
    assert await holds("is_off_duty", "any", entity_id=[TV, RADIO])
    assert not await holds("is_off_duty", "all", entity_id=[TV, RADIO])
    assert await holds("is_on_duty", entity_id=[TV, RADIO])
    assert not await holds("is_on_duty", "all", entity_id=[TV, RADIO])
    # A device that must stay on is never off duty.
    assert not await holds("is_off_duty", entity_id=[FREEZER])
    assert await holds("is_on_duty", entity_id=[FREEZER])
    assert not await holds("is_off_duty", "all", device_id=[service])

    await _plug(hass, od, "off", "switch.radio_plug")
    assert await holds("is_off_duty", "all", entity_id=[TV, RADIO])
    assert not await holds("is_on_duty", entity_id=[TV, RADIO])

    # Nothing that Off Duty watches: neither is true.
    assert not await holds("is_off_duty", entity_id=["switch.plug"])
    assert not await holds("is_on_duty", entity_id=["switch.plug"])
    assert not await holds("is_on_duty")

    # While Off Duty is not running nobody knows.
    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    assert not await holds("is_off_duty", entity_id=[TV])
    assert not await holds("is_on_duty", entity_id=[TV])


@pytest.mark.parametrize(
    "config",
    [
        {"condition": "off_duty.is_off_duty"},
        {"condition": "off_duty.is_off_duty", "target": {"entity_id": [TV]}, "options": {"behavior": "most"}},
        {"condition": "off_duty.is_off_duty", "target": {"entity_id": [TV]}, "options": {"for": 5}},
        {"condition": "off_duty.is_asleep", "target": {"entity_id": [TV]}},
    ],
    ids=["no target", "no such behavior", "an unknown option", "no such condition"],
)
async def test_a_condition_that_is_refused(hass: HomeAssistant, config: dict[str, Any]) -> None:
    import probatio

    await _house(hass)
    with pytest.raises(probatio.Invalid):
        await condition_helper.async_validate_condition_config(hass, config)


async def test_an_automation_with_a_trigger_and_a_condition(hass: HomeAssistant) -> None:
    """Tell me when the radio goes off duty, but only while the TV is off duty too."""
    _tv, od, _ids = await _house(hass)
    told = await _automations(
        hass,
        _on("went_off_duty", entity_id=[RADIO]),
        conditions=[
            {"condition": "off_duty.is_off_duty", "target": {"entity_id": [TV]}, "options": {"behavior": "any"}}
        ],
    )
    await _plug(hass, od, "off", "switch.radio_plug")
    assert told == []
    await _plug(hass, od, "on", "switch.radio_plug")
    await _plug(hass, od, "off")
    await _plug(hass, od, "off", "switch.radio_plug")
    assert _kinds(told) == [("off_duty.went_off_duty", "Kitchen Radio")]
