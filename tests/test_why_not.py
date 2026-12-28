"""Why a device is on duty or off duty: every part of its rule with its answer. Looking changes nothing."""

from __future__ import annotations

import copy
from collections.abc import Iterator
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, MagicMock, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.config_entries import ConfigEntryDisabler
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.const import EVENT_CHANGED
from custom_components.off_duty.manager import DeviceState, OffDutyManager, unloaded_entries
from custom_components.off_duty.rules import CalendarEvent
from custom_components.off_duty.why_not import WhyNot, needs

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
NIGHT = {"rule": "times", "start": "23:00", "end": "07:00"}
DAY = {"rule": "times", "start": "08:00", "end": "17:00"}
COLD = {"rule": "number", "entity": "sensor.outside", "below": 5, "minutes": 10}
AWAY = {"rule": "away", "minutes": 5}
TRUE = {"rule": "template", "template": "{{ is_state('switch.plug', 'off') }}"}


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    with (
        patch("custom_components.off_duty.pings.async_ping", AsyncMock(return_value=MagicMock(packets_sent=0))),
        patch("custom_components.off_duty.pings._resolve", AsyncMock(return_value=["192.168.1.40"])),
    ):
        yield


@pytest.fixture(autouse=True)
async def at_noon(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(NOW)


async def _house(hass: HomeAssistant, rules: dict[str, dict], **options: Any) -> tuple[Any, dict[str, str]]:
    """Each device on an integration of its own."""
    install_fake(hass)
    for key in rules:
        await add_fake_entry(hass, [key])
    ids = {key: device_id(hass, key) for key in rules}
    od = await add_off_duty(hass, {ids[key]: rule for key, rule in rules.items()}, **options)
    await evaluate(hass, od)
    return od, ids


def _why(hass: HomeAssistant, od: Any, dev: str) -> dict[str, Any]:
    answer = WhyNot(hass, dev).answer(od.runtime_data)
    assert answer is not None
    return answer


def _leaves(answer: dict[str, Any]) -> list[dict[str, Any]]:
    return [condition for item in answer["items"] for condition in item["conditions"]]


def _besides(answer: dict[str, Any]) -> dict[str, dict[str, Any]]:
    return {line["key"]: line for line in answer["besides"]}


async def _one(hass: HomeAssistant, rule: dict) -> tuple[Any, str, dict[str, Any]]:
    """The answer for the only condition of the rule of one device."""
    od, ids = await _house(hass, {"tv": rule})
    (condition,) = _leaves(_why(hass, od, ids["tv"]))
    return od, ids["tv"], condition


# ---------------------------------------------------------------------- which part is missing


@pytest.mark.parametrize(
    ("join", "groups", "wanted"),
    [
        ("or", [("and", [False])], {"join": "or", "items": [0]}),
        ("or", [("and", [True])], None),
        ("and", [("and", [True]), ("and", [False])], {"join": "and", "items": [1]}),
        ("and", [("and", [False]), ("and", [False])], {"join": "and", "items": [0, 1]}),
        ("or", [("and", [False]), ("and", [False])], {"join": "or", "items": [0, 1]}),
        ("or", [("and", [False]), ("and", [True])], None),
        # The mockup: the plug, and one of the other two.
        (
            "and",
            [("and", [False]), ("or", [False, False])],
            {"join": "and", "items": [0, {"join": "or", "items": [1, 2]}]},
        ),
        ("and", [("and", [True]), ("or", [False, False])], {"join": "or", "items": [1, 2]}),
        ("and", [("and", [False]), ("or", [False, True])], {"join": "and", "items": [0]}),
        # Or: of a group of "and" that holds in part, only the rest.
        ("or", [("and", [True, False]), ("and", [False])], {"join": "or", "items": [1, 2]}),
        (
            "or",
            [("and", [False, False]), ("and", [False])],
            {"join": "or", "items": [{"join": "and", "items": [0, 1]}, 2]},
        ),
    ],
)
def test_what_a_rule_still_needs(join: str, groups: list, wanted: dict | None) -> None:
    assert needs(join, groups) == wanted


async def test_a_rule_with_a_group(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("person.alex", "home", {"device_trackers": ["device_tracker.phone"]})
    rule = {"rule": "combined", "join": "and", "conditions": [PLUG, {"join": "or", "conditions": [AWAY, NIGHT]}]}
    od, ids = await _house(hass, {"tv": rule})
    answer = _why(hass, od, ids["tv"])
    assert (answer["off_duty"], answer["holds"], answer["join"]) == (False, False, "and")
    assert [(item["join"], len(item["conditions"])) for item in answer["items"]] == [("and", 1), ("or", 2)]
    plug, away, night = _leaves(answer)
    assert [c["rule"] for c in (plug, away, night)] == [PLUG, AWAY, NIGHT]
    assert [c["off"] for c in (plug, away, night)] == [True, False, False]
    assert plug["now"] == {"entity": "switch.plug", "state": "off"}
    assert away["now"] == {"away": False, "person": "person.alex"}
    assert night["next"] == {"at": "2026-12-23T23:00:00+00:00", "days": 0}
    assert answer["needs"] == {"join": "or", "items": [1, 2]}
    assert answer["besides"] == []


# ---------------------------------------------------------------------- each condition


@pytest.mark.parametrize(
    ("rule", "states", "off", "now"),
    [
        (PLUG, {"switch.plug": "on"}, False, {"entity": "switch.plug", "state": "on"}),
        ({"rule": "entity", "entity": "input_select.mode", "state": "Away"}, {"input_select.mode": "away"}, True, None),
        (COLD, {"sensor.outside": "8"}, False, {"entity": "sensor.outside", "state": "8"}),
        ({"rule": "sun_down"}, {"sun.sun": "below_horizon"}, True, {"entity": "sun.sun", "state": "below_horizon"}),
        ({"rule": "calendar", "entity": "calendar.rota"}, {"calendar.rota": "on"}, True, None),
        (TRUE, {"switch.plug": "on"}, False, {"true": False, "unseen": None}),
        (NIGHT, {}, False, None),
        ({"rule": "dates", "start": "11-01", "end": "03-31"}, {}, True, None),
        ({"rule": "manual"}, {}, False, None),
    ],
)
async def test_what_a_condition_reads(
    hass: HomeAssistant, rule: dict, states: dict[str, str], off: bool, now: dict | None
) -> None:
    for entity, state in states.items():
        hass.states.async_set(entity, state)
    _od, _dev, condition = await _one(hass, rule)
    assert (condition["off"], condition["how"], condition["problem"]) == (off, "answered", None)
    entity = rule.get("entity")
    assert condition["now"] == (now or ({"entity": entity, "state": states[entity]} if entity else None))


async def test_the_height_of_the_sun(hass: HomeAssistant) -> None:
    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 3.2})
    _od, _dev, condition = await _one(hass, {"rule": "sun_down", "below": -4})
    assert (condition["off"], condition["now"], condition["next"]) == (False, {"degrees": 3.2}, None)


async def test_a_switch_and_a_device_it_follows(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"tv": {"rule": "switch"}})
    dev = ids["tv"]
    own = er.async_get(hass).async_get_entity_id("switch", "off_duty", f"{dev}_off_duty_switch")
    assert _leaves(_why(hass, od, dev))[0]["now"] == {"entity": own, "state": "off"}
    await add_fake_entry(hass, ["speaker"])
    speaker = device_id(hass, "speaker")
    rules = {dev: {"rule": "switch"}, speaker: {"rule": "follows", "device": dev}}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": rules})
    await hass.async_block_till_done()
    await od.runtime_data.async_set_switch(dev, True)
    await evaluate(hass, od)
    (follows,) = _leaves(_why(hass, od, speaker))
    assert follows["off"] is True
    assert follows["now"] == {"device": dev, "off_duty": True, "reason": "Its Off Duty switch is on"}
    # A pause: the other one is on duty, but its rule still counts, and so the text says the same.
    await od.runtime_data.async_pause()
    (follows,) = _leaves(_why(hass, od, speaker))
    assert (follows["off"], follows["now"]["off_duty"]) == (True, True)


async def test_the_next_moment_is_of_that_condition(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    weekend = {**DAY, "days": ["sat", "sun"]}
    od, ids = await _house(hass, {"tv": {**DAY, "join": "and", "second": weekend}})
    day, sat = _leaves(_why(hass, od, ids["tv"]))
    assert (day["off"], day["next"]) == (True, {"at": "2026-12-23T17:00:00+00:00", "days": 0})
    assert (sat["off"], sat["next"]) == (False, {"at": "2026-12-26T08:00:00+00:00", "days": 3})
    # Looked at past that moment and before the next pass: the answer is still the old one, so nothing is known.
    freezer.move_to(NOW.replace(hour=17, second=5))
    assert _leaves(_why(hass, od, ids["tv"]))[0]["next"] is None


async def test_the_events_of_a_calendar_with_a_word(hass: HomeAssistant) -> None:
    hass.states.async_set("calendar.rota", "on")
    rule = {"rule": "calendar", "entity": "calendar.rota", "word": "nights"}
    hour = timedelta(hours=1)
    events = [
        CalendarEvent(NOW - hour, NOW + hour, "SECRET day shift"),
        CalendarEvent(NOW + 7 * hour, NOW + 15 * hour, "SECRET nights"),
    ]
    od, ids = await _house(hass, {"tv": rule})
    with patch.object(od.runtime_data.calendars, "events", return_value=events):
        await evaluate(hass, od)
        answer = _why(hass, od, ids["tv"])
        (condition,) = _leaves(answer)
        # The calendar is on for another event: that would only confuse.
        assert (condition["off"], condition["now"]) == (False, None)
        assert condition["next"] == {"at": "2026-12-23T19:00:00+00:00", "days": 0}
        assert "SECRET" not in str(answer)
    # An event that goes on further than was read has no known end.
    with patch.object(
        od.runtime_data.calendars, "events", return_value=[CalendarEvent(NOW - hour, NOW + 90 * hour, "Nights")]
    ):
        await evaluate(hass, od)
        (condition,) = _leaves(_why(hass, od, ids["tv"]))
        assert (condition["off"], condition["next"]) == (True, None)
    with patch.object(od.runtime_data.calendars, "events", return_value=None):
        await evaluate(hass, od)
        (condition,) = _leaves(_why(hass, od, ids["tv"]))
        assert (condition["off"], condition["how"]) == (True, "stands")


async def test_without_a_usable_state_the_last_answer_stands(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    od, dev, condition = await _one(hass, PLUG)
    assert (condition["off"], condition["how"]) == (True, "answered")
    hass.states.async_set("switch.plug", "unavailable")
    await evaluate(hass, od)
    (condition,) = _leaves(_why(hass, od, dev))
    assert (condition["off"], condition["how"]) == (True, "stands")
    assert condition["now"] == {"entity": "switch.plug", "state": "unavailable"}
    assert _why(hass, od, dev)["holds"] is True


@pytest.mark.parametrize(
    ("rule", "entity", "state", "attributes"),
    [
        ({"rule": "plug_power", "entity": "sensor.w", "watts": 5, "minutes": 10}, "sensor.w", "1", {}),
        ({"rule": "away", "minutes": 10}, "person.alex", "not_home", {"device_trackers": ["device_tracker.x"]}),
    ],
)
async def test_minutes_that_go_on_without_a_state(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, rule: dict, entity: str, state: str, attributes: dict
) -> None:
    hass.states.async_set(entity, state, attributes)
    od, dev, condition = await _one(hass, rule)
    until = (NOW + timedelta(minutes=10)).isoformat()
    assert (condition["off"], condition["counts_until"], condition["how"]) == (False, until, "answered")
    hass.states.async_set(entity, "unavailable", attributes)
    freezer.tick(60)
    await evaluate(hass, od)
    (condition,) = _leaves(_why(hass, od, dev))
    assert (condition["counts_until"], condition["how"]) == (until, "stands")


async def test_the_minutes_are_counted_by_the_manager(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Not from the last change of the state: a sensor that goes on changing under its limit does not start again."""
    hass.states.async_set("sensor.outside", "4")
    od, dev, condition = await _one(hass, COLD)
    until = (NOW + timedelta(minutes=10)).isoformat()
    assert condition["counts_until"] == until
    freezer.tick(timedelta(minutes=7))
    hass.states.async_set("sensor.outside", "3.5")
    await evaluate(hass, od)
    (condition,) = _leaves(_why(hass, od, dev))
    assert (condition["off"], condition["counts_until"]) == (False, until)
    # Without a number the count neither starts nor ends, and nobody knows when it is over.
    hass.states.async_set("sensor.outside", "unavailable")
    await evaluate(hass, od)
    (condition,) = _leaves(_why(hass, od, dev))
    assert (condition["how"], condition["counts_until"]) == ("stands", None)
    hass.states.async_set("sensor.outside", "3")
    freezer.tick(timedelta(minutes=4))
    await evaluate(hass, od)
    (condition,) = _leaves(_why(hass, od, dev))
    assert (condition["off"], condition["counts_until"]) == (True, None)
    assert condition["since"] == (NOW + timedelta(minutes=11)).isoformat()


async def test_a_ping_that_fails(hass: HomeAssistant) -> None:
    _od, _dev, condition = await _one(hass, {"rule": "no_answer", "host": "192.168.1.40", "minutes": 2})
    assert (condition["off"], condition["how"], condition["now"]) == (False, "stands", {"answers": None})


async def test_a_host_that_answers_and_one_that_does_not(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    ping = AsyncMock()
    ping.return_value.packets_sent, ping.return_value.is_alive = 2, True
    with patch("custom_components.off_duty.pings.async_ping", ping):
        od, ids = await _house(hass, {"tv": {"rule": "no_answer", "host": "192.168.1.40", "minutes": 2}})
        await hass.async_block_till_done(wait_background_tasks=True)
        await evaluate(hass, od)
        (condition,) = _leaves(_why(hass, od, ids["tv"]))
        assert (condition["now"], condition["counts_until"]) == ({"answers": True}, None)
        ping.return_value.is_alive = False
        freezer.tick(61)
        async_fire_time_changed(hass)
        await hass.async_block_till_done(wait_background_tasks=True)
        await evaluate(hass, od)
        (condition,) = _leaves(_why(hass, od, ids["tv"]))
        assert (condition["now"], condition["off"]) == ({"answers": False}, False)
        assert condition["counts_until"] == (NOW + timedelta(seconds=181)).isoformat()


async def test_a_template_with_nothing_to_go_by_and_one_with_an_error(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "unavailable")
    bad = {"rule": "template", "template": "{{ states('switch.plug') | float }}"}
    od, ids = await _house(hass, {"tv": TRUE, "hifi": bad})
    (condition,) = _leaves(_why(hass, od, ids["tv"]))
    assert (condition["how"], condition["now"]) == ("stands", {"true": False, "unseen": "switch.plug"})
    (condition,) = _leaves(_why(hass, od, ids["hifi"]))
    assert (condition["how"], condition["problem"]["key"], condition["now"]) == ("stands", "template_error", None)


async def test_a_condition_that_cannot_work(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    alone = {"rule": "away", "person": "person.gone", "minutes": 5}
    follows = {"rule": "follows", "device": "nobody"}
    od, ids = await _house(hass, {"tv": {**PLUG, "join": "and", "second": alone}, "hifi": follows})
    plug, away = _leaves(_why(hass, od, ids["tv"]))
    assert (plug["off"], plug["problem"]) == (True, None)
    assert (away["off"], away["how"], away["now"]) == (False, "broken", None)
    assert away["problem"]["key"] == "away_gone"
    (condition,) = _leaves(_why(hass, od, ids["hifi"]))
    assert (condition["off"], condition["problem"]["key"], condition["now"]) == (False, "follow_gone", None)


async def test_the_rule_of_a_label_that_reads_the_device_itself(hass: HomeAssistant) -> None:
    from homeassistant.helpers import device_registry as dr
    from homeassistant.helpers import label_registry as lr

    install_fake(hass)
    await add_fake_entry(hass, ["tv"])
    dev = device_id(hass, "tv")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(dev, labels={label})
    own = er.async_entries_for_device(er.async_get(hass), dev)[0].entity_id
    rule = {**DAY, "join": "or", "second": {"rule": "entity", "entity": own, "state": "42"}}
    od = await add_off_duty(hass, {}, groups=[{"label": label, **rule}])
    await evaluate(hass, od)
    day, entity = _leaves(_why(hass, od, dev))
    # Neither was judged: the rule as a whole does not count for this device.
    assert [c["how"] for c in (day, entity)] == ["broken", "broken"]
    assert [c["off"] for c in (day, entity)] == [False, False]
    assert (day["problem"], entity["problem"]["key"]) == (None, "own_entity")
    assert day["next"] is None


# ---------------------------------------------------------------------- since when


async def test_since_when_is_only_said_when_it_was_seen(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set("switch.plug", "off")
    od, dev, condition = await _one(hass, PLUG)
    # Off already when the rule was saved: nobody knows how long.
    assert (condition["off"], condition["since"]) == (True, None)
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    since = (NOW + timedelta(hours=1)).isoformat()
    assert _leaves(_why(hass, od, dev))[0]["since"] == since
    # Through a reload of Off Duty, a stretch without a state, and more passes.
    freezer.tick(timedelta(hours=1))
    hass.states.async_set("switch.plug", "unavailable")
    await evaluate(hass, od)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert _leaves(_why(hass, od, dev))[0]["since"] == since


def test_a_store_from_before_since_when_was_kept() -> None:
    state = DeviceState("x", "TV", dict(PLUG))
    saved = state.saved()
    saved["checks"] = [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}]
    state.restore(saved, True)
    (check,) = state.checks
    assert (check.off, check.since, check.known) == (True, None, False)
    # The first answer after it says nothing about since when, the next change does.
    check.answer(False, "", NOW)
    assert check.since is None
    check.answer(True, "x", NOW)
    assert check.since == NOW
    # What an older Off Duty reads is as it was.
    assert {"off", "reason", "below_since"} <= set(state.saved()["checks"][0])


# ---------------------------------------------------------------------- what goes before the rule


async def test_set_by_hand_and_woken(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    od, ids = await _house(hass, {"tv": PLUG})
    manager, dev = od.runtime_data, ids["tv"]
    await manager.async_set([dev], NOW.date() + timedelta(days=3), False)
    answer = _why(hass, od, dev)
    assert (answer["off_duty"], answer["holds"]) == (True, False)
    assert answer["besides"] == [{"key": "hand", "reason": "Set by hand until 2026-12-26"}]
    until = NOW + timedelta(hours=2)
    await manager.async_wake([dev], until)
    answer = _why(hass, od, dev)
    assert answer["off_duty"] is False
    assert answer["besides"][0] == {"key": "woken", "until": until.isoformat()}
    # It comes back at the end of the wake.
    assert answer["besides"][1]["key"] == "hand"


async def test_a_holiday_and_a_wake_without_an_end(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    od, ids = await _house(hass, {"tv": PLUG})
    await od.runtime_data.async_start_holiday([ids["tv"]], None)
    assert _besides(_why(hass, od, ids["tv"]))["holiday"]["reason"] == "On holiday"
    await od.runtime_data.async_wake([ids["tv"]])
    answer = _why(hass, od, ids["tv"])
    assert (answer["off_duty"], answer["holds"]) == (False, True)
    assert _besides(answer)["woken"] == {"key": "woken", "until": None}


async def test_the_wait_of_the_rule(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    od, ids = await _house(hass, {"tv": {**PLUG, "wait": 5}})
    answer = _why(hass, od, ids["tv"])
    assert (answer["off_duty"], answer["holds"], answer["needs"]) == (False, True, None)
    (line,) = answer["besides"]
    assert (line["key"], line["since"]) == ("wait", NOW.isoformat())
    assert line["until"] == (NOW + timedelta(minutes=5)).isoformat()


async def test_a_trial_and_a_pause(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set("switch.plug", "off")
    trial = {**PLUG, "trial_until": (NOW + timedelta(days=2)).isoformat()}
    od, ids = await _house(hass, {"tv": trial, "hifi": PLUG})
    assert _why(hass, od, ids["tv"])["besides"] == [{"key": "trial", "over": False}]
    freezer.tick(timedelta(days=3))
    assert _besides(_why(hass, od, ids["tv"]))["trial"]["over"] is True
    await od.runtime_data.async_pause()
    paused = _besides(_why(hass, od, ids["hifi"]))["paused"]
    assert paused == {"key": "paused", "until": None, "reason": "Its plug is off (switch.plug)"}


async def test_waiting_for_the_boot_delay(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    od, ids = await _house(hass, {"tv": PLUG})
    assert _why(hass, od, ids["tv"])["besides"] == []
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    (line,) = _why(hass, od, ids["tv"])["besides"]
    assert line == {"key": "starts", "at": (NOW + timedelta(seconds=60)).isoformat(), "tries": 0}


async def test_while_home_assistant_starts(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.set_state(CoreState.starting)
    od, ids = await _house(hass, {"tv": PLUG})
    assert "starting" in _besides(_why(hass, od, ids["tv"]))


# ---------------------------------------------------------------------- off duty, and still loaded


async def test_only_marked(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    od, ids = await _house(hass, {"tv": {**PLUG, "mark_only": True}})
    line = _besides(_why(hass, od, ids["tv"]))["loaded"]
    assert line["note"] == "Marked only, integration stays loaded"


async def test_the_other_devices_of_the_integration_are_named(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.other", "on")
    entry = await add_fake_entry(hass, ["printer", "filament_unit", "spool"])
    ids = {key: device_id(hass, key) for key in ("printer", "filament_unit", "spool")}
    other = {"rule": "plug_off", "entity": "switch.other"}
    od = await add_off_duty(hass, {ids["printer"]: PLUG, ids["spool"]: other})
    await evaluate(hass, od)
    line = _besides(_why(hass, od, ids["printer"]))["loaded"]
    assert line["note"] == "Shares its integration with other devices: marked only"
    assert (line["names"], line["more"]) == (["Filament Unit", "Spool"], 0)
    # With the whole integration in its rule only the one that has a rule of its own counts.
    rules = {ids["printer"]: {**PLUG, "whole_integration": True}, ids["spool"]: other}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": rules})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert _besides(_why(hass, od, ids["printer"]))["loaded"]["names"] == ["Spool"]
    # Off duty as well, but it has to be seen again: that one keeps it loaded.
    await od.runtime_data.async_set([ids["spool"]], None, True)
    hass.states.async_set("sensor.spool", "unavailable")
    assert entry.entry_id not in unloaded_entries(hass)


async def test_an_integration_that_is_disabled_or_does_not_unload(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "on")
    od, ids = await _house(hass, {"tv": PLUG, "hifi": PLUG})
    manager = od.runtime_data
    entry = hass.config_entries.async_get_entry(manager.devices[ids["tv"]].entry_id)
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    hass.states.async_set("switch.plug", "off")
    with patch.object(hass.config_entries, "async_unload", AsyncMock(return_value=False)):
        await evaluate(hass, od)
    tv, hifi = (_besides(_why(hass, od, ids[key]))["loaded"] for key in ("tv", "hifi"))
    assert (tv["note"], tv["disabled"]) == ("", True)
    assert (hifi["note"], hifi["disabled"], hifi["busy"]) == ("", False, False)


async def test_a_device_that_must_stay_on_and_one_without_a_rule(hass: HomeAssistant) -> None:
    od, ids = await _house(hass, {"freezer": {"rule": "must_stay_on"}})
    assert WhyNot(hass, ids["freezer"]).answer(od.runtime_data) is None
    assert WhyNot(hass, "nobody").answer(od.runtime_data) is None


# ---------------------------------------------------------------------- looking changes nothing


EVERYTHING = {
    "plug": {**PLUG, "wait": 5},
    "power": {"rule": "plug_power", "entity": "sensor.watts", "watts": 5, "minutes": 10},
    "cold": COLD,
    "group": {
        "rule": "combined",
        "join": "and",
        "conditions": [PLUG, {"join": "or", "conditions": [AWAY, NIGHT]}, TRUE, {"rule": "sun_down", "end_offset": 30}],
    },
    "dates": {"rule": "dates", "start": "11-01", "end": "03-31", "tries": 2},
    "ping": {"rule": "no_answer", "host": "192.168.1.40", "minutes": 2},
    "switch": {"rule": "switch"},
    "trial": {**PLUG, "trial_until": (NOW + timedelta(minutes=20)).isoformat()},
    "broken": {"rule": "away", "person": "person.gone", "minutes": 5},
    "word": {"rule": "calendar", "entity": "calendar.rota", "word": "nights"},
    "held": {**DAY, "mark_only": True},
    "early": {**NIGHT, "start_early": 5},
    "freezer": {"rule": "must_stay_on"},
}


def _inside(value: Any) -> Any:
    """An object as what is in it, at every depth: not every one of them can be compared."""
    if isinstance(value, list):
        return [_inside(item) for item in value]
    if hasattr(value, "__dict__"):
        return {key: _inside(item) for key, item in vars(value).items()}
    return copy.deepcopy(value)


def _everything(hass: HomeAssistant, manager: OffDutyManager) -> Any:
    """All that Off Duty knows: what it stores, what it only keeps in memory, its timers and its notes."""
    memory = {device: _inside(state) for device, state in manager.devices.items()}
    timers = [
        dict(planned)
        for planned in (
            manager._wait_timers,
            manager._wake_timers,
            manager._early_timers,
            manager._try_timers,
            manager._pause_timers,
            manager._maintenance_timers,
        )
    ]
    unloaded = copy.deepcopy(unloaded_entries(hass))
    calendars = copy.deepcopy((manager.calendars._known, manager.calendars._tried, manager.calendars._stale))
    return copy.deepcopy(manager._data()), memory, timers, unloaded, calendars, len(manager._unsubs)


async def test_looking_changes_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("sensor.watts", "2")
    hass.states.async_set("sensor.outside", "4")
    hass.states.async_set("sun.sun", "above_horizon", {"elevation": 8})
    hass.states.async_set("calendar.rota", "off")
    hass.states.async_set("person.alex", "not_home", {"device_trackers": ["device_tracker.phone"]})
    od, ids = await _house(hass, EVERYTHING)
    manager = od.runtime_data
    await manager.async_wake([ids["dates"]], NOW + timedelta(minutes=30))
    events = async_capture_events(hass, EVENT_CHANGED)

    async def look() -> None:
        before = _everything(hass, manager)
        with (
            patch.object(manager._store, "async_delay_save") as later,
            patch.object(manager._store, "async_save") as now,
        ):
            looks = [WhyNot(hass, dev) for dev in ids.values()]
            for _ in range(3):
                for one in looks:
                    one.answer(manager)
            await hass.async_block_till_done()
        assert not later.called and not now.called
        assert _everything(hass, manager) == before
        assert not events

    await look()
    # A pass that was already planned may not come in between.
    manager._debouncer.async_cancel()
    # Long after the last pass: every wait is over, and every state is another one. Only a pass may notice.
    freezer.tick(timedelta(hours=3))
    await look()
    for entity, state in {
        "switch.plug": "on",
        "sensor.watts": "80",
        "sensor.outside": "unavailable",
        "person.alex": "home",
        "sun.sun": "below_horizon",
    }.items():
        # Without Off Duty's own look at a change.
        with patch.object(manager._debouncer, "async_schedule_call"):
            hass.states.async_set(entity, state, {"device_trackers": ["device_tracker.phone"]})
            await hass.async_block_till_done()
    await look()
    # The pass then does what it would have done.
    await evaluate(hass, od)
    assert events


# ---------------------------------------------------------------------- the command


async def test_the_panel_asks_once_and_gets_the_changes(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set("switch.plug", "on")
    od, ids = await _house(hass, {"tv": PLUG, "freezer": {"rule": "must_stay_on"}})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/why", "device_id": ids["freezer"]})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"] is None

    await client.send_json_auto_id({"type": "off_duty/why", "device_id": ids["tv"]})
    assert (await client.receive_json())["success"]
    first = (await client.receive_json())["event"]
    assert (first["off_duty"], _leaves(first)[0]["now"]["state"]) == (False, "on")
    # Passes that change nothing about it are not sent.
    for _ in range(3):
        freezer.tick(15)
        await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    changed = (await client.receive_json())["event"]
    assert (changed["off_duty"], _leaves(changed)[0]["off"]) == (True, True)
    # It goes on through a reload of Off Duty, with the rule that was saved.
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {ids["tv"]: NIGHT}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    while _leaves(answer := (await client.receive_json())["event"])[0]["rule"] != NIGHT:
        pass
    assert _leaves(answer)[0]["off"] is False


async def test_only_for_administrators(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> None:
    hass.states.async_set("switch.plug", "on")
    od, ids = await _house(hass, {"tv": PLUG})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/why", "device_id": ids["tv"]})
    assert (await client.receive_json())["success"]
    assert (await client.receive_json())["event"]["off_duty"] is False
    # Somebody who is no administrator any more hears nothing after that.
    hass_admin_user.groups = [await hass.auth.async_get_group(GROUP_ID_USER)]
    hass_admin_user.is_owner = False
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await client.send_json_auto_id({"type": "off_duty/why", "device_id": ids["tv"]})
    refused = await client.receive_json()
    assert refused["error"]["code"] == "unauthorized"


def test_the_clock_of_the_tests() -> None:
    assert dt_util.utcnow() == NOW
