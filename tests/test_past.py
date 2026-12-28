"""Test on the past: what a rule would have done in the last 10 days, from what the recorder kept."""

from __future__ import annotations

import asyncio
import json
import random
import threading
from datetime import UTC, datetime, timedelta
from typing import Any
from unittest.mock import AsyncMock, patch
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.recorder import Recorder
from homeassistant.components.recorder.db_schema import RecorderRuns, States
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.recorder import session_scope
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.components.recorder.common import async_wait_recording_done

from custom_components.off_duty import past
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.past import (
    DAY,
    LEAD,
    MAYBE,
    OFF,
    ON,
    UNKNOWN,
    Deadline,
    PastError,
    Question,
    lane,
    points_of,
    result,
    spans_of,
    unloaded_lane,
)
from custom_components.off_duty.rules import (
    CalendarEvent,
    PowerTrack,
    combine,
    conditions,
    last_stands,
    rule_says_off,
    wait_of,
)
from custom_components.off_duty.suggestions import Change, Span

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

ZONE = ZoneInfo("Europe/Amsterdam")
NOW = datetime(2026, 12, 24, 14, 20, tzinfo=ZONE).astimezone(UTC)
HOUR, MINUTE = 3600, 60
OWN = "sensor.monitor"
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
NIGHTS = {"rule": "times", "start": "23:00", "end": "07:00"}


def ts(text: str, zone: ZoneInfo = ZONE) -> float:
    return datetime.fromisoformat(text).replace(tzinfo=zone).timestamp()


def changes(*some: tuple[str | float, str]) -> list[Change]:
    return [Change(ts(at) if isinstance(at, str) else at, state, None) for at, state in some]


def ask(rule: dict[str, Any], now: datetime = NOW, days: int = 10, boot_delay: float = 60, **more: Any) -> Question:
    told = {"plug_off", "plug_power", "entity", "number"}
    worked_out = {"times", "dates", "sun_down", "calendar"}
    reads = [
        [c["entity"]] if c["rule"] in told else [] if c["rule"] in worked_out else more.get("people")
        for c in conditions(rule)
    ]
    more.pop("people", None)
    return Question(rule, now, days, ZONE, boot_delay, reads, own=[OWN], **more)


def run(
    question: Question,
    history: dict[str, list[Change]] | None = None,
    own: list[Change] | None = None,
    sensors: dict[str, list[tuple[float, bool]]] | None = None,
    runs: Any = None,
) -> dict[str, Any]:
    """The answer, with the state each entity has now taken from the end of its history."""
    history = {**(history or {}), OWN: own or []}
    for entity, some in history.items():
        question.current.setdefault(entity, (some[-1].at, some[-1].state) if some else None)
    mine = {OWN: history.pop(OWN)}
    answer = result(question, history, mine, sensors or {}, runs, Deadline(60))
    assert json.loads(json.dumps(answer)) == answer
    return answer


def times(answer: dict[str, Any], bar: str, kind: int) -> list[tuple[str, str]]:
    """The stretches of one kind on a bar, as local times."""
    segs = answer[bar]
    ends = [*(at for at, _ in segs[1:]), answer["now"]]

    def local(at: int) -> str:
        return datetime.fromtimestamp(answer["start"] + at, ZONE).strftime("%d %H:%M")

    return [(local(at), local(end)) for (at, said), end in zip(segs, ends, strict=True) if said == kind]


def nights(start: str, end: str, first: int = 12, last: int = 24) -> list[Change]:
    """A device that is off every night: from `start` on the day before to `end`."""
    some: list[tuple[str | float, str]] = [(f"2026-12-{first:02} 12:00", "on")]
    for day in range(first, last):
        some += [
            (f"2026-12-{day if start > '12' else day + 1:02} {start}", "unavailable"),
            (f"2026-12-{day + 1:02} {end}", "on"),
        ]
    return changes(*some)


# ---------------------------------------------------------------- the rule


def test_a_time_of_day_against_a_device_that_keeps_to_it() -> None:
    answer = run(ask(NIGHTS), own=nights("23:01", "06:59"))
    assert (answer["total"], answer["right"], answer["wrong"], answer["missed"], answer["untold"]) == (10, 10, 0, 0, 0)
    assert times(answer, "rule", OFF)[0] == ("14 23:00", "15 07:00")
    assert len(times(answer, "rule", OFF)) == 10
    assert answer["rule_known"] == answer["known"] == answer["now"] == 10 * DAY
    assert len(answer["midnights"]) == 10 and answer["not_told"] == []
    # Nothing to gain with other times.
    assert answer["better"] is None


def test_better_times_are_worked_out_with_the_same_test_and_only_offered() -> None:
    own = nights("23:41", "06:58")
    answer = run(ask(NIGHTS), own=own)
    assert (answer["total"], answer["right"], answer["wrong"]) == (10, 0, 10)
    better = answer["better"]
    assert (better["start"], better["end"], better["weekdays"]) == ("23:45", "07:00", None)
    assert (better["right"], better["total"]) == (10, 10)
    again = run(ask({**NIGHTS, "start": better["start"], "end": better["end"]}), own=own)
    assert (again["right"], again["total"], again["better"]) == (better["right"], better["total"], None)
    # Only for a rule that is one time of day, and nothing else.
    history = {"switch.plug": changes(("2026-12-01 00:00", "off"))}
    for rule in (
        {**NIGHTS, "join": "and", "second": PLUG},
        {**NIGHTS, "on_duty": True},
        {"rule": "dates", "start": "12-01", "end": "12-31"},
    ):
        assert run(ask(rule), history, own=own)["better"] is None, rule


def test_a_plug_the_wait_and_an_outage_the_rule_does_not_know() -> None:
    history = {
        "switch.plug": changes(
            ("2026-12-01 08:00", "on"),
            ("2026-12-16 20:00", "off"),
            ("2026-12-16 23:00", "on"),
            # Shorter than the wait: never off duty.
            ("2026-12-18 10:00", "off"),
            ("2026-12-18 10:10", "on"),
            ("2026-12-20 20:00", "off"),
        )
    }
    own = changes(
        ("2026-12-01 08:00", "on"),
        ("2026-12-16 20:01", "unavailable"),
        ("2026-12-16 23:00", "on"),
        ("2026-12-19 03:00", "unavailable"),
        ("2026-12-19 04:00", "on"),
        ("2026-12-20 20:01", "unavailable"),
    )
    answer = run(ask({**PLUG, "wait": 10}), history, own)
    assert times(answer, "rule", OFF) == [("16 20:10", "16 23:00"), ("20 20:10", "24 14:20")]
    assert (answer["total"], answer["right"], answer["missed"]) == (2, 2, 1)
    assert run(ask(PLUG), history, own)["total"] == 3


def test_minutes_that_began_before_the_record_are_not_known() -> None:
    rule = {"rule": "plug_power", "entity": "sensor.power", "watts": 5, "minutes": 60}
    power = changes(("2026-12-16 12:00", "2"), ("2026-12-16 18:00", "80"), ("2026-12-17 01:00", "1"))
    answer = run(ask(rule), {"sensor.power": power}, changes(("2026-12-01 00:00", "on")))
    assert times(answer, "rule", UNKNOWN) == [("14 14:20", "16 13:00")]
    assert times(answer, "rule", OFF) == [("16 13:00", "16 18:00"), ("17 02:00", "24 14:20")]
    # In kW, the sensor says something else.
    answer = run(
        ask(rule, watts={"sensor.power": 1000.0}), {"sensor.power": power}, changes(("2026-12-01 00:00", "on"))
    )
    assert times(answer, "rule", OFF) == []


def test_the_last_answer_stands_while_an_entity_is_unavailable() -> None:
    plug = changes(
        ("2026-12-10 00:00", "off"),
        ("2026-12-15 00:00", "unavailable"),
        ("2026-12-17 00:00", "on"),
        ("2026-12-18 00:00", "unknown"),
        ("2026-12-19 00:00", "off"),
    )
    answer = run(ask(PLUG), {"switch.plug": plug})
    assert times(answer, "rule", OFF) == [("14 14:20", "17 00:00"), ("19 00:00", "24 14:20")]
    # One that begins unavailable has no last answer.
    answer = run(ask(PLUG), {"switch.plug": changes(("2026-12-01 00:00", "unavailable"), ("2026-12-20 00:00", "off"))})
    assert times(answer, "rule", UNKNOWN) == [("14 14:20", "20 00:00")]
    # Nothing on record at all.
    answer = run(ask(PLUG), {"switch.plug": []})
    assert (answer["rule_known"], answer["total"]) == (0, 0)


def test_what_is_not_on_record_does_not_matter_when_the_other_condition_decides() -> None:
    plug = changes(("2026-12-20 12:00", "off"))
    answer = run(ask({**NIGHTS, "join": "and", "second": PLUG}), {"switch.plug": plug})
    assert times(answer, "rule", UNKNOWN)[0] == ("14 23:00", "15 07:00")
    assert len(times(answer, "rule", UNKNOWN)) == 6 and len(times(answer, "rule", OFF)) == 4
    answer = run(ask({**NIGHTS, "join": "or", "second": PLUG}), {"switch.plug": plug})
    assert times(answer, "rule", OFF)[0] == ("14 23:00", "15 07:00")
    assert times(answer, "rule", UNKNOWN)[0] == ("14 14:20", "14 23:00")


@pytest.mark.parametrize(
    "other",
    [
        {"rule": "template", "template": "{{ true }}"},
        {"rule": "no_answer", "host": "192.0.2.5"},
        {"rule": "follows", "device": "x"},
        {"rule": "switch"},
    ],
)
def test_a_condition_the_past_does_not_tell_is_named_and_never_counted(other: dict[str, Any]) -> None:
    own = nights("23:01", "06:59")
    answer = run(ask({**other, "join": "and", "second": NIGHTS}), own=own)
    assert answer["not_told"] == [other["rule"]]
    assert (answer["total"], answer["missed"]) == (0, 0)
    assert len(times(answer, "rule", MAYBE)) == 10 and not times(answer, "rule", OFF)
    answer = run(ask({**other, "join": "or", "second": NIGHTS}), own=own)
    assert (answer["total"], answer["right"], answer["missed"]) == (10, 10, 0)
    assert times(answer, "rule", ON) == []


def test_everybody_is_away_with_a_person_who_is_not_on_record() -> None:
    rule = {"rule": "away", "minutes": 30}
    history = {
        "person.a": changes(
            ("2026-12-01 00:00", "home"), ("2026-12-15 08:00", "not_home"), ("2026-12-19 18:00", "home")
        ),
        "person.b": changes(
            ("2026-12-17 08:00", "Work"), ("2026-12-18 08:00", "unavailable"), ("2026-12-20 08:00", "Work")
        ),
    }
    answer = run(ask(rule, people=["person.a", "person.b"]), history)
    # Known while A is home, whatever B does. Then not, until B is on record and the minutes are over.
    assert times(answer, "rule", ON) == [("14 14:20", "15 08:00"), ("19 18:00", "24 14:20")]
    assert times(answer, "rule", UNKNOWN) == [("15 08:00", "17 08:30")]
    assert times(answer, "rule", OFF) == [("17 08:30", "19 18:00")]


def test_events_of_a_calendar_the_sun_and_its_height() -> None:
    def at(text: str) -> datetime:
        return dt_util.utc_from_timestamp(ts(text))

    events = [
        CalendarEvent(at("2026-12-16 09:00"), at("2026-12-16 17:00"), "Shift"),
        CalendarEvent(at("2026-12-17 09:00"), at("2026-12-17 17:00"), "Dentist"),
    ]
    rule = {"rule": "calendar", "entity": "calendar.rota", "word": "shift"}
    answer = run(ask(rule, planned={"calendar.rota": events}))
    assert times(answer, "rule", OFF) == [("16 09:00", "16 17:00")]
    # A calendar that could not be read is no calendar without events.
    answer = run(ask(rule))
    assert answer["not_told"] == ["calendar"] and answer["total"] == 0

    days = range(8, 27)
    sun = [at(f"2026-12-{day:02} 16:30") for day in days], [at(f"2026-12-{day:02} 08:45") for day in days]
    answer = run(ask({"rule": "sun_down", "start_offset": 30, "end_offset": -15}, sun=sun))
    assert times(answer, "rule", OFF)[0] == ("14 17:00", "15 08:30")
    assert run(ask({"rule": "sun_down"}))["not_told"] == ["sun_down"]
    # Lower than 6 degrees for the first half of each UTC day.
    answer = run(ask({"rule": "sun_down", "below": 6}, height=lambda moment: 0.0 if moment.hour < 12 else 20.0))
    assert len(times(answer, "rule", OFF)) == 10


def test_the_clocks_change() -> None:
    """The night of 25 October 2026 has 02:00 to 03:00 twice."""
    now = datetime(2026, 10, 27, 12, tzinfo=ZONE).astimezone(UTC)
    answer = run(ask({"rule": "times", "start": "01:00", "end": "05:00"}, now=now, days=3))
    segs = answer["rule"]
    lasted = [segs[index + 1][0] - at for index, (at, kind) in enumerate(segs) if kind == OFF]
    assert lasted == [5 * HOUR, 4 * HOUR, 4 * HOUR]
    assert [b - a for a, b in zip(answer["midnights"], answer["midnights"][1:], strict=False)] == [25 * HOUR, DAY]


def test_the_answer_is_what_the_manager_would_have_said() -> None:
    """Random days, worked out step by step with the manager's own checks, and in one go."""
    rng = random.Random(57)
    rules = [
        {
            "rule": "combined",
            "join": "and",
            "wait": 7,
            "conditions": [
                {
                    "join": "or",
                    "conditions": [PLUG, {"rule": "number", "entity": "sensor.n", "below": 5, "minutes": 9}],
                },
                {"rule": "away", "minutes": 11},
            ],
        },
        {
            "rule": "plug_power",
            "entity": "sensor.n",
            "watts": 5,
            "minutes": 4,
            "wait": 3,
            "join": "or",
            "second": {"rule": "entity", "entity": "switch.plug", "state": "ON"},
        },
        {"rule": "number", "entity": "sensor.n", "above": 5, "join": "and", "second": {**NIGHTS, "on_duty": True}},
    ]
    begin = int(NOW.timestamp()) - DAY - int(LEAD.total_seconds())
    choices = {
        "switch.plug": ["on", "off", "unavailable"],
        "sensor.n": ["2", "9", "unavailable", "eco"],
        "person.a": ["home", "not_home", "unknown"],
        "person.b": ["home", "Work", "unavailable"],
    }
    calm = {"switch.plug": "on", "sensor.n": "7", "person.a": "home", "person.b": "home"}
    for rule in rules:
        for _ in range(6):
            history = {}
            for entity, words in choices.items():
                some, at = [Change(begin, calm[entity], None)], begin
                while (at := at + rng.randint(1, 60) * MINUTE) < NOW.timestamp():
                    some.append(Change(at, rng.choice(words), None))
                history[entity] = some
            question = ask(rule, days=1, people=["person.a", "person.b"])
            question.current = {entity: (some[-1].at, some[-1].state) for entity, some in history.items()}
            deadline = Deadline(60)
            found = lane(question, past.answers_of(question, history, deadline), deadline)
            assert {kind for _, kind in found} <= {ON, OFF}
            offs = spans_of(found, OFF, NOW.timestamp())

            # The manager: every 60 seconds here, because every moment of these days is a whole minute.
            members = conditions(rule)
            checks = [(False, PowerTrack()) for _ in members]
            held, off, wanted = None, False, []
            place = dict.fromkeys(history, 0)
            for at in range(begin, int(NOW.timestamp()), MINUTE):
                now = dt_util.utc_from_timestamp(at)
                for entity, some in history.items():
                    while place[entity] + 1 < len(some) and some[place[entity] + 1].at <= at:
                        place[entity] += 1
                state = {entity: some[place[entity]].state for entity, some in history.items()}
                for index, condition in enumerate(members):
                    entity = condition.get("entity")
                    if entity and last_stands(condition, state[entity]):
                        continue
                    track = checks[index][1]
                    said = rule_says_off(
                        condition,
                        entity_state=state.get(entity),
                        sun_state=None,
                        switch_on=False,
                        local=now.astimezone(ZONE),
                        now=now,
                        track=track,
                        people=[state["person.a"], state["person.b"]],
                    )[0]
                    checks[index] = (said, track)
                holds = combine(rule, [(said, "") for said, _ in checks])[0]
                held = (held or now) if holds else None
                off = holds and (off or now >= held + wait_of(rule))
                if at >= question.start:
                    wanted.append(off)
            mine = [
                any(low <= at < high for low, high in offs)
                for at in range(int(question.start), begin + DAY + int(LEAD.total_seconds()), MINUTE)
            ]
            assert mine == wanted
            assert any(wanted) and not all(wanted)


# ---------------------------------------------------------------- the device


def test_hours_in_which_off_duty_had_it_unloaded_say_nothing() -> None:
    own = nights("23:01", "07:01")
    # Its sensor says it was unloaded in the first nights, the log in two others.
    unloaded = [(ts(f"2026-12-{day:02} {clock}"), said) for day, clock, said in [(14, "23:02", True), (15, "07:01", False), (15, "23:02", True), (16, "07:01", False)]]  # fmt: skip
    lines = [
        Span(ts("2026-12-17 23:02"), ts("2026-12-18 07:01")),
        # Without a line that it was set up again: not known until the device was seen.
        Span(ts("2026-12-19 23:02"), None),
    ]
    answer = run(ask(NIGHTS, unloaded=lines), own=own, sensors={"binary_sensor.od": unloaded})
    assert times(answer, "real", UNKNOWN) == [
        ("14 23:02", "15 07:01"),
        ("15 23:02", "16 07:01"),
        ("17 23:02", "18 07:01"),
        ("19 23:02", "20 07:01"),
    ]
    assert (answer["total"], answer["right"], answer["untold"], answer["wrong"]) == (10, 6, 4, 0)
    assert answer["unloaded"] == 4 * (8 * HOUR - MINUTE)
    assert answer["known"] == answer["now"] - answer["unloaded"]


def test_a_sensor_that_said_unloaded_before_the_days_shown_and_still_does() -> None:
    question = ask(PLUG)
    lane_ = unloaded_lane(question, {"binary_sensor.od": [(question.start - 5, True)]}, [(question.start, True)])
    assert lane_ == [(question.start, True)]


def test_a_device_without_history_or_without_entities() -> None:
    answer = run(ask(NIGHTS), own=[])
    assert (answer["known"], answer["total"], answer["untold"]) == (0, 10, 10)
    question = ask(NIGHTS)
    question.own = []
    assert result(question, {}, {}, {}, None, Deadline(60))["known"] == 0


def test_the_time_home_assistant_was_off_is_empty_on_both_bars_and_cuts_no_period_in_two() -> None:
    runs = [(ts("2026-12-01 00:00"), ts("2026-12-16 01:00")), (ts("2026-12-16 01:20"), None)]
    answer = run(ask(NIGHTS), own=nights("23:01", "06:59"), runs=runs)
    assert times(answer, "rule", UNKNOWN) == times(answer, "real", UNKNOWN) == [("16 01:00", "16 01:20")]
    assert (answer["total"], answer["right"]) == (10, 10)


def test_grace_short_periods_and_the_boot_delay() -> None:
    plug = changes(
        ("2026-12-01 00:00", "on"),
        ("2026-12-16 10:00", "off"),
        ("2026-12-16 10:03", "on"),
        ("2026-12-17 10:00", "off"),
        ("2026-12-17 12:00", "on"),
        ("2026-12-24 14:18", "off"),
    )
    own = changes(("2026-12-01 00:00", "on"), ("2026-12-17 10:04", "unavailable"), ("2026-12-17 12:15", "on"))
    # Three minutes in which the device was on all the time is not right, and one that has just begun is not judged.
    answer = run(ask(PLUG), {"switch.plug": plug}, own)
    assert (answer["total"], answer["right"], answer["wrong"], answer["missed"]) == (2, 1, 1, 1)
    # The device needs that long to be back: its boot delay says so.
    assert run(ask(PLUG, boot_delay=600), {"switch.plug": plug}, own)["missed"] == 0


def test_a_state_that_is_not_in_the_database_yet() -> None:
    assert points_of(changes((5, "on")), (9, "off")) == [(5, "on"), (9, "off")]
    assert points_of(changes((5, "on"), (9.2, "off")), (9, "off")) == [(5, "on"), (9, "off")]
    assert points_of(changes((5, "on")), None) == [(5, "on")]
    assert points_of([], (9, "off")) == [(9, "off")]


def test_very_many_states_stay_small_and_a_test_that_takes_too_long_ends() -> None:
    many = [Change(NOW.timestamp() - 90_000 + at * 0.9, "off" if at % 2 else "on", None) for at in range(100_000)]
    answer = run(ask(PLUG), {"switch.plug": many}, own=nights("23:01", "06:59"))
    assert len(answer["rule"]) <= past.MAX_SEGMENTS
    assert times(answer, "rule", UNKNOWN)[0][0] == "14 14:20"
    question = ask(PLUG)
    question.current = {"switch.plug": None}
    with pytest.raises(PastError) as err:
        result(question, {"switch.plug": many}, {}, {}, None, Deadline(0))
    assert err.value.code == "too_slow"


# ---------------------------------------------------------------- with a recorder


@pytest.fixture
async def mock_recorder_before_hass(async_test_recorder: Any) -> None:
    """The recorder has to be prepared before hass exists."""


@pytest.fixture
async def recorder(async_test_recorder: Any, hass: HomeAssistant) -> Any:
    async with async_test_recorder(hass) as instance:
        yield instance


@pytest.fixture
def connect(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> Any:
    """Open a connection with a fresh token: the usual one expires while days go by."""

    async def connect() -> Any:
        refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    return connect


async def _test(client: Any, dev: str, rule: dict[str, Any]) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/test", "device_id": dev, "rule": rule})
    return await client.receive_json()


class House:
    """A monitor behind a plug, over some days."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory, dev: str, sensor: str) -> None:
        self.hass, self.freezer, self.dev, self.sensor = hass, freezer, dev, sensor

    async def set(self, entity_id: str, state: str, after: float = 0) -> None:
        self.freezer.tick(after)
        self.hass.states.async_set(entity_id, state)
        await async_wait_recording_done(self.hass)

    async def evening(self, off: bool = True) -> None:
        await self.set("switch.plug", "off", 16 * HOUR)
        await self.set(self.sensor, "unavailable" if off else "41", 30)
        await self.set("switch.plug", "on", 8 * HOUR - 60)
        await self.set(self.sensor, "42", 30)


@pytest.fixture
async def house(recorder: Recorder, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    await hass.config.async_set_time_zone("Europe/Amsterdam")
    freezer.move_to(datetime(2026, 12, 14, 7, tzinfo=ZONE))
    install_fake(hass)
    await add_fake_entry(hass, ["monitor"])
    sensor = er.async_get(hass).async_get_entity_id("sensor", FAKE, "monitor_power")
    assert sensor
    return House(hass, freezer, device_id(hass, "monitor"), sensor)


async def test_a_rule_is_tested_and_nothing_changes(house: House, hass: HomeAssistant, connect: Any) -> None:
    entry = await add_off_duty(hass, {}, suggestions=False)
    await house.set("switch.plug", "on", 1)
    for off in (True, True, False, True):
        await house.evening(off)
    house.freezer.tick(HOUR)
    manager = entry.runtime_data
    before = (dict(entry.options), manager._data(), len(manager.log), {s.entity_id: s for s in hass.states.async_all()})
    heard: list[Any] = []
    hass.bus.async_listen("state_changed", heard.append)
    hass.bus.async_listen("off_duty_changed", heard.append)
    client = await connect()
    with session_scope(hass=hass, read_only=True) as session:
        rows = session.query(States).count()

    answer = await _test(client, house.dev, {**PLUG, "wait": 5, "boot_delay": 30})
    assert answer["success"], answer
    found = answer["result"]
    assert (found["total"], found["right"], found["wrong"], found["missed"]) == (4, 3, 1, 0)
    assert found["days"] == 10
    # The days from before the first line of the record are not known, on either bar.
    assert found["rule"][0] == found["real"][0] == [0, UNKNOWN]
    assert 4 * DAY < found["known"] < 4 * DAY + 2 * HOUR

    await async_wait_recording_done(hass)
    after = (dict(entry.options), manager._data(), len(manager.log), {s.entity_id: s for s in hass.states.async_all()})
    assert after == before and not heard
    with session_scope(hass=hass, read_only=True) as session:
        assert session.query(States).count() == rows
    assert not hass.data[DOMAIN]["past"]


async def test_the_nights_off_duty_unloaded_it_are_empty(house: House, hass: HomeAssistant, connect: Any) -> None:
    await house.set("switch.plug", "on", 1)
    entry = await add_off_duty(hass, {house.dev: {**PLUG, "boot_delay": 0}})
    house.freezer.tick(16 * HOUR)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, entry)
    await async_wait_recording_done(hass)
    assert hass.states.get(house.sensor).state == "unavailable"
    client = await connect()
    # Still unloaded, for this rule and for any other.
    house.freezer.tick(HOUR)
    for rule in (PLUG, NIGHTS):
        found = (await _test(client, house.dev, rule))["result"]
        assert found["off"] <= 1 and found["unloaded"] >= HOUR - 5
        assert found["real"][-1][1] == UNKNOWN
        assert (found["right"], found["wrong"], found["missed"]) == (0, 0, 0) and found["untold"]
    # Set up again, and then without its rule: the log still knows.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, entry)
    house.freezer.tick(1)
    await evaluate(hass, entry)
    assert hass.states.get(house.sensor).state == "42"
    house.freezer.tick(HOUR)
    for options in (dict(entry.options), {**entry.options, "devices": {}}):
        hass.config_entries.async_update_entry(entry, options=options)
        await hass.async_block_till_done()
        await async_wait_recording_done(hass)
        found = (await _test(client, house.dev, NIGHTS))["result"]
        assert HOUR - 5 <= found["unloaded"] <= HOUR + 5
        assert found["off"] <= 1


async def test_the_minutes_of_an_early_start_say_nothing(house: House, hass: HomeAssistant, connect: Any) -> None:
    """The device is seen again before the end of its rule because Off Duty wanted that: the rule is not wrong."""
    rule = {**NIGHTS, "start_early": 20, "boot_delay": 0}
    entry = await add_off_duty(hass, {house.dev: rule})
    loaded = []
    for hours, minutes in ((23, 1), (6, 41), (7, 1), (8, 0)):
        day = 14 if hours == 23 else 15
        house.freezer.move_to(datetime(2026, 12, day, hours, minutes, tzinfo=ZONE))
        await evaluate(hass, entry)
        await async_wait_recording_done(hass)
        loaded.append(hass.states.get(house.sensor).state != "unavailable")
    assert loaded == [False, True, True, True]
    found = (await _test(await connect(), house.dev, rule))["result"]
    assert (found["wrong"], found["missed"]) == (0, 0)
    # Empty until the rule ended, and told as time in which Off Duty had it unloaded.
    assert abs(found["unloaded"] - 8 * HOUR) < 2 * MINUTE


async def test_only_the_newest_states_are_read(house: House, hass: HomeAssistant, connect: Any) -> None:
    await add_off_duty(hass, {})
    for state in ("on", "off", "on", "off", "on"):
        await house.set("switch.plug", state, HOUR)
    client = await connect()
    first = (await _test(client, house.dev, PLUG))["result"]
    with patch.object(past, "MAX_STATES", 3):
        cut = (await _test(client, house.dev, PLUG))["result"]
    with patch.object(past, "MAX_ALL_STATES", 0):
        none = (await _test(client, house.dev, PLUG))["result"]
    assert (first["total"], cut["total"], none["total"]) == (2, 1, 0)
    assert first["rule_known"] - cut["rule_known"] == 2 * HOUR


async def test_a_recorder_that_keeps_less(house: House, recorder: Recorder, hass: HomeAssistant, connect: Any) -> None:
    await add_off_duty(hass, {})
    with patch.object(recorder, "keep_days", 3):
        found = (await _test(await connect(), house.dev, NIGHTS))["result"]
    assert (found["days"], found["now"]) == (3, 3 * DAY)


async def test_a_restart_is_read_from_the_runs(house: House, hass: HomeAssistant, connect: Any) -> None:
    await add_off_duty(hass, {})
    await house.set("switch.plug", "on", 1)
    house.freezer.tick(DAY)
    now = dt_util.utcnow()
    with session_scope(hass=hass) as session:
        old = RecorderRuns(start=now - timedelta(days=20), end=now - timedelta(hours=9), created=now)
        session.add(old)
        session.query(RecorderRuns).filter(RecorderRuns.end.is_(None)).update({"start": now - timedelta(hours=8)})
    found = (await _test(await connect(), house.dev, NIGHTS))["result"]
    assert [found["now"] - 9 * HOUR, UNKNOWN] in found["rule"]


async def test_one_test_at_a_time_and_not_for_ever(house: House, hass: HomeAssistant, connect: Any) -> None:
    await add_off_duty(hass, {})
    client, other = await connect(), await connect()
    go = threading.Event()
    real = past.look

    def slow(*args: Any) -> Any:
        go.wait(5)
        return real(*args)

    with patch.object(past, "look", slow), patch.object(past, "LIMIT", 0):
        assert (await _test(client, house.dev, PLUG))["error"]["code"] == "too_slow"
        # It still runs in its thread, so this connection has to wait. Another one does not.
        assert (await _test(client, house.dev, PLUG))["error"]["code"] == "busy"
        assert (await _test(other, house.dev, PLUG))["error"]["code"] == "too_slow"
    go.set()
    # The clock stands still here, so only turns of the loop can be waited for.
    for _ in range(1_000_000):
        if not hass.data[DOMAIN]["past"]:
            break
        await asyncio.sleep(0)
    assert (await _test(client, house.dev, PLUG))["success"]


async def test_what_is_refused(house: House, hass: HomeAssistant, connect: Any) -> None:
    await add_off_duty(hass, {})
    client = await connect()

    async def error(dev: str, rule: dict[str, Any]) -> str:
        return (await _test(client, dev, rule))["error"]["code"]

    assert await error("nothing", PLUG) == "not_found"
    assert await error(house.dev, {"rule": "times", "start": "25:00", "end": "07:00"}) == "invalid_format"
    # The rule could never be saved.
    assert await error(house.dev, {**PLUG, "entity": house.sensor}) == "own_entity"
    assert await error(house.dev, {"rule": "away"}) == "away_nobody"
    for rule in ({"rule": "manual"}, {"rule": "must_stay_on"}, {"rule": "template", "template": "{{ now() }}"}):
        assert (await _test(client, house.dev, rule))["result"] is None
    with patch.object(past, "read_newest", side_effect=RuntimeError("the database is locked")):
        assert await error(house.dev, PLUG) == "history_failed"
    assert not hass.data[DOMAIN]["past"]


async def test_the_calendar_the_sun_and_everybody(house: House, hass: HomeAssistant, connect: Any) -> None:
    await add_off_duty(hass, {})
    client = await connect()
    now = dt_util.utcnow()
    hass.states.async_set("calendar.rota", "off")
    rule = {"rule": "calendar", "entity": "calendar.rota"}
    event = CalendarEvent(now - timedelta(hours=9), now - timedelta(hours=5), "Shift")
    with patch.object(past, "async_fetch", AsyncMock(return_value=[event])) as fetch:
        found = (await _test(client, house.dev, rule))["result"]
    assert (found["total"], found["not_told"]) == (1, [])
    assert fetch.await_args.args[1] == "calendar.rota"
    # One that cannot be read, or has very many events: named, and not counted as "no events".
    for failing in (AsyncMock(side_effect=ValueError), AsyncMock(return_value=[event] * 501)):
        with patch.object(past, "async_fetch", failing):
            assert (await _test(client, house.dev, rule))["result"]["not_told"] == ["calendar"]

    down = (await _test(client, house.dev, {"rule": "sun_down"}))["result"]
    low = (await _test(client, house.dev, {"rule": "sun_down", "below": -0.83}))["result"]
    assert down["total"] in (10, 11)
    # The height of the sun is looked at every 4 minutes, and says the same.
    for one, two in zip(down["rule"], low["rule"], strict=True):
        assert abs(one[0] - two[0]) <= 600 and one[1] == two[1]

    for number in range(3):
        hass.states.async_set(f"person.p{number}", "home", {"device_trackers": [f"device_tracker.p{number}"]})
    assert (await _test(client, house.dev, {"rule": "away"}))["result"]["not_told"] == []
    with patch.object(past, "MAX_ENTITIES", 2):
        assert (await _test(client, house.dev, {"rule": "away"}))["result"]["not_told"] == ["away"]


async def test_without_a_recorder_and_for_somebody_who_is_no_administrator(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["monitor"])
    await add_off_duty(hass, {})
    dev = device_id(hass, "monitor")
    assert (await _test(await hass_ws_client(hass), dev, PLUG))["error"]["code"] == "no_recorder"
    reader = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _test(reader, dev, PLUG))["error"]["code"] == "unauthorized"
