"""The map of what hangs on what: every key that holds an entity or a device is in it, and nothing is made up."""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any

import pytest
import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty.const import RULES
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, SETTINGS

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake

# The keys of a rule and of a condition that name an entity or a device: each has a rule in `RULES_WITH` below.
IN_THE_MAP = {
    "entity",
    "person",
    "device",
    "room",
    "wake_switch",
    "spare",
    "value_entity",
    "stuck_entity",
    "signal_entity",
    "run_before",
    "run_after",
    "checklist",
    "automations",
    "start_after",
    "public_holidays",
}
# The ones that name none. A new key goes here only when that is true of it, or when the map says so in words
# (`template`). `event_switch` is about the switch of `wake_switch`, and `host` is an address of the network.
NAMES_NOTHING = {
    *(
        "rule",
        "join",
        "second",
        "conditions",
        "condition",
        "unless",
        "start",
        "end",
        "days",
        "on_duty",
        "weeks",
        "cycle",
    ),
    *(
        "start_offset",
        "end_offset",
        "below",
        "above",
        "watts",
        "minutes",
        "state",
        "states",
        "attribute",
        "hours",
        "word",
    ),
    *(
        "host",
        "template",
        "boot_delay",
        "tries",
        "note",
        "stored_at",
        "whole_integration",
        "mark_only",
        "wait",
        "waits",
        "from",
        "to",
    ),
    *(
        "wait_else",
        "trial_until",
        "trial_days",
        "charge_reminder",
        "exercise_reminder",
        "exercise_text",
        "keep_login",
        "update_check",
        "checklist_off",
        "checklist_back",
        "wake_lan",
        "event_switch",
        "start_early",
        "boot_answer",
    ),
    *("boot_auto", "turn_on", "on_fail", "battery_below", "quiet_hours", "value_above", "value_below", "value_minutes"),
    *("stuck_hours", "can_wait"),
    # Which saved condition: what that looks at is in the map, as if it was written in the rule.
    "saved",
    # An app: the rule does not need it, and goes on without it.
    "stop_app",
}
# The settings that name an entity a rule or holiday mode reads.
SETTINGS_IN_THE_MAP = {"holiday_persons", "holiday_calendar", "public_holidays_from", "internet_entity"}
# And the ones that do not. Where alerts go (`notify`, `escalate_to`) is not what a rule hangs on.
SETTINGS_WITHOUT = {
    *("boot_delay", "stagger", "missing_minutes", "suggestions", "show_reason", "group_alerts", "alert_buttons"),
    *(
        "power_report",
        "holiday_report",
        "battery_forecast",
        "season_check",
        "do_not_disturb",
        "do_not_disturb_from",
        "do_not_disturb_to",
        "not_back_minutes",
        "notify",
        "notify_repeat",
    ),
    *("escalate_to", "escalate_minutes", "summary", "summary_day", "summary_time", "holiday_away", "holiday_hours"),
    *("holiday_word", "holiday_end_home", "holiday_near", "energy_price", "readers", "admins_control", "ask_to_wake"),
}


def _keys(schema: Any, seen: set[int] | None = None) -> Iterator[str]:
    """Every key somewhere in a schema, also inside the functions that pick the schema of a kind."""
    seen = set() if seen is None else seen
    if id(schema) in seen:
        return
    seen.add(id(schema))
    if isinstance(schema, vol.Schema):
        yield from _keys(schema.schema, seen)
    elif isinstance(schema, dict):
        for key, value in schema.items():
            if isinstance(name := getattr(key, "schema", key), str):
                yield name
            yield from _keys(value, seen)
    elif isinstance(schema, list | tuple):
        for item in schema:
            yield from _keys(item, seen)
    elif isinstance(schema, vol.All | vol.Any):
        yield from _keys(schema.validators, seen)
    elif cells := getattr(schema, "__closure__", None):
        for cell in cells:
            # The schemas by the kind of rule: a kind is not a key.
            found = cell.cell_contents
            yield from _keys(list(found.values()) if isinstance(found, dict) else found, seen)
    elif callable(schema) and (code := getattr(schema, "__code__", None)):
        # `_group_or_condition` looks its schemas up by name.
        for name in code.co_names:
            yield from _keys(schema.__globals__.get(name) if name.startswith("_") else None, seen)


def test_every_key_of_a_rule_was_decided_on() -> None:
    """A new key fails here: put it in the map, or in the list of keys that name nothing."""
    # Not the keys inside a cycle: those are checked in `parse_cycle`.
    keys = {key for schema in (RULE_SCHEMA, GROUP_RULE_SCHEMA) for key in _keys(schema)}
    assert keys >= IN_THE_MAP
    assert keys - IN_THE_MAP - NAMES_NOTHING == set()
    assert NAMES_NOTHING - keys == set()


def test_every_setting_was_decided_on() -> None:
    assert set(SETTINGS) == SETTINGS_IN_THE_MAP | SETTINGS_WITHOUT


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    install_fake(hass)
    keys = ("tv", "printer", "freezer", "lamp")
    for key in keys:
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in keys}


def _device(hass: HomeAssistant, entry: MockConfigEntry, name: str, via: str | None = None) -> str:
    registry = dr.async_get(hass)
    made = registry.async_get_or_create(config_entry_id=entry.entry_id, identifiers={(entry.domain, name)}, name=name)
    if via:
        registry.async_update_device(made.id, via_device_id=via)
    return made.id


def _entity(hass: HomeAssistant, entry: MockConfigEntry, entity_id: str, device: str | None = None) -> None:
    domain, name = entity_id.split(".")
    made = er.async_get(hass).async_get_or_create(
        domain, entry.domain, entity_id, suggested_object_id=name, config_entry=entry, device_id=device
    )
    assert made.entity_id == entity_id
    hass.states.async_set(entity_id, "on")


def _mesh(hass: HomeAssistant, title: str = "Mesh", domain: str = "fake_mesh") -> MockConfigEntry:
    entry = MockConfigEntry(domain=domain, title=title)
    entry.add_to_hass(hass)
    return entry


async def _ask(client: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/dependencies"})
    answer = await client.receive_json()
    assert answer["success"], answer
    return answer["result"]


def _uses(answer: dict[str, Any], kind: str, thing_id: str) -> list[dict[str, Any]]:
    return next((t["uses"] for t in answer["things"] if (t["kind"], t["id"]) == (kind, thing_id)), [])


async def test_every_key_in_the_map_is_found(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    """One rule for each of the keys, with a thing of its own."""
    hass.states.async_set(
        "person.sim", "home", {"source": "device_tracker.sim", "device_trackers": ["device_tracker.sim"]}
    )
    tv, printer, freezer, lamp = home["tv"], home["printer"], home["freezer"], home["lamp"]
    await add_off_duty(
        hass,
        {
            tv: {
                "rule": "unless",
                "condition": {
                    "rule": "entity",
                    "entity": "input_boolean.quiet",
                    "state": "on",
                    "join": "or",
                    "second": {"rule": "follows", "device": printer},
                },
                "unless": [{"rule": "calendar", "entity": "calendar.films"}],
                "wake_switch": "switch.tv_plug",
                "event_switch": True,
                "run_before": "script.before",
                "run_after": "script.after",
                "checklist": "todo.garden",
                "checklist_off": ["Drain the pump"],
                "automations": ["automation.one", "automation.two"],
                "start_after": [lamp],
            },
            printer: {"rule": "weeks", "start": "22:00", "end": "07:00", "public_holidays": "skip"},
            lamp: {"rule": "away", "person": "person.sim"},
            freezer: {
                "rule": "must_stay_on",
                "entity": "switch.freezer",
                "turn_on": "always",
                "spare": "switch.spare",
                "value_entity": "sensor.cellar",
                "value_above": 5,
                "stuck_entity": "sensor.stuck",
                "stuck_hours": 6,
                "signal_entity": "sensor.signal",
            },
        },
        public_holidays_from="calendar.public",
        internet_entity="binary_sensor.internet",
        holiday_calendar="calendar.trips",
        holiday_persons=["person.sim"],
        holiday_away=True,
    )
    answer = await _ask(await hass_ws_client(hass))

    def use(device: str, what: str, **more: Any) -> dict[str, Any]:
        return {"for": "device", "id": device, "use": what, **more}

    def setting(key: str) -> dict[str, Any]:
        return {"for": "setting", "id": key, "use": key}

    assert _uses(answer, "entity", "input_boolean.quiet") == [use(tv, "condition", index=0)]
    assert _uses(answer, "device", printer) == [use(tv, "condition", index=1)]
    # The exception comes after the conditions, as in `everything`.
    assert _uses(answer, "entity", "calendar.films") == [use(tv, "condition", index=2)]
    assert _uses(answer, "entity", "switch.tv_plug") == [use(tv, "wake_switch")]
    assert _uses(answer, "entity", "script.before") == [use(tv, "run_before")]
    assert _uses(answer, "entity", "script.after") == [use(tv, "run_after")]
    assert _uses(answer, "entity", "todo.garden") == [use(tv, "checklist")]
    assert "Drain" not in str(answer)
    assert _uses(answer, "entity", "automation.two") == [use(tv, "automations")]
    assert _uses(answer, "device", lamp) == [use(tv, "start_after")]
    assert _uses(answer, "entity", "switch.freezer") == [use(freezer, "entity")]
    assert _uses(answer, "entity", "switch.spare") == [use(freezer, "spare")]
    assert _uses(answer, "entity", "sensor.cellar") == [use(freezer, "value_entity")]
    assert _uses(answer, "entity", "sensor.stuck") == [use(freezer, "stuck_entity")]
    assert _uses(answer, "entity", "sensor.signal") == [use(freezer, "signal_entity")]
    assert _uses(answer, "entity", "calendar.public") == [
        use(printer, "public_holidays", index=0),
        setting("public_holidays_from"),
    ]
    assert _uses(answer, "entity", "binary_sensor.internet") == [setting("internet_entity")]
    assert _uses(answer, "entity", "calendar.trips") == [setting("holiday_calendar")]
    assert _uses(answer, "entity", "person.sim") == [use(lamp, "condition", index=0), setting("holiday_persons")]
    assert answer["templates"] == 0
    # The most used first.
    counts = [len({(use["for"], use["id"]) for use in thing["uses"]}) for thing in answer["things"]]
    assert counts == sorted(counts, reverse=True)
    # What is not in Home Assistant is said to be gone.
    gone = {thing["id"]: thing["gone"] for thing in answer["things"]}
    assert gone["script.before"] is True and gone["person.sim"] is False and gone[lamp] is False


# A rule of each kind, and the entity or device it hangs on. None: it hangs on nothing in Home Assistant.
KINDS: dict[str, tuple[dict[str, Any], str | None]] = {
    "plug_off": ({"entity": "switch.x"}, "switch.x"),
    "plug_power": ({"entity": "sensor.x", "watts": 5, "minutes": 5}, "sensor.x"),
    "times": ({"start": "22:00", "end": "07:00"}, None),
    "weeks": ({"start": "22:00", "end": "07:00", "weeks": "odd"}, None),
    # On nothing by itself: what is saved is put in it when the rules are read (tests/test_saved_conditions.py).
    "saved": ({"saved": "x"}, None),
    "dates": ({"start": "11-01", "end": "03-31"}, None),
    "sun_down": ({}, "sun.sun"),
    "entity": ({"entity": "input_boolean.x", "state": "on"}, "input_boolean.x"),
    "attribute": ({"entity": "climate.x", "attribute": "mode", "state": "off"}, "climate.x"),
    "number": ({"entity": "sensor.x", "below": 5}, "sensor.x"),
    "idle": ({"entity": "light.x", "hours": 5}, "light.x"),
    "room": ({"room": "study", "minutes": 30}, "study"),
    "not": ({"condition": {"rule": "entity", "entity": "input_boolean.x", "state": "on"}}, "input_boolean.x"),
    "follows": ({"device": "PRINTER"}, "PRINTER"),
    "gone": ({"device": "PRINTER", "minutes": 10}, "PRINTER"),
    "away": ({"person": "person.x"}, "person.x"),
    "calendar": ({"entity": "calendar.x"}, "calendar.x"),
    "no_answer": ({"host": "192.0.2.7"}, None),
    "template": ({"template": "{{ is_state('light.secret', 'on') }}"}, None),
    "combined": (
        {
            "join": "or",
            "conditions": [
                {"rule": "plug_off", "entity": "switch.x"},
                {
                    "join": "and",
                    "conditions": [
                        {"rule": "dates", "start": "11-01", "end": "03-31"},
                        {"rule": "times", "start": "22:00", "end": "07:00"},
                    ],
                },
            ],
        },
        "switch.x",
    ),
    "unless": (
        {
            "condition": {"rule": "times", "start": "22:00", "end": "07:00"},
            "unless": [{"rule": "calendar", "entity": "calendar.x"}],
        },
        "calendar.x",
    ),
    "switch": ({}, None),
    "manual": ({}, None),
    "must_stay_on": ({"entity": "switch.x"}, "switch.x"),
}


def test_every_kind_of_rule_was_decided_on() -> None:
    assert set(RULES) <= set(KINDS)


@pytest.mark.parametrize("kind", KINDS)
async def test_every_kind_of_rule(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, kind: str) -> None:
    fields, wanted = KINDS[kind]
    fields = {key: home["printer"] if value == "PRINTER" else value for key, value in fields.items()}
    wanted = home["printer"] if wanted == "PRINTER" else wanted
    rule = RULE_SCHEMA({"rule": kind, **fields})
    await add_off_duty(hass, {home["tv"]: rule})
    answer = await _ask(await hass_ws_client(hass))
    assert [thing["id"] for thing in answer["things"]] == ([wanted] if wanted else [])
    # What a template reads is not looked into: only that there is one.
    assert answer["templates"] == (kind == "template")
    assert "light.secret" not in str(answer)


async def test_a_room_and_its_sensors(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    """A rule for an empty room needs the room and the sensors in it, but not those of the device itself."""
    mesh = _mesh(hass)
    motion = _device(hass, mesh, "Motion", via=(hub := _device(hass, mesh, "Hub")))
    _entity(hass, mesh, "binary_sensor.motion", motion)
    tv, lamp = home["tv"], home["lamp"]
    camera = er.async_get(hass).async_get_or_create("binary_sensor", "other", "camera", device_id=tv).entity_id
    for entity in ("binary_sensor.motion", camera):
        er.async_get(hass).async_update_entity(entity, device_class="motion")
    study = ar.async_get(hass).async_create("Study").id
    for device in (motion, tv):
        dr.async_get(hass).async_update_device(device, area_id=study)
    empty = {"rule": "room", "room": study, "minutes": 30}
    second = {"rule": "plug_off", "entity": "switch.x", "join": "and", "second": empty}
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(lamp, labels={label})
    await add_off_duty(hass, {tv: second}, groups=[{"label": label, **empty}])
    answer = await _ask(await hass_ws_client(hass))
    of_tv = {"for": "device", "id": tv, "use": "condition", "index": 1}
    of_label = {"for": "label", "id": label, "use": "condition", "index": 0}
    assert _uses(answer, "area", study) == [of_tv, of_label]
    seen = {"entity": "binary_sensor.motion"}
    assert _uses(answer, "device", motion) == [{**of_tv, **seen}, {**of_label, **seen}]
    assert [(use["id"], use["use"]) for use in _uses(answer, "device", hub)] == [(tv, "via"), (label, "via")]
    # For the label its sensor counts: another device with that label would go by it.
    assert _uses(answer, "device", tv) == [{**of_label, "entity": camera}]
    # A room that is gone is told.
    ar.async_get(hass).async_delete(study)
    await hass.async_block_till_done()
    answer = await _ask(await hass_ws_client(hass))
    assert [(t["gone"], len(t["uses"])) for t in answer["things"] if t["id"] == study] == [(True, 2)]


async def test_a_plug_is_one_thing_with_its_hub_and_its_integration(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    """Its switch and its power sensor are the same plug, behind a router that is behind a hub."""
    mesh = _mesh(hass)
    hub = _device(hass, mesh, "Hub")
    router = _device(hass, mesh, "Router", via=hub)
    plug = _device(hass, mesh, "Plug", via=router)
    _entity(hass, mesh, "switch.plug", plug)
    _entity(hass, mesh, "sensor.plug_power", plug)
    tv, printer = home["tv"], home["printer"]
    await add_off_duty(
        hass,
        {
            tv: {"rule": "plug_off", "entity": "switch.plug"},
            printer: {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3, "minutes": 5},
        },
    )
    answer = await _ask(await hass_ws_client(hass))
    assert _uses(answer, "device", plug) == [
        {"for": "device", "id": tv, "use": "condition", "index": 0, "entity": "switch.plug"},
        {"for": "device", "id": printer, "use": "condition", "index": 0, "entity": "sensor.plug_power"},
    ]
    behind = [
        {"for": "device", "id": tv, "use": "via", "through": plug},
        {"for": "device", "id": printer, "use": "via", "through": plug},
    ]
    assert _uses(answer, "device", router) == behind and _uses(answer, "device", hub) == behind
    # Two rules hang on this integration, and only one on that of each television and printer.
    entries = [thing for thing in answer["things"] if thing["kind"] == "entry"]
    assert [(thing["id"], thing["name"], thing["domain"]) for thing in entries] == [
        (mesh.entry_id, "Mesh", "fake_mesh")
    ]
    assert [use["through"] for use in entries[0]["uses"]] == [plug, plug]


async def test_hubs_that_are_behind_each_other(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    """The registry does not forbid a circle. The map ends there."""
    mesh = _mesh(hass)
    one = _device(hass, mesh, "One")
    two = _device(hass, mesh, "Two", via=one)
    dr.async_get(hass).async_update_device(one, via_device_id=two)
    _entity(hass, mesh, "switch.plug", one)
    await add_off_duty(hass, {home["tv"]: {"rule": "plug_off", "entity": "switch.plug"}})
    answer = await _ask(await hass_ws_client(hass))
    assert [use["use"] for use in _uses(answer, "device", one)] == ["condition"]
    assert [use["use"] for use in _uses(answer, "device", two)] == ["via"]


async def test_watched_devices_behind_a_hub(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    mesh = _mesh(hass)
    hub = _device(hass, mesh, "Hub")
    lights = [_device(hass, mesh, f"Light {n}", via=hub) for n in range(3)]
    rule = {"rule": "dates", "start": "11-01", "end": "03-31"}
    await add_off_duty(hass, {light: rule for light in lights})
    answer = await _ask(await hass_ws_client(hass))
    assert _uses(answer, "device", hub) == [{"for": "device", "id": light, "use": "via"} for light in lights]
    assert _uses(answer, "entry", mesh.entry_id) == [
        {"for": "device", "id": light, "use": "integration"} for light in lights
    ]


async def test_a_label_and_everybody_away(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    """The rule of a label is one use, however many devices have it. Everybody is each person with a tracker."""
    label = lr.async_get(hass).async_create("Seasonal").label_id
    room = ar.async_get(hass).async_create("Attic").id
    for key in ("tv", "printer"):
        dr.async_get(hass).async_update_device(home[key], labels={label})
    dr.async_get(hass).async_update_device(home["lamp"], area_id=room)
    for name in ("alex", "sam"):
        hass.states.async_set(f"person.{name}", "home", {"device_trackers": [f"device_tracker.{name}"]})
    hass.states.async_set("person.nobody", "unknown", {"device_trackers": []})
    await add_off_duty(
        hass,
        {},
        groups=[{"label": label, "rule": "away"}, {"area": room, "rule": "plug_off", "entity": "switch.attic"}],
    )
    answer = await _ask(await hass_ws_client(hass))
    for name in ("alex", "sam"):
        assert _uses(answer, "entity", f"person.{name}") == [
            {"for": "label", "id": label, "use": "condition", "index": 0}
        ]
    assert _uses(answer, "entity", "person.nobody") == []
    assert _uses(answer, "entity", "switch.attic") == [{"for": "area", "id": room, "use": "condition", "index": 0}]
    named = {thing["id"]: thing.get("name") for thing in answer["things"]}
    assert named[label] == "Seasonal" and named[room] == "Attic"
    assert {use["id"] for use in _uses(answer, "label", label)} == {home["tv"], home["printer"]}
    assert _uses(answer, "area", room) == [{"for": "device", "id": home["lamp"], "use": "source"}]


async def test_what_is_gone_and_what_is_its_own(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    """A removed label or device is still in the map, as gone. A sensor of the device itself is not a thing it needs."""
    own = next(e.entity_id for e in er.async_get(hass).entities.values() if e.device_id == home["freezer"])
    await add_off_duty(
        hass,
        {
            home["tv"]: {"rule": "follows", "device": "not-there"},
            home["freezer"]: {"rule": "must_stay_on", "value_entity": own, "value_above": 5},
        },
        groups=[{"label": "not_there", "rule": "plug_off", "entity": "switch.x"}],
    )
    answer = await _ask(await hass_ws_client(hass))
    things = {thing["id"]: thing["gone"] for thing in answer["things"]}
    assert things == {"not-there": True, "switch.x": True}


async def test_nothing_is_changed(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    entry = await add_off_duty(hass, {home["tv"]: {"rule": "plug_off", "entity": "switch.x"}})
    before, said = dict(entry.options), []
    hass.bus.async_listen("*", said.append)
    client = await hass_ws_client(hass)
    first = await _ask(client)
    assert await _ask(client) == first
    await hass.async_block_till_done()
    assert dict(entry.options) == before and said == []


async def test_only_for_administrators(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {home["tv"]: {"rule": "plug_off", "entity": "switch.x"}})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    await client.send_json_auto_id({"type": "off_duty/dependencies"})
    answer = await client.receive_json()
    assert not answer["success"] and answer["error"]["code"] == "unauthorized"
