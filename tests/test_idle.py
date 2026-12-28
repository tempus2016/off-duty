"""The rule "not used for a while": off duty once nobody has used an entity for some hours."""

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
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import EXCEPTIONS, TURNABLE
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.health import fingerprint
from custom_components.off_duty.idle import IN_USE, NOT_IN_USE, IdleTrack, mark_of
from custom_components.off_duty.names import why
from custom_components.off_duty.past import OFF, ON, UNKNOWN
from custom_components.off_duty.planned import Device, describe, stretches
from custom_components.off_duty.renames import WAIT
from custom_components.off_duty.rules import PowerTrack, ahead, rule_says_off
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA
from custom_components.off_duty.why_not import WhyNot

from .conftest import add_fake_entry, add_off_duty, device_id, install_fake
from .test_is_not import _version
from .test_past import HOUR, House, _test, connect, house, mock_recorder_before_hass, recorder  # noqa: F401

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
MOTION = "binary_sensor.study_motion"
PLAYER = "media_player.study"
RULE = {"rule": "idle", "entity": MOTION, "hours": 3.0}
PLAYS = {"rule": "idle", "entity": PLAYER, "hours": 3.0, "states": ["playing", "paused"]}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
MINUTE = 60


def at(hours: float) -> datetime:
    return NOW + timedelta(hours=hours)


# ---------------------------------------------------------------------- the count


def _count(*said: tuple[str, float, float]) -> IdleTrack:
    """A track that looked at these: the mark, since when, and when it looked."""
    track = IdleTrack()
    for mark, changed, now in said:
        track.look(mark, at(changed), at(now))
    return track


def test_every_change_is_use_and_the_count_begins_at_the_last() -> None:
    track = _count(("a", -2, 0))
    assert track.counted(at(0)) == timedelta(hours=2)
    track.look("b", at(0.5), at(0.6))
    assert track.counted(at(1.5)) == timedelta(hours=1)
    # A clock that was put back never makes it longer.
    assert _count(("a", 5, 0)).counted(at(0)) == timedelta(0)


def test_with_states_it_counts_from_leaving_them() -> None:
    track = _count((NOT_IN_USE, -1, 0), (IN_USE, 1, 1))
    assert track.below_since is None and track.counted(at(9)) == timedelta(0)
    # Long after: it was in use all that time.
    track.look(NOT_IN_USE, at(10), at(10))
    track.look(NOT_IN_USE, at(11), at(11))
    assert track.counted(at(12)) == timedelta(hours=2)


def test_the_count_stands_still_while_nothing_is_known() -> None:
    track = _count(("a", 0, 0), ("", 2, 2), ("", 2, 4))
    assert track.counted(at(5)) == timedelta(hours=2)
    # The same again: on with the count, without the time nobody knows about.
    track.look("a", at(6), at(6))
    assert track.counted(at(6.5)) == timedelta(hours=2.5)
    # Something else: used, and nobody knows when. So from when it came back.
    track.look("", at(7), at(7))
    track.look("b", at(9), at(9))
    assert track.counted(at(9.5)) == timedelta(hours=0.5)


def test_in_use_before_a_gap_and_after_it() -> None:
    track = _count((IN_USE, 0, 0), ("", 1, 1), (IN_USE, 2, 2))
    assert track.below_since is None
    track.look("", at(3), at(3))
    track.look(NOT_IN_USE, at(4), at(4))
    assert track.below_since == at(4)


def test_nothing_is_counted_before_it_said_something() -> None:
    track = _count(("", -9, 0))
    assert track.below_since is None and track.saved(at(0)) is None
    track.look("a", at(1), at(1))
    assert track.below_since == at(1)


def test_a_restart_is_a_gap_and_a_reload_is_not() -> None:
    track = _count(("a", 0, 0))
    track.stop(at(2))
    kept = track.saved(at(2))
    assert kept == {"mark": "a", "since": at(0).isoformat(), "at": at(2).isoformat(), "gap": False}

    def after(reloading: bool, mark: str, changed: float, now: float) -> timedelta:
        again = IdleTrack()
        again.restore(kept, reloading)
        again.look(mark, at(changed), at(now))
        return again.counted(at(now))

    # Home Assistant was off for an hour, and writes every state again.
    assert after(False, "a", 3, 3) == timedelta(hours=2)
    # Off Duty was reloaded: nothing changed in between, so the minute without it counts as well.
    assert after(True, "a", 0, 3) == timedelta(hours=3)
    # It changed and changed back while Off Duty was not there.
    assert after(True, "a", 2.5, 3) == timedelta(hours=0.5)
    assert after(True, "b", 2.5, 3) == after(False, "b", 2.5, 3) == timedelta(hours=0.5)


def test_a_reload_in_the_middle_of_a_gap() -> None:
    track = _count(("a", 0, 0), ("", 2, 2))
    track.stop(at(3))
    again = IdleTrack()
    again.restore(track.saved(at(3)), True)
    again.look("", at(2), at(3))
    assert again.counted(at(4)) == timedelta(hours=2)
    again.look("a", at(5), at(5))
    assert again.counted(at(5)) == timedelta(hours=2)


@pytest.mark.parametrize(
    "kept",
    [
        None,
        3,
        [],
        {},
        {"mark": "a"},
        {"mark": 5, "since": NOW.isoformat(), "at": NOW.isoformat()},
        {"mark": "", "since": NOW.isoformat(), "at": NOW.isoformat()},
        {"mark": IN_USE, "since": NOW.isoformat(), "at": NOW.isoformat()},
        {"mark": "a", "since": "yesterday", "at": NOW.isoformat()},
        {"mark": "a", "since": NOW.isoformat(), "at": "2026-12-28T12:00:00"},
    ],
)
def test_nonsense_in_the_store_is_left_out(kept: Any) -> None:
    track = IdleTrack()
    track.restore(kept, False)
    assert track == IdleTrack()


def test_what_is_kept_in_the_store_and_how_often() -> None:
    track = _count(("a", 0, 0))
    assert track.saved(at(0.1)) is None
    # Not on every pass: once an hour, until it is long enough.
    asked = [minutes for minutes in range(0, 600, 5) if track.worth_saving(RULE, at(minutes / 60))]
    assert asked == [60, 120, 180]
    assert track.saved(at(3)) is not None
    # The store has a run that is over now. That is written, once.
    track.look("b", at(4), at(4))
    assert track.worth_saving(RULE, at(4)) and not track.worth_saving(RULE, at(4))
    assert track.saved(at(4)) is None


def test_the_mark_never_shows_the_state() -> None:
    assert mark_of(RULE, "on") == fingerprint("on") != "on"
    assert mark_of(PLAYS, "Playing") == mark_of(PLAYS, "paused") == IN_USE
    assert mark_of(PLAYS, "idle") == mark_of(PLAYS, "off") == NOT_IN_USE
    for nothing in ("unavailable", "unknown", None):
        assert mark_of(RULE, nothing) == mark_of(PLAYS, nothing) == ""


def test_the_answer() -> None:
    def says(track: PowerTrack, hours: float) -> tuple[bool, str]:
        now = at(hours)
        return rule_says_off(RULE, entity_state="off", sun_state=None, switch_on=False, local=now, now=now, track=track)

    track = _count(("a", 0, 0))
    assert says(track, 2.99) == (False, "")
    assert says(track, 3) == (True, f"{MOTION} was not used for 3 h")
    assert says(IdleTrack(), 99) == (False, "")


# ---------------------------------------------------------------------- what can be saved


def test_the_schema() -> None:
    assert RULE_SCHEMA({"rule": "idle", "entity": MOTION, "hours": 3}) == RULE
    assert RULE_SCHEMA(PLAYS) == PLAYS
    assert GROUP_RULE_SCHEMA(RULE)["rule"] == "idle"
    assert RULE_SCHEMA({**RULE, "join": "and", "second": PLUG_OFF, "wait": 5, "boot_delay": 0})


@pytest.mark.parametrize(
    "wrong",
    [
        {"hours": 0.4},
        {"hours": 721},
        {"hours": float("nan")},
        {"hours": float("inf")},
        {"hours": None},
        {"states": []},
        {"states": ["playing", "Playing"]},
        {"states": ["unavailable"]},
        {"states": [str(n) for n in range(11)]},
        {"state": "playing"},
        {"minutes": 5},
        {"attribute": "source"},
        {"entity": "nonsense"},
    ],
)
def test_rules_that_are_refused(wrong: dict) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({**RULE, **wrong})
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "idle", "entity": MOTION})


def test_it_is_not_turned_round_and_no_exception() -> None:
    """The count is on the short side: that keeps a device on duty. Turned round it would take one off duty."""
    assert "idle" not in TURNABLE and "idle" not in EXCEPTIONS
    for rule in ({"rule": "not", "condition": RULE}, {"rule": "unless", "condition": PLUG_OFF, "unless": [RULE]}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(rule)


# ---------------------------------------------------------------------- a device


class Study:
    """A television in a study, with a motion sensor there."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, clock
        # In the middle of a day: a new day is written in the store as well.
        clock.move_to("2026-03-10 09:00:00+00:00")

    async def begin(self, rule: dict = RULE, said: str | None = "off", **options: Any) -> None:
        install_fake(self.hass)
        self.entity = rule.get("entity", MOTION)
        if said is not None:
            self.hass.states.async_set(self.entity, said)
        self.entry = await add_fake_entry(self.hass, ["tv"])
        self.dev = device_id(self.hass, "tv")
        self.od = await add_off_duty(self.hass, {self.dev: {"boot_delay": 0, **rule}}, **options)
        await self.wait()

    async def wait(self, hours: float = 0) -> None:
        self.clock.tick(timedelta(hours=hours))
        await self.od.runtime_data.async_evaluate()
        await self.hass.async_block_till_done()
        await self.od.runtime_data.async_evaluate()
        await self.hass.async_block_till_done()

    async def say(self, state: str, hours: float = 0) -> None:
        self.hass.states.async_set(self.entity, state)
        await self.hass.async_block_till_done()
        await self.wait(hours)

    @property
    def state(self) -> Any:
        return self.od.runtime_data.devices[self.dev]

    @property
    def off(self) -> bool:
        assert self.state.off_duty is (self.entry.state is ConfigEntryState.NOT_LOADED)
        return self.state.off_duty

    @property
    def why(self) -> dict[str, Any]:
        return WhyNot(self.hass, self.dev).answer(self.od.runtime_data)["items"][0]["conditions"][0]


@pytest.fixture
def study(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Study:
    return Study(hass, freezer)


async def test_a_quiet_afternoon(study: Study) -> None:
    await study.begin()
    assert study.entity in study.od.runtime_data._tracked_entities()
    await study.wait(2.9)
    assert not study.off
    await study.wait(0.2)
    assert study.off and study.state.reason == f"{MOTION} was not used for 3 h"
    # Unavailable: the last answer stands, however long.
    await study.say("unavailable", 9)
    assert study.off
    await study.say("off", 1)
    assert study.off
    # Somebody comes in.
    await study.say("on")
    assert not study.off
    await study.say("off", 2.9)
    assert not study.off
    await study.wait(0.2)
    assert study.off


async def test_a_short_use_between_two_passes_counts(study: Study) -> None:
    await study.begin()
    await study.wait(2)
    study.hass.states.async_set(MOTION, "on")
    study.hass.states.async_set(MOTION, "off")
    await study.wait(2)
    assert not study.off
    await study.wait(1)
    assert study.off


async def test_only_another_attribute_is_no_use(study: Study) -> None:
    await study.begin()
    await study.wait(2)
    study.hass.states.async_set(MOTION, "off", {"battery": 80})
    await study.wait(1)
    assert study.off


async def test_a_player_that_plays_is_in_use(study: Study) -> None:
    await study.begin(PLAYS, "playing")
    await study.wait(30)
    assert not study.off and study.state.idles[0][1].below_since is None
    # Paused is use as well, and off and standby are the same.
    await study.say("paused", 5)
    assert not study.off
    await study.say("standby", 2)
    await study.say("off", 0.9)
    assert not study.off
    await study.wait(0.1)
    assert study.off and study.state.reason == f"{PLAYER} was not used for 3 h"
    await study.say("playing")
    assert not study.off


async def test_what_home_assistant_knows_counts_when_the_rule_is_new(study: Study) -> None:
    study.hass.states.async_set(MOTION, "off")
    study.clock.tick(timedelta(hours=2))
    await study.begin()
    assert not study.off
    await study.wait(1)
    assert study.off


async def test_an_outage_never_takes_a_device_off_duty(study: Study) -> None:
    await study.begin()
    await study.wait(2)
    await study.say("unavailable", 20)
    assert not study.off
    await study.say("off", 0.9)
    assert not study.off
    await study.wait(0.1)
    assert study.off


async def test_an_entity_that_is_gone_or_never_said_anything(study: Study) -> None:
    await study.begin(said=None)
    await study.wait(50)
    assert not study.off
    await study.say("unknown", 50)
    assert not study.off
    await study.say("off", 3)
    assert study.off


async def test_a_reload_neither_begins_again_nor_adds(study: Study) -> None:
    await study.begin()
    await study.wait(2)
    # Home Assistant itself forgets the time here. Off Duty does not.
    await study.say("unavailable")
    await study.say("off")
    await study.hass.config_entries.async_reload(study.od.entry_id)
    await study.wait(0.9)
    assert not study.off
    await study.hass.config_entries.async_reload(study.od.entry_id)
    await study.wait(0.1)
    assert study.off


async def test_used_while_off_duty_was_not_there(study: Study) -> None:
    await study.begin()
    await study.wait(2)
    await study.hass.config_entries.async_unload(study.od.entry_id)
    study.clock.tick(timedelta(minutes=5))
    study.hass.states.async_set(MOTION, "on")
    study.hass.states.async_set(MOTION, "off")
    study.clock.tick(timedelta(minutes=5))
    await study.hass.config_entries.async_setup(study.od.entry_id)
    await study.wait(1)
    assert not study.off
    await study.wait(2)
    assert study.off


async def _restart(study: Study, storage: dict[str, Any], said: str | None, idle: Any, hours: float = 1) -> None:
    """Home Assistant starts with this in the store, after it was off for so many hours."""
    check = {"off": False, "reason": "", "below_since": None, "since": None, "known": True, "idle": idle}
    study.hass.set_state(CoreState.starting)
    install_fake(study.hass)
    study.entry = await add_fake_entry(study.hass, ["tv"])
    study.dev, study.entity = device_id(study.hass, "tv"), MOTION
    rule = {"boot_delay": 0, **RULE}
    storage["off_duty"] = {
        "version": 1,
        "minor_version": 1,
        "key": "off_duty",
        "data": {"states": {study.dev: {"rule": rule, "checks": [check]}}},
    }
    if said is not None:
        study.hass.states.async_set(MOTION, said)
    study.od = await add_off_duty(study.hass, {study.dev: rule})
    study.clock.tick(timedelta(minutes=1))
    study.hass.set_state(CoreState.running)
    study.od.runtime_data._started_cb(study.hass)
    await study.hass.async_block_till_done(wait_background_tasks=True)


def _kept(hours: float, off_for: float = 1, said: str = "off") -> dict[str, Any]:
    now = datetime.now(UTC)
    since, until = now - timedelta(hours=hours + off_for), now - timedelta(hours=off_for)
    return {"mark": fingerprint(said), "since": since.isoformat(), "at": until.isoformat(), "gap": False}


@pytest.mark.parametrize("said", ["off", "unavailable", None])
async def test_a_restart_goes_on_with_the_count(study: Study, hass_storage: dict[str, Any], said: str | None) -> None:
    await _restart(study, hass_storage, said, _kept(2, 10))
    # Ten hours that nobody saw are not counted.
    await study.say("off")
    assert not study.off
    await study.wait(0.9)
    assert not study.off
    await study.wait(0.1)
    assert study.off


async def test_another_state_after_a_restart_is_use(study: Study, hass_storage: dict[str, Any]) -> None:
    await _restart(study, hass_storage, "on", _kept(2.9))
    await study.wait(2.9)
    assert not study.off
    await study.wait(0.2)
    assert study.off


@pytest.mark.parametrize("idle", [None, 5, {"mark": "x"}])
async def test_a_store_with_nonsense_loads(study: Study, hass_storage: dict[str, Any], idle: Any) -> None:
    await _restart(study, hass_storage, "off", idle)
    await study.wait(2.9)
    assert not study.off


async def test_what_is_written_when_home_assistant_stops(study: Study) -> None:
    await study.begin()
    await study.wait(0.05)
    assert "idle" not in study.state.saved()["checks"][0]
    manager = study.od.runtime_data
    manager._stop_idles()
    kept = study.state.saved()["checks"][0]["idle"]
    assert datetime.fromisoformat(kept["at"]) - datetime.fromisoformat(kept["since"]) >= timedelta(minutes=3)


async def test_an_entity_that_changes_all_the_time_is_not_written(study: Study) -> None:
    """A power sensor says something else every few seconds: that must not wear out an SD card."""
    await study.begin()
    saves: list[int] = []
    study.od.runtime_data._save = lambda: saves.append(1)
    for value in range(40):
        await study.say(str(value), 10 / HOUR)
    assert saves == [] and "idle" not in study.state.saved()["checks"][0]
    # Quiet for a while, and something else wrote the store: from now on it has this run.
    await study.wait(0.5)
    assert saves == [] and set(study.state.saved()["checks"][0]["idle"]) == {"mark", "since", "at", "gap"}
    await study.say("99")
    assert saves == [1]
    for _ in range(8):
        await study.wait(0.25)
    assert len(saves) == 3


async def test_a_renamed_entity_keeps_its_count(study: Study) -> None:
    registry = er.async_get(study.hass)
    registry.async_get_or_create("binary_sensor", "demo", "m", suggested_object_id="study_motion")
    await study.begin()
    await study.wait(2)
    registry.async_update_entity(MOTION, new_entity_id="binary_sensor.new_motion")
    study.hass.states.async_remove(MOTION)
    study.entity = "binary_sensor.new_motion"
    await study.say("off")
    study.clock.tick(WAIT + 1)
    await study.wait()
    assert study.state.rule["entity"] == "binary_sensor.new_motion"
    since = study.state.idles[0][1].counted(datetime.now(UTC))
    assert timedelta(hours=2) <= since < timedelta(hours=2, minutes=5)
    study.hass.states.async_set("binary_sensor.new_motion", "on")
    await study.hass.async_block_till_done()
    assert study.state.idles[0][1].counted(datetime.now(UTC)) == timedelta(0)


async def test_other_hours_keep_the_count_and_another_entity_does_not(study: Study, connect: Any) -> None:  # noqa: F811
    await study.begin()
    await study.wait(2)
    await study.say("unavailable")
    await study.say("off")
    client = await connect()

    async def save(rule: dict) -> str | None:
        await client.send_json_auto_id(
            {"type": "off_duty/rule/set", "device_id": study.dev, "rule": {"boot_delay": 0, **rule}}
        )
        answer = await client.receive_json()
        await study.hass.async_block_till_done()
        await study.wait()
        return None if answer["success"] else answer["error"]["code"]

    assert await save({**RULE, "hours": 2}) is None
    assert study.off
    study.hass.states.async_set(PLAYER, "idle")
    assert await save({**PLAYS, "hours": 2}) is None
    assert not study.off
    own = er.async_get(study.hass).async_get_entity_id("sensor", "fake_tv", "tv_power")
    assert own and await save({**RULE, "entity": own}) == "own_entity"
    assert await save({**RULE, "entity": "binary_sensor.off_duty_tv"}) in ("off_duty_entity", "own_entity")


async def test_with_others_in_a_rule(study: Study) -> None:
    """The plug is off, and nobody used the room for 3 hours."""
    study.hass.states.async_set("switch.plug", "off")
    await study.begin({**PLUG_OFF, "join": "and", "second": RULE})
    study.entity = MOTION
    await study.say("off", 2.9)
    assert not study.off
    await study.wait(0.1)
    assert study.off
    await study.say("on")
    assert not study.off


# ---------------------------------------------------------------------- what is known ahead


def test_at_the_earliest() -> None:
    assert ahead(RULE, NOW, UTC) is None
    found = ahead(RULE, NOW, UTC, earliest=[at(2)])
    assert found and found["off_at"] == at(2) and found["off_how"] == "earliest"
    assert found["unknown"] == ["idle"] and found["on_at"] is None and not found["off_now"]
    night = {"rule": "times", "start": "23:00", "end": "07:00", "join": "and", "second": RULE}
    assert ahead(night, NOW, UTC, earliest=[None, at(2)])["off_at"] == at(11)
    assert ahead(night, NOW, UTC, earliest=[None, at(13)])["off_at"] == at(13)


def test_the_calendar_says_nothing_about_it() -> None:
    assert stretches([Device("dev", "TV", RULE)], NOW, at(48), UTC, ([], []), {}, {}) == []


async def test_the_preview(study: Study, connect: Any) -> None:  # noqa: F811
    await study.begin()
    await study.wait(1)
    await study.say("unavailable")
    await study.say("off")
    client = await connect()

    async def ask(rule: dict, **more: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/preview", "rule": rule, **more})
        return (await client.receive_json())["result"]

    now = datetime.now(UTC)

    def hours(text: str) -> float:
        return round((datetime.fromisoformat(text) - now).total_seconds() / HOUR, 1)

    # Home Assistant alone knows of no more than a moment, Off Duty of an hour.
    assert hours((await ask(RULE))["off_at"]) == 3
    known = await ask({**RULE, "hours": 5}, device_id=study.dev)
    assert hours(known["off_at"]) == 4 and hours(known["idle"][0]["since"]) == -1
    assert known["idle"][0]["entity"] == MOTION and known["idle"][0]["states"] == []
    study.hass.states.async_set(PLAYER, "playing")
    plays = await ask(PLAYS, device_id=study.dev)
    assert plays["idle"][0]["since"] is None and hours(plays["off_at"]) == 3


async def test_why_not(study: Study) -> None:
    await study.begin()
    await study.wait(1)
    since = study.state.idles[0][1].below_since
    said = study.why
    assert said["now"] == {"entity": MOTION, "state": "off", "unused": since.isoformat()}
    assert said["counts_until"] == (since + timedelta(hours=3)).isoformat() and said["how"] == "answered"
    await study.say("unavailable", 1)
    said = study.why
    assert said["how"] == "stands" and said["counts_until"] is None
    await study.say("off", 2)
    assert study.off and study.why["off"]


# ---------------------------------------------------------------------- the past


async def test_the_past(house: House, hass: HomeAssistant, connect: Any) -> None:  # noqa: F811
    await add_off_duty(hass, {}, suggestions=False)
    await house.set(house.sensor, "42", 1)
    await house.set(MOTION, "off", 1)
    # How long it was off before the record begins nobody knows.
    await house.set(MOTION, "on", 2 * HOUR)
    await house.set(MOTION, "off", MINUTE)
    await house.set(MOTION, "unavailable", 2 * HOUR)
    await house.set(MOTION, "off", 5 * HOUR)
    await house.set(MOTION, "on", 2 * HOUR)
    await house.set(house.sensor, "43", HOUR)
    client = await connect()
    answer = await _test(client, house.dev, RULE)
    assert answer["success"], answer
    bar = answer["result"]["rule"]
    assert [kind for _, kind in bar] == [UNKNOWN, ON, OFF, ON]
    # Two hours before the gap, and one after it.
    lasted = bar[3][0] - bar[2][0]
    assert lasted == pytest.approx(HOUR, abs=5)


# ---------------------------------------------------------------------- who sees what


async def test_nobody_is_told_who_should_not_be(study: Study) -> None:
    await study.begin(PLAYS, "idle")
    named = {**PLAYS, "states": ["Grandma"]}
    shown = redacted_rule(named, Aliases(study.hass))
    assert shown == {"rule": "idle", "entity": "entity_1", "hours": 3.0, "states": ["state_1"]}
    await study.wait(3)
    seen = for_reader({"devices": [{"id": "a", "rule": named, "reason": study.state.reason}]})["devices"][0]
    assert seen["rule"] == named
    study.hass.states.async_set(PLAYER, "idle", {"friendly_name": "Study speaker"})
    assert await why(study.hass, [PLAYS], None) == "Study speaker not used"
    assert describe(PLAYS, {}) == f"Off duty {PLAYER} was not used for 3 h."


async def test_the_options_flow(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["tv"])
    dev = device_id(hass, "tv")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def fill(**typed: Any) -> dict[str, Any]:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "idle"})
        return await options.async_configure(flow["flow_id"], typed)

    assert (await fill(entity=MOTION, hours=3))["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == RULE
    await fill(entity=PLAYER, hours=3, used=[" playing ", "Playing", "paused", " "])
    assert od.options["devices"][dev] == PLAYS
    assert (await fill(entity=PLAYER, hours=3, used=["unavailable"]))["errors"] == {"used": "state"}
    assert (await fill(entity=PLAYER, hours=3, used=list("abcdefghijk")))["errors"] == {"used": "states_too_many"}


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("state", ["off", "playing", "unavailable", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    old = _version("v1.0.1", tmp_path)

    def answer(rule: dict) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=state if condition["rule"] == "idle" else "on",
                sun_state=None,
                switch_on=False,
                local=NOW,
                now=NOW,
                track=old.PowerTrack(at(-900)),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    mixed = [PLUG_OFF, {"join": "or", "conditions": [PLAYS, RULE]}]
    for rule in (RULE, PLAYS, {**PLUG_OFF, "join": "or", "second": RULE}, {**RULE, "join": "or", "second": PLUG_OFF}):
        assert answer(rule) is False, rule
    assert answer({"rule": "combined", "join": "or", "conditions": mixed}) is False
