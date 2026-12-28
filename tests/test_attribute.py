"""A condition that looks at an attribute of an entity: the chosen source of a receiver, and not only its state."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from enum import Enum
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.past import MAYBE, OFF, ON
from custom_components.off_duty.planned import describe
from custom_components.off_duty.rule_health import renamed
from custom_components.off_duty.rules import (
    PowerTrack,
    attribute_says,
    closed,
    combine,
    conditions,
    last_stands,
    rule_says_off,
    state_among,
    stored,
)
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version
from .test_past import HOUR, House, _test, connect, house, mock_recorder_before_hass, recorder  # noqa: F401

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
RECEIVER = "media_player.receiver"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
SOURCE = {"rule": "attribute", "entity": RECEIVER, "attribute": "source", "state": "Console"}
LOUD = {"rule": "attribute", "entity": RECEIVER, "attribute": "volume_level", "above": 0.5, "minutes": 10.0}
READ = "media_player.receiver (source)"


def turned(condition: dict, **more: Any) -> dict:
    return {"rule": "not", "condition": condition, **more}


# ---------------------------------------------------------------------- what an attribute says


def test_a_value_as_text() -> None:
    class Mode(Enum):
        ECO = "eco"

    for value, said in (
        ("TV", "TV"),
        (" TV ", "TV"),
        (True, "true"),
        (False, "false"),
        (21, "21"),
        (21.0, "21"),
        (21.5, "21.5"),
        (Mode.ECO, "eco"),
        (date(2026, 12, 28), "2026-12-28"),
        (["a", 2, None, {"x": 1}, ["deep"]], ("a", "2")),
        ((), ()),
        (None, "unavailable"),
        ("", "unavailable"),
        ({"a": 1}, "unavailable"),
    ):
        assert attribute_says(value) == said, value


def test_held_against_what_the_rule_waits_for() -> None:
    assert state_among(SOURCE, "console") == "Console"
    assert state_among(SOURCE, ("TV", "CONSOLE")) == "Console"
    assert state_among(SOURCE, ()) is None and state_among(SOURCE, "TV") is None
    (source,) = conditions(SOURCE)
    assert last_stands(source, "unavailable") and last_stands(source, None)
    assert not last_stands(source, ()) and not last_stands(source, "TV")
    (loud,) = conditions(LOUD)
    assert last_stands(loud, ("1",)) and last_stands(loud, "true") and not last_stands(loud, "0.4")


# ---------------------------------------------------------------------- the shape


def test_one_reader_opens_it_wherever_it_is() -> None:
    source, loud = {**SOURCE, "rule": "entity"}, {**LOUD, "rule": "number"}
    assert conditions({**SOURCE, "boot_delay": 5}) == [source]
    assert conditions(turned(LOUD)) == [{**loud, "negate": True}]
    rule = {
        "rule": "combined",
        "join": "and",
        "conditions": [PLUG_OFF, turned(SOURCE), {"join": "or", "conditions": [LOUD, SOURCE]}],
        "wait": 3,
    }
    assert conditions(rule) == [PLUG_OFF, {**source, "negate": True}, loud, source]
    assert stored(rule) == rule
    for shape in (SOURCE, LOUD, {**turned(SOURCE), "boot_delay": 5}):
        assert closed({**conditions(shape)[0], **({"boot_delay": 5} if "boot_delay" in shape else {})}) == shape


@pytest.mark.parametrize("broken", [{"rule": "attribute"}, {**SOURCE, "attribute": ""}, {**SOURCE, "attribute": 5}])
def test_without_an_attribute_it_never_holds(broken: dict) -> None:
    """From edited storage: the device stays on duty, also turned round."""
    for rule in (broken, turned(broken)):
        (condition,) = conditions(rule)
        said = rule_says_off(
            condition,
            entity_state="Console",
            sun_state=None,
            switch_on=False,
            local=NOW,
            now=NOW,
            track=PowerTrack(),
        )
        assert said == (False, "")


def test_the_schema() -> None:
    bare = {"rule": "attribute", "entity": RECEIVER, "attribute": "source"}
    for wrong in (
        bare,
        {**SOURCE, "attribute": " "},
        {**SOURCE, "attribute": "x" * 101},
        {**SOURCE, "states": ["a", "b"]},
        {**SOURCE, "above": 1},
        {**SOURCE, "minutes": 5},
        {**LOUD, "below": 0.1},
        {**LOUD, "states": ["a", "b"]},
        {**SOURCE, "state": "unavailable"},
        # It is written in one way only: 1.0.1 would look at the state.
        {**SOURCE, "rule": "entity"},
        {**LOUD, "rule": "number"},
        turned({**SOURCE, "rule": "entity"}),
        {**PLUG_OFF, "attribute": "source"},
        {**PLUG_OFF, "join": "or", "second": bare},
    ):
        for schema in (RULE_SCHEMA, GROUP_RULE_SCHEMA):
            with pytest.raises(Exception, match=r".+") as raised:
                schema(wrong)
            assert type(raised.value).__name__ in ("MultipleInvalid", "Invalid"), wrong
    several = {**bare, "states": ["Console", "TV"]}
    # Of any entity, also one whose state is no number.
    for right in (SOURCE, LOUD, several, turned(SOURCE), turned(LOUD), {**PLUG_OFF, "join": "and", "second": SOURCE}):
        assert RULE_SCHEMA(right) == right and GROUP_RULE_SCHEMA(right) == right


# ---------------------------------------------------------------------- the manager


async def _watch(hass: HomeAssistant, rule: dict) -> tuple[Any, Any, Any]:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["console"])
    dev = device_id(hass, "console")
    od = await add_off_duty(hass, {dev: {"boot_delay": 0, **rule}})
    return od, od.runtime_data.devices[dev], entry


async def test_the_state_stays_and_the_source_changes(hass: HomeAssistant) -> None:
    """Home Assistant sends an event for that too, and the manager hears it: nothing here asks it to look."""
    hass.states.async_set(RECEIVER, "on", {"source": "Console"})
    _, state, entry = await _watch(hass, turned(SOURCE))
    assert not state.off_duty

    async def choose(state_: str = "on", **attributes: Any) -> None:
        hass.states.async_set(RECEIVER, state_, attributes)
        await hass.async_block_till_done(wait_background_tasks=True)

    with patch("custom_components.off_duty.manager.Debouncer.async_schedule_call", autospec=True) as asked:
        await choose(source="TV")
        assert asked.call_count == 1
    manager = hass.config_entries.async_entries(DOMAIN)[0].runtime_data

    async def look(state_: str = "on", **attributes: Any) -> bool:
        await choose(state_, **attributes)
        await manager.async_evaluate()
        return state.off_duty

    assert await look(source="TV") and entry.state is ConfigEntryState.NOT_LOADED
    assert state.reason == f"Not: {READ} is “Console”"
    # Not there, empty, or no entity to have it: the last answer stands. On either side.
    for nothing in ({}, {"source": None}, {"source": ""}, {"source": "unknown"}):
        assert await look(**nothing), nothing
    assert await look("unavailable", source="Console")
    assert not await look(source="console")
    for nothing in ({}, {"source": None}):
        assert not await look(**nothing), nothing
    # A list: one of them is enough, and an empty one is an answer.
    assert not await look(source=["TV", "Console"])
    assert await look(source=[])


async def test_a_number_waits_its_minutes(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(RECEIVER, "playing", {"volume_level": 0.6, "unit_of_measurement": "dB"})
    od, state, _ = await _watch(hass, LOUD)
    await evaluate(hass, od)
    assert not state.off_duty
    freezer.tick(timedelta(minutes=11))
    # The state is no number, and that does not matter.
    await evaluate(hass, od)
    # The unit of an entity is that of its state.
    assert state.off_duty and state.reason == "media_player.receiver (volume_level) is over 0.5 for 10 min"
    hass.states.async_set(RECEIVER, "playing", {})
    await evaluate(hass, od)
    assert state.off_duty
    hass.states.async_set(RECEIVER, "playing", {"volume_level": 0.5})
    await evaluate(hass, od)
    assert not state.off_duty


async def test_the_text_of_a_long_value_is_not_told(hass: HomeAssistant) -> None:
    text = "Grandma " * 10
    hass.states.async_set(RECEIVER, "on", {"source": text})
    od, state, _ = await _watch(hass, {**SOURCE, "state": text.strip()})
    await evaluate(hass, od)
    assert state.off_duty and state.reason == f"{READ} is …"
    shown = WhyNot(hass, state.device_id).answer(od.runtime_data)["items"][0]["conditions"][0]
    assert shown["now"]["entity"] == READ and len(shown["now"]["state"]) == 50


async def test_why_not(hass: HomeAssistant) -> None:
    hass.states.async_set(RECEIVER, "on", {"source": ["TV", "Radio"]})
    od, state, _ = await _watch(hass, SOURCE)
    await evaluate(hass, od)

    def line() -> dict[str, Any]:
        return WhyNot(hass, state.device_id).answer(od.runtime_data)["items"][0]["conditions"][0]

    assert line()["now"] == {"entity": READ, "state": "TV, Radio"} and line()["how"] == "answered"
    hass.states.async_set(RECEIVER, "off")
    await evaluate(hass, od)
    assert line()["now"] == {"entity": READ, "state": None} and line()["how"] == "stands"
    hass.states.async_set(RECEIVER, "on", {"source": []})
    await evaluate(hass, od)
    assert line()["now"] == {"entity": READ, "state": "[]"} and line()["how"] == "answered"


async def test_missing_for_a_week_is_pointed_out(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(RECEIVER, "on", {"source": "Console"})
    od, state, _ = await _watch(hass, SOURCE)
    await evaluate(hass, od)
    hass.states.async_set(RECEIVER, "on")
    await evaluate(hass, od)
    assert READ in od.runtime_data.unseen_since
    freezer.tick(timedelta(days=6))
    await evaluate(hass, od)
    # A receiver that is off has no source for days, and nothing is wrong.
    assert state.off_duty and not state.health
    freezer.tick(timedelta(days=2))
    await evaluate(hass, od)
    (problem,) = state.health
    assert (problem.key, problem.index, problem.entity, problem.stuck) == ("entity_unavailable", 0, READ, True)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"rule_{state.device_id}")
    assert issue and issue.translation_placeholders["entity"] == READ

    od.runtime_data.entity_renamed(RECEIVER, "media_player.amplifier")
    assert "media_player.amplifier (source)" in od.runtime_data.unseen_since
    od.runtime_data.entity_renamed("media_player.amplifier", RECEIVER)
    hass.states.async_set(RECEIVER, "on", {"source": "TV"})
    await evaluate(hass, od)
    assert not state.off_duty and not state.health and not od.runtime_data.unseen_since


async def test_an_entity_that_is_gone(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(RECEIVER, "on", {"source": "TV"})
    od, state, _ = await _watch(hass, turned(SOURCE))
    await evaluate(hass, od)
    assert state.off_duty
    hass.states.async_remove(RECEIVER)
    await evaluate(hass, od)
    assert state.off_duty
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == "entity_gone"


async def test_its_own_entity_is_refused(hass: HomeAssistant, hass_ws_client: Any) -> None:
    from homeassistant.helpers import entity_registry as er

    od, state, _ = await _watch(hass, PLUG_OFF)
    own = er.async_get(hass).async_get_entity_id("sensor", "fake_tv", "console_power")
    client = await hass_ws_client(hass)

    async def save(rule: dict) -> str | None:
        await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": state.device_id, "rule": rule})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return None if answer["success"] else answer["error"]["code"]

    assert await save(turned({**SOURCE, "entity": own})) == "own_entity"
    assert await save({**SOURCE, "rule": "entity"}) == "invalid_format"
    assert await save({**SOURCE, "state": " Console"}) is None
    assert od.options["devices"][state.device_id] == SOURCE


async def test_the_options_flow(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["console"])
    dev = device_id(hass, "console")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def fill(kind: str, **typed: Any) -> dict[str, Any]:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": kind})
        result = await options.async_configure(flow["flow_id"], typed)
        assert result["type"] is FlowResultType.CREATE_ENTRY
        return od.options["devices"][dev]

    assert await fill("entity", entity=RECEIVER, attribute=" source ", state=["Console"]) == SOURCE
    assert await fill("entity", entity=RECEIVER, attribute="source", state=["Console"], negate=True) == turned(SOURCE)
    assert await fill("entity", entity=RECEIVER, attribute=" ", state=["on"]) == {
        "rule": "entity",
        "entity": RECEIVER,
        "state": "on",
    }
    number = await fill("number", entity="sensor.sun", attribute="height", number_is="over", limit=5, minutes=1)
    assert number == {"rule": "attribute", "entity": "sensor.sun", "attribute": "height", "above": 5.0, "minutes": 1.0}


# ---------------------------------------------------------------------- the past


async def test_the_past(house: House, hass: HomeAssistant, connect: Any) -> None:  # noqa: F811
    await add_off_duty(hass, {}, suggestions=False)

    async def choose(after: float, state: str = "on", **attributes: Any) -> None:
        house.freezer.tick(after)
        hass.states.async_set(RECEIVER, state, attributes)
        await hass.async_block_till_done()

    await house.set(house.sensor, "42", 1)
    await choose(1, source="TV", volume_level=0.2)
    await choose(HOUR, source="Console", volume_level=0.2)
    # Off, so without a source: the last answer stands.
    await choose(HOUR, "off")
    await choose(HOUR, source="TV", volume_level=0.9)
    await choose(HOUR, "unavailable")
    await house.set(house.sensor, "43", HOUR)
    client = await connect()

    async def bar(rule: dict) -> list[int]:
        answer = await _test(client, house.dev, rule)
        assert answer["success"], answer
        return [kind for _, kind in answer["result"]["rule"]]

    assert (await bar(SOURCE))[1:] == [ON, OFF, ON]
    assert (await bar(turned(SOURCE)))[1:] == [OFF, ON, OFF]
    assert (await bar({**LOUD, "minutes": 5.0}))[1:] == [ON, OFF]
    # Never on record, as an attribute Home Assistant leaves out of its history: that cannot be told.
    assert await bar({**SOURCE, "attribute": "entity_picture"}) == [MAYBE]


# ---------------------------------------------------------------------- who sees what


async def test_nobody_is_told_who_should_not_be(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    hass.states.async_set(RECEIVER, "on", {"friendly_name": "Receiver", "source": "Grandma"})
    rule = {**SOURCE, "state": "Grandma"}
    several = {"rule": "attribute", "entity": RECEIVER, "attribute": "source", "states": ["Grandma", "off"]}

    shown = redacted_rule(turned(several, second=rule, join="or"), Aliases(hass))
    assert shown["condition"]["attribute"] == "attribute_1" and shown["condition"]["states"] == ["state_1", "state_2"]
    assert "Grandma" not in str(shown) and "source" not in str(shown)

    reason = f"The sun is down and not: {READ} is “Grandma” and {READ} is “A and B” and sensor.mode is on"
    device = {"id": "a", "rule": turned(several, second=rule, join="or"), "reason": reason}
    seen = for_reader({"devices": [device]})["devices"][0]
    asked = {"rule": "attribute", "entity": RECEIVER, "attribute": "source", "state": ""}
    assert seen["rule"] == {**turned(asked), "second": asked, "join": "or"}
    hidden = f"The sun is down and not: {READ} is … and {READ} is … and sensor.mode is on"
    assert seen["reason"] == hidden
    assert log_for_reader([{"action": "off_duty", "reason": reason}])[0]["reason"] == hidden
    # What the rule asks cannot get around the quotes, nor the name of the attribute around the brackets.
    tricky = {**SOURCE, "attribute": "so(ur)ce", "state": "a” b"}
    says = {"sun_state": None, "switch_on": False, "local": NOW, "now": NOW, "track": PowerTrack()}
    _, said = rule_says_off(conditions(tricky)[0], entity_state="a” b", **says)
    assert said == f"{RECEIVER} (so[ur]ce) is “a b”"
    assert (
        for_reader({"devices": [{"id": "a", "reason": said}]})["devices"][0]["reason"] == f"{RECEIVER} (so[ur]ce) is …"
    )

    # The name of an integration, voice and the calendar are for everybody.
    assert await why(hass, conditions(rule), None) == "Receiver (source)"
    assert await why(hass, conditions(LOUD), None) == "Receiver (volume_level) is over 0.5"
    assert describe({**rule, "join": "and", "second": LOUD}, {}) == (
        f"Off duty {READ} is as asked and media_player.receiver (volume_level) is over 0.5 for 10 min."
    )


def test_a_new_name_is_followed() -> None:
    assert conditions(renamed(turned(SOURCE), RECEIVER, "media_player.new"))[0]["entity"] == "media_player.new"


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("state", ["Console", "0.9", "off", "unavailable", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    """1.0.1 knows no attribute. It must not hold the state of the entity against what the attribute should say."""
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=state if "attribute" in condition or condition["rule"] in ("not", "attribute") else "on",
                sun_state=None,
                switch_on=False,
                local=NOW,
                now=NOW,
                track=old.PowerTrack(),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    mixed = [PLUG_OFF, {"join": "or", "conditions": [turned(LOUD), SOURCE]}]
    for rule in (
        SOURCE,
        LOUD,
        turned(SOURCE),
        {**SOURCE, "join": "or", "second": PLUG_OFF},
        {**PLUG_OFF, "join": "or", "second": LOUD},
        {"rule": "combined", "join": "or", "conditions": mixed},
    ):
        assert answer(rule) is False, rule
    # What the kind of its own is for.
    assert answer({**SOURCE, "rule": "entity"}) is (state == "Console")


def test_in_a_reason_with_others() -> None:
    rule = {**PLUG_OFF, "join": "and", "second": SOURCE}
    _, reason = combine(rule, [(True, "Its plug is off (switch.plug)"), (True, f"{READ} is “Console”")])
    assert reason == f"Its plug is off (switch.plug) and {READ} is “Console”"
