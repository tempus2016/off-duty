"""A rule with more than two conditions, in groups joined by "and" or "or"."""

from __future__ import annotations

import itertools
import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.const import MAX_CONDITIONS, MAX_GROUPS, RULE_COMBINED
from custom_components.off_duty.names import why
from custom_components.off_duty.rules import (
    combine,
    conditions,
    follow_order,
    follow_problem,
    followed,
    holding,
    parts,
    stored,
    too_much,
)

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = {"rule": "plug_off", "entity": "switch.plug"}
OTHER = {"rule": "plug_off", "entity": "switch.other"}
MODE = {"rule": "entity", "entity": "sensor.mode", "state": "away"}
NIGHT = {"rule": "times", "start": "23:00", "end": "07:00"}
DATES = {"rule": "dates", "start": "11-01", "end": "03-31"}
POWER = {"rule": "plug_power", "entity": "sensor.watts", "watts": 3, "minutes": 2}
SUN = {"rule": "sun_down"}
SIX = [PLUG, OTHER, MODE, NIGHT, DATES, SUN]


def _group(join: str, *members: dict) -> dict:
    return {"join": join, "conditions": list(members)}


def _combined(join: str, *items: dict, **own: Any) -> dict:
    return {"rule": "combined", "join": join, "conditions": list(items), **own}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# ---------------------------------------------------------------------- the pure checks


def _shapes() -> list[tuple[dict, list]]:
    """Rules of every shape, each with the same thing as nested lists of how many conditions a group has."""
    found: list[tuple[dict, list]] = []
    for top, inner in itertools.product(("and", "or"), repeat=2):
        found += [
            ({**PLUG}, [top, [1]]),
            ({**PLUG, "join": top, "second": MODE}, [top, [1, 1]]),
            (_combined(top, PLUG, MODE, NIGHT), [top, [1, 1, 1]]),
            (_combined(top, PLUG, _group(inner, MODE, NIGHT)), [top, [1, (inner, 2)]]),
            (_combined(top, _group(inner, PLUG, OTHER), MODE), [top, [(inner, 2), 1]]),
            (_combined(top, _group(inner, PLUG, OTHER), _group(inner, MODE, NIGHT)), [top, [(inner, 2), (inner, 2)]]),
            (
                _combined(top, _group(inner, PLUG, OTHER), _group("and", MODE, NIGHT), _group("or", DATES, SUN)),
                [top, [(inner, 2), ("and", 2), ("or", 2)]],
            ),
            (_combined(top, _group(inner, PLUG, OTHER, MODE), NIGHT, DATES, SUN), [top, [(inner, 3), 1, 1, 1]]),
        ]
    return found


def test_the_truth_table_of_every_shape() -> None:
    """Worked out here in another way: with Python's own all and any over the nested lists."""
    checked = 0
    for rule, (top, sizes) in _shapes():
        count = len(conditions(rule))
        assert count == sum(size if isinstance(size, int) else size[1] for size in sizes)
        for offs in itertools.product((False, True), repeat=count):
            left = list(offs)
            said = []
            for size in sizes:
                join, length = ("and", size) if isinstance(size, int) else size
                mine, left = left[:length], left[length:]
                said.append(all(mine) if join == "and" else any(mine))
            wanted = all(said) if top == "and" else any(said)
            off, reason = combine(rule, [(value, f"Reason {index}") for index, value in enumerate(offs)])
            assert off is wanted, (rule, offs)
            assert bool(reason) is wanted
            assert bool(holding(rule, list(offs))) is wanted
            checked += 1
    assert checked > 500


def test_one_and_two_conditions_are_kept_as_ever() -> None:
    one = {**PLUG, "boot_delay": 30}
    two = {**PLUG, "join": "and", "second": MODE, "whole_integration": True}
    # What is in the old shape already is not touched at all.
    assert stored(one) is one and stored(two) is two
    # Sent as a list, it is kept in the old shape too, key for key in the order the panel always sent them.
    assert json.dumps(stored(_combined("or", PLUG, boot_delay=30))) == json.dumps(one)
    assert json.dumps(stored(_combined("and", PLUG, MODE, whole_integration=True))) == json.dumps(two)
    # A group of one is that condition, and one group alone is the whole rule.
    assert stored(_combined("or", _group("and", PLUG))) == PLUG
    assert stored(_combined("or", _group("and", PLUG, MODE))) == {**PLUG, "join": "and", "second": MODE}
    assert stored(_combined("or", _group("and", PLUG), _group("or", MODE))) == {**PLUG, "join": "or", "second": MODE}
    assert stored(_combined("and", _group("or", PLUG, MODE, NIGHT))) == _combined("or", PLUG, MODE, NIGHT)


def test_more_is_kept_as_a_combined_rule() -> None:
    three = _combined("or", PLUG, MODE, NIGHT, boot_delay=5)
    grouped = _combined("or", PLUG, _group("and", NIGHT, MODE))
    for rule in (three, grouped):
        assert stored(rule) == rule
        # Kept and read again, it is the same rule.
        assert parts(stored(rule)) == parts(rule)
    assert stored(_combined("or", PLUG, _group("and", NIGHT), _group("and", MODE, DATES))) == _combined(
        "or", PLUG, NIGHT, _group("and", MODE, DATES)
    )
    assert conditions(grouped) == [PLUG, NIGHT, MODE]
    assert parts(grouped) == ("or", [("and", [PLUG]), ("and", [NIGHT, MODE])])
    # The old shape reads as groups of one.
    assert parts({**PLUG, "join": "and", "second": MODE, "boot_delay": 5}) == (
        "and",
        [("and", [PLUG]), ("and", [MODE])],
    )
    assert parts({**PLUG, "boot_delay": 5, "whole_integration": True}) == ("or", [("and", [PLUG])])


# What Off Duty 0.3.0 does with a rule, copied from its rules.py (`git show v0.3.0:custom_components/off_duty/rules.py`).
# Its manager makes one check for each of `conditions(rule)` and asks `rule_says_off` for each, which answers
# (False, "") for a "rule" it does not know: its last line. So for a combined rule it sees one condition that never
# holds, and leaves the device on duty. It would act on a part of the rule only if it found a "second".
V030_RULES = {"plug_off", "plug_power", "dates", "times", "sun_down", "entity", "switch", "manual", "must_stay_on"}


def _v030_conditions(rule: dict) -> list[dict]:
    second = rule.get("second")
    return [rule, second] if second else [rule]


def _v030_combine(rule: dict, answers: list[tuple[bool, str]]) -> tuple[bool, str]:
    if len(answers) > 1 and rule.get("join") == "and":
        if not all(off for off, _ in answers):
            return False, ""
        first, second = (reason for _, reason in answers)
        return True, f"{first} and {second[:1].lower()}{second[1:]}"
    return next((answer for answer in answers if answer[0]), (False, ""))


def test_an_older_off_duty_leaves_a_combined_rule_on_duty() -> None:
    assert RULE_COMBINED not in V030_RULES
    for rule, _ in _shapes():
        kept = stored(rule)
        if kept.get("rule") != RULE_COMBINED:
            continue
        seen = _v030_conditions(kept)
        assert seen == [kept], "it finds no second condition to act on"
        # The one condition it sees has no entity, no times and no dates it could read by mistake.
        assert not {"entity", "start", "end", "watts", "state"} & set(kept)
        assert _v030_combine(kept, [(False, "")]) == (False, "")


def test_the_limits() -> None:
    assert too_much(_combined("or", *SIX)) is None
    assert too_much(_combined("or", *SIX, POWER)) == f"a rule has {MAX_CONDITIONS} conditions at most"
    assert too_much(_combined("or", _group("and", PLUG, OTHER), _group("and", MODE, NIGHT), DATES, SUN, POWER))
    three = [_group("and", PLUG, OTHER), _group("and", MODE, NIGHT), _group("and", DATES, SUN)]
    assert too_much(_combined("or", *three)) is None
    pairs = [_group("and", PLUG), _group("and", OTHER), _group("and", MODE), _group("and", NIGHT, DATES)]
    assert too_much(_combined("or", *pairs)) is None, "a group of one is no group"
    four = _combined("or", _group("and", PLUG, OTHER), _group("and", MODE, NIGHT), _group("and", DATES), SUN)
    assert too_much(four) is None
    assert MAX_GROUPS == 3 and MAX_CONDITIONS == 6


def test_reasons() -> None:
    def said(rule: dict, *offs: bool) -> str:
        reasons = [
            "Its plug is off (switch.plug)",
            "Sensor.mode is away",
            "Between 23:00 and 07:00",
            "Office PC is off duty",
        ]
        return combine(rule, list(zip(offs, reasons, strict=False)))[1]

    # Two conditions: as it always was.
    assert (
        said({**PLUG, "join": "and", "second": MODE}, True, True)
        == "Its plug is off (switch.plug) and sensor.mode is away"
    )
    assert said({**PLUG, "join": "or", "second": MODE}, True, True) == "Its plug is off (switch.plug)"
    assert said({**PLUG, "join": "or", "second": MODE}, False, True) == "Sensor.mode is away"
    # Joined by "or": the first one that holds. Joined by "and": all of them.
    either = _combined("or", PLUG, MODE, NIGHT)
    assert said(either, False, True, True) == "Sensor.mode is away"
    every = _combined("and", PLUG, MODE, NIGHT)
    assert (
        said(every, True, True, True)
        == "Its plug is off (switch.plug) and sensor.mode is away and between 23:00 and 07:00"
    )
    assert said(every, True, True, False) == ""
    # A group gives its own reasons: the plug is on, so the group is why.
    grouped = _combined("or", PLUG, _group("and", MODE, NIGHT))
    assert said(grouped, False, True, True) == "Sensor.mode is away and between 23:00 and 07:00"
    assert said(grouped, True, True, True) == "Its plug is off (switch.plug)"
    assert said(grouped, False, True, False) == ""
    # A reason that starts with the name of a device keeps its capital, wherever it is.
    follows = {"rule": "follows", "device": "pc"}
    assert said(_combined("and", PLUG, MODE, NIGHT, follows), True, True, True, True) == (
        "Its plug is off (switch.plug) and sensor.mode is away and 2 more"
    )
    assert said(_combined("and", PLUG, _group("or", MODE, NIGHT), follows), True, False, True, True) == (
        "Its plug is off (switch.plug) and between 23:00 and 07:00 and Office PC is off duty"
    )


def test_the_conditions_that_count() -> None:
    grouped = _combined("or", PLUG, _group("and", MODE, NIGHT))
    assert holding(grouped, [True, True, False]) == [PLUG], "half a group says nothing"
    assert holding(grouped, [False, True, True]) == [MODE, NIGHT]
    assert holding(grouped, [False, True, False]) == []
    # Two conditions joined by "or" that both hold are both named, as before.
    assert holding({**PLUG, "join": "or", "second": MODE}, [True, True]) == [PLUG, MODE]
    assert holding(_combined("and", PLUG, _group("or", MODE, NIGHT)), [True, False, True]) == [PLUG, NIGHT]
    assert holding(_combined("and", PLUG, _group("or", MODE, NIGHT)), [False, True, True]) == []


def test_following_is_seen_in_every_condition() -> None:
    def follows(device: str) -> dict:
        return {"rule": "follows", "device": device}

    rule = _combined("or", PLUG, _group("and", NIGHT, follows("pc")), follows("tv"))
    assert followed(rule) == ["pc", "tv"]
    rules = {"pc": PLUG, "tv": PLUG, "lamp": rule, "monitor": _combined("and", MODE, NIGHT, follows("lamp"))}
    # A loop through the third condition of one rule and a group of another.
    assert follow_problem(rules, "fan", "monitor") is None
    assert follow_problem(rules, "pc", "monitor") == "follow_loop", "monitor follows lamp, in a group lamp follows pc"
    assert follow_problem(rules, "tv", "lamp") == "follow_loop"
    order = follow_order(rules)
    assert order.index("lamp") < order.index("monitor") and order.index("tv") < order.index("lamp")


# ---------------------------------------------------------------------- with Home Assistant


async def _tv(hass: HomeAssistant, rule: dict, **options: Any):
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: rule}, **options)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[dev]


async def test_plug_off_or_night_while_away(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The rule of the mockup, row by row: the plug is off, or it is night and the house is in away mode."""
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to("2026-12-22 12:00:00+00:00")
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("sensor.mode", "home")
    rule = _combined("or", PLUG, _group("and", NIGHT, MODE))
    tv, od, state = await _tv(hass, rule)
    binary = "binary_sensor.off_duty_lounge_tv"

    async def at(clock: str, plug: str, mode: str) -> tuple[bool, str]:
        freezer.move_to(f"2026-12-22 {clock}:00+00:00")
        hass.states.async_set("switch.plug", plug)
        hass.states.async_set("sensor.mode", mode)
        await evaluate(hass, od)
        return state.off_duty, state.reason

    assert await at("12:00", "on", "home") == (False, "")
    assert await at("12:00", "on", "away") == (False, "")
    assert await at("23:30", "on", "home") == (False, "")
    assert tv.state is ConfigEntryState.LOADED
    assert await at("23:30", "on", "away") == (True, "Between 23:00 and 07:00 and sensor.mode is away")
    assert tv.state is ConfigEntryState.NOT_LOADED
    attributes = hass.states.get(binary).attributes
    # For whoever reads the binary sensor: what the first condition looks at, as with every rule.
    assert (hass.states.get(binary).state, attributes["rule"]) == ("on", "plug_off")
    assert attributes["reason"] == "Between 23:00 and 07:00 and sensor.mode is away"
    assert await at("23:30", "off", "away") == (True, "Its plug is off (switch.plug)")
    assert await at("12:00", "off", "home") == (True, "Its plug is off (switch.plug)")
    assert await at("12:00", "on", "away") == (False, "")
    # Every entity of every condition is listened to.
    assert {"switch.plug", "sensor.mode"} <= set(od.runtime_data._tracked_entities())


async def test_two_of_the_same_kind_keep_their_own_wait(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Two plugs with a power sensor each, and a third condition: each wait is its own, through a reload."""
    hass.states.async_set("sensor.watts", "1", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.more_watts", "50", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.mode", "home")
    more = {**POWER, "entity": "sensor.more_watts"}
    rule = _combined("and", POWER, more, _group("or", MODE, DATES))
    freezer.move_to("2026-07-01 12:00:00+00:00")
    _tv_entry, od, state = await _tv(hass, rule)
    first = state.checks[0].track.below_since
    assert first is not None and state.checks[1].track.below_since is None
    freezer.tick(60)
    hass.states.async_set("sensor.more_watts", "2", {"unit_of_measurement": "W"})
    await evaluate(hass, od)
    second = state.checks[1].track.below_since
    assert second == first + timedelta(seconds=60)

    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    assert [check.track.below_since for check in state.checks[:2]] == [first, second]
    freezer.tick(65)
    hass.states.async_set("sensor.mode", "away")
    await evaluate(hass, od)
    assert [check.off for check in state.checks] == [True, False, True, False] and not state.off_duty
    freezer.tick(60)
    await evaluate(hass, od)
    assert state.off_duty
    assert state.reason == (
        "Its plug draws under 3 W for 2 min (sensor.watts) and its plug draws under 3 W for 2 min "
        "(sensor.more_watts) and sensor.mode is away"
    )


async def test_the_waits_follow_their_conditions_when_the_rule_changes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A condition is moved, another one is added, a third is changed: only the changed one starts again."""
    hass.states.async_set("sensor.watts", "1", {"unit_of_measurement": "W"})
    hass.states.async_set("sensor.more_watts", "1", {"unit_of_measurement": "W"})
    hass.states.async_set("switch.plug", "on")
    more = {**POWER, "entity": "sensor.more_watts"}
    _tv_entry, od, state = await _tv(hass, {**POWER, "join": "and", "second": more})
    dev = state.device_id
    since = state.checks[0].track.below_since
    assert since is not None
    freezer.tick(60)
    changed = {**more, "minutes": 5}
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {dev: _combined("and", PLUG, _group("or", changed, POWER))}}
    )
    await hass.async_block_till_done()
    state = od.runtime_data.devices[dev]
    started_again = since + timedelta(seconds=60)
    assert [check.track.below_since for check in state.checks] == [None, started_again, since], (
        "the changed one counts from now"
    )


async def test_a_combined_rule_survives_a_restart_with_its_waits(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = _combined("or", PLUG, _group("and", POWER, MODE))
    since = (datetime.now(UTC) - timedelta(seconds=100)).isoformat()
    saved = {
        "rule": rule,
        "off_duty": False,
        "reason": "",
        "since": None,
        "checks": [
            {"off": False, "reason": "", "below_since": None},
            {"off": False, "reason": "", "below_since": since},
            {"off": True, "reason": "sensor.mode is away", "below_since": None},
        ],
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    # While Home Assistant starts, nothing has a state yet: the last answers stand.
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: rule})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    assert [check.off for check in state.checks] == [False, False, True] and not state.off_duty
    hass.states.async_set("sensor.watts", "1", {"unit_of_measurement": "W"})
    hass.states.async_set("switch.plug", "on")
    freezer.tick(25)
    await evaluate(hass, od)
    assert state.off_duty, "100 seconds before the restart and 25 after it"
    assert state.reason == "Its plug draws under 3 W for 2 min (sensor.watts) and sensor.mode is away"
    assert tv.state is ConfigEntryState.LOADED, "nothing is unloaded before Home Assistant has started"
    assert od.runtime_data._data()["states"][dev]["rule"] == rule


async def test_what_an_older_off_duty_stored_for_a_combined_rule_loads(
    hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    """After a downgrade and an update: 0.3.0 kept one answer for the whole rule, where there are three conditions."""
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = _combined("or", PLUG, MODE, NIGHT)
    saved = {"rule": rule, "off_duty": False, "reason": "", "since": None, "checks": [{"off": False, "reason": ""}]}
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    hass.states.async_set("switch.plug", "off")
    od = await add_off_duty(hass, {dev: rule})
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert len(state.checks) == 3 and state.off_duty


async def test_the_reason_in_the_name_stays_short(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.other", "off")
    hass.states.async_set("sensor.mode", "away")
    hass.states.async_set("sensor.watts", "50", {"unit_of_measurement": "W"})
    tv, od, state = await _tv(hass, _combined("and", PLUG, OTHER, MODE), show_reason=True)
    assert state.off_duty
    assert tv.title == "lounge_tv (off duty: its plug is off and 2 more)"
    assert await why(hass, [PLUG, MODE], None) == "its plug is off, mode: away", "two are both named, as before"
    # Only the conditions that count: the group does not hold, the plug does.
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {state.device_id: _combined("or", PLUG, _group("and", MODE, POWER))}}
    )
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert tv.title == "lounge_tv (off duty: its plug is off)"


# ---------------------------------------------------------------------- saving


async def _watched(hass: HomeAssistant, hass_ws_client: Any, rule: dict | None = None):
    install_fake(hass)
    for name in ("switch.plug", "switch.other"):
        hass.states.async_set(name, "on")
    hass.states.async_set("sensor.mode", "home")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: rule} if rule else {})
    return od, dev, await hass_ws_client(hass)


async def test_a_device_set_by_hand_stays_so_when_a_condition_is_added(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    od, dev, client = await _watched(hass, hass_ws_client, {**PLUG, "join": "or", "second": MODE})
    await od.runtime_data.async_set([dev], None, False)
    await hass.async_block_till_done()

    async def save(rule: dict) -> bool:
        assert (await _call(client, "rule/set", device_id=dev, rule=rule))["success"]
        await hass.async_block_till_done()
        return dev in od.runtime_data.overrides

    # A third condition changes the shape the rule is kept in, not what kind of rule it is.
    assert await save(_combined("or", PLUG, MODE, NIGHT))
    assert await save({**PLUG, "join": "or", "second": MODE})
    # Another kind of rule ends it, as ever.
    assert not await save({"rule": "must_stay_on"})


async def test_saving_keeps_the_shape(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od, dev, client = await _watched(hass, hass_ws_client)

    async def save(rule: dict) -> dict:
        assert (await _call(client, "rule/set", device_id=dev, rule=rule))["success"]
        await hass.async_block_till_done()
        return od.options["devices"][dev]

    # One and two conditions are written exactly as they are sent, as before.
    for rule in ({**PLUG, "boot_delay": 30}, {**PLUG, "join": "or", "second": MODE, "boot_delay": 30}):
        assert json.dumps(await save(rule)) == json.dumps(rule)
    # And in that shape however they are sent.
    assert await save(_combined("and", PLUG, MODE)) == {**PLUG, "join": "and", "second": MODE}
    assert await save(_combined("or", _group("and", PLUG))) == PLUG
    # More is kept as it is.
    grouped = _combined("or", PLUG, _group("and", NIGHT, MODE), boot_delay=5, whole_integration=True)
    assert await save(grouped) == grouped
    state = od.runtime_data.devices[dev]
    assert len(state.checks) == 3 and state.rule == grouped
    assert (await _call(client, "subscribe"))["success"]
    snapshot = (await client.receive_json())["event"]
    assert snapshot["devices"][0]["rule"] == grouped


@pytest.mark.parametrize(
    "rule",
    [
        _combined("or", *SIX, POWER),
        _combined(
            "or",
            _group("and", PLUG, OTHER),
            _group("and", MODE, NIGHT),
            _group("and", DATES, SUN),
            _group("and", POWER, PLUG),
        ),
        _combined("or", PLUG, _group("and", MODE, _group("or", NIGHT, DATES))),
        _combined("or"),
        _combined("or", PLUG, _group("and")),
        _combined("xor", PLUG, MODE, NIGHT),
        _combined("or", PLUG, _group("xor", MODE, NIGHT)),
        {"rule": "combined", "join": "or"},
        {"rule": "combined", "conditions": [PLUG, MODE, NIGHT]},
        _combined("or", PLUG, MODE, {"rule": "switch"}),
        _combined("or", PLUG, MODE, {"rule": "manual"}),
        _combined("or", PLUG, MODE, {"rule": "must_stay_on"}),
        _combined("or", PLUG, MODE, {"rule": "combined", "join": "or", "conditions": [NIGHT]}),
        _combined("or", PLUG, MODE, {"rule": "dates", "start": "13-01", "end": "03-31"}),
        _combined("or", PLUG, MODE, NIGHT, second=DATES),
        _combined("or", PLUG, MODE, NIGHT, entity="switch.plug"),
        _combined("or", PLUG, MODE, {"rule": "sun_down", "below": 3, "start_offset": 10}),
        {**PLUG, "conditions": [MODE, NIGHT]},
        {"rule": "switch", "join": "or", "conditions": [MODE, NIGHT]},
    ],
)
async def test_what_is_refused(hass: HomeAssistant, hass_ws_client: Any, rule: dict) -> None:
    od, dev, client = await _watched(hass, hass_ws_client)
    answer = await _call(client, "rule/set", device_id=dev, rule=rule)
    assert answer["error"]["code"] == "invalid_format", answer
    assert od.options["devices"] == {}


async def test_every_condition_is_checked_when_a_rule_is_saved(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od, dev, client = await _watched(hass, hass_ws_client)
    own = er.async_entries_for_device(er.async_get(hass), dev)[0].entity_id
    mine = {"rule": "entity", "entity": own, "state": "42"}

    async def refused(rule: dict) -> str:
        return (await _call(client, "rule/set", device_id=dev, rule=rule))["error"]["code"]

    # Wherever it is: last, or in a group.
    assert await refused(_combined("or", PLUG, MODE, mine)) == "own_entity"
    assert await refused(_combined("or", PLUG, _group("and", NIGHT, mine))) == "own_entity"
    gone = {"rule": "calendar", "entity": "calendar.gone"}
    assert await refused(_combined("or", PLUG, _group("and", NIGHT, gone))) == "calendar_gone"
    assert await refused(_combined("and", PLUG, MODE, {"rule": "no_answer", "host": "1.1.1.1"})) == "host_outside"
    assert await refused(_combined("and", PLUG, MODE, {"rule": "away", "person": "person.nobody"})) == "away_gone"
    assert await refused(_combined("and", PLUG, MODE, {"rule": "template", "template": "{{ nothing_here }}"})) == (
        "template_error"
    )
    assert (
        await refused(_combined("and", PLUG, _group("or", MODE, {"rule": "follows", "device": dev}))) == "follow_self"
    )
    assert (
        await refused(_combined("and", PLUG, _group("or", MODE, {"rule": "follows", "device": "x"}))) == "follow_gone"
    )
    assert od.options["devices"] == {}


async def test_the_whole_rule_is_copied_to_other_devices(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od, dev, client = await _watched(hass, hass_ws_client)
    install_fake(hass, "fake_printer")
    await add_fake_entry(hass, ["printer"], domain="fake_printer")
    printer = device_id(hass, "printer", "fake_printer")
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {printer: {**PLUG, "boot_delay": 90}}})
    await hass.async_block_till_done()
    rule = _combined("or", PLUG, _group("and", NIGHT, MODE), boot_delay=5, whole_integration=True)
    assert (await _call(client, "rule/set", device_id=dev, rule=rule, also=[printer]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == rule
    # Every condition and group; the boot delay stays the printer's own, and the tick is not copied.
    assert od.options["devices"][printer] == _combined("or", PLUG, _group("and", NIGHT, MODE), boot_delay=90)

    # A condition the other device cannot have stops both, and says which device it is about.
    own = er.async_entries_for_device(er.async_get(hass), printer)[0].entity_id
    bad = _combined("or", PLUG, _group("and", NIGHT, {"rule": "entity", "entity": own, "state": "42"}))
    answer = await _call(client, "rule/set", device_id=dev, rule=bad, also=[printer])
    assert answer["error"]["code"] == "own_entity"
    assert answer["error"]["translation_placeholders"] == {"name": "Printer"}
    assert od.options["devices"][dev] == rule


async def test_the_options_flow_does_not_replace_a_rule_with_several_conditions(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["printer"])
    tv, printer = device_id(hass, "lounge_tv"), device_id(hass, "printer")
    three = _combined("or", PLUG, MODE, NIGHT)
    two = {**PLUG, "join": "and", "second": MODE}
    od = await add_off_duty(hass, {tv: three, printer: two})
    options = hass.config_entries.options
    for dev in (tv, printer):
        result = await options.async_init(od.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": dev, "rule": "sun_down"})
        assert (result["type"], result["step_id"]) == (FlowResultType.FORM, "add_device")
        assert result["errors"] == {"device": "several_conditions"}
    assert od.options["devices"] == {tv: three, printer: two}

    # The other parts of the flow leave it as it is.
    result = await options.async_init(od.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    defaults = {"boot_delay": 45, "missing_minutes": 5, "not_back_minutes": 10, "notify": [], "notify_repeat": 0}
    result = await options.async_configure(result["flow_id"], {**defaults, "suggestions": True, "show_reason": False})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await hass.async_block_till_done()
    assert od.options["devices"] == {tv: three, printer: two} and od.options["boot_delay"] == 45
    # A rule with one condition can still be replaced there.
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {tv: three, printer: PLUG}})
    await hass.async_block_till_done()
    result = await options.async_init(od.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": printer, "rule": "sun_down"})
    assert result["step_id"] == "rule"


async def test_the_editor_can_ask_about_every_condition(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od, dev, client = await _watched(hass, hass_ws_client)
    texts = [f"{{{{ is_state('sensor.mode', '{index}') }}}}" for index in range(MAX_CONDITIONS)]
    answer = await _call(client, "device", device_id=dev, templates=texts)
    assert answer["success"] and len(answer["result"]["templates"]) == MAX_CONDITIONS
    assert not (await _call(client, "device", device_id=dev, templates=[*texts, "{{ 1 }}"]))["success"]
