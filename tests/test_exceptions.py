"""Exceptions of a rule: while one of them holds the device is on duty, whatever the rule itself says."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import EXCEPTIONS, RULES, TURNABLE
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.past import MAYBE, OFF, ON
from custom_components.off_duty.planned import IF_NO_EXCEPTION, IF_THE_REST, describe
from custom_components.off_duty.rule_health import inputs, renamed
from custom_components.off_duty.rules import (
    CalendarEvent,
    PowerTrack,
    ahead,
    combine,
    conditions,
    early_of,
    ends_at,
    everything,
    exception_holds,
    exceptions,
    followed,
    holding,
    not_known_ahead,
    parts,
    rule_says_off,
    stored,
    wait_of,
    windows,
)
from custom_components.off_duty.transfer import _has_template, _here, _too_long
from custom_components.off_duty.unused import DATES_DAYS, days_needed, judged, only_plug
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_calendar import ROTA, _printer, remove_the_calendars, settle  # noqa: F401 - removes the calendars
from .test_is_not import _version
from .test_past import HOUR, House, _test, connect, house, mock_recorder_before_hass, recorder  # noqa: F401
from .test_planned import at, plan, spans

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
ZONE = ZoneInfo("Europe/Amsterdam")
MODE = "input_select.house_mode"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
NIGHT = {"rule": "times", "start": "23:00", "end": "07:00"}
MIDNIGHT = {"rule": "times", "start": "01:00", "end": "03:00"}
GUEST = {"rule": "entity", "entity": MODE, "state": "Guest"}
DRAWS = {"rule": "number", "entity": "sensor.draw", "above": 40.0, "minutes": 0.0}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}
SOURCE = {"rule": "attribute", "entity": "media_player.receiver", "attribute": "source", "state": "Console"}


def turned(condition: dict, **more: Any) -> dict:
    return {"rule": "not", "condition": condition, **more}


def but(rule: dict, *unless: dict, **own: Any) -> dict:
    """The rule with these exceptions, as it is kept."""
    return {"rule": "unless", "condition": rule, "unless": list(unless), **own}


# ---------------------------------------------------------------------- the shape


def test_the_rule_and_its_exceptions_are_never_mixed_up() -> None:
    rule = but({**PLUG_OFF, "join": "or", "second": NIGHT}, GUEST, turned(DRAWS), NIGHT, wait=5, boot_delay=30)
    assert conditions(rule) == [PLUG_OFF, NIGHT]
    assert parts(rule) == parts(rule["condition"])
    assert exceptions(rule) == [GUEST, {**DRAWS, "negate": True}, NIGHT]
    # What is worked out: for each exception, that it does not hold.
    assert everything(rule) == [PLUG_OFF, NIGHT, {**GUEST, "negate": True}, DRAWS, {**NIGHT, "on_duty": True}]
    assert wait_of(rule) == timedelta(minutes=5)
    assert stored(rule) == rule
    combined = {"rule": "combined", "join": "and", "conditions": [PLUG_OFF, NIGHT, {"join": "or", "conditions": [GUEST, DRAWS]}]}  # fmt: skip
    assert stored(but(combined, SOURCE)) == but(combined, SOURCE)
    # A rule without exceptions is what it always was.
    for plain in (PLUG_OFF, combined, {"rule": "manual"}):
        assert everything(plain) == conditions(plain) and exceptions(plain) == []


def test_times_the_other_way_round_and_back() -> None:
    in_use = {**NIGHT, "on_duty": True}
    assert everything(but(PLUG_OFF, in_use))[1] == NIGHT
    assert everything(but(PLUG_OFF, turned(GUEST)))[1] == GUEST


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "unless"},
        {"rule": "unless", "condition": None, "unless": [GUEST]},
        {"rule": "unless", "condition": but(PLUG_OFF, GUEST), "unless": [GUEST]},
        but(PLUG_OFF, {"rule": "plug_power", "entity": "sensor.power", "watts": 5}),
        but(PLUG_OFF, {}),
    ],
)
def test_what_storage_can_hold_and_a_form_cannot_make(rule: dict) -> None:
    """Edited by hand: nothing breaks, and the device stays on duty."""
    said = [
        rule_says_off(
            condition,
            entity_state="off" if condition.get("entity") == "switch.plug" else "0",
            sun_state=None,
            switch_on=True,
            local=NOW,
            now=NOW,
            track=PowerTrack(),
        )
        for condition in everything(rule)
    ]
    assert combine(rule, said)[0] is False


def test_an_answer_for_each_or_none_at_all() -> None:
    """Who still goes through `conditions` alone is told so, instead of leaving the exceptions out."""
    rule = but(PLUG_OFF, GUEST)
    plug, fine = (True, "Its plug is off"), (True, "Not: guests")
    assert combine(rule, [plug, fine]) == (True, "Its plug is off")
    assert combine(rule, [plug, (False, "")]) == (False, "")
    assert combine(rule, [(False, ""), fine]) == (False, "")
    for wrong in ([plug], [plug, fine, fine]):
        with pytest.raises(ValueError, match="an answer for each"):
            combine(rule, wrong)
    assert exception_holds(rule, [True, False]) and not exception_holds(rule, [False, True])
    assert not exception_holds(PLUG_OFF, [False])
    # An exception is never why a device is off duty, and while one holds nothing is.
    assert holding(rule, [True, True]) == [PLUG_OFF] and holding(rule, [True, False]) == []
    either = but({**PLUG_OFF, "join": "or", "second": NIGHT}, GUEST)
    assert combine(either, [(True, "a"), (True, "b"), (False, "")]) == (False, "")


def test_the_schema() -> None:
    for schema in (RULE_SCHEMA, GROUP_RULE_SCHEMA):
        for right in (
            but(PLUG_OFF, GUEST),
            but(NIGHT, DRAWS, WINTER, {**NIGHT, "start": "01:00", "on_duty": True}),
            but({**PLUG_OFF, "join": "and", "second": SOURCE}, SOURCE, turned(SOURCE), {"rule": "away"}),
            but({"rule": "combined", "join": "and", "conditions": [PLUG_OFF, NIGHT, GUEST]}, turned(DRAWS), wait=5),
        ):
            assert schema(right) == right
        for wrong in (
            {"rule": "unless"},
            {"rule": "unless", "condition": PLUG_OFF},
            {"rule": "unless", "unless": [GUEST]},
            but(PLUG_OFF),
            but(PLUG_OFF, GUEST, GUEST, GUEST, GUEST),
            # Not a second way to write it: 1.0.1 would unload during the exception.
            {**PLUG_OFF, "unless": [GUEST]},
            but(but(PLUG_OFF, GUEST), GUEST),
            but({**PLUG_OFF, "wait": 5}, GUEST),
            but({"rule": "manual"}, GUEST),
            but({"rule": "switch"}, GUEST),
            but({"rule": "must_stay_on"}, GUEST),
            but(PLUG_OFF, PLUG_OFF),
            but(PLUG_OFF, {"rule": "no_answer", "host": "tv.lan", "minutes": 3}),
            but(PLUG_OFF, but(PLUG_OFF, GUEST)),
            but(PLUG_OFF, {**GUEST, "negate": True}),
            but(PLUG_OFF, {**GUEST, "join": "or", "second": NIGHT}),
            but(PLUG_OFF, {"rule": "combined", "join": "or", "conditions": [GUEST]}),
            but(PLUG_OFF, {"rule": "entity", "entity": MODE}),
            but(PLUG_OFF, {**DRAWS, "below": 5}),
            but(PLUG_OFF, {"rule": "sun_down", "below": 3, "start_offset": 5}),
        ):
            with pytest.raises(Exception, match=r".+") as raised:
                schema(wrong)
            assert type(raised.value).__name__ in ("MultipleInvalid", "Invalid"), wrong
    # What can be an exception was decided for each kind.
    never = {"plug_off", "plug_power", "no_answer", "idle", "room", "gone", "switch", "manual", "must_stay_on"}
    assert set(RULES) - EXCEPTIONS == never
    assert EXCEPTIONS - TURNABLE == {"times"}


# ---------------------------------------------------------------------- the order of what decides


async def _watch(hass: HomeAssistant, rule: dict, **options: Any) -> tuple[Any, Any, Any]:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["console"])
    dev = device_id(hass, "console")
    od = await add_off_duty(hass, {dev: {"boot_delay": 0, **rule}}, **options)
    return od, od.runtime_data.devices[dev], entry


async def _set(hass: HomeAssistant, od: Any, entity: str, state: str | None) -> None:
    if state is None:
        hass.states.async_remove(entity)
    else:
        hass.states.async_set(entity, state)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)


async def test_an_exception_goes_before_the_rule(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    od, state, entry = await _watch(hass, but(PLUG_OFF, GUEST))
    await evaluate(hass, od)
    assert state.off_duty and entry.state is ConfigEntryState.NOT_LOADED
    # Only the rule itself is the reason.
    assert state.reason == "Its plug is off (switch.plug)"

    await _set(hass, od, MODE, "Guest")
    await evaluate(hass, od)
    assert not state.off_duty and entry.state is ConfigEntryState.LOADED

    def why_on() -> str:
        return [line["reason"] for line in od.runtime_data.log if line["action"] == "on_duty"][-1]

    assert why_on() == "An exception of its rule holds"
    await _set(hass, od, MODE, "Home")
    assert state.off_duty
    # And when the rule ends by itself, that is what is said.
    await _set(hass, od, "switch.plug", "on")
    assert not state.off_duty
    assert why_on() == "Rule no longer applies"


async def test_one_of_them_is_enough(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    hass.states.async_set("sensor.draw", "10")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST, DRAWS))
    await evaluate(hass, od)
    assert state.off_duty
    await _set(hass, od, "sensor.draw", "41")
    assert not state.off_duty
    await _set(hass, od, MODE, "Guest")
    await _set(hass, od, "sensor.draw", "10")
    assert not state.off_duty
    await _set(hass, od, MODE, "Home")
    assert state.off_duty


async def test_not_before_what_somebody_set(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Guest")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST, wait=10))
    manager = od.runtime_data
    await evaluate(hass, od)
    assert not state.off_duty and state.waiting_until is None
    # By hand, and at once.
    await manager.async_set([state.device_id], None, False)
    await hass.async_block_till_done()
    assert state.off_duty
    # A wake goes before that.
    await manager.async_wake([state.device_id])
    await hass.async_block_till_done()
    assert not state.off_duty
    await evaluate(hass, od)
    assert not state.off_duty

    await manager.async_start_holiday([state.device_id], None)
    await hass.async_block_till_done()
    assert state.off_duty and state.reason.startswith("On holiday")
    await manager.async_end_holiday()
    await hass.async_block_till_done()
    # The exception holds again, now that nothing is set.
    await evaluate(hass, od)
    assert not state.off_duty

    # The wait of the rule begins when the exception ends.
    await _set(hass, od, MODE, "Home")
    assert not state.off_duty and state.waiting_until
    freezer.tick(timedelta(minutes=9))
    await evaluate(hass, od)
    assert not state.off_duty
    freezer.tick(timedelta(minutes=2))
    await evaluate(hass, od)
    assert state.off_duty


async def test_back_on_duty_is_as_ever(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """It gets its boot delay. How long it took to start says nothing: it may have been on for hours."""
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    od, state, entry = await _watch(hass, but(PLUG_OFF, GUEST, boot_delay=60))
    await evaluate(hass, od)
    assert state.off_duty
    await _set(hass, od, MODE, "Guest")
    assert not state.off_duty and entry.state is ConfigEntryState.NOT_LOADED
    assert state.boot_from is None
    freezer.tick(timedelta(seconds=61))
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.LOADED


async def test_a_limit_waits_its_minutes(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """The minutes of an exception are how long it has to hold before it counts. Its end counts at once."""
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("sensor.draw", "10")
    od, state, _ = await _watch(hass, but(PLUG_OFF, {**DRAWS, "minutes": 5}))
    await evaluate(hass, od)
    assert state.off_duty
    await _set(hass, od, "sensor.draw", "80")
    assert state.off_duty
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert not state.off_duty
    await _set(hass, od, "sensor.draw", "10")
    assert state.off_duty


# ---------------------------------------------------------------------- an exception that says nothing


async def test_the_last_answer_stands(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST))
    await evaluate(hass, od)
    for nothing in ("unavailable", "unknown"):
        await _set(hass, od, MODE, nothing)
        assert state.off_duty, nothing
    await _set(hass, od, MODE, "Guest")
    for nothing in ("unavailable", "unknown"):
        await _set(hass, od, MODE, nothing)
        assert not state.off_duty, nothing


async def test_never_known_leaves_it_on_duty(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "unavailable")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST))
    await evaluate(hass, od)
    assert not state.off_duty
    await _set(hass, od, MODE, "Home")
    assert state.off_duty


async def test_the_answer_survives_a_reload_and_another_exception(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Guest")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST))
    await evaluate(hass, od)
    hass.states.async_set(MODE, "unavailable")
    # Moved to the second place, and with the plug as one of two conditions.
    rule = but({**PLUG_OFF, "join": "or", "second": MIDNIGHT}, DRAWS, GUEST, boot_delay=0)
    hass.states.async_set("sensor.draw", "10")
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: rule}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    state = od.runtime_data.devices[state.device_id]
    assert not state.off_duty and [check.off for check in state.checks][2:] == [True, False]


async def test_an_entity_that_is_gone(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Nobody can say whether the exception holds, so the device is on duty, and that is pointed out."""
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST))
    await evaluate(hass, od)
    await _set(hass, od, MODE, None)
    assert state.off_duty
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == "entity_gone"
    (problem,) = state.health
    assert (problem.index, problem.entity) == (1, MODE)
    assert [line["reason"] for line in od.runtime_data.log if line["action"] == "on_duty"] == [
        "Its rule no longer works"
    ]


async def test_unavailable_for_long_is_not_why_it_is_off_duty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST))
    await evaluate(hass, od)
    await _set(hass, od, MODE, "unavailable")
    freezer.tick(timedelta(days=8))
    await evaluate(hass, od)
    (problem,) = state.health
    assert state.off_duty and (problem.key, problem.index, problem.stuck) == ("entity_unavailable", 1, False)


async def test_a_device_as_an_exception(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """Never while the TV is off duty: the TV is evaluated first, and two that wait for each other are refused."""
    install_fake(hass)
    await add_fake_entry(hass, ["tv"])
    await add_fake_entry(hass, ["speakers"])
    tv, speakers = device_id(hass, "tv"), device_id(hass, "speakers")
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    follows = {"rule": "follows", "device": tv}
    od = await add_off_duty(hass, {speakers: but(PLUG_OFF, follows, boot_delay=0), tv: {**GUEST, "boot_delay": 0}})
    await evaluate(hass, od)
    state = od.runtime_data.devices[speakers]
    assert followed(state.rule) == [tv]
    assert state.off_duty
    await _set(hass, od, MODE, "Guest")
    assert od.runtime_data.devices[tv].off_duty and not state.off_duty

    client = await hass_ws_client(hass)

    async def error(rule: dict) -> str | None:
        await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": tv, "rule": rule})
        answer = await client.receive_json()
        return None if answer["success"] else answer["error"]["code"]

    assert await error(but(GUEST, {"rule": "follows", "device": speakers})) == "follow_loop"
    assert await error(but(GUEST, {"rule": "follows", "device": tv})) == "follow_self"
    assert await error(but(GUEST, {"rule": "template", "template": "{{ nonsense("})) == "template_error"


async def test_its_own_entity_is_refused(hass: HomeAssistant, hass_ws_client: Any) -> None:
    from homeassistant.helpers import entity_registry as er

    od, state, _ = await _watch(hass, PLUG_OFF)
    own = er.async_get(hass).async_get_entity_id("sensor", "fake_tv", "console_power")
    client = await hass_ws_client(hass)
    for exception in ({**DRAWS, "entity": own}, turned({**GUEST, "entity": own})):
        rule = but(PLUG_OFF, exception)
        await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": state.device_id, "rule": rule})
        assert (await client.receive_json())["error"]["code"] == "own_entity"
    assert od.options["devices"][state.device_id]["rule"] == "plug_off"


async def test_a_template_as_an_exception(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    template = {"rule": "template", "template": "{{ is_state('input_select.house_mode', 'Guest') }}"}
    od, state, _ = await _watch(hass, but(PLUG_OFF, template))
    await evaluate(hass, od)
    assert state.off_duty and MODE in od.runtime_data._read_by(state.device_id)
    await _set(hass, od, MODE, "Guest")
    assert not state.off_duty
    assert _has_template(but(PLUG_OFF, template)) and not _has_template(but(PLUG_OFF, GUEST))


async def test_an_event_as_an_exception(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    from homeassistant.util import dt as dt_util

    hass.states.async_set("switch.plug", "off")
    rota, _, od, state = await _printer(
        hass, but(PLUG_OFF, {"rule": "calendar", "entity": ROTA, "word": "home"}, boot_delay=0)
    )
    await settle(hass, od)
    assert state.off_duty
    now = dt_util.now()
    rota.add("Working from home", now - timedelta(hours=1), now + timedelta(hours=1))
    rota.add("Dentist", now + timedelta(hours=1), now + timedelta(hours=2))
    await settle(hass, od)
    assert not state.off_duty
    freezer.tick(timedelta(hours=1, minutes=1))
    await settle(hass, od)
    assert state.off_duty


async def test_a_rule_of_a_label(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["console"])
    dev = device_id(hass, "console")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(dev, labels={label})
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Home")
    od = await add_off_duty(hass, {}, groups=[{"label": label, **but(PLUG_OFF, GUEST)}])
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].off_duty
    await _set(hass, od, MODE, "Guest")
    assert not od.runtime_data.devices[dev].off_duty


# ---------------------------------------------------------------------- why not


async def test_why_not_tells_them_apart(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set(MODE, "Guest")
    od, state, _ = await _watch(hass, but(PLUG_OFF, GUEST, {**MIDNIGHT, "on_duty": True}))
    await evaluate(hass, od)
    answer = WhyNot(hass, state.device_id).answer(od.runtime_data)
    (item,) = answer["items"]
    (plug,) = item["conditions"]
    guest, times = answer["unless"]
    # As they are written: this one holds, and that is why it is on duty.
    assert (plug["off"], guest["off"], answer["holds"]) == (True, True, False)
    assert guest["rule"] == GUEST and guest["now"] == {"entity": MODE, "state": "Guest"}
    assert times["rule"] == {**MIDNIGHT, "on_duty": True} and times["next"]["at"]
    # The rule itself asks for nothing more.
    assert answer["needs"] is None
    await _set(hass, od, MODE, "Home")
    assert WhyNot(hass, state.device_id).answer(od.runtime_data)["unless"][0]["off"] is False


async def test_without_exceptions_there_is_an_empty_list(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    od, state, _ = await _watch(hass, PLUG_OFF)
    assert WhyNot(hass, state.device_id).answer(od.runtime_data)["unless"] == []


# ---------------------------------------------------------------------- ahead, the calendar and the timeline


def test_the_next_moment() -> None:
    now = at("2026-12-28 12:00").astimezone(UTC)
    found = ahead(but(NIGHT, MIDNIGHT), now, ZONE)
    assert found["off_at"] == at("2026-12-28 23:00") and found["on_at"] == at("2026-12-29 01:00")
    assert found["off_how"] == "exact" and found["unknown"] == []
    # During the exception, the next moment is its end.
    found = ahead(but(NIGHT, MIDNIGHT), at("2026-12-29 02:00").astimezone(UTC), ZONE)
    assert found["off_at"] == at("2026-12-29 03:00") and found["on_at"] == at("2026-12-29 07:00")
    # One that nobody knows ahead: off duty then at the earliest, if no exception holds.
    found = ahead(but(NIGHT, GUEST), now, ZONE)
    assert found["unknown"] == ["unless"] and found["off_how"] == "earliest"
    # Only the exception is known ahead: there is still something to say.
    assert ahead(but(PLUG_OFF, NIGHT), now, ZONE)["unknown"] == ["plug_off"]
    assert ahead(but(PLUG_OFF, GUEST), now, ZONE) is None


def test_between_two_moments() -> None:
    start, end = at("2026-12-28 12:00"), at("2026-12-29 12:00")
    found, only_if = windows(but(NIGHT, MIDNIGHT), start, end, ZONE)
    assert found == [
        (at("2026-12-28 23:00"), at("2026-12-29 01:00")),
        (at("2026-12-29 03:00"), at("2026-12-29 07:00")),
    ]
    assert only_if is False
    assert windows(but(NIGHT, GUEST), start, end, ZONE)[1] is True
    # As things are now.
    assert windows(but(NIGHT, GUEST), start, end, ZONE, answers=[False, False])[0] == []
    assert len(windows(but(NIGHT, GUEST), start, end, ZONE, answers=[False, True])[0]) == 1
    assert not_known_ahead(but(NIGHT, GUEST, MIDNIGHT), ZONE) == [{**GUEST, "negate": True}]


def test_the_end_that_starts_a_device_early() -> None:
    """An exception that begins ends the time off duty as well."""
    now = at("2026-12-29 00:30")
    rule = but(NIGHT, MIDNIGHT, start_early=5)
    assert ends_at(rule, now, now + timedelta(hours=9), ZONE, [True, True]) == at("2026-12-29 01:00")
    assert early_of(rule) == timedelta(minutes=5)
    assert early_of(but(PLUG_OFF, MIDNIGHT, start_early=5)) == timedelta(minutes=5)
    assert RULE_SCHEMA(but(PLUG_OFF, MIDNIGHT, start_early=5))["start_early"] == 5
    assert "start_early" not in RULE_SCHEMA(but(PLUG_OFF, GUEST, start_early=5))
    events = {"calendar.work": [CalendarEvent(at("2026-12-29 02:00"), at("2026-12-29 04:00"), "Early shift")]}
    shift = but(NIGHT, {"rule": "calendar", "entity": "calendar.work"})
    until = now + timedelta(hours=9)
    assert ends_at(shift, now, until, ZONE, [True, True], planned=events) == at("2026-12-29 02:00")


def test_what_is_planned() -> None:
    days = ("2026-12-28 12:00", "2026-12-29 12:00")
    found = plan(but(NIGHT, MIDNIGHT), *days)
    assert spans(found) == [("2026-12-28T23:00", "2026-12-29T01:00"), ("2026-12-29T03:00", "2026-12-29T07:00")]
    assert found[0].summary == "Desk monitor"
    (night,) = plan(but(NIGHT, GUEST), *days)
    assert night.summary.endswith(IF_NO_EXCEPTION)
    # Both are not known: the rest of its rule.
    (night,) = plan(but({**NIGHT, "join": "and", "second": GUEST}, DRAWS), *days)
    assert night.summary.endswith(IF_THE_REST)
    # Whole days stay whole days when the exceptions are dates too.
    (december,) = plan(
        but(WINTER, {"rule": "dates", "start": "12-24", "end": "01-02"}), "2026-12-20 00:00", "2026-12-23 00:00"
    )
    assert december.all_day
    words = describe(but(NIGHT, GUEST, MIDNIGHT, wait=5), {})
    assert " Not while " in words and ", or " in words and words.endswith("After a wait of 5 min.")


# ---------------------------------------------------------------------- the past


async def test_the_past(house: House, hass: HomeAssistant, connect: Any) -> None:  # noqa: F811
    await add_off_duty(hass, {}, suggestions=False)
    await house.set(house.sensor, "42", 1)
    await house.set("switch.plug", "off", 1)
    await house.set(MODE, "Home", 1)
    await house.set(MODE, "Guest", HOUR)
    await house.set(MODE, "unavailable", HOUR)
    await house.set(MODE, "Home", HOUR)
    await house.set("switch.plug", "on", HOUR)
    await house.set(house.sensor, "43", HOUR)
    client = await connect()

    async def told(rule: dict) -> dict[str, Any]:
        answer = await _test(client, house.dev, rule)
        assert answer["success"], answer
        return answer["result"]

    found = await told(but(PLUG_OFF, GUEST))
    assert [kind for _, kind in found["rule"]][1:] == [OFF, ON, OFF, ON]
    # An exception the past does not know is said, and the hours it could have changed are not certain.
    follows = {"rule": "template", "template": "{{ true }}"}
    found = await told(but(PLUG_OFF, follows))
    assert found["not_told"] == ["template"]
    assert MAYBE in [kind for _, kind in found["rule"]] and OFF not in [kind for _, kind in found["rule"]]
    # Other times are not worked out for a rule with an exception.
    assert not (await told(but(NIGHT, GUEST))).get("better")


# ---------------------------------------------------------------------- everything else that goes through a rule


def test_what_goes_through_a_rule_by_itself() -> None:
    rule = but(PLUG_OFF, turned(GUEST), {"rule": "follows", "device": "there"})
    assert inputs(rule) == [(0, "switch.plug"), (1, MODE)]
    new = renamed(rule, MODE, "input_select.new")
    assert exceptions(new)[0]["entity"] == "input_select.new" and conditions(new) == [PLUG_OFF]
    assert _here(rule, {"there": "here"})["unless"][1]["device"] == "here"
    # Pointed out when unused as ever, but "its plug is always on" is only said of a rule that is nothing else.
    assert judged(rule) and only_plug(rule) is None and only_plug(PLUG_OFF)
    assert days_needed(but(PLUG_OFF, WINTER)) == DATES_DAYS


def test_the_largest_rule_fits_in_a_file() -> None:
    pair = {"join": "or", "conditions": [turned(GUEST), turned(DRAWS)]}
    combined = {"rule": "combined", "join": "and", "conditions": [pair, pair, pair]}
    largest = but(combined, turned(GUEST), turned(DRAWS), turned(SOURCE))
    assert _too_long(largest) is None and RULE_SCHEMA(largest) == largest
    assert (
        _too_long({**largest, "unless": [turned(GUEST)] * 9})
        == "a rule has no more than six conditions and three exceptions"
    )


async def test_who_sees_what(hass: HomeAssistant) -> None:
    rule = but(
        PLUG_OFF,
        {"rule": "calendar", "entity": "calendar.work", "word": "Dentist"},
        turned({"rule": "template", "template": "{{ secret }}"}),
        {**SOURCE, "state": "Grandma"},
    )
    shown = redacted_rule(rule, Aliases(hass))
    assert [part["rule"] for part in shown["unless"]] == ["calendar", "not", "attribute"]
    assert not any(word in str(shown) for word in ("Dentist", "secret", "Grandma", "calendar.work"))
    seen = for_reader({"devices": [{"id": "a", "rule": rule}]})["devices"][0]["rule"]
    assert not any(word in str(seen) for word in ("Dentist", "secret", "Grandma"))
    assert [part["rule"] for part in seen["unless"]] == ["calendar", "not", "attribute"]


async def test_the_options_flow_does_not_throw_them_away(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["console"])
    dev = device_id(hass, "console")
    od = await add_off_duty(hass, {dev: but(PLUG_OFF, GUEST)})
    options = hass.config_entries.options
    flow = await options.async_init(od.entry_id)
    flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
    flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "plug_off"})
    assert flow["type"] is FlowResultType.FORM and flow["errors"] == {"device": "several_conditions"}
    assert od.options["devices"][dev] == but(PLUG_OFF, GUEST)


async def test_its_kind_is_that_of_the_rule(hass: HomeAssistant) -> None:
    """What triggers, automations and the energy figures say about a device with exceptions."""
    from custom_components.off_duty.websocket import _kind

    assert _kind(but(PLUG_OFF, GUEST)) == "plug_off"
    power = {"rule": "plug_power", "entity": "sensor.power", "watts": 5}
    od, state, _ = await _watch(hass, but(power, DRAWS))
    assert od.runtime_data.attributes(state)["rule"] == "plug_power"


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("state", ["Guest", "Home", "off", "unavailable", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    """1.0.1 knows no exceptions. It must not unload during one."""
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=state,
                sun_state="below_horizon",
                switch_on=True,
                local=NOW,
                now=NOW,
                track=old.PowerTrack(),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    everywhere = {"rule": "times", "start": "00:00", "end": "23:59"}
    for rule in (
        but(PLUG_OFF, GUEST),
        but(everywhere, turned(GUEST)),
        but({**PLUG_OFF, "join": "or", "second": everywhere}, DRAWS, boot_delay=5),
        but({"rule": "combined", "join": "or", "conditions": [PLUG_OFF, everywhere, GUEST]}, SOURCE),
    ):
        assert answer(rule) is False, rule
    # What the shape is for: with one key more it would go off duty.
    assert answer({**everywhere, "unless": [GUEST]}) is True
