"""The rule health check: a rule whose plug or entity is gone, disabled or unavailable for long is pointed out."""

from __future__ import annotations

import asyncio
import logging
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty.automations import Automations
from custom_components.off_duty.const import DOMAIN, EVENT_CHANGED
from custom_components.off_duty.manager import OffDutyManager
from custom_components.off_duty.renames import WAIT as RENAME_WAIT
from custom_components.off_duty.rule_health import (
    ENTITY_DISABLED,
    ENTITY_GONE,
    ENTITY_UNAVAILABLE,
    GONE_WAIT,
    LONG,
    NO_CONDITION,
    gone_wait,
    inputs,
    renamed,
)
from custom_components.off_duty.rules import stored

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.plug"
PLUG_OFF = {"rule": "plug_off", "entity": PLUG}
ALWAYS = {"rule": "times", "start": "00:00", "end": "00:00"}

# One rule of each kind that reads an entity by its id: the rule, the entity, and a state in which it is fine.
READS = {
    "plug_off": (PLUG_OFF, PLUG, "on"),
    "plug_power": (
        {"rule": "plug_power", "entity": "sensor.plug_power", "watts": 3, "minutes": 2},
        "sensor.plug_power",
        "40",
    ),
    "entity": ({"rule": "entity", "entity": "input_boolean.guests", "state": "off"}, "input_boolean.guests", "on"),
    "number": (
        {"rule": "number", "entity": "sensor.outside", "below": 5, "minutes": 2},
        "sensor.outside",
        "8.4",
    ),
    "idle": ({"rule": "idle", "entity": "sensor.motion", "hours": 1}, "sensor.motion", "on"),
    "sun_down": ({"rule": "sun_down"}, "sun.sun", "above_horizon"),
    "must_stay_on": ({"rule": "must_stay_on", "entity": PLUG}, PLUG, "on"),
}


def _register(hass: HomeAssistant, entity_id: str, **more: Any) -> None:
    """Put an entity in the registry, as one that an integration made."""
    domain, name = entity_id.split(".")
    er.async_get(hass).async_get_or_create(domain, "made_up", name, suggested_object_id=name, **more)


async def _device(hass: HomeAssistant, rule: dict, key: str = "office_printer", **options: Any):
    install_fake(hass)
    entry = await add_fake_entry(hass, [key])
    dev = device_id(hass, key)
    od = await add_off_duty(hass, {dev: rule}, **options)
    await evaluate(hass, od)
    return entry, od, od.runtime_data.devices[dev]


def _health(state: Any) -> list[tuple[str, int, str]]:
    return [(p.key, p.index, p.entity) for p in state.health]


def _issues(hass: HomeAssistant) -> dict[str, ir.IssueEntry]:
    found = ir.async_get(hass).issues
    return {issue_id: issue for (domain, issue_id), issue in found.items() if domain == DOMAIN and "rule_" in issue_id}


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, **time: float) -> None:
    freezer.tick(timedelta(**time))
    await evaluate(hass, od)


async def _gone_long_enough(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any) -> None:
    """Gone only counts once it has lasted: five minutes with the boot delay of these tests."""
    await _later(hass, freezer, od, minutes=5)


async def _renames_written(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The renames of a moment are written together, a little later."""
    freezer.tick(timedelta(seconds=RENAME_WAIT + 0.1))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


# ---------------------------------------------------------------------- every kind, every way


@pytest.mark.parametrize("kind", READS)
async def test_an_entity_that_is_fine_is_not_pointed_out(hass: HomeAssistant, kind: str) -> None:
    rule, entity, fine = READS[kind]
    _register(hass, entity)
    hass.states.async_set(entity, fine)
    _, od, state = await _device(hass, rule)
    assert state.health == [] and state.problem == "" and _issues(hass) == {}
    assert od.runtime_data.snapshot()["devices"][0]["health"] == []


@pytest.mark.parametrize("kind", READS)
async def test_an_entity_that_is_gone(hass: HomeAssistant, freezer: FrozenDateTimeFactory, kind: str) -> None:
    """No state and not in the registry: it will never answer again. Said once that has lasted."""
    rule, entity, _ = READS[kind]
    _, od, state = await _device(hass, rule)
    assert state.health == [] and _issues(hass) == {}
    await _gone_long_enough(hass, freezer, od)
    index = NO_CONDITION if kind == "must_stay_on" else 0
    assert _health(state) == [(ENTITY_GONE, index, entity)]
    shown = od.runtime_data.snapshot()["devices"][0]["health"]
    assert shown == [
        {"key": ENTITY_GONE, "index": index, "entity": entity, "since": None, "stuck": False, "shared": True}
    ]


@pytest.mark.parametrize("kind", READS)
async def test_an_entity_that_is_disabled(hass: HomeAssistant, kind: str) -> None:
    rule, entity, _ = READS[kind]
    _register(hass, entity, disabled_by=er.RegistryEntryDisabler.USER)
    _, _, state = await _device(hass, rule)
    assert [(p.key, p.entity) for p in state.health] == [(ENTITY_DISABLED, entity)]


@pytest.mark.parametrize("kind", READS)
@pytest.mark.parametrize("silent", ["unavailable", "unknown", None])
async def test_unavailable_is_pointed_out_after_a_day_and_not_before(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, kind: str, silent: str | None
) -> None:
    """A plug that drops off the Wi-Fi overnight is no fault of the rule. `None`: its integration is not loaded."""
    rule, entity, fine = READS[kind]
    _register(hass, entity)
    if silent:
        hass.states.async_set(entity, silent)
    _, od, state = await _device(hass, rule)
    began = dt_util.utcnow()
    assert state.health == [] and od.runtime_data.unseen_since == {entity: began}
    await _later(hass, freezer, od, hours=23, minutes=59)
    assert state.health == [] and _issues(hass) == {}
    await _later(hass, freezer, od, minutes=1)
    assert [(p.key, p.entity, p.since) for p in state.health] == [(ENTITY_UNAVAILABLE, entity, began)]
    # Nine days on it still says since when, for "unavailable for 9 days".
    await _later(hass, freezer, od, days=8)
    assert state.health[0].since == began
    hass.states.async_set(entity, fine)
    await evaluate(hass, od)
    assert state.health == [] and od.runtime_data.unseen_since == {} and _issues(hass) == {}


async def test_a_break_starts_the_count_again(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(PLUG, "unavailable")
    _, od, state = await _device(hass, PLUG_OFF)
    await _later(hass, freezer, od, hours=20)
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    hass.states.async_set(PLUG, "unavailable")
    await _later(hass, freezer, od, hours=20)
    assert state.health == []


async def test_a_calendar_and_a_person(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Their own checks say "gone" in their own words, as before. Unavailable for long is said as for a plug."""
    rule = stored(
        {
            "rule": "combined",
            "join": "or",
            "conditions": [
                {"rule": "calendar", "entity": "calendar.rota"},
                {"rule": "away", "person": "person.alex"},
            ],
        }
    )
    _, od, state = await _device(hass, rule)
    assert _health(state) == [("calendar_gone", 0, "calendar.rota"), ("away_gone", 1, "person.alex")]
    assert state.problem == "calendar_gone"
    hass.states.async_set("calendar.rota", "unavailable")
    hass.states.async_set("person.alex", "unknown", {"device_trackers": ["device_tracker.phone"]})
    await evaluate(hass, od)
    assert state.health == []
    await _later(hass, freezer, od, hours=25)
    assert _health(state) == [(ENTITY_UNAVAILABLE, 0, "calendar.rota"), (ENTITY_UNAVAILABLE, 1, "person.alex")]


async def test_rules_that_read_no_entity_have_nothing_to_check(hass: HomeAssistant) -> None:
    for rule in (ALWAYS, {"rule": "dates", "start": "11-01", "end": "03-31"}, {"rule": "manual"}, {"rule": "switch"}):
        assert inputs(rule) == []
    _, _, state = await _device(hass, ALWAYS)
    assert state.health == []


async def test_the_older_problems_are_in_the_same_list(hass: HomeAssistant) -> None:
    """A rule that follows a device that is not watched, and a template with an error: what they meant, they mean."""
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    await add_fake_entry(hass, ["lounge_tv"])
    printer, tv = device_id(hass, "office_printer"), device_id(hass, "lounge_tv")
    od = await add_off_duty(
        hass,
        {
            printer: {"rule": "follows", "device": "not_a_device"},
            tv: {"rule": "template", "template": "{{ no_such_name > 2 }}"},
        },
    )
    await evaluate(hass, od)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert _health(devices[printer]) == [("follow_gone", 0, "")] and devices[printer].problem == "follow_gone"
    assert _health(devices[tv]) == [("template_error", 0, "")] and devices[tv].problem == "template_error"
    assert set(_issues(hass)) == {f"rule_{printer}", f"rule_{tv}"}
    assert _issues(hass)[f"rule_{tv}"].translation_key == "rule_broken"


async def test_what_a_template_reads_is_checked_too(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """A template is never rewritten, so an entity it names that is gone is at least said."""
    hass.states.async_set("input_boolean.house_away", "off")
    _, od, state = await _device(
        hass, {"rule": "template", "template": "{{ is_state('input_boolean.house_away', 'on') }}"}
    )
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert state.health == []
    hass.states.async_remove("input_boolean.house_away")
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    assert state.health == []
    await _gone_long_enough(hass, freezer, od)
    assert _health(state) == [(ENTITY_GONE, 0, "input_boolean.house_away")]


# ---------------------------------------------------------------------- what it does to the rule


async def test_a_plug_that_is_gone_puts_the_device_back_on_duty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Before this, the last answer stood for ever: a device whose plug was deleted stayed unloaded for good."""
    hass.states.async_set(PLUG, "off")
    printer, od, state = await _device(hass, PLUG_OFF)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    await _gone_long_enough(hass, freezer, od)
    assert not state.off_duty and state.problem == ENTITY_GONE
    assert od.runtime_data.log[-1]["action"] == "on_duty"
    assert od.runtime_data.log[-1]["reason"] == "Its rule no longer works"
    await _later(hass, freezer, od, seconds=61)
    await hass.async_block_till_done()
    assert printer.state is ConfigEntryState.LOADED


async def test_a_plug_that_is_disabled_puts_the_device_back_on_duty(hass: HomeAssistant) -> None:
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "off")
    _, od, state = await _device(hass, PLUG_OFF)
    assert state.off_duty
    er.async_get(hass).async_update_entity(PLUG, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == ENTITY_DISABLED


async def test_a_power_plug_that_is_gone_ends_the_wait_and_the_answer(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    rule, entity, _ = READS["plug_power"]
    hass.states.async_set(entity, "1")
    _, od, state = await _device(hass, rule)
    await _later(hass, freezer, od, minutes=3)
    assert state.off_duty
    hass.states.async_remove(entity)
    await evaluate(hass, od)
    assert state.off_duty and state.checks[0].track.below_since is not None
    await _gone_long_enough(hass, freezer, od)
    assert not state.off_duty and state.checks[0].track.below_since is None


@pytest.mark.parametrize("silent", ["unavailable", None])
async def test_unavailable_keeps_the_last_answer_however_long(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, silent: str | None
) -> None:
    """In the registry, so it may come back. Off duty on an old answer for a day is a fault, and said so."""
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "off")
    printer, od, state = await _device(hass, PLUG_OFF)
    assert state.off_duty
    if silent:
        hass.states.async_set(PLUG, silent)
    else:
        hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    assert state.off_duty and state.health == []
    await _later(hass, freezer, od, days=9)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED and state.problem == ""
    assert [(p.key, p.stuck) for p in state.health] == [(ENTITY_UNAVAILABLE, True)]
    # By hand it is off duty whatever the rule says: then the plug holds nothing.
    await od.runtime_data.async_set([state.device_id], None, False)
    assert [(p.key, p.stuck) for p in state.health] == [(ENTITY_UNAVAILABLE, False)]


async def test_on_duty_with_an_unavailable_plug_is_a_warning_only(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "on")
    _, od, state = await _device(hass, PLUG_OFF)
    hass.states.async_set(PLUG, "unavailable")
    await evaluate(hass, od)
    await _later(hass, freezer, od, days=2)
    assert not state.off_duty and [(p.key, p.stuck) for p in state.health] == [(ENTITY_UNAVAILABLE, False)]


async def test_gone_counts_as_not_true_in_a_rule_with_more_conditions(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Joined by "and" the rule ends. Joined by "or" the other condition goes on deciding, and the warning stays."""
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    await add_fake_entry(hass, ["lounge_tv"])
    printer, tv = device_id(hass, "office_printer"), device_id(hass, "lounge_tv")
    hass.states.async_set(PLUG, "off")
    od = await add_off_duty(
        hass,
        {
            printer: {**PLUG_OFF, "join": "and", "second": ALWAYS},
            tv: {**PLUG_OFF, "join": "or", "second": ALWAYS},
        },
    )
    await evaluate(hass, od)
    both, either = od.runtime_data.devices[printer], od.runtime_data.devices[tv]
    assert both.off_duty and either.off_duty
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    await _gone_long_enough(hass, freezer, od)
    assert not both.off_duty and _health(both) == [(ENTITY_GONE, 0, PLUG)]
    assert either.off_duty and either.reason == "Between 00:00 and 00:00"
    # Off duty by its other condition: the plug holds nothing, so this is a warning and no fault.
    assert [(p.key, p.stuck) for p in either.health] == [(ENTITY_GONE, False)]


async def test_nothing_is_judged_while_home_assistant_starts(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Its integration may not have made the plug yet. Since when it was unavailable is kept from before the restart."""
    install_fake(hass)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    began = dt_util.utcnow() - timedelta(days=9)
    saved = {
        "rule": PLUG_OFF,
        "off_duty": True,
        "reason": "Its plug is off (switch.plug)",
        "since": began.isoformat(),
        "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
    }
    data = {"states": {dev: saved}, "inputs": {PLUG: began.isoformat(), "switch.not_read": began.isoformat()}}
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": data}
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    assert state.off_duty and state.health == [] and _issues(hass) == {}
    assert od.runtime_data.unseen_since[PLUG] == began
    # Started, and the plug is in the registry without a state: unavailable for 9 days, not gone.
    _register(hass, PLUG)
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert state.off_duty and [(p.key, p.since, p.stuck) for p in state.health] == [(ENTITY_UNAVAILABLE, began, True)]
    assert od.runtime_data.unseen_since == {PLUG: began}
    # And one that is not in the registry either is gone: on duty.
    er.async_get(hass).async_remove(PLUG)
    await evaluate(hass, od)
    assert state.off_duty
    await _gone_long_enough(hass, freezer, od)
    assert not state.off_duty and _health(state) == [(ENTITY_GONE, 0, PLUG)]
    await _later(hass, freezer, od, seconds=61)
    await hass.async_block_till_done()
    assert printer.state is ConfigEntryState.LOADED


async def test_since_when_survives_a_reload_and_is_written(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "unavailable")
    _, od, state = await _device(hass, PLUG_OFF)
    began = dt_util.utcnow()
    await _later(hass, freezer, od, hours=5)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["inputs"] == {PLUG: began.isoformat()}
    assert od.runtime_data.unseen_since == {PLUG: began}
    await _later(hass, freezer, od, hours=19)
    assert od.runtime_data.devices[state.device_id].health[0].since == began


@pytest.mark.parametrize(
    "inputs_key", [{}, {"inputs": None}, {"inputs": {PLUG: 7, "x": "not a time"}}, {"inputs": ["a"]}]
)
async def test_a_store_from_before_loads(
    hass: HomeAssistant, hass_storage: dict[str, Any], inputs_key: dict[str, Any]
) -> None:
    """No `inputs` key, or something that is not what Off Duty wrote."""
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    hass.states.async_set(PLUG, "on")
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"states": {}, **inputs_key}}
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    assert od.state is ConfigEntryState.LOADED and od.runtime_data.unseen_since == {}


# ---------------------------------------------------------------------- gone for a moment only


def test_how_long_gone_has_to_last() -> None:
    """Five minutes, and never shorter than the boot delay of the device."""
    assert timedelta(minutes=5) == GONE_WAIT
    assert gone_wait(60) == timedelta(minutes=5) and gone_wait(900) == timedelta(minutes=15)


async def test_an_entity_that_is_gone_for_a_moment_changes_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """A template switch in YAML has no registry entry: reloading the YAML takes its state away for a moment.

    The last answer stands, as it did before the rules were checked: no line in the log, no event, no
    Repairs issue, and the integration stays unloaded.
    """
    hass.states.async_set(PLUG, "off")
    printer, od, state = await _device(hass, PLUG_OFF)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED
    lines, since = len(od.runtime_data.log), state.since
    events: list[Any] = []
    hass.bus.async_listen(EVENT_CHANGED, events.append)
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    began = dt_util.utcnow()
    assert od.runtime_data.gone_since == {PLUG: began}
    await _later(hass, freezer, od, minutes=4, seconds=59)
    assert state.off_duty and state.since == since and printer.state is ConfigEntryState.NOT_LOADED
    assert state.health == [] and state.problem == "" and _issues(hass) == {}
    assert len(od.runtime_data.log) == lines and events == []
    assert od.runtime_data.snapshot()["devices"][0]["health"] == []
    # Back: the count is over, and a next time begins at nothing.
    hass.states.async_set(PLUG, "off")
    await evaluate(hass, od)
    assert od.runtime_data.gone_since == {}
    hass.states.async_remove(PLUG)
    await _later(hass, freezer, od, minutes=3)
    await _later(hass, freezer, od, minutes=4, seconds=59)
    assert state.off_duty and state.health == [] and events == []
    # Gone for good: on duty, and said.
    await _later(hass, freezer, od, seconds=1)
    assert not state.off_duty and _health(state) == [(ENTITY_GONE, 0, PLUG)]
    assert od.runtime_data.log[-1]["reason"] == "Its rule no longer works" and len(events) == 1
    assert list(_issues(hass)) == [f"rule_{state.device_id}"]


async def test_an_entity_that_is_deleted_and_made_again_changes_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """MQTT discovery that is cleared and published again deletes the registry entry and makes a new one."""
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "off")
    printer, od, state = await _device(hass, PLUG_OFF)
    lines = len(od.runtime_data.log)
    er.async_get(hass).async_remove(PLUG)
    hass.states.async_remove(PLUG)
    await hass.async_block_till_done()
    await _later(hass, freezer, od, seconds=20)
    assert state.off_duty and state.health == []
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "off")
    await _later(hass, freezer, od, days=1)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED
    assert state.health == [] and len(od.runtime_data.log) == lines and od.runtime_data.gone_since == {}


async def test_gone_waits_at_least_the_boot_delay_of_the_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Back on duty means: set up after the boot delay. An entity that is back before then must cost nothing."""
    hass.states.async_set(PLUG, "off")
    printer, od, state = await _device(hass, {**PLUG_OFF, "boot_delay": 900})
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    await _later(hass, freezer, od, minutes=14, seconds=59)
    assert state.off_duty and state.health == [] and printer.state is ConfigEntryState.NOT_LOADED
    await _later(hass, freezer, od, seconds=1)
    assert not state.off_duty and _health(state) == [(ENTITY_GONE, 0, PLUG)]


async def test_since_when_gone_survives_a_reload_and_moves_with_a_rename(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    """Every change of the options starts Off Duty again: the count must not begin again each time."""
    hass.states.async_set(PLUG, "off")
    _, od, state = await _device(hass, PLUG_OFF)
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    began = dt_util.utcnow()
    await _later(hass, freezer, od, minutes=3)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["gone"] == {PLUG: began.isoformat()}
    assert od.runtime_data.gone_since == {PLUG: began}
    state = od.runtime_data.devices[state.device_id]
    assert state.off_duty and state.health == []
    await _later(hass, freezer, od, minutes=2)
    assert not state.off_duty and _health(state) == [(ENTITY_GONE, 0, PLUG)]
    od.runtime_data.entity_renamed(PLUG, "switch.shed_plug")
    assert od.runtime_data.gone_since == {"switch.shed_plug": began}


@pytest.mark.parametrize("gone_key", [{"gone": None}, {"gone": {PLUG: 7, "x": "not a time"}}, {"gone": ["a"]}])
async def test_a_store_with_something_else_for_gone_loads(
    hass: HomeAssistant, hass_storage: dict[str, Any], gone_key: dict[str, Any]
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    hass.states.async_set(PLUG, "on")
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"states": {}, **gone_key}}
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    assert od.state is ConfigEntryState.LOADED and od.runtime_data.gone_since == {}


async def test_a_stop_of_home_assistant_forgets_what_was_gone_for_a_moment(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """After the start its integration may be slow, and the time Home Assistant was down says nothing.

    One that was gone long enough already was acted on: that one is kept.
    """
    hass.states.async_set(PLUG, "off")
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    await add_fake_entry(hass, ["lounge_tv"])
    printer, tv = device_id(hass, "office_printer"), device_id(hass, "lounge_tv")
    hass.states.async_set("switch.tv_plug", "off")
    od = await add_off_duty(hass, {printer: PLUG_OFF, tv: {"rule": "plug_off", "entity": "switch.tv_plug"}})
    await evaluate(hass, od)
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    began = dt_util.utcnow()
    await _later(hass, freezer, od, minutes=6)
    hass.states.async_remove("switch.tv_plug")
    await _later(hass, freezer, od, minutes=1)
    assert set(od.runtime_data.gone_since) == {PLUG, "switch.tv_plug"}
    od.runtime_data._stop_cb(None)
    assert od.runtime_data.gone_since == {PLUG: began}


# ---------------------------------------------------------------------- what Off Duty unloaded itself


async def test_an_entity_of_an_integration_off_duty_unloaded_is_not_pointed_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The rule of one device reads an entity of another, and Off Duty keeps that one unloaded for days."""
    install_fake(hass)
    tv_entry = await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["office_printer"])
    tv, printer = device_id(hass, "lounge_tv"), device_id(hass, "office_printer")
    of_tv = er.async_entries_for_device(er.async_get(hass), tv)[0].entity_id
    hass.states.async_set(PLUG, "on")
    od = await add_off_duty(hass, {tv: PLUG_OFF, printer: {"rule": "entity", "entity": of_tv, "state": "42"}})
    await evaluate(hass, od)
    manager = od.runtime_data
    state = manager.devices[printer]
    assert state.off_duty and tv_entry.state is ConfigEntryState.LOADED
    # A holiday, or a rule for the season: the TV is unloaded for nine days.
    hass.states.async_set(PLUG, "off")
    await evaluate(hass, od)
    assert tv_entry.state is ConfigEntryState.NOT_LOADED
    await _later(hass, freezer, od, days=9)
    assert state.off_duty, "the last answer stands, as it did"
    assert state.health == [] and _issues(hass) == {} and manager.unseen_since == {}
    # Loaded again, and its entity says nothing: from here it counts, as for any other.
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    await _later(hass, freezer, od, seconds=61)
    await hass.async_block_till_done()
    assert tv_entry.state is ConfigEntryState.LOADED
    hass.states.async_set(of_tv, "unavailable")
    await evaluate(hass, od)
    began = dt_util.utcnow()
    assert manager.unseen_since == {of_tv: began}
    await _later(hass, freezer, od, hours=23)
    assert state.health == []
    await _later(hass, freezer, od, hours=1)
    assert [(p.key, p.entity, p.since, p.stuck) for p in state.health] == [(ENTITY_UNAVAILABLE, of_tv, began, True)]


# ---------------------------------------------------------------------- somebody is working on it


async def test_nothing_is_pointed_out_while_somebody_works_on_a_must_stay_on_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Its plug may be pulled out for the work as well: that is no fault of the rule."""
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "unavailable")
    _, od, state = await _device(hass, {"rule": "must_stay_on", "entity": PLUG})
    await _later(hass, freezer, od, hours=25)
    assert [p.key for p in state.health] == [ENTITY_UNAVAILABLE]
    assert list(_issues(hass)) == [f"rule_{state.device_id}"]
    await od.runtime_data.async_start_maintenance([state.device_id], None)
    await evaluate(hass, od)
    assert state.health == [] and _issues(hass) == {}
    assert od.runtime_data.snapshot()["devices"][0]["health"] == []
    # Gone or disabled is not said either.
    er.async_get(hass).async_update_entity(PLUG, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_remove(PLUG)
    await _later(hass, freezer, od, hours=1)
    assert state.health == [] and _issues(hass) == {}
    await od.runtime_data.async_end_maintenance([state.device_id])
    await evaluate(hass, od)
    assert [p.key for p in state.health] == [ENTITY_DISABLED] and list(_issues(hass)) == [f"rule_{state.device_id}"]


# ---------------------------------------------------------------------- Repairs


async def test_one_repairs_issue_that_clears_itself(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "on", {"friendly_name": "Office plug"})
    _, od, state = await _device(
        hass, {**PLUG_OFF, "join": "or", "second": {"rule": "entity", "entity": "light.x", "state": "off"}}
    )
    dev = state.device_id
    await _gone_long_enough(hass, freezer, od)
    # Two things wrong, one issue: it tells the first.
    issue = _issues(hass)[f"rule_{dev}"]
    assert list(_issues(hass)) == [f"rule_{dev}"]
    assert issue.translation_key == "rule_entity_gone" and issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {"name": "Office Printer", "entity": "light.x"}
    assert not issue.is_fixable
    hass.states.async_set("light.x", "on")
    hass.states.async_set(PLUG, "unavailable", {"friendly_name": "Office plug"})
    await evaluate(hass, od)
    assert _issues(hass) == {}
    began = dt_util.utcnow()
    await _later(hass, freezer, od, hours=30)
    issue = _issues(hass)[f"rule_{dev}"]
    assert issue.translation_key == "rule_entity_unavailable"
    assert issue.translation_placeholders == {
        "name": "Office Printer",
        "entity": "Office plug (switch.plug)",
        "since": dt_util.as_local(began).strftime("%Y-%m-%d %H:%M"),
    }
    er.async_get(hass).async_update_entity(PLUG, disabled_by=er.RegistryEntryDisabler.USER)
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    assert _issues(hass)[f"rule_{dev}"].translation_key == "rule_entity_disabled"
    er.async_get(hass).async_update_entity(PLUG, disabled_by=None)
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    assert _issues(hass) == {}


async def test_an_ignored_issue_stays_ignored_through_a_reload_and_goes_when_off_duty_is_disabled(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
) -> None:
    _, od, state = await _device(hass, PLUG_OFF)
    await _gone_long_enough(hass, freezer, od)
    issue_id = f"rule_{state.device_id}"
    ir.async_ignore_issue(hass, DOMAIN, issue_id, True)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert _issues(hass)[issue_id].dismissed_version is not None
    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert _issues(hass) == {}


async def test_nobody_is_notified(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    sent: list[Any] = []

    async def note(call: Any) -> None:
        sent.append(call)

    hass.services.async_register("notify", "mobile_app_pixel", note)
    _, od, _ = await _device(hass, PLUG_OFF, notify=["notify.mobile_app_pixel"])
    await _gone_long_enough(hass, freezer, od)
    await hass.async_block_till_done()
    assert _issues(hass) and sent == []


# ---------------------------------------------------------------------- a label or a room


async def test_the_rule_of_a_label_is_pointed_out_once(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    install_fake(hass)
    seasonal = lr.async_get(hass).async_create("Seasonal").label_id
    devices = []
    for key in ("lounge_tv", "patio_lights"):
        await add_fake_entry(hass, [key])
        devices.append(device_id(hass, key))
        dr.async_get(hass).async_update_device(devices[-1], labels={seasonal})
    od = await add_off_duty(hass, {}, groups=[{"label": seasonal, **PLUG_OFF}])
    await evaluate(hass, od)
    await _gone_long_enough(hass, freezer, od)
    manager = od.runtime_data
    assert [_health(manager.devices[d]) for d in devices] == [[(ENTITY_GONE, 0, PLUG)]] * 2
    # One issue, for the label, and one place in the panel: the rule itself.
    assert list(_issues(hass)) == [f"rule_label_{seasonal}"]
    assert _issues(hass)[f"rule_label_{seasonal}"].translation_placeholders == {"name": "Seasonal", "entity": PLUG}
    shown = manager.snapshot()
    assert [p["key"] for p in shown["groups"][0]["health"]] == [ENTITY_GONE]
    assert all(p["shared"] for d in shown["devices"] for p in d["health"])
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    assert _issues(hass) == {} and manager.snapshot()["groups"][0]["health"] == []


async def test_a_problem_of_one_member_is_its_own(hass: HomeAssistant) -> None:
    """The rule of the label reads an entity of the very integration Off Duty would unload for this device."""
    install_fake(hass)
    seasonal = lr.async_get(hass).async_create("Seasonal").label_id
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    dr.async_get(hass).async_update_device(tv, labels={seasonal})
    own = er.async_entries_for_device(er.async_get(hass), tv)[0].entity_id
    od = await add_off_duty(hass, {}, groups=[{"label": seasonal, "rule": "entity", "entity": own, "state": "0"}])
    await evaluate(hass, od)
    assert _health(od.runtime_data.devices[tv]) == [("own_entity", 0, own)]
    assert not od.runtime_data.devices[tv].health[0].shared
    assert list(_issues(hass)) == [f"rule_{tv}"] and od.runtime_data.snapshot()["groups"][0]["health"] == []


# ---------------------------------------------------------------------- an entity gets another id


def test_every_place_a_rule_keeps_an_entity_id_is_rewritten() -> None:
    old, new = "switch.office_plug", "switch.printer_plug"
    template = {"rule": "template", "template": "{{ is_state('switch.office_plug', 'off') }}"}
    cases = [
        ({"rule": "plug_off", "entity": old, "boot_delay": 30}, {"rule": "plug_off", "entity": new, "boot_delay": 30}),
        (
            {"rule": "times", "start": "1", "end": "2", "join": "and", "second": {"rule": "entity", "entity": old}},
            {"rule": "times", "start": "1", "end": "2", "join": "and", "second": {"rule": "entity", "entity": new}},
        ),
        (
            {
                "rule": "combined",
                "join": "or",
                "conditions": [
                    {"rule": "plug_power", "entity": old, "watts": 3},
                    {
                        "join": "and",
                        "conditions": [{"rule": "away", "person": old}, {"rule": "calendar", "entity": old}],
                    },
                    template,
                ],
                "automations": ["automation.a", old],
                "wake_switch": old,
            },
            {
                "rule": "combined",
                "join": "or",
                "conditions": [
                    {"rule": "plug_power", "entity": new, "watts": 3},
                    {
                        "join": "and",
                        "conditions": [{"rule": "away", "person": new}, {"rule": "calendar", "entity": new}],
                    },
                    template,
                ],
                "automations": ["automation.a", new],
                "wake_switch": new,
            },
        ),
        (
            {"rule": "must_stay_on", "entity": old, "turn_on": "always", "spare": old},
            {"rule": "must_stay_on", "entity": new, "turn_on": "always", "spare": new},
        ),
        (
            {"label": "seasonal", "rule": "plug_off", "entity": old},
            {"label": "seasonal", "rule": "plug_off", "entity": new},
        ),
        # Nothing of it in there, or only as text: left as it is.
        (template, template),
        ({"rule": "follows", "device": old}, {"rule": "follows", "device": old}),
        ({"rule": "no_answer", "host": old}, {"rule": "no_answer", "host": old}),
    ]
    for before, after in cases:
        copy = repr(before)
        assert renamed(before, old, new) == after
        assert repr(before) == copy, "the rule that was given is not changed"


async def test_a_rename_is_followed_in_one_update(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    old, new = "switch.office_plug", "switch.printer_plug"
    install_fake(hass)
    seasonal = lr.async_get(hass).async_create("Seasonal").label_id
    made = {}
    for key in ("office_printer", "lounge_tv", "freezer", "patio_lights"):
        await add_fake_entry(hass, [key])
        made[key] = device_id(hass, key)
    dr.async_get(hass).async_update_device(made["patio_lights"], labels={seasonal})
    _register(hass, old)
    hass.states.async_set(old, "1")
    hass.states.async_set(PLUG, "on")
    power = {"rule": "plug_power", "entity": old, "watts": 3, "minutes": 2, "automations": ["automation.done"]}
    od = await add_off_duty(
        hass,
        {
            made["office_printer"]: power,
            made["lounge_tv"]: {"rule": "times", "start": "03:00", "end": "03:01", "join": "or", "second": PLUG_OFF},
            made["freezer"]: {"rule": "must_stay_on", "entity": old},
        },
        groups=[{"label": seasonal, "rule": "entity", "entity": old, "state": "0"}],
    )
    await evaluate(hass, od)
    await _later(hass, freezer, od, minutes=3)
    printer = od.runtime_data.devices[made["office_printer"]]
    assert printer.off_duty
    since, held, lines = printer.since, printer.held_since, len(od.runtime_data.log)
    caplog.set_level(logging.INFO, logger="custom_components.off_duty.renames")
    hass.states.async_remove(old)
    with patch.object(
        hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry
    ) as update:
        er.async_get(hass).async_update_entity(old, new_entity_id=new)
        hass.states.async_set(new, "1")
        await hass.async_block_till_done()
        await _renames_written(hass, freezer)
    await evaluate(hass, od)

    assert update.call_count == 1
    options = od.options
    assert options["devices"][made["office_printer"]] == {**power, "entity": new}
    assert options["devices"][made["lounge_tv"]]["second"] == PLUG_OFF, "another plug: not touched"
    assert options["devices"][made["freezer"]] == {"rule": "must_stay_on", "entity": new}
    assert options["groups"] == [{"label": seasonal, "rule": "entity", "entity": new, "state": "0"}]
    assert "Rule updated: switch.office_plug is now switch.printer_plug" in caplog.text
    log = [(line["name"], line["action"], line["reason"]) for line in od.runtime_data.log[lines:]]
    reason = "switch.office_plug is now switch.printer_plug"
    assert log == [
        ("Office Printer", "rule_updated", reason),
        ("Freezer", "rule_updated", reason),
        ("Seasonal", "rule_updated", reason),
    ]
    # Nothing happened to the device: it is off duty as it was, with its wait, and nothing is pointed out.
    printer = od.runtime_data.devices[made["office_printer"]]
    assert printer.off_duty and printer.since == since and printer.held_since == held
    assert printer.reason == "Its plug draws under 3 W for 2 min (switch.printer_plug)"
    assert all(state.health == [] for state in od.runtime_data.devices.values())
    assert _issues(hass) == {}
    assert od.runtime_data.devices[made["patio_lights"]].rule["entity"] == new


async def test_two_renames_in_one_moment_are_one_update(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """A device that is renamed together with its entities: the plug's switch and its power sensor."""
    power = "sensor.plug_power"
    _register(hass, PLUG)
    _register(hass, power)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(power, "0")
    rule = {**PLUG_OFF, "join": "and", "second": {"rule": "plug_power", "entity": power, "watts": 3, "minutes": 2}}
    _, od, state = await _device(hass, rule)
    await _later(hass, freezer, od, minutes=3)
    assert state.off_duty
    dev, since, lines = state.device_id, state.since, len(od.runtime_data.log)
    with patch.object(
        hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry
    ) as update:
        for old, new, value in ((PLUG, "switch.shed_plug", "off"), (power, "sensor.shed_plug_power", "0")):
            hass.states.async_remove(old)
            er.async_get(hass).async_update_entity(old, new_entity_id=new)
            hass.states.async_set(new, value)
        await hass.async_block_till_done()
        # Not written yet, but nothing reads the old ids any more.
        assert update.call_count == 0 and inputs(od.runtime_data.devices[dev].rule) == [
            (0, "switch.shed_plug"),
            (1, "sensor.shed_plug_power"),
        ]
        await evaluate(hass, od)
        assert od.runtime_data.devices[dev].health == []
        await _renames_written(hass, freezer)
    assert update.call_count == 1
    await evaluate(hass, od)
    assert inputs(od.options["devices"][dev]) == [(0, "switch.shed_plug"), (1, "sensor.shed_plug_power")]
    state = od.runtime_data.devices[dev]
    assert state.off_duty and state.since == since and state.health == [] and _issues(hass) == {}
    assert [line["reason"] for line in od.runtime_data.log[lines:]] == [
        "switch.plug is now switch.shed_plug",
        "sensor.plug_power is now sensor.shed_plug_power",
    ]
    assert od.runtime_data.gone_since == {}


async def test_a_rename_while_off_duty_starts_again_is_not_lost(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """The second entity gets its new id while Off Duty reloads for the first: no manager listens then.

    The reload is held half way (the old manager has stopped, the new one is not there yet), so that the
    second rename really arrives in between.
    """
    power = "sensor.plug_power"
    _register(hass, PLUG)
    _register(hass, power)
    hass.states.async_set(PLUG, "off")
    hass.states.async_set(power, "0")
    rule = {**PLUG_OFF, "join": "and", "second": {"rule": "plug_power", "entity": power, "watts": 3, "minutes": 2}}
    printer, od, state = await _device(hass, rule)
    await _later(hass, freezer, od, minutes=3)
    assert state.off_duty
    dev, since = state.device_id, state.since

    stopped, go_on = asyncio.Event(), asyncio.Event()
    stop = OffDutyManager.async_stop

    async def held_stop(self: OffDutyManager, restore: bool) -> None:
        await stop(self, restore)
        stopped.set()
        await go_on.wait()

    with patch.object(OffDutyManager, "async_stop", held_stop):
        hass.states.async_remove(PLUG)
        er.async_get(hass).async_update_entity(PLUG, new_entity_id="switch.shed_plug")
        hass.states.async_set("switch.shed_plug", "off")
        # The moment is over: the first rename is written, and Off Duty starts again for it.
        freezer.tick(timedelta(seconds=RENAME_WAIT + 0.1))
        async_fire_time_changed(hass)
        await asyncio.wait_for(stopped.wait(), 5)
        assert od.state is not ConfigEntryState.LOADED
        hass.states.async_remove(power)
        er.async_get(hass).async_update_entity(power, new_entity_id="sensor.shed_plug_power")
        hass.states.async_set("sensor.shed_plug_power", "0")
        # Its moment is over as well, and Off Duty is still on its way.
        freezer.tick(timedelta(seconds=RENAME_WAIT + 0.1))
        async_fire_time_changed(hass)
        await asyncio.sleep(0)
        go_on.set()
        await hass.async_block_till_done()
    await _renames_written(hass, freezer)
    await evaluate(hass, od)

    assert od.state is ConfigEntryState.LOADED
    assert inputs(od.options["devices"][dev]) == [(0, "switch.shed_plug"), (1, "sensor.shed_plug_power")]
    state = od.runtime_data.devices[dev]
    assert inputs(state.rule) == [(0, "switch.shed_plug"), (1, "sensor.shed_plug_power")]
    await _later(hass, freezer, od, minutes=10)
    assert state.off_duty and state.since == since and printer.state is ConfigEntryState.NOT_LOADED
    assert state.health == [] and _issues(hass) == {} and od.runtime_data.gone_since == {}


async def test_a_rename_of_an_entity_no_rule_uses_changes_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(PLUG, "on")
    _, od, _ = await _device(hass, PLUG_OFF)
    _register(hass, "switch.other")
    with patch.object(
        hass.config_entries, "async_update_entry", wraps=hass.config_entries.async_update_entry
    ) as update:
        er.async_get(hass).async_update_entity("switch.other", new_entity_id="switch.another")
        await hass.async_block_till_done()
        await _renames_written(hass, freezer)
    assert update.call_count == 0 and od.options["devices"] == {next(iter(od.options["devices"])): PLUG_OFF}
    assert "groups" not in od.options


async def test_since_when_moves_along_with_a_rename(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _register(hass, PLUG)
    hass.states.async_set(PLUG, "unavailable")
    _, od, state = await _device(hass, PLUG_OFF)
    began = dt_util.utcnow()
    await _later(hass, freezer, od, hours=30)
    hass.states.async_remove(PLUG)
    er.async_get(hass).async_update_entity(PLUG, new_entity_id="switch.shed_plug")
    hass.states.async_set("switch.shed_plug", "unavailable")
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await _renames_written(hass, freezer)
    await evaluate(hass, od)
    state = od.runtime_data.devices[state.device_id]
    assert [(p.key, p.entity, p.since) for p in state.health] == [(ENTITY_UNAVAILABLE, "switch.shed_plug", began)]


def test_an_automation_that_was_switched_off_is_remembered_under_its_new_id(hass: HomeAssistant) -> None:
    automations = Automations(hass)
    automations.periods = {"dev": {"seen": ["automation.a", "automation.b"], "held": ["automation.a"]}}
    automations.pending = {"automation.c": "dev"}
    assert automations.rename("automation.a", "automation.done")
    assert automations.rename("automation.c", "automation.check")
    assert not automations.rename("automation.zzz", "automation.yyy")
    assert automations.periods == {"dev": {"seen": ["automation.done", "automation.b"], "held": ["automation.done"]}}
    assert automations.pending == {"automation.check": "dev"}


# ---------------------------------------------------------------------- and the rest


async def test_a_rule_that_cannot_work_is_not_also_suggested_as_unused(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(PLUG, "on")
    _, od, state = await _device(hass, PLUG_OFF, suggestions=True)
    await _later(hass, freezer, od, days=74)
    shown = od.runtime_data.snapshot()["devices"][0]
    assert shown["unused"] is not None and shown["health"] == []
    hass.states.async_remove(PLUG)
    await evaluate(hass, od)
    await _gone_long_enough(hass, freezer, od)
    shown = od.runtime_data.snapshot()["devices"][0]
    assert shown["unused"] is None and [p["key"] for p in shown["health"]] == [ENTITY_GONE]


def test_a_day_is_the_limit() -> None:
    assert timedelta(hours=24) == LONG
