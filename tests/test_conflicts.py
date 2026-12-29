"""The check of the rules (conflicts.py): what it finds, and above all what it says nothing about."""

from __future__ import annotations

import random
import time as clock
from datetime import UTC, date, datetime, time, timedelta
from typing import Any
from unittest.mock import patch
from zoneinfo import ZoneInfo

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component

from custom_components.off_duty import conflicts as module
from custom_components.off_duty.conflicts import (
    ALWAYS,
    AT_ONCE,
    FOLLOWER,
    NEVER,
    NEVER_EXCEPTION,
    SHARED,
    TURNS_OFF,
    TURNS_ON,
    UNLOADS_SPARE,
    UNLOADS_SWITCH,
    WAIT,
    Automation,
    Question,
    Subject,
    check,
    starts_at,
    switches,
    two_at_once,
)
from custom_components.off_duty.past import Deadline, PastError
from custom_components.off_duty.rules import _judge, combine, everything
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

LONDON = ZoneInfo("Europe/London")
NOW = datetime(2026, 12, 28, 14, 20, tzinfo=UTC)
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
NIGHT = {"rule": "times", "start": "23:00", "end": "07:00"}
MORNING = {"rule": "times", "start": "08:00", "end": "10:00"}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}
SUMMER = {"rule": "dates", "start": "06-01", "end": "08-31"}


def both(*items: dict, join: str = "and", **own: Any) -> dict:
    return {"rule": "combined", "join": join, "conditions": list(items), **own}


def unless(rule: dict, *exceptions: dict, **own: Any) -> dict:
    return {"rule": "unless", "condition": rule, "unless": list(exceptions), **own}


def suns(now: datetime = NOW, days: int = 370) -> tuple[list[datetime], list[datetime]]:
    """A sun that sets at 17:00 and comes up at 07:30, every day."""
    first = now.date() - timedelta(days=days)
    each = [first + timedelta(days=ahead) for ahead in range(2 * days)]
    return [datetime.combine(d, time(17), UTC) for d in each], [datetime.combine(d, time(7, 30), UTC) for d in each]


def look(*rules: dict, automations: tuple = (), now: datetime = NOW, **more: Any) -> list[dict[str, Any]]:
    subjects = tuple(Subject("device", f"d{index}", rule) for index, rule in enumerate(rules))
    return check(Question(now, LONDON, subjects, automations, **more), Deadline(30))


def keys(*rules: dict, **more: Any) -> list[str]:
    return [found["key"] for found in look(*rules, **more)]


# ---------------------------------------------------------------------- never and always


@pytest.mark.parametrize(
    "rule",
    [
        both(NIGHT, MORNING),
        both(WINTER, SUMMER),
        # Whatever the plug does.
        both(NIGHT, MORNING, PLUG),
        both({**NIGHT, "days": ["mon"]}, {"rule": "times", "start": "23:00", "end": "23:30", "days": ["wed"]}),
        both({"rule": "sun_down"}, {"rule": "times", "start": "12:00", "end": "13:00"}),
        # Longer after the sunset than the night lasts.
        {"rule": "sun_down", "start_offset": 720, "end_offset": -180},
    ],
)
def test_a_rule_that_never_holds(rule: dict) -> None:
    assert keys(rule, sun=suns()) == [NEVER]


def test_an_exception_that_is_always_in_the_way() -> None:
    assert keys(unless(NIGHT, {"rule": "times", "start": "22:00", "end": "08:00"})) == [NEVER_EXCEPTION]
    assert keys(unless(both(NIGHT, MORNING), WINTER)) == [NEVER]
    assert keys(unless(WINTER, {"rule": "dates", "start": "10-01", "end": "04-30"})) == [NEVER_EXCEPTION]


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "dates", "start": "01-01", "end": "12-31"},
        {"rule": "times", "start": "08:00", "end": "08:00"},
        both(WINTER, {"rule": "dates", "start": "04-01", "end": "10-31"}, join="or"),
        both(NIGHT, {**NIGHT, "on_duty": True}, join="or"),
        # Whatever the plug does.
        both({"rule": "dates", "start": "01-01", "end": "12-31"}, PLUG, join="or"),
    ],
)
def test_a_rule_that_always_holds(rule: dict) -> None:
    assert keys(rule) == [ALWAYS]


@pytest.mark.parametrize(
    "rule",
    [
        PLUG,
        NIGHT,
        WINTER,
        SUMMER,
        {"rule": "manual"},
        {"rule": "switch"},
        {"rule": "must_stay_on"},
        # It hangs on something nobody knows ahead.
        both(NIGHT, PLUG),
        both(NIGHT, PLUG, join="or"),
        both(NIGHT, {"rule": "calendar", "entity": "calendar.work"}),
        both({"rule": "dates", "start": "01-01", "end": "12-31"}, PLUG),
        unless(NIGHT, {"rule": "calendar", "entity": "calendar.work"}),
        unless({"rule": "dates", "start": "01-01", "end": "12-31"}, {"rule": "away"}),
        # Seldom is not never, and most of the year is not always.
        {"rule": "dates", "start": "12-24", "end": "12-24"},
        {"rule": "dates", "start": "12-29", "end": "12-27"},
        both(WINTER, {**NIGHT, "days": ["sun"]}),
        both(SUMMER, NIGHT),
        # All week but one minute.
        {"rule": "times", "start": "08:01", "end": "08:00"},
        both(WINTER, {"rule": "dates", "start": "04-02", "end": "10-31"}, join="or"),
        {"rule": "sun_down", "start_offset": 60, "end_offset": -60},
        {"rule": "sun_down", "below": -90},
        {"rule": "weeks", "start": "23:00", "end": "07:00", "weeks": "odd"},
        {"rule": "weeks", "start": "23:00", "end": "07:00", "cycle": {"on": 1, "off": 27, "from": "2026-12-01"}},
        # What cannot be read is told by nobody here.
        {"rule": "times"},
        {"rule": "of_later", "entity": "switch.plug"},
        {},
    ],
)
def test_nothing_is_said_about(rule: dict) -> None:
    assert keys(rule, sun=suns()) == []


def test_public_holidays_that_nobody_knows_are_a_doubt() -> None:
    skipped = {"rule": "weeks", "start": "00:00", "end": "00:00", "public_holidays": "skip"}
    always = both(skipped, {"rule": "dates", "start": "01-01", "end": "12-31"})
    assert keys(always) == []
    assert keys(always, public=lambda day: None) == []
    assert keys(always, public=lambda day: day == date(2027, 12, 25)) == []
    assert keys(always, public=lambda day: False) == [ALWAYS]


def test_a_day_in_a_leap_year_is_said_for_the_next_months_only() -> None:
    leap = {"rule": "dates", "start": "02-29", "end": "02-29"}
    assert keys(leap) == [NEVER]
    assert keys(leap, now=datetime(2027, 12, 28, tzinfo=UTC)) == []


def test_without_a_sunset_every_day_the_sun_says_nothing() -> None:
    rule = both({"rule": "sun_down"}, {"rule": "times", "start": "12:00", "end": "13:00"})
    assert keys(rule) == [] and keys(rule, sun=suns()) == [NEVER]


# ---------------------------------------------------------------------- two things at once


def state(entity: str, *states: str, negate: bool = False) -> dict:
    plain = {"rule": "entity", "entity": entity, **({"state": states[0]} if len(states) == 1 else {"states": states})}
    return {"rule": "not", "condition": plain} if negate else plain


def number(**limit: float) -> dict:
    return {"rule": "number", "entity": "sensor.t", "minutes": 5, **limit}


@pytest.mark.parametrize(
    ("rule", "entity"),
    [
        (both(PLUG, state("switch.plug", "on")), "switch.plug"),
        (both(PLUG, state("switch.plug", "OFF", negate=True)), "switch.plug"),
        (unless(PLUG, state("switch.plug", "off")), "switch.plug"),
        (both(state("sensor.x", "a", "b"), state("sensor.x", "c")), "sensor.x"),
        (both(number(below=5), number(above=10)), "sensor.t"),
        (both(number(below=5), number(above=5)), "sensor.t"),
        (both(NIGHT, both(PLUG, state("switch.plug", "on")) | {"join": "and"}), "switch.plug"),
        # Each of the two ways stands in its own way.
        (
            both(
                both(PLUG, state("switch.plug", "on")),
                both(state("sensor.x", "a"), state("sensor.x", "b")),
                join="or",
            ),
            "switch.plug",
        ),
    ],
)
def test_two_things_at_once(rule: dict, entity: str) -> None:
    assert two_at_once(rule) == entity


@pytest.mark.parametrize(
    "rule",
    [
        both(PLUG, state("switch.plug", "on"), join="or"),
        both(PLUG, state("switch.other", "on")),
        both(PLUG, state("switch.plug", "Off")),
        both(state("sensor.x", "a", "b"), state("sensor.x", "b", "c")),
        both(state("sensor.x", "a", negate=True), state("sensor.x", "b", negate=True)),
        both(number(below=10), number(above=5)),
        both(number(below=5.0002), number(above=5.0001)),
        both(state("sensor.t", "7"), number(above=5)),
        # An attribute can be a list, and says several things.
        both(
            {"rule": "attribute", "entity": "light.x", "attribute": "effects", "state": "a"},
            {"rule": "attribute", "entity": "light.x", "attribute": "effects", "state": "b"},
        ),
        # Turned round it holds as well while its minutes count.
        both({"rule": "not", "condition": number(below=5)}, {"rule": "not", "condition": number(above=4)}),
        both(PLUG, {"rule": "plug_power", "entity": "switch.plug", "watts": 3, "minutes": 5}),
        both(both(PLUG, state("switch.plug", "on")), NIGHT, join="or"),
    ],
)
def test_what_an_entity_can_be(rule: dict) -> None:
    assert two_at_once(rule) is None


# ---------------------------------------------------------------------- the wait


def test_a_wait_that_is_longer_than_the_rule_holds() -> None:
    short = {"rule": "times", "start": "12:00", "end": "12:30"}
    assert look({**short, "wait": 45}) == [
        {"for": "device", "id": "d0", "hint": False, "key": WAIT, "minutes": 30.0},
    ]
    # Exactly as long: the rule ends at the moment the wait is over.
    assert keys({**short, "wait": 30}) == [WAIT]
    assert keys({**short, "wait": 29}) == []
    # Also while it holds right now, and with something nobody knows.
    assert keys({**short, "wait": 45}, now=NOW.replace(hour=12, minute=10)) == [WAIT]
    assert keys(both(short, PLUG, wait=45)) == [WAIT]
    assert keys(both(short, PLUG, wait=45, join="or")) == []
    assert keys(both(NIGHT, PLUG, wait=45)) == []


def test_a_wait_that_is_only_sometimes_too_long() -> None:
    short = {"rule": "times", "start": "12:00", "end": "12:30"}
    long = {"rule": "times", "start": "11:00", "end": "13:00", "days": ["sun"]}
    assert keys(both(short, long, join="or", wait=45)) == []
    # Once a year is enough.
    assert keys(both(short, {"rule": "dates", "start": "08-01", "end": "08-01"}, join="or", wait=45)) == []


def test_other_waits_at_other_hours() -> None:
    short = {"rule": "times", "start": "12:00", "end": "12:30", "wait": 45}
    other = {"from": "11:00", "to": "13:00"}
    assert keys({**short, "waits": [{**other, "minutes": 10}]}) == []
    assert keys({**short, "waits": [{**other, "minutes": 40}], "wait_else": 0}) == [WAIT]
    # It can begin to hold after the hours of the long wait.
    late = {"from": "11:00", "to": "12:10", "minutes": 40}
    assert keys(both(short, PLUG, wait=40, waits=[late], wait_else=5)) == []


def test_a_season_that_goes_on_now_is_not_as_short_as_the_rest_of_it() -> None:
    # The last ten minutes of the winter.
    now = datetime(2027, 3, 31, 22, 50, tzinfo=UTC)
    assert keys({**WINTER, "wait": 60}, now=now) == []


# ---------------------------------------------------------------------- against something else


def follows(device: str, **more: Any) -> dict:
    return {"rule": "follows", "device": device, **more}


def test_a_follower_with_a_part_of_the_same_rule() -> None:
    twice = both(follows("d0"), PLUG, join="or")
    assert look(PLUG, twice) == [{"for": "device", "id": "d1", "hint": True, "key": FOLLOWER, "device": "d0"}]
    assert keys(PLUG, both(follows("d0"), PLUG)) == [FOLLOWER]
    assert keys(both(PLUG, NIGHT, join="or"), twice) == [FOLLOWER]
    assert keys(both(PLUG, NIGHT), both(follows("d0"), PLUG)) == [FOLLOWER]


@pytest.mark.parametrize(
    ("first", "second"),
    [
        (PLUG, follows("d0")),
        (PLUG, both(follows("d0"), NIGHT, join="or")),
        (both(PLUG, NIGHT), both(follows("d0"), PLUG, join="or")),
        (both(PLUG, NIGHT, join="or"), both(follows("d0"), PLUG)),
        ({**PLUG, "wait": 5}, both(follows("d0"), PLUG, join="or")),
        (unless(PLUG, MORNING), both(follows("d0"), PLUG, join="or")),
        ({**PLUG, "trial_until": "2099-01-01T00:00:00+00:00"}, both(follows("d0"), PLUG, join="or")),
        (PLUG, both({"rule": "not", "condition": follows("d0")}, PLUG)),
        # Each device counts these minutes for itself.
        ({"rule": "away", "minutes": 5}, both(follows("d0"), {"rule": "away", "minutes": 5}, join="or")),
        ({"rule": "switch"}, both(follows("d0"), {"rule": "switch"}, join="or")),
        (PLUG, both(follows("gone"), PLUG, join="or")),
    ],
)
def test_a_follower_that_adds_something(first: dict, second: dict) -> None:
    assert FOLLOWER not in keys(first, second)


def test_a_switch_that_another_device_must_have_on() -> None:
    must = {"rule": "must_stay_on", "entity": "switch.plug"}
    assert look(must, PLUG) == [
        {"for": "device", "id": "d1", "hint": True, "key": SHARED, "entity": "switch.plug", "device": "d0"}
    ]
    assert keys(must, both(NIGHT, PLUG)) == [SHARED]
    assert keys(must, {**PLUG, "entity": "switch.other"}) == []
    assert keys({"rule": "must_stay_on"}, PLUG) == []


def test_an_automation_that_switches_off_what_must_stay_on() -> None:
    must = {"rule": "must_stay_on", "entity": "switch.plug"}
    off = Automation("automation.x", "Night", turns_off=frozenset({"switch.plug"}))
    assert look(must, automations=(off,)) == [
        {"for": "device", "id": "d0", "hint": True, "key": TURNS_OFF, "entity": "switch.plug", "automation": "Night"}
    ]
    # Off and on again is how somebody restarts a router.
    again = Automation("automation.y", "Restart", frozenset({"switch.plug"}), frozenset({"switch.plug"}))
    assert keys(must, automations=(again,)) == []
    assert keys({**must, "entity": "switch.other"}, automations=(off,)) == []


def turns_on(at: str, days: frozenset[str] | None = None, **more: Any) -> tuple[Automation, ...]:
    clock_time = time.fromisoformat(at)
    return (Automation("automation.x", "Evening desk", frozenset({"switch.plug"}), at=((clock_time, days),), **more),)


def test_an_automation_that_turns_a_plug_on_when_the_rule_needs_it_off() -> None:
    rule = both(NIGHT, PLUG)
    assert look(rule, automations=turns_on("23:05")) == [
        {
            "for": "device",
            "id": "d0",
            "hint": True,
            "key": TURNS_ON,
            "entity": "switch.plug",
            "automation": "Evening desk",
            "time": "23:05",
        }
    ]
    # At the end of its hours, or outside them, nothing is in the way.
    assert keys(rule, automations=turns_on("07:00")) == []
    assert keys(rule, automations=turns_on("19:00")) == []
    # A plug that goes on is how a rule with nothing but the plug ends.
    assert keys(PLUG, automations=turns_on("23:05")) == []
    assert keys(both(NIGHT, PLUG, join="or"), automations=turns_on("23:05")) == []
    # By the days.
    weekend = both({**NIGHT, "days": ["sat"]}, PLUG)
    assert keys(weekend, automations=turns_on("23:05", frozenset({"mon"}))) == []
    assert keys(weekend, automations=turns_on("23:05", frozenset({"mon", "sat"}))) == [TURNS_ON]
    # The rule switches that automation off itself, or it switches the plug off as well.
    assert keys({**rule, "automations": ["automation.x"]}, automations=turns_on("23:05")) == []
    assert keys(rule, automations=turns_on("23:05", turns_off=frozenset({"switch.plug"}))) == []
    # A third condition that nobody knows can be what decides.
    assert keys(both(NIGHT, PLUG, {"rule": "away"}), automations=turns_on("23:05")) == []


def test_what_is_wrong_goes_before_the_hints_and_hides_those_of_its_own_rule() -> None:
    must = {"rule": "must_stay_on", "entity": "switch.plug"}
    assert [(f["id"], f["key"]) for f in look(must, PLUG, both(NIGHT, MORNING, PLUG))] == [
        ("d2", NEVER),
        ("d1", SHARED),
    ]


# ---------------------------------------------------------------------- automations


def test_what_an_automation_switches() -> None:
    config = {
        "triggers": [{"trigger": "state", "entity_id": "switch.of_the_trigger"}],
        "conditions": [{"condition": "state", "entity_id": "switch.c", "state": "on"}],
        "actions": [
            {"action": "switch.turn_on", "target": {"entity_id": "switch.a"}},
            {"service": "homeassistant.turn_off", "data": {"entity_id": ["switch.b", "switch.d"]}},
            {"action": "switch.turn_on", "entity_id": "switch.old, switch.older"},
            {"action": "switch.toggle", "target": {"entity_id": "switch.toggled"}},
            {"action": "switch.turn_on", "target": {"entity_id": "switch.disabled"}, "enabled": False},
            {"action": "switch.turn_on", "target": {"area_id": "study"}},
            {"action": "{{ x }}", "target": {"entity_id": "switch.template"}},
            {"type": "turn_off", "device_id": "x", "domain": "switch", "entity_id": "0123"},
            {
                "choose": [
                    {"conditions": [], "sequence": [{"action": "light.turn_on", "target": {"entity_id": "light.a"}}]}
                ]
            },
            {"if": [], "then": [{"action": "switch.turn_off", "target": {"entity_id": "switch.then"}}], "else": []},
            {"wait_for_trigger": [{"action": "switch.turn_on", "entity_id": "switch.waited"}]},
        ],
    }
    on, off = switches(config, {"0123": "switch.device"}.get)
    assert on == {"switch.a", "switch.old", "switch.older", "light.a"}
    assert off == {"switch.b", "switch.d", "switch.device", "switch.then"}
    single = {"action": {"service": "switch.turn_on", "target": {"entity_id": "switch.a"}}}
    assert switches(single, str) == ({"switch.a"}, set())
    for broken in (None, [], {}, {"actions": "x"}, {"actions": [1, None, {"target": 5, "action": "a.turn_on"}]}):
        assert switches(broken, str) == (set(), set())


def test_when_an_automation_starts() -> None:
    timed = {"trigger": "time", "at": "23:05:00"}
    assert starts_at({"triggers": [timed]}) == ((time(23, 5), None),)
    assert starts_at({"trigger": {"platform": "time", "at": ["06:00", "input_datetime.x"]}}) == ((time(6), None),)
    assert starts_at({"triggers": [{**timed, "weekday": "mon"}]}) == ((time(23, 5), frozenset({"mon"})),)
    assert starts_at({"triggers": [{**timed, "enabled": False}, {"trigger": "sun"}]}) == ()
    # Its conditions can keep it from running.
    assert starts_at({"triggers": [timed], "conditions": ["{{ false }}"]}) == ()
    assert starts_at(None) == () and starts_at({"triggers": [timed], "conditions": []}) != ()


# ---------------------------------------------------------------------- right, and in time


def _some_rule(pick: random.Random) -> dict:
    def clock_time() -> str:
        return f"{pick.randrange(24):02}:{pick.choice((0, 15, 30, 45)):02}"

    def condition() -> dict:
        kind = pick.choice(("times", "times", "dates", "plug", "state", "on_duty", "room", "gone"))
        if kind in ("times", "on_duty"):
            days = pick.sample(["mon", "tue", "wed", "thu", "fri", "sat", "sun"], pick.randint(1, 7))
            own = {"on_duty": True} if kind == "on_duty" else {}
            return {"rule": "times", "start": clock_time(), "end": clock_time(), "days": days, **own}
        if kind == "dates":
            first, last = f"{pick.randint(1, 12):02}-{pick.randint(1, 28):02}", f"{pick.randint(1, 12):02}-28"
            return {"rule": "dates", "start": first, "end": last}
        if kind == "room":
            return {"rule": "room", "room": "study", "minutes": pick.choice((10, 30))}
        if kind == "gone":
            return {"rule": "gone", "device": "ap", "minutes": pick.choice((10, 30))}
        return PLUG if kind == "plug" else state("switch.plug", pick.choice(("on", "off")))

    rule = both(*(condition() for _ in range(pick.randint(2, 3))), join=pick.choice(("and", "or")))
    if pick.random() < 0.3:
        rule = unless(rule, {"rule": "times", "start": clock_time(), "end": clock_time()})
    return RULE_SCHEMA(rule)


def test_what_is_found_is_so() -> None:
    """Hundreds of rules, each looked at every quarter of an hour for a year with its plug on and off and its room
    empty and not."""
    pick = random.Random(67)
    counted = {NEVER: 0, ALWAYS: 0, AT_ONCE: 0, NEVER_EXCEPTION: 0}
    for _ in range(200):
        rule = _some_rule(pick)
        found = keys(rule)
        # Most rules have nothing: of those there is nothing to prove.
        if not found:
            continue
        members = everything(rule)
        judges = [_judge(member, LONDON, ([], [])) for member in members]
        seen = set()
        for quarter in range(0, 366 * 96, 7):
            at = NOW + timedelta(minutes=15 * quarter)
            for plug, empty in (("on", 0), ("off", 0), ("on", 20), ("off", 20), ("on", 60), ("off", 60)):
                said = [
                    judge(at)
                    if judge
                    else plug == "off"
                    if member["rule"] == "plug_off"
                    else empty >= member["minutes"]
                    if member["rule"] in ("room", "gone")
                    else (member["state"] == plug) != bool(member.get("negate"))
                    for judge, member in zip(judges, members, strict=True)
                ]
                seen.add(combine(rule, [(one, "") for one in said])[0])
            if len(seen) == 2:
                break
        assert seen == {found[0] == ALWAYS}, (rule, found)
        counted[found[0]] += 1
    assert counted[NEVER] and counted[AT_ONCE]


def test_two_hundred_rules_in_time() -> None:
    """All of them different. Of twenty the whole year has to be looked at, with the sun in it."""
    slow = [
        both({"rule": "sun_down", "start_offset": index}, MORNING | {"start": f"08:{index:02}"}, WINTER, NIGHT)
        for index in range(20)
    ]
    usual = [both({**NIGHT, "start": f"22:{index % 60:02}"}, PLUG, wait=index // 60) for index in range(180)]
    began = clock.monotonic()
    assert keys(*slow, *usual, sun=suns()) == [NEVER] * 20
    assert clock.monotonic() - began < 15


def test_it_gives_up_when_it_takes_too_long() -> None:
    subjects = tuple(Subject("device", str(index), NIGHT) for index in range(3))
    with pytest.raises(PastError):
        check(Question(NOW, LONDON, subjects), Deadline(0))


# ---------------------------------------------------------------------- in Home Assistant


def test_what_never_goes_off_duty_unloads_nothing() -> None:
    must = Subject("device", "m", {"rule": "must_stay_on"}, unloads=((UNLOADS_SPARE, "switch.spare", ("d", "e")),))

    def said(rule: dict) -> list[str]:
        others = (Subject("device", "d", rule), Subject("device", "e", PLUG))
        return [one["key"] for one in check(Question(NOW, LONDON, (must, *others)), Deadline(30))]

    assert said(NIGHT) == [UNLOADS_SPARE]
    assert said(both(NIGHT, MORNING)) == [NEVER]
    assert said({"rule": "times", "start": "08:00", "end": "08:00"}) == [ALWAYS, UNLOADS_SPARE]


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    install_fake(hass)
    keys = ("tv", "printer", "freezer")
    for key in keys:
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in keys}


async def _check(client: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/check"})
    return await client.receive_json()


async def test_the_command(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any, caplog: pytest.LogCaptureFixture
) -> None:
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("switch.freezer", "on")
    await async_setup_component(
        hass,
        "automation",
        {
            "automation": [
                {
                    "id": "secret",
                    "alias": "Secret evening",
                    "triggers": [{"trigger": "time", "at": "23:05:00"}],
                    "actions": [{"action": "switch.turn_on", "target": {"entity_id": "switch.plug"}}],
                },
                {
                    "id": "off",
                    "alias": "Secret saving",
                    "triggers": [{"trigger": "state", "entity_id": "switch.plug"}],
                    "actions": [{"action": "switch.turn_off", "target": {"entity_id": "switch.freezer"}}],
                },
            ]
        },
    )
    label = lr.async_get(hass).async_create("Seasonal")
    tv, printer, freezer = home.values()
    od = await add_off_duty(
        hass,
        {
            tv: both(NIGHT, PLUG),
            printer: both(NIGHT, MORNING, note="Secret note"),
            freezer: {"rule": "must_stay_on", "entity": "switch.freezer"},
        },
        groups=[{"label": label.label_id, **both(NIGHT, MORNING)}],
    )
    await evaluate(hass, od)
    options, client = dict(od.options), await hass_ws_client(hass)
    answer = (await _check(client))["result"]
    assert answer["rules"] == 3 and answer["skipped"] == 1  # the label has no device
    assert [(f["id"], f["key"], f["hint"], f.get("automation")) for f in answer["findings"]] == [
        (printer, NEVER, False, None),
        (tv, TURNS_ON, True, "Secret evening"),
        (freezer, TURNS_OFF, True, "Secret saving"),
    ]
    assert dict(od.options) == options
    # Not one that is switched off.
    await hass.services.async_call("automation", "turn_off", {"entity_id": "automation.secret_evening"}, blocking=True)
    assert [f["key"] for f in (await _check(client))["result"]["findings"]] == [NEVER, TURNS_OFF]
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    assert not [r for r in caplog.records if r.name.startswith("custom_components.off_duty") and "ecret" in r.message]


async def test_what_is_told_elsewhere_is_not_told_again(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    tv, printer, freezer = home.values()
    never = both(NIGHT, MORNING)
    od = await add_off_duty(
        hass,
        {
            tv: both(NIGHT, MORNING, {"rule": "follows", "device": "gone"}),
            printer: {**never, "trial_until": "2099-01-01T00:00:00+00:00"},
            freezer: never,
        },
    )
    await evaluate(hass, od)
    assert od.runtime_data.devices[tv].health
    answer = (await _check(await hass_ws_client(hass)))["result"]
    assert (answer["rules"], answer["skipped"]) == (1, 2)
    assert [f["id"] for f in answer["findings"]] == [freezer]


async def test_one_at_a_time_and_a_failure_ends_it(
    hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any
) -> None:
    await add_off_duty(hass, {home["tv"]: NIGHT})
    client = await hass_ws_client(hass)
    hass.data["off_duty"]["checking"] = True
    assert (await _check(client))["error"]["code"] == "busy"
    hass.data["off_duty"]["checking"] = False
    with patch.object(module, "check", side_effect=PastError("too_slow")):
        assert (await _check(client))["error"]["code"] == "too_slow"
    with patch.object(module, "check", side_effect=RuntimeError("Secret")):
        answer = await _check(client)
    assert answer["error"]["code"] == "check_failed" and "Secret" not in str(answer)
    assert (await _check(client))["result"]["findings"] == []


async def test_the_sun_of_home_assistant(hass: HomeAssistant, home: dict[str, str], hass_ws_client: Any) -> None:
    rule = both({"rule": "sun_down"}, {"rule": "times", "start": "12:00", "end": "13:00"})
    await add_off_duty(hass, {home["tv"]: rule})
    client = await hass_ws_client(hass)
    await hass.config.async_set_time_zone("Europe/London")
    hass.config.latitude, hass.config.longitude = 51.5, 0.0
    assert [f["key"] for f in (await _check(client))["result"]["findings"]] == [NEVER]
    # Where it stays dark at noon in the winter, and where that cannot be told.
    hass.config.latitude = 78.2
    assert (await _check(client))["result"]["findings"] == []


@pytest.mark.parametrize(
    ("rules", "found"),
    [
        ({"tv": PLUG, "lamp": PLUG}, True),
        # One that includes the others of its integration.
        ({"tv": {**PLUG, "whole_integration": True}}, True),
        # It stays loaded: for the other device, which has no rule or must stay on, or because a rule says so.
        ({"tv": PLUG}, False),
        ({"tv": PLUG, "lamp": {"rule": "must_stay_on"}}, False),
        ({"tv": PLUG, "lamp": {**PLUG, "mark_only": True}}, False),
        ({"tv": PLUG, "lamp": {**PLUG, "trial_until": "2099-01-01T00:00:00+00:00"}}, False),
        # Nor when the way back can only be seen while it is loaded, or a value that is watched is read from it.
        ({"tv": PLUG, "lamp": {"rule": "plug_off", "entity": "switch.own"}}, False),
        ({"tv": PLUG, "lamp": PLUG, "value": True}, False),
    ],
)
async def test_a_switch_or_spare_that_off_duty_may_unload(
    hass: HomeAssistant, hass_ws_client: Any, rules: dict[str, Any], found: bool
) -> None:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["tv", "lamp"])
    await add_fake_entry(hass, ["freezer"])
    registry = er.async_get(hass)
    tv, freezer = device_id(hass, "tv"), device_id(hass, "freezer")
    for name in ("shared", "spare", "own"):
        registry.async_get_or_create("switch", "test", name, suggested_object_id=name, config_entry=entry, device_id=tv)
        hass.states.async_set(f"switch.{name}", "on")
    registry.async_get_or_create("sensor", "test", "t", suggested_object_id="t", config_entry=entry, device_id=tv)
    hass.states.async_set("sensor.t", "4")
    hass.states.async_set("switch.plug", "on")
    must = {"rule": "must_stay_on", "entity": "switch.shared", "spare": "switch.spare"}
    if rules.pop("value", False):
        must |= {"value_entity": "sensor.t", "value_above": 8}
    await add_off_duty(hass, {freezer: must, **{device_id(hass, key): rule for key, rule in rules.items()}})
    answer = (await _check(await hass_ws_client(hass)))["result"]["findings"]
    assert [(one["key"], one["entity"], one["device"], one["id"], one["hint"]) for one in answer] == (
        [
            (UNLOADS_SWITCH, "switch.shared", tv, freezer, True),
            (UNLOADS_SPARE, "switch.spare", tv, freezer, True),
        ]
        if found
        else []
    )
