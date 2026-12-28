"""The rule "a room is empty": off duty once every presence and motion sensor in a room has been off for some minutes."""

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
from custom_components.off_duty.past import MAYBE, OFF, ON, UNKNOWN
from custom_components.off_duty.planned import Device, describe, stretches
from custom_components.off_duty.rooms import refused_room, sensors_in
from custom_components.off_duty.rules import PowerTrack, ahead, combine, rule_says_off
from custom_components.off_duty.wake_lan import UNSEEN as SAYS_NOTHING
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_is_not import _version
from .test_past import HOUR, House, _test, connect, house, mock_recorder_before_hass, recorder  # noqa: F401

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
RULE = {"rule": "room", "room": "bedroom", "minutes": 30.0}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
EMPTY = "Bedroom has been empty for 30 min"
PIR, BED = "binary_sensor.pir", "binary_sensor.bed"


def sensor(hass: HomeAssistant, name: str, room: str | None = "bedroom", kind: str = "motion", **more: Any) -> str:
    """A binary sensor in the registry, in a room of its own."""
    registry = er.async_get(hass)
    entity = registry.async_get_or_create(
        "binary_sensor", more.pop("platform", "demo"), name, original_device_class=kind, original_name=name, **more
    )
    entity_id = f"binary_sensor.{name}"
    if entity.entity_id != entity_id:
        registry.async_update_entity(entity.entity_id, new_entity_id=entity_id)
    registry.async_update_entity(entity_id, area_id=room)
    return entity_id


# ---------------------------------------------------------------------- what can be saved


def test_the_schema() -> None:
    assert RULE_SCHEMA({"rule": "room", "room": "bedroom", "minutes": 30}) == RULE
    assert GROUP_RULE_SCHEMA(RULE)["rule"] == "room"
    assert RULE_SCHEMA({**RULE, "join": "and", "second": PLUG_OFF, "wait": 5, "boot_delay": 0})
    assert RULE_SCHEMA({"rule": "unless", "condition": RULE, "unless": [{**PLUG_OFF, "rule": "entity", "state": "on"}]})


@pytest.mark.parametrize(
    "wrong",
    [
        {"minutes": 0.5},
        {"minutes": 241},
        {"minutes": float("nan")},
        {"minutes": None},
        {"room": ""},
        {"room": "x" * 256},
        {"room": ["bedroom"]},
        {"area": "bedroom"},
        {"entity": PIR},
        {"negate": True},
    ],
)
def test_rules_that_are_refused(wrong: dict) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({**RULE, **wrong})
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "room", "room": "bedroom"})


def test_it_is_not_turned_round_and_no_exception() -> None:
    """The time is on the short side: that keeps a device on duty. Turned round it would take one off duty."""
    assert "room" not in TURNABLE and "room" not in EXCEPTIONS
    for rule in ({"rule": "not", "condition": RULE}, {"rule": "unless", "condition": PLUG_OFF, "unless": [RULE]}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(rule)


def test_an_empty_room_does_not_say_that_the_device_is_on_again() -> None:
    assert "room" in SAYS_NOTHING


# ---------------------------------------------------------------------- which sensors


@pytest.fixture
def bedroom(hass: HomeAssistant) -> str:
    install_fake(hass)
    ar.async_get(hass).async_create("Bedroom")
    ar.async_get(hass).async_create("Attic")
    return "bedroom"


async def test_which_sensors_are_in_a_room(hass: HomeAssistant, bedroom: str) -> None:
    entry = await add_fake_entry(hass, ["tv"])
    tv = device_id(hass, "tv")
    assert refused_room(hass, tv, "cellar") == "room_gone"
    assert refused_room(hass, tv, bedroom) == "room_no_sensor"
    # Its own sensor, and one of its integration without a device: both go away with it.
    registry = er.async_get(hass)
    registry.async_get_or_create("binary_sensor", "fake_tv", "a", device_id=tv, original_device_class="motion")
    dr.async_get(hass).async_update_device(tv, area_id=bedroom)
    sensor(hass, "same_entry", config_entry=entry)
    assert refused_room(hass, tv, bedroom) == "room_own_sensor" and sensors_in(hass, tv, bedroom) == ()

    other = await add_fake_entry(hass, ["lamp"])
    lamp = device_id(hass, "lamp")
    dr.async_get(hass).async_update_device(lamp, area_id=bedroom)
    there = {
        sensor(hass, "pir"),
        sensor(hass, "bed", kind="occupancy"),
        sensor(hass, "radar", kind="presence"),
        sensor(hass, "on_lamp", None, device_id=lamp, config_entry=other),
        sensor(hass, "hidden", hidden_by=er.RegistryEntryHider.USER),
    }
    # What somebody chose as its class goes before what its integration says.
    registry.async_update_entity(sensor(hass, "chosen", kind="opening"), device_class="occupancy")
    registry.async_update_entity(sensor(hass, "taken_away"), device_class="opening")
    sensor(hass, "door", kind="door")
    sensor(hass, "upstairs", "attic")
    # On a device here, but with a room of its own.
    sensor(hass, "elsewhere", "attic", device_id=lamp, config_entry=other)
    sensor(hass, "disabled", disabled_by=er.RegistryEntryDisabler.USER)
    sensor(hass, "ours", platform="off_duty")
    registry.async_get_or_create("sensor", "demo", "s", original_device_class="motion")
    assert set(sensors_in(hass, tv, bedroom)) == there | {"binary_sensor.chosen"}
    assert refused_room(hass, tv, bedroom) is None
    assert "binary_sensor.on_lamp" not in sensors_in(hass, tv, bedroom, {other.entry_id})
    # For the lamp itself its own does not count.
    assert "binary_sensor.on_lamp" not in sensors_in(hass, lamp, bedroom)


# ---------------------------------------------------------------------- a device


class Bedroom:
    """A television in a bedroom, with a motion sensor on the wall and one under the bed."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, clock
        clock.move_to("2026-03-10 09:00:00+00:00")
        install_fake(hass)
        ar.async_get(hass).async_create("Bedroom")

    async def begin(
        self, rule: dict = RULE, pir: str | None = "off", bed: str | None = "off", before: float = 0, **options: Any
    ) -> None:
        for name, said in (("pir", pir), ("bed", bed)):
            sensor(self.hass, name)
            if said is not None:
                self.hass.states.async_set(f"binary_sensor.{name}", said)
        self.clock.tick(timedelta(minutes=before))
        self.entry = await add_fake_entry(self.hass, ["tv"])
        self.dev = device_id(self.hass, "tv")
        self.od = await add_off_duty(self.hass, {self.dev: {"boot_delay": 0, **rule}}, **options)
        await self.wait()

    async def wait(self, minutes: float = 0) -> None:
        self.clock.tick(timedelta(minutes=minutes))
        for _ in range(2):
            await self.manager.async_evaluate()
            await self.hass.async_block_till_done()

    async def say(self, entity: str, state: str, minutes: float = 0) -> None:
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
    def track(self) -> Any:
        return self.state.idles[0][1]

    @property
    def why(self) -> dict[str, Any]:
        return WhyNot(self.hass, self.dev).answer(self.manager)["items"][0]["conditions"][0]


@pytest.fixture
def room(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Bedroom:
    return Bedroom(hass, freezer)


async def test_a_room_that_empties(room: Bedroom) -> None:
    await room.begin(pir="on")
    await room.wait(300)
    assert not room.off and room.track.below_since is None
    await room.say(PIR, "off", 29)
    assert not room.off
    # The other one: somebody is still in bed.
    await room.say(BED, "on", 20)
    await room.say(BED, "off", 29)
    assert not room.off
    await room.wait(1)
    assert room.off and room.state.reason == EMPTY
    await room.say(PIR, "on")
    assert not room.off


async def test_somebody_between_two_passes_counts(room: Bedroom) -> None:
    await room.begin()
    await room.wait(20)
    room.hass.states.async_set(BED, "on")
    room.hass.states.async_set(BED, "off")
    await room.wait(20)
    assert not room.off
    await room.wait(10)
    assert room.off


async def test_what_home_assistant_knows_counts_when_the_rule_is_new(room: Bedroom) -> None:
    await room.begin(before=20)
    assert not room.off
    await room.wait(10)
    assert room.off


async def test_an_unavailable_sensor_leaves_the_last_answer(room: Bedroom) -> None:
    await room.begin()
    await room.wait(10)
    # On duty, and it stays so: nobody knows who is there. The time stands still.
    await room.say(PIR, "unavailable", 300)
    assert not room.off and room.why["how"] == "stands"
    await room.say(PIR, "off", 19)
    assert not room.off
    await room.wait(1)
    assert room.off
    # Off duty, and it stays so.
    await room.say(BED, "unknown", 300)
    assert room.off
    # But somebody who is seen by the other one is there.
    await room.say(PIR, "on")
    assert not room.off
    await room.say(PIR, "off", 60)
    assert not room.off
    await room.say(BED, "off", 29)
    assert not room.off
    await room.wait(1)
    assert room.off


async def test_a_sensor_that_is_unavailable_for_a_day_is_told(room: Bedroom) -> None:
    await room.begin()
    await room.say(PIR, "unavailable", 23 * 60)
    assert room.state.health == []
    await room.wait(61)
    assert [(p.key, p.entity) for p in room.state.health] == [("entity_unavailable", PIR)]
    assert ir.async_get(room.hass).async_get_issue("off_duty", f"rule_{room.dev}")


async def test_a_gap_is_never_counted(room: Bedroom) -> None:
    """The sensor that was away is taken out: how the room was meanwhile nobody knows."""
    await room.begin()
    await room.wait(10)
    await room.say(PIR, "unavailable", 100)
    er.async_get(room.hass).async_update_entity(PIR, area_id=None)
    await room.wait()
    await room.wait(19)
    assert not room.off
    await room.wait(1)
    assert room.off


async def test_a_sensor_that_is_added_counts_by_itself(room: Bedroom) -> None:
    await room.begin()
    await room.wait(20)
    radar = sensor(room.hass, "radar", kind="occupancy")
    room.hass.states.async_set(radar, "off")
    await room.wait(10)
    # That it is new is no sign of somebody.
    assert room.off and radar in room.track.sensors
    # It is listened to: no pass is needed in between.
    room.hass.states.async_set(radar, "on")
    room.hass.states.async_set(radar, "off")
    await room.wait()
    assert not room.off


async def test_a_sensor_that_moves_or_is_disabled_does_not_count_any_more(room: Bedroom) -> None:
    await room.begin(pir="on")
    ar.async_get(room.hass).async_create("Attic")
    er.async_get(room.hass).async_update_entity(PIR, area_id="attic")
    await room.wait(30)
    await room.wait(30)
    assert room.off
    await room.say(BED, "on")
    assert not room.off
    er.async_get(room.hass).async_update_entity(PIR, area_id="bedroom")
    er.async_get(room.hass).async_update_entity(BED, disabled_by=er.RegistryEntryDisabler.USER)
    await room.wait(60)
    assert not room.off


async def test_a_renamed_sensor_keeps_the_count(room: Bedroom) -> None:
    await room.begin()
    await room.wait(20)
    er.async_get(room.hass).async_update_entity(PIR, new_entity_id="binary_sensor.other")
    room.hass.states.async_remove(PIR)
    room.hass.states.async_set("binary_sensor.other", "off")
    await room.hass.async_block_till_done()
    await room.wait(9)
    assert not room.off
    await room.wait(1.1)
    assert room.off


async def test_a_room_that_gets_another_name(room: Bedroom) -> None:
    await room.begin()
    await room.wait(30)
    ar.async_get(room.hass).async_update("bedroom", name="Guest room")
    await room.wait()
    assert room.off and room.state.reason == "Guest room has been empty for 30 min"


async def test_a_room_that_is_gone_leaves_the_device_on_duty(room: Bedroom) -> None:
    await room.begin()
    await room.wait(30)
    assert room.off
    ar.async_get(room.hass).async_delete("bedroom")
    await room.wait()
    assert not room.off and [p.key for p in room.state.health] == ["room_gone"]
    assert room.why["how"] == "broken" and room.why["now"] is None
    assert ir.async_get(room.hass).async_get_issue("off_duty", f"rule_{room.dev}").translation_key == "rule_broken"


async def test_a_room_without_a_sensor_leaves_the_device_on_duty_after_a_while(room: Bedroom) -> None:
    await room.begin()
    await room.wait(30)
    registry = er.async_get(room.hass)
    for entity in (PIR, BED):
        registry.async_update_entity(entity, area_id=None)
    await room.wait(4)
    # It may be for a moment.
    assert room.off and room.state.health == []
    await room.wait(6)
    assert not room.off and [p.key for p in room.state.health] == ["room_no_sensor"]
    registry.async_update_entity(PIR, area_id="bedroom")
    await room.wait()
    # Home Assistant knows that this one was off all the time.
    assert room.state.health == [] and room.off


async def test_a_reload_goes_on_with_the_count(room: Bedroom) -> None:
    await room.begin()
    await room.wait(20)
    await room.hass.config_entries.async_reload(room.od.entry_id)
    await room.wait(9)
    assert not room.off
    await room.wait(1)
    assert room.off
    # Somebody came and went while Off Duty was not there.
    await room.hass.config_entries.async_unload(room.od.entry_id)
    room.clock.tick(60)
    room.hass.states.async_set(PIR, "on")
    room.hass.states.async_set(PIR, "off")
    await room.hass.config_entries.async_setup(room.od.entry_id)
    await room.wait(1)
    assert not room.off


@pytest.mark.parametrize("minutes", [2.0, 30.0])
async def test_after_a_crash_an_empty_room_is_still_empty(room: Bedroom, hass_storage: Any, minutes: float) -> None:
    """Also with a time shorter than what a count usually has to last before the store has it."""
    hass, rule = room.hass, {"boot_delay": 0, **RULE, "minutes": minutes}
    now = datetime.now(UTC)
    count = {
        "mark": "not in use",
        "since": (now - timedelta(hours=3, minutes=minutes)).isoformat(),
        "at": (now - timedelta(hours=3)).isoformat(),
        "gap": False,
    }
    check = {"off": True, "reason": "x", "below_since": None, "since": None, "known": True, "idle": count}
    hass.set_state(CoreState.starting)
    room.entry = await add_fake_entry(hass, ["tv"])
    room.dev = device_id(hass, "tv")
    hass_storage["off_duty"] = {
        "version": 1,
        "minor_version": 1,
        "key": "off_duty",
        "data": {"states": {room.dev: {"rule": rule, "off_duty": True, "checks": [check]}}},
    }
    for name in ("pir", "bed"):
        sensor(hass, name)
    room.od = await add_off_duty(hass, {room.dev: rule})
    room.clock.tick(60)
    for entity in (PIR, BED):
        hass.states.async_set(entity, "off")
    hass.set_state(CoreState.running)
    room.manager._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await room.wait()
    assert room.off
    await room.say(PIR, "on")
    assert not room.off


async def test_a_short_time_is_in_the_store_as_soon_as_it_counts(room: Bedroom) -> None:
    await room.begin({**RULE, "minutes": 2})
    await room.wait(1.9)
    assert "idle" not in room.state.saved()["checks"][0]
    await room.wait(0.1)
    assert room.off and "idle" in room.state.saved()["checks"][0]


async def test_nothing_is_judged_while_home_assistant_starts(room: Bedroom) -> None:
    room.hass.set_state(CoreState.starting)
    await room.begin()
    await room.wait(100)
    assert not room.off and room.state.health == []


async def test_other_minutes_keep_the_count_and_another_room_does_not(room: Bedroom, connect: Any) -> None:  # noqa: F811
    await room.begin()
    ar.async_get(room.hass).async_create("Attic")
    sensor(room.hass, "up", "attic")
    await room.wait(15)
    room.hass.states.async_set("binary_sensor.up", "off")
    client = await connect()

    async def save(rule: dict) -> str | None:
        await client.send_json_auto_id(
            {"type": "off_duty/rule/set", "device_id": room.dev, "rule": {"boot_delay": 0, **rule}}
        )
        answer = await client.receive_json()
        await room.hass.async_block_till_done()
        await room.wait()
        return None if answer["success"] else answer["error"]["code"]

    assert await save({**RULE, "minutes": 10}) is None
    assert room.off
    assert await save({**RULE, "room": "attic", "minutes": 10}) is None
    assert not room.off
    assert await save({**RULE, "room": "cellar"}) == "room_gone"
    ar.async_get(room.hass).async_create("Hall")
    assert await save({**RULE, "room": "hall"}) == "room_no_sensor"
    registry = er.async_get(room.hass)
    registry.async_get_or_create(
        "binary_sensor", "fake_tv", "m", device_id=room.dev, config_entry=room.entry, original_device_class="motion"
    )
    dr.async_get(room.hass).async_update_device(room.dev, area_id="hall")
    assert await save({**RULE, "room": "hall"}) == "room_own_sensor"

    await client.send_json_auto_id({"type": "off_duty/device", "device_id": room.dev})
    rooms = (await client.receive_json())["result"]["rooms"]
    assert rooms == [
        {"id": "attic", "name": "Attic", "sensors": ["binary_sensor.up"]},
        {"id": "bedroom", "name": "Bedroom", "sensors": [BED, PIR]},
    ]


async def test_with_others_in_a_rule(room: Bedroom) -> None:
    room.hass.states.async_set("switch.plug", "off")
    await room.begin({**PLUG_OFF, "join": "and", "second": RULE})
    await room.wait(30)
    # The name of the room keeps its capital.
    assert room.off and room.state.reason == f"Its plug is off (switch.plug) and {EMPTY}"
    await room.say(BED, "on")
    assert not room.off


async def test_the_rule_of_a_room_about_that_room(room: Bedroom) -> None:
    """Its key for the room is not the one of the rule: both are about the same room here."""
    for name in ("pir", "bed"):
        room.hass.states.async_set(sensor(room.hass, name), "off")
    room.entry = await add_fake_entry(room.hass, ["tv"])
    room.dev = device_id(room.hass, "tv")
    dr.async_get(room.hass).async_update_device(room.dev, area_id="bedroom")
    room.od = await add_off_duty(room.hass, {}, groups=[{"area": "bedroom", "boot_delay": 0, **RULE}])
    await room.wait(30)
    assert room.off and room.state.source.id == "bedroom" and room.state.reason == EMPTY


# ---------------------------------------------------------------------- sensors Off Duty unloads itself


async def _cameras(room: Bedroom, steady: bool) -> list[MockConfigEntry]:
    """Two cameras with a motion sensor in the room they watch, each off duty while that room is empty."""
    entries, rules = [], {}
    for name in ("one", "two"):
        entry = await add_fake_entry(room.hass, [name])
        dev = device_id(room.hass, name)
        room.hass.states.async_set(sensor(room.hass, name, None, config_entry=entry, device_id=dev), "off")
        dr.async_get(room.hass).async_update_device(dev, area_id="bedroom")
        entries.append(entry)
        rules[dev] = {"boot_delay": 0, **RULE}
    if steady:
        room.hass.states.async_set(sensor(room.hass, "pir"), "off")
    room.dev = next(iter(rules))
    room.od = await add_off_duty(room.hass, rules)
    await room.wait(30)
    assert all(state.off_duty for state in room.manager.devices.values())
    return entries


async def test_two_cameras_that_only_see_each_other_stay_loaded(room: Bedroom) -> None:
    entries = await _cameras(room, steady=False)
    assert [entry.state for entry in entries] == [ConfigEntryState.LOADED] * 2
    await room.say("binary_sensor.two", "on")
    assert not room.state.off_duty


async def test_with_a_sensor_that_stays_both_are_unloaded(room: Bedroom) -> None:
    entries = await _cameras(room, steady=True)
    assert [entry.state for entry in entries] == [ConfigEntryState.NOT_LOADED] * 2
    for name in ("one", "two"):
        room.hass.states.async_set(f"binary_sensor.{name}", "unavailable")
    await room.wait(60)
    # The sensors that rest do not hold up the one that is left.
    assert room.track.sensors == (PIR,) and room.state.health == [] and room.track.away is None
    await room.say(PIR, "on")
    assert not any(state.off_duty for state in room.manager.devices.values())
    await room.wait(1)
    assert [entry.state for entry in entries] == [ConfigEntryState.LOADED] * 2


# ---------------------------------------------------------------------- what is known ahead


def at(hours: float) -> datetime:
    return NOW + timedelta(hours=hours)


def test_at_the_earliest() -> None:
    assert ahead(RULE, NOW, UTC) is None
    found = ahead(RULE, NOW, UTC, earliest=[at(0.4)])
    assert found and found["off_at"] == at(0.4) and found["off_how"] == "earliest" and found["unknown"] == ["room"]
    assert stretches([Device("dev", "TV", RULE)], NOW, at(48), UTC, ([], []), {}, {}) == []


async def test_the_preview(room: Bedroom, connect: Any) -> None:  # noqa: F811
    await room.begin()
    await room.wait(10)
    client = await connect()

    async def ask(rule: dict, **more: Any) -> dict[str, Any] | None:
        await client.send_json_auto_id({"type": "off_duty/preview", "rule": rule, **more})
        return (await client.receive_json())["result"]

    now = datetime.now(UTC)
    found = await ask(RULE, device_id=room.dev)
    assert datetime.fromisoformat(found["off_at"]) == now + timedelta(minutes=20)
    empty = {"room": "bedroom", "sensors": 2, "occupied": False, "entity": None}
    assert found["idle"] == [] and found["rooms"] == [
        {**empty, "empty_since": (now - timedelta(minutes=10)).isoformat()}
    ]
    # For a device without a rule, by what Home Assistant knows.
    assert (await ask(RULE))["rooms"] == found["rooms"]
    room.hass.states.async_set(PIR, "on")
    shown = (await ask(RULE, device_id=room.dev))["rooms"]
    assert shown == [{**empty, "occupied": True, "entity": PIR, "empty_since": None}]
    # Nobody can say anything about a room without sensors.
    assert await ask({**RULE, "room": "cellar"}, device_id=room.dev) is None


async def test_why_not(room: Bedroom) -> None:
    await room.begin()
    await room.wait(10)
    since = room.track.below_since
    said = room.why
    assert said["now"] == {
        "room": "bedroom",
        "sensors": 2,
        "occupied": False,
        "entity": None,
        "empty_since": since.isoformat(),
    }
    assert said["counts_until"] == (since + timedelta(minutes=30)).isoformat() and said["how"] == "answered"
    await room.say(BED, "on")
    assert room.why["now"]["entity"] == BED and room.why["counts_until"] is None
    await room.say(BED, "unavailable")
    assert room.why["now"]["occupied"] is None and room.why["how"] == "stands"


# ---------------------------------------------------------------------- the past


async def test_the_past(house: House, hass: HomeAssistant, connect: Any) -> None:  # noqa: F811
    ar.async_get(hass).async_create("Bedroom")
    for name in ("pir", "bed"):
        sensor(hass, name)
    await add_off_duty(hass, {}, suggestions=False)
    await house.set(house.sensor, "42", 1)
    await house.set(PIR, "off", 1)
    await house.set(BED, "off", 1)
    await house.set(PIR, "on", HOUR)
    await house.set(PIR, "off", 60)
    await house.set(BED, "unavailable", 600)
    await house.set(BED, "off", HOUR)
    # Ten minutes before the gap, and twenty after it.
    await house.set(BED, "on", HOUR)
    await house.set(house.sensor, "43", HOUR)
    client = await connect()
    answer = await _test(client, house.dev, RULE)
    assert answer["success"], answer
    bar = answer["result"]["rule"]
    # How long both were off before the record began nobody knows, so half an hour is not known.
    assert [kind for _, kind in bar] == [UNKNOWN, OFF, ON, OFF, ON]
    assert bar[2][0] - bar[1][0] == pytest.approx(HOUR / 2, abs=5)
    assert bar[4][0] - bar[3][0] == pytest.approx(40 * 60, abs=5)
    # Without sensors the past says nothing.
    er.async_get(hass).async_update_entity(PIR, area_id=None)
    er.async_get(hass).async_update_entity(BED, area_id=None)
    refused = await _test(client, house.dev, RULE)
    assert refused["error"]["code"] == "room_no_sensor"
    assert MAYBE not in {kind for _, kind in bar}


# ---------------------------------------------------------------------- who sees what


async def test_who_sees_what(room: Bedroom) -> None:
    await room.begin()
    await room.wait(30)
    alias = Aliases(room.hass)
    assert redacted_rule({**RULE, "area": "bedroom"}, alias) == {**RULE, "room": "area_1", "area": "area_1"}
    # The name of a room anybody can see in Home Assistant. Which sensors are in it is not told here.
    seen = for_reader({"devices": [{"id": "a", "rule": RULE, "reason": room.state.reason}]})["devices"][0]
    assert seen["rule"] == RULE and seen["reason"] == EMPTY
    assert await why(room.hass, [RULE], None) == "Bedroom is empty"
    assert describe(RULE, {"room:bedroom": "Bedroom"}) == f"Off duty {EMPTY}."
    # Gone: an id says nothing in a sentence.
    assert describe(RULE, {}) == "Off duty its room has been empty for 30 min."


async def test_the_options_flow(hass: HomeAssistant, bedroom: str) -> None:
    await add_fake_entry(hass, ["tv"])
    dev = device_id(hass, "tv")
    sensor(hass, "pir")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def fill(**typed: Any) -> dict[str, Any]:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "room"})
        return await options.async_configure(flow["flow_id"], typed)

    assert (await fill(room="attic", minutes=30))["errors"] == {"room": "room_no_sensor"}
    assert (await fill(room="bedroom", minutes=30))["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == RULE


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("state", ["off", "on", "unavailable", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=state if condition["rule"] == "room" else "on",
                sun_state=None,
                switch_on=False,
                local=NOW,
                now=NOW,
                track=old.PowerTrack(at(-900)),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    mixed = [PLUG_OFF, {"join": "or", "conditions": [RULE, RULE]}]
    for rule in (RULE, {**PLUG_OFF, "join": "or", "second": RULE}, {**RULE, "join": "or", "second": PLUG_OFF}):
        assert answer(rule) is False, rule
    assert answer({"rule": "combined", "join": "or", "conditions": mixed}) is False


def test_the_answer() -> None:
    def says(since: datetime | None, room_name: str = "") -> tuple[bool, str]:
        more = {"entity_state": None, "sun_state": None, "switch_on": False, "local": NOW, "now": NOW}
        return rule_says_off(RULE, **more, track=PowerTrack(since), room_name=room_name)

    assert says(None) == (False, "") == says(at(-0.49))
    assert says(at(-0.5), "Bedroom") == (True, EMPTY)
    # Not in the middle of a sentence either.
    assert combine({**PLUG_OFF, "join": "and", "second": RULE}, [(True, "A"), (True, EMPTY)])[1] == f"A and {EMPTY}"
