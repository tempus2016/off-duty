"""A condition that is turned round: off duty while an entity is NOT in a state, while somebody is home."""

from __future__ import annotations

import importlib.util
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import TURNABLE
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.past import Deadline, replay
from custom_components.off_duty.planned import describe
from custom_components.off_duty.rule_health import renamed
from custom_components.off_duty.rules import (
    CalendarEvent,
    PowerTrack,
    ahead,
    closed,
    combine,
    conditions,
    ends_at,
    parts,
    rule_says_off,
    stored,
    windows,
)
from custom_components.off_duty.transfer import _too_long
from custom_components.off_duty.websocket import _CONDITIONS, GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
MODE = "input_select.house_mode"
GUEST = {"rule": "entity", "entity": MODE, "state": "Guest"}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
COLD = {"rule": "number", "entity": "sensor.outside", "below": 5.0, "minutes": 10.0}
WORK = {"rule": "calendar", "entity": "calendar.work"}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}


def turned(condition: dict, **more: Any) -> dict:
    """The condition turned round, as it is kept."""
    return {"rule": "not", "condition": condition, **more}


def flat(condition: dict) -> dict:
    """And as everything reads it."""
    return {**condition, "negate": True}


def says(rule: dict, track: PowerTrack | None = None, now: datetime = NOW, **about: Any) -> tuple[bool, str]:
    more = {"entity_state": None, "sun_state": None, "switch_on": False, **about}
    return rule_says_off(rule, local=now, now=now, track=track or PowerTrack(), **more)


# ---------------------------------------------------------------------- the shape


def test_one_reader_opens_it_wherever_it_is() -> None:
    assert conditions(turned(GUEST, boot_delay=5)) == [flat(GUEST)]
    assert conditions({**PLUG_OFF, "join": "and", "second": turned(GUEST)}) == [PLUG_OFF, flat(GUEST)]
    assert parts(turned(GUEST, join="and", second=PLUG_OFF)) == ("and", [("and", [flat(GUEST)]), ("and", [PLUG_OFF])])
    rule = {
        "rule": "combined",
        "join": "and",
        "conditions": [PLUG_OFF, turned(COLD), {"join": "or", "conditions": [turned(GUEST), WINTER]}],
        "wait": 3,
    }
    assert conditions(rule) == [PLUG_OFF, flat(COLD), flat(GUEST), WINTER]
    # And back as it was, also when it becomes a rule of one or two.
    assert stored(rule) == rule
    assert stored({"rule": "combined", "join": "or", "conditions": [turned(GUEST)], "wait": 3}) == turned(GUEST, wait=3)
    group = {"rule": "combined", "join": "or", "conditions": [{"join": "and", "conditions": [PLUG_OFF, turned(GUEST)]}]}
    assert stored(group) == {**PLUG_OFF, "join": "and", "second": turned(GUEST)}
    assert closed({**flat(GUEST), "boot_delay": 5}) == turned(GUEST, boot_delay=5)
    assert closed(GUEST) is GUEST


@pytest.mark.parametrize("inner", [None, "x", {}, PLUG_OFF, {"rule": "not", "condition": GUEST}, {"rule": "manual"}])
def test_nothing_to_turn_round_never_holds(inner: Any) -> None:
    """From edited storage: the device stays on duty."""
    (condition,) = conditions({"rule": "not", "condition": inner})
    assert says(condition, entity_state="on") == (False, "")


# ---------------------------------------------------------------------- the answer


def test_every_kind_gives_the_opposite() -> None:
    evening = datetime(2026, 12, 28, 19, 0, tzinfo=UTC)
    events = [CalendarEvent(NOW - timedelta(hours=1), NOW + timedelta(hours=1), "Shift")]
    for rule, holds, holds_not, reason in (
        (GUEST, {"entity_state": "guest"}, {"entity_state": "Home"}, f"Not: {MODE} is Guest"),
        ({**COLD, "minutes": 0}, {"entity_state": "2"}, {"entity_state": "7"},
         "Not: sensor.outside is under 5 °C for 0 min"),
        ({"rule": "away", "minutes": 0}, {"people": ["not_home"]}, {"people": ["home"]}, "Not: Nobody is home"),
        (WORK, {"entity_state": "on"}, {"entity_state": "off"}, "Not: During an event of calendar.work"),
        ({**WORK, "word": "shift"}, {"events": events}, {"events": []}, "Not: During an event of calendar.work"),
        ({"rule": "sun_down"}, {"sun_state": "below_horizon"}, {"sun_state": "above_horizon"}, "Not: The sun is down"),
        ({"rule": "sun_down", "below": -6}, {"sun_elevation": -9}, {"sun_elevation": 3}, "Not: The sun is below -6°"),
        ({"rule": "follows", "device": "tv"}, {"followed_off": (True, "TV")}, {"followed_off": (False, "TV")},
         "Not: TV is off duty"),
        ({"rule": "template", "template": "x"}, {"template_true": True}, {}, "Not: Its template is true"),
    ):  # fmt: skip
        assert says(rule, unit="°C", **holds)[0] and says(rule, unit="°C", **holds_not) == (False, ""), rule
        assert says(flat(rule), unit="°C", **holds) == (False, ""), rule
        assert says(flat(rule), unit="°C", **holds_not) == (True, reason), rule
    assert says(flat({"rule": "sun_down", "start_offset": 30}), now=evening, sun_state="below_horizon")[0] is False
    assert says(flat(WINTER)) == (False, "")
    assert says(flat(WINTER), now=datetime(2026, 7, 1, tzinfo=UTC)) == (True, "Not: Between 11-01 and 03-31")
    several = {"rule": "entity", "entity": MODE, "states": ["Guest", "Party"]}
    assert says(flat(several), entity_state="party") == (False, "")
    assert says(flat(several), entity_state="Home") == (True, f"Not: {MODE} is Guest / Party")


def test_in_a_reason_it_starts_small() -> None:
    rule = {**PLUG_OFF, "join": "and", "second": turned({"rule": "follows", "device": "tv"})}
    off, reason = combine(rule, [(True, "Its plug is off (switch.plug)"), (True, "Not: TV is off duty")])
    assert off and reason == "Its plug is off (switch.plug) and not: TV is off duty"


# ---------------------------------------------------------------------- when


def test_ahead_and_between_two_moments() -> None:
    summer = ahead(turned(WINTER), NOW, UTC)
    assert not summer["off_now"]
    assert (summer["off_at"], summer["on_at"]) == (
        datetime(2027, 4, 1, tzinfo=UTC),
        datetime(2027, 11, 1, tzinfo=UTC),
    )
    # What nobody can know ahead is named as turned round, whatever it is.
    night = {"rule": "times", "start": "23:00", "end": "07:00"}
    found = ahead({**night, "join": "and", "second": turned(GUEST)}, NOW, UTC)
    assert found["unknown"] == ["not"] and found["off_how"] == "earliest"

    planned = {"calendar.work": [CalendarEvent(NOW + timedelta(hours=2), NOW + timedelta(hours=5), "Shift")]}
    end = NOW + timedelta(hours=12)
    spans, may = windows(turned(WORK), NOW, end, UTC, planned=planned)
    assert not may and spans == [(NOW, NOW + timedelta(hours=2)), (NOW + timedelta(hours=5), end)]
    # An early start goes by this.
    assert ends_at(turned(WORK), NOW, end, UTC, [True], planned=planned) == NOW + timedelta(hours=2)
    assert windows(turned(WORK), NOW, end, UTC) is None


def test_the_past_is_turned_round_too() -> None:
    begin = NOW - timedelta(hours=6)

    def hours(rule: dict, *states: Any) -> list[tuple[float, bool | None]]:
        points = [(begin.timestamp() + 3600 * hour, state) for hour, state in enumerate(states)]
        found = replay(rule, points, begin, NOW, Deadline(5))
        # Every answer begins with one that is not known. When the first state said something, that is over at once.
        found = found[1:] if len(found) > 1 and found[1][0] == found[0][0] else found
        return [(round((at - begin.timestamp()) / 3600, 2), off) for at, off in found]

    # Unavailable keeps the last answer, before and after.
    assert hours(flat(GUEST), "Home", "unavailable", "Guest", "unavailable", "Home") == [
        (0, True),
        (2, False),
        (4, True),
    ]
    # The minutes are those of the condition: on duty 10 minutes after it got cold, off duty at once when it is not.
    assert hours(flat(COLD), "9", "2", "2", "9") == [(0, True), (1.17, False), (3, True)]
    # Cold from the first moment: nobody knows for how long already.
    assert hours(flat(COLD), "2", "9") == [(0, None), (0.17, False), (1, True)]
    away = flat({"rule": "away", "minutes": 5})
    assert hours(away, ["home"], ["not_home"], ["unknown"], ["home"]) == [(0, True), (1.08, False), (3, True)]
    assert hours(away, ["unknown"], ["home"]) == [(0, None), (1, True)]


def test_the_words_of_the_calendar() -> None:
    assert describe(turned(GUEST), {}) == f"Off duty not {MODE} is Guest."
    assert describe({**PLUG_OFF, "join": "and", "second": turned(WORK)}, {"calendar.work": "Work"}) == (
        "Off duty its plug is off (switch.plug) and not during an event of Work."
    )


# ---------------------------------------------------------------------- the manager


async def _watch(hass: HomeAssistant, rule: dict) -> tuple[Any, Any, Any]:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["speakers", "tv"])
    dev = device_id(hass, "speakers")
    od = await add_off_duty(hass, {dev: {"boot_delay": 0, "whole_integration": True, **rule}})
    return od, od.runtime_data.devices[dev], entry


async def test_an_outage_is_never_a_reason(hass: HomeAssistant) -> None:
    """Without a state an entity is in none of the states either. That may not have the device off duty."""
    od, state, entry = await _watch(hass, turned(GUEST))
    for missing in (None, "unavailable", "unknown"):
        if missing:
            hass.states.async_set(MODE, missing)
        await evaluate(hass, od)
        assert not state.off_duty and entry.state is ConfigEntryState.LOADED, missing

    hass.states.async_set(MODE, "Home")
    await evaluate(hass, od)
    assert state.off_duty and entry.state is ConfigEntryState.NOT_LOADED
    assert state.reason == f"Not: {MODE} is Guest"
    # The last answer stands on this side too.
    hass.states.async_set(MODE, "unavailable")
    await evaluate(hass, od)
    assert state.off_duty

    hass.states.async_set(MODE, "guest")
    await evaluate(hass, od)
    assert not state.off_duty
    hass.states.async_set(MODE, "unavailable")
    await evaluate(hass, od)
    assert not state.off_duty


async def test_an_entity_that_is_gone_leaves_it_on_duty(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set(MODE, "Home")
    od, state, _ = await _watch(hass, turned(GUEST))
    await evaluate(hass, od)
    assert state.off_duty
    hass.states.async_remove(MODE)
    await evaluate(hass, od)
    assert state.off_duty
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == "entity_gone"


async def test_the_minutes_are_those_of_the_condition(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    hass.states.async_set("sensor.outside", "2")
    od, state, _ = await _watch(hass, turned(COLD))
    await evaluate(hass, od)
    # Seen for the first time: it may have been cold for hours. Nothing is unloaded for that.
    assert not state.off_duty and not state.checks[0].known
    # The panel does not count down to something that does not come.
    shown = WhyNot(hass, state.device_id).answer(od.runtime_data)["items"][0]["conditions"][0]
    assert shown["counts_until"] is None and shown["how"] == "answered" and not shown["off"]
    freezer.tick(timedelta(minutes=11))
    await evaluate(hass, od)
    assert not state.off_duty and state.checks[0].known

    # Off duty at once when it is not cold, and until it has been cold for 10 minutes.
    hass.states.async_set("sensor.outside", "8")
    await evaluate(hass, od)
    assert state.off_duty and state.reason == "Not: sensor.outside is under 5 for 10 min"
    hass.states.async_set("sensor.outside", "3")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=9))
    await evaluate(hass, od)
    assert state.off_duty
    freezer.tick(timedelta(minutes=2))
    await evaluate(hass, od)
    assert not state.off_duty


async def test_somebody_nobody_can_find_changes_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    person = "person.alex"

    def at(where: str) -> None:
        hass.states.async_set(person, where, {"device_trackers": ["device_tracker.phone"]})

    at("unknown")
    od, state, _ = await _watch(hass, turned({"rule": "away", "person": person, "minutes": 5.0}))
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=10))
    await evaluate(hass, od)
    assert not state.off_duty
    at("home")
    await evaluate(hass, od)
    assert state.off_duty
    at("unknown")
    freezer.tick(timedelta(minutes=10))
    await evaluate(hass, od)
    assert state.off_duty
    at("not_home")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert not state.off_duty
    at("unknown")
    await evaluate(hass, od)
    assert not state.off_duty


@pytest.mark.parametrize(
    ("condition", "problem"),
    [
        ({"rule": "follows", "device": "gone"}, "follow_gone"),
        ({"rule": "away", "person": "person.gone", "minutes": 5.0}, "away_gone"),
        ({"rule": "calendar", "entity": "calendar.gone"}, "calendar_gone"),
    ],
)
async def test_what_cannot_work_leaves_it_on_duty(hass: HomeAssistant, condition: dict, problem: str) -> None:
    od, state, _ = await _watch(hass, turned(condition))
    await evaluate(hass, od)
    assert not state.off_duty and state.problem == problem
    assert state.checks[0].how == "broken"


async def test_on_duty_with_another_device(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["speakers"])
    await add_fake_entry(hass, ["tv"])
    speakers, tv = device_id(hass, "speakers"), device_id(hass, "tv")
    hass.states.async_set("switch.plug", "off")
    rules = {speakers: turned({"rule": "follows", "device": tv}), tv: {**PLUG_OFF, "boot_delay": 0}}
    od = await add_off_duty(hass, rules)
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert devices[tv].off_duty and not devices[speakers].off_duty
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    assert not devices[tv].off_duty and devices[speakers].off_duty


# ---------------------------------------------------------------------- saving


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_saving(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["speakers"])
    dev = device_id(hass, "speakers")
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    client = await hass_ws_client(hass)

    async def error(rule: dict) -> str | None:
        answer = await _call(client, "rule/set", device_id=dev, rule=rule)
        await hass.async_block_till_done()
        return None if answer["success"] else answer["error"]["code"]

    for wrong in (
        {"rule": "not"},
        turned({}),
        turned("x"),
        turned([GUEST]),
        turned({"rule": "entity", "entity": MODE}),
        turned(turned(GUEST)),
        turned(PLUG_OFF),
        turned({"rule": "times", "start": "23:00", "end": "07:00"}),
        turned({"rule": "manual"}),
        turned({**GUEST, "boot_delay": 5}),
        turned({**GUEST, "second": PLUG_OFF, "join": "and"}),
        turned({"rule": "combined", "join": "and", "conditions": [GUEST]}),
        # It is written in one way only: an older Off Duty would read this one the other way round.
        flat(GUEST),
        {**PLUG_OFF, "join": "and", "second": flat(GUEST)},
        {**PLUG_OFF, "condition": GUEST},
    ):
        assert await error(wrong) == "invalid_format", wrong
    assert od.options["devices"][dev] == PLUG_OFF
    # An entity of the device itself is refused in there too.
    assert await error(turned({"rule": "follows", "device": dev})) == "follow_self"

    whole = {
        "rule": "combined",
        "join": "and",
        "conditions": [PLUG_OFF, {"join": "or", "conditions": [turned(GUEST), turned(COLD)]}],
    }
    for rule in (turned(GUEST), {**PLUG_OFF, "join": "or", "second": turned(WINTER)}, whole):
        assert await error(rule) is None, rule
        assert od.options["devices"][dev] == rule


def test_a_label_has_it_too_and_only_the_kinds_that_can() -> None:
    assert GROUP_RULE_SCHEMA(turned(GUEST)) == turned(GUEST)
    assert RULE_SCHEMA(turned(WINTER, start_early=5))["start_early"] == 5
    assert "start_early" not in RULE_SCHEMA(turned(GUEST, start_early=5))
    # Every kind of condition was thought about.
    assert set(_CONDITIONS) - TURNABLE == {
        "not", "attribute", "times", "weeks", "plug_off", "plug_power", "no_answer", "idle", "room", "gone", "saved",
    }  # fmt: skip


async def test_the_options_flow(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["speakers"])
    dev = device_id(hass, "speakers")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def form(kind: str) -> dict[str, Any]:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        return await options.async_configure(flow["flow_id"], {"device": dev, "rule": kind})

    assert "negate" not in (await form("plug_off"))["data_schema"].schema
    flow = await form("entity")
    typed = {"entity": MODE, "state": ["Guest"], "negate": True, "boot_delay": 30}
    result = await options.async_configure(flow["flow_id"], typed)
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == turned(GUEST, boot_delay=30)


# ---------------------------------------------------------------------- everything that goes through a rule by itself


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    hass.states.async_set(MODE, "Home", {"friendly_name": "House mode"})
    assert await why(hass, [flat(GUEST)], None) == "not: House mode: Guest"
    assert await why(hass, [flat({"rule": "away"})], None) == "not: nobody is home"
    assert await why(hass, [flat({"rule": "follows", "device": "TV"})], None) == "TV is on duty"
    assert await why(hass, [flat({"rule": "away"})], None, "de") == "nicht: niemand ist zu Hause"


async def test_who_sees_what(hass: HomeAssistant) -> None:
    secret = {**WORK, "word": "Dentist"}
    shown = redacted_rule(turned({**GUEST, "state": "Grandma"}), Aliases(hass))
    assert shown["condition"]["state"] == "state_1" and MODE not in str(shown)
    assert "Dentist" not in str(redacted_rule(turned(secret), Aliases(hass)))
    # Somebody who only looks: neither a word nor a template, wherever it is.
    template = {"rule": "template", "template": "{{ secret }}"}
    rule = turned(secret, join="and", second=turned(template))
    seen = for_reader({"devices": [{"id": "a", "rule": rule}]})["devices"][0]["rule"]
    assert seen["condition"] == {**WORK, "word": ""}
    assert seen["second"] == turned({"rule": "template", "template": ""})


def test_a_new_name_is_followed_inside_it() -> None:
    rule = {
        "rule": "combined",
        "join": "or",
        "conditions": [PLUG_OFF, {"join": "and", "conditions": [turned(GUEST), PLUG_OFF]}],
    }
    assert conditions(renamed(rule, MODE, "input_select.new"))[1]["entity"] == "input_select.new"
    assert renamed(turned(GUEST), MODE, "input_select.new") == turned({**GUEST, "entity": "input_select.new"})


def test_the_largest_rule_fits_in_a_file() -> None:
    pair = {"join": "or", "conditions": [turned(GUEST), turned(COLD)]}
    largest = {"rule": "combined", "join": "and", "conditions": [pair, pair, pair]}
    assert _too_long(largest) is None and RULE_SCHEMA(largest) == largest


# ---------------------------------------------------------------------- an older Off Duty


def _version(tag: str, tmp_path: Path) -> Any:
    """The rules of an older version, from git. A copy without its tags, as in CI, has none."""
    package = tmp_path / "old_off_duty"
    package.mkdir()
    (package / "__init__.py").touch()
    for name in ("const.py", "rules.py"):
        asked = ["git", "show", f"{tag}:custom_components/off_duty/{name}"]
        found = subprocess.run(asked, cwd=Path(__file__).parent, capture_output=True, check=False)
        if found.returncode:
            pytest.skip(f"{tag} is not in this copy of the repository")
        (package / name).write_bytes(found.stdout)
    for name in ("old_off_duty", "old_off_duty.const", "old_off_duty.rules"):
        at = package / f"{name.partition('.')[2] or '__init__'}.py"
        spec = importlib.util.spec_from_file_location(name, at)
        assert spec and spec.loader
        sys.modules[name] = module = importlib.util.module_from_spec(spec)
        spec.loader.exec_module(module)
    return sys.modules["old_off_duty.rules"]


@pytest.mark.parametrize("state", ["Guest", "Home", "unavailable", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    """1.0.1 does not check stored rules at its start. It must not do the opposite of what they say."""
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict, plug: str) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=plug if condition["rule"] == "plug_off" else state,
                sun_state=None,
                switch_on=False,
                local=NOW,
                now=NOW,
                track=old.PowerTrack(),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    either = {"join": "or", "conditions": [turned(GUEST), PLUG_OFF]}
    both = {"join": "and", "conditions": [turned(GUEST), PLUG_OFF]}
    for rule in (
        turned(GUEST),
        turned(GUEST, join="or", second=PLUG_OFF),
        {**PLUG_OFF, "join": "or", "second": turned(GUEST)},
        {"rule": "combined", "join": "and", "conditions": [either, PLUG_OFF]},
        {"rule": "combined", "join": "or", "conditions": [either, both]},
    ):
        assert answer(rule, "on") is False, rule
    # Joined by "and" it never holds, whatever the plug says. By "or" the plug still counts, as it should.
    assert answer({**PLUG_OFF, "join": "and", "second": turned(GUEST)}, "off") is False
    assert answer({**PLUG_OFF, "join": "or", "second": turned(GUEST)}, "off") is True
    # What the shape is for: with one more key it would do the opposite.
    assert answer(flat(GUEST), "on") is (state == "Guest")
