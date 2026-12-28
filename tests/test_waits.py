"""Another wait at some hours (`waits`): long by day for a plug that flicks, none at night."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from zoneinfo import ZoneInfo

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.past import MAYBE, OFF
from custom_components.off_duty.planned import Device, describe, stretches
from custom_components.off_duty.rules import (
    ahead,
    latest_off,
    parts,
    soonest_off,
    stored,
    wait_at,
    wait_of,
    with_waits,
)
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version
from .test_past import ask, changes, run, times

LONDON = ZoneInfo("Europe/London")
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
NIGHTS = {"rule": "times", "start": "23:00", "end": "07:00"}
AT_ONCE = {"from": "23:00", "to": "07:00", "minutes": 0}
BY_DAY = {"from": "07:00", "to": "23:00", "minutes": 10}
# Ten minutes, and none at night. And the same said the other way round: none, and ten minutes by day.
NIGHT = {**PLUG_OFF, "wait": 10, "waits": [AT_ONCE]}
DAY = {**PLUG_OFF, "wait": 10, "waits": [BY_DAY], "wait_else": 0}


def at(text: str, fold: int = 0) -> datetime:
    """A time on the clock in London as the moment it is."""
    return datetime.fromisoformat(text).replace(tzinfo=LONDON, fold=fold).astimezone(UTC)


def minutes(rule: dict, text: str, fold: int = 0) -> float:
    return wait_at(rule, at(text, fold), LONDON).total_seconds() / 60


# ---------------------------------------------------------------------- the rule itself


@pytest.mark.parametrize("rule", [NIGHT, DAY])
def test_the_hour_the_wait_begins_decides(rule: dict) -> None:
    said = {clock: minutes(rule, f"2026-12-28 {clock}") for clock in ("06:59:59", "07:00", "14:00", "22:59", "23:00")}
    assert said == {"06:59:59": 0, "07:00": 10, "14:00": 10, "22:59": 10, "23:00": 0}
    assert minutes(rule, "2026-12-28 00:00") == 0
    # For everything that asks about the rule and not about a moment: the longest.
    assert wait_of(rule) == timedelta(minutes=10)


def test_three_and_the_hours_between() -> None:
    rule = RULE_SCHEMA(
        {
            **PLUG_OFF,
            "wait": 5,
            "waits": [
                {"from": "22:00", "to": "06:00", "minutes": 0},
                {"from": "06:00", "to": "08:00", "minutes": 60},
                {"from": "12:00", "to": "13:00", "minutes": 2.5},
            ],
        }
    )
    assert (rule["wait"], rule["wait_else"]) == (60, 5)
    clocks = ("00:00", "06:00", "08:00", "12:30", "13:00", "21:59", "22:00")
    assert [minutes(rule, f"2026-12-28 {c}") for c in clocks] == [0, 60, 5, 2.5, 5, 5, 0]


def test_how_it_is_kept() -> None:
    """The longest wait is in `wait`, however it was sent, and what is kept stays what it is."""
    assert RULE_SCHEMA({**PLUG_OFF, "wait": 10, "waits": [AT_ONCE]}) == NIGHT
    for sent in ({**PLUG_OFF, "waits": [BY_DAY]}, {**PLUG_OFF, "wait": 0, "waits": [BY_DAY]}, DAY):
        assert RULE_SCHEMA(sent) == DAY
    assert RULE_SCHEMA(NIGHT) == NIGHT and GROUP_RULE_SCHEMA(DAY) == DAY
    # None left: as a rule without them.
    assert RULE_SCHEMA({**PLUG_OFF, "wait": 10, "waits": []}) == {**PLUG_OFF, "wait": 10}
    assert RULE_SCHEMA({**DAY, "waits": []}) == {**PLUG_OFF, "wait": 0}
    # Of the rule, not of a condition, in every shape a rule has.
    assert parts(DAY) == parts(PLUG_OFF)
    mine = {key: DAY[key] for key in ("wait", "waits", "wait_else")}
    combined = {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"rule": "sun_down"}], **mine}
    assert stored(combined) == {**PLUG_OFF, "join": "or", "second": {"rule": "sun_down"}, **mine}
    unless = RULE_SCHEMA({"rule": "unless", "condition": PLUG_OFF, "unless": [NIGHTS], **mine})
    assert {key: unless[key] for key in mine} == mine and minutes(unless, "2026-12-28 12:00") == 10


def _hours(*pairs: str) -> dict:
    return {**PLUG_OFF, "waits": [{"from": p[:5], "to": p[6:], "minutes": 5} for p in pairs]}


def test_what_is_refused() -> None:
    for rule in (
        _hours("22:00-02:00", "01:00-03:00"),
        _hours("01:00-03:00", "22:00-02:00"),
        _hours("08:00-20:00", "10:00-12:00"),
        _hours("10:00-12:00", "08:00-20:00"),
        _hours("10:00-12:00", "10:00-12:00"),
        _hours("22:00-06:00", "23:00-05:00"),
        _hours("22:00-06:00", "05:00-23:00"),
        _hours("10:00-10:00"),
        _hours("01:00-02:00", "03:00-04:00", "05:00-06:00", "07:00-08:00"),
        _hours("25:00-02:00"),
        {**PLUG_OFF, "waits": [{**AT_ONCE, "minutes": 121}]},
        {**PLUG_OFF, "waits": [{**AT_ONCE, "minutes": -1}]},
        {**PLUG_OFF, "waits": [{**AT_ONCE, "minutes": "nan"}]},
        {**PLUG_OFF, "waits": [{"from": "23:00", "to": "07:00"}]},
        {**PLUG_OFF, "waits": [{**AT_ONCE, "days": ["mon"]}]},
        {**PLUG_OFF, "waits": AT_ONCE},
        {"rule": "manual", "waits": [AT_ONCE]},
        {"rule": "switch", "waits": [AT_ONCE]},
        {"rule": "must_stay_on", "waits": [AT_ONCE]},
    ):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(rule)
    # Two that touch are fine, also around midnight and all day long.
    for rule in (_hours("22:00-00:00", "00:00-02:00"), _hours("22:00-06:00", "06:00-22:00")):
        assert len(RULE_SCHEMA(rule)["waits"]) == 2


def test_edited_storage_never_waits_less() -> None:
    """What cannot be read counts as the longest wait, and none is longer than what an older version does."""
    for waits in ("soon", [5], [{**AT_ONCE, "to": "late"}], [AT_ONCE, AT_ONCE], [{**AT_ONCE, "minutes": None}]):
        assert minutes({**PLUG_OFF, "wait": 10, "waits": waits}, "2026-12-28 23:30") == 10
    assert minutes({**NIGHT, "waits": [{**AT_ONCE, "minutes": 50}]}, "2026-12-28 23:30") == 10
    assert minutes({**DAY, "wait_else": "x"}, "2026-12-28 23:30") == 10


def test_the_clocks_change() -> None:
    rule = with_waits({**PLUG_OFF, "wait": 30, "waits": [{"from": "01:30", "to": "02:30", "minutes": 0}]})
    # Forward, 28 March 2027: 01:00 is 02:00. The half hour from 01:30 is skipped, so these hours begin at the change.
    change = datetime(2027, 3, 28, 1, tzinfo=UTC)
    said = [wait_at(rule, change + timedelta(minutes=m), LONDON).total_seconds() / 60 for m in (-1, 0, 29, 30)]
    assert said == [30, 0, 0, 30]
    # Hours that are skipped altogether do not count that night.
    skipped = with_waits({**PLUG_OFF, "wait": 30, "waits": [{"from": "01:10", "to": "01:50", "minutes": 0}]})
    assert {wait_at(skipped, change + timedelta(minutes=m), LONDON).total_seconds() for m in range(-120, 120)} == {1800}
    # Back, 25 October 2026: 02:00 is 01:00. 01:30 comes twice, and counts both times.
    assert [minutes(rule, "2026-10-25 01:40", fold) for fold in (0, 1)] == [0, 0]
    assert [minutes(rule, "2026-10-25 01:10", fold) for fold in (0, 1)] == [30, 30]
    # What a wait lasts is real minutes, whatever the clock does meanwhile.
    begin = at("2026-10-25 01:10")
    assert latest_off(rule, begin, begin, LONDON)[0] == begin + timedelta(minutes=30)


def test_an_older_version_never_unloads_sooner(tmp_path: Path) -> None:
    """1.0.1 knows only `wait`. That is the longest one, so it waits too long at some hours, and never too short."""
    old = _version("v1.0.1", tmp_path)
    three = [{**AT_ONCE, "minutes": 3}, {"from": "08:00", "to": "09:00", "minutes": 45}]
    for sent in (
        {**PLUG_OFF, "wait": 10, "waits": [AT_ONCE]},
        {**PLUG_OFF, "waits": [BY_DAY]},
        {**PLUG_OFF, "wait": 1, "waits": three},
        {"rule": "combined", "join": "and", "conditions": [PLUG_OFF, NIGHTS, {"rule": "away"}], "waits": three},
    ):
        rule = RULE_SCHEMA(sent)
        longest = old.wait_of(rule)
        asked = {wait_at(rule, at("2026-12-28 00:00") + timedelta(minutes=m), LONDON) for m in range(1440)}
        assert longest == max(asked) and len(asked) > 1
        assert json.loads(json.dumps(rule)) == rule
    # It goes by the plug as before.
    for plug, off in (("on", False), ("off", True)):
        (condition,) = old.conditions(DAY)
        moment = at("2026-12-28 12:00")
        said = old.rule_says_off(
            condition,
            entity_state=plug,
            sun_state=None,
            switch_on=False,
            local=moment,
            now=moment,
            track=old.PowerTrack(),
        )
        assert old.combine(DAY, [said])[0] is off


# ---------------------------------------------------------------------- the preview, the calendar and the past


def test_the_preview_uses_the_wait_of_that_hour() -> None:
    waits = {"wait": 30, "waits": [{"from": "23:00", "to": "07:00", "minutes": 5}]}
    late = ahead({**NIGHTS, **waits}, at("2026-12-28 14:00"), LONDON)
    assert (late["off_at"], late["wait"], late["off_how"]) == (at("2026-12-28 23:05"), 5, "exact")
    early = ahead({**NIGHTS, "start": "22:50", **waits}, at("2026-12-28 14:00"), LONDON)
    # It began before eleven: it keeps its half hour.
    assert (early["off_at"], early["wait"]) == (at("2026-12-28 23:20"), 30)


def test_the_preview_of_a_time_and_something_nobody_knows() -> None:
    waits = {"wait": 60, "waits": [{"from": "23:00", "to": "07:00", "minutes": 0}]}
    now = at("2026-12-28 14:00")
    # At 23:00, or sooner. And a plug that goes off at 22:59 starts a wait of an hour, which ends at 23:59.
    either = ahead({**NIGHTS, "join": "or", "second": PLUG_OFF, **waits}, now, LONDON)
    assert (either["off_at"], either["off_how"], either["wait"]) == (at("2026-12-28 23:00"), "sooner", 0)
    assert (either["off_latest"], either["off_latest_days"]) == (at("2026-12-29 00:00"), 1)
    # From 22:00 with the plug: at the earliest at 23:00, however it comes about.
    both = ahead({**NIGHTS, "start": "22:00", "join": "and", "second": PLUG_OFF, **waits}, now, LONDON)
    assert (both["off_at"], both["off_how"], both["on_how"]) == (at("2026-12-28 23:00"), "earliest", "latest")
    assert "off_latest" not in both
    # With one wait for all hours nothing changes.
    plain = ahead({**NIGHTS, "join": "or", "second": PLUG_OFF, "wait": 60}, now, LONDON)
    assert (plain["off_at"], plain["off_how"], plain["wait"]) == (at("2026-12-29 00:00"), "sooner", 60)
    assert "off_latest" not in plain


def test_a_window_shorter_than_the_wait_of_its_hour() -> None:
    rule = {"rule": "times", "start": "12:00", "end": "12:20", "wait": 30, "waits": [{**BY_DAY, "minutes": 30}]}
    found = ahead({**rule, "wait_else": 0}, at("2026-12-28 09:00"), LONDON)
    assert found["off_at"] is None
    assert soonest_off(rule, at("2026-12-28 12:00"), at("2026-12-28 12:20"), LONDON) is None


def test_the_calendar_starts_when_the_wait_of_that_hour_is_over() -> None:
    def plan(rule: dict) -> list[tuple[datetime, datetime]]:
        days = at("2026-12-28 12:00"), at("2026-12-29 12:00")
        return [(s.low, s.high) for s in stretches([Device("dev", "TV", rule)], *days, LONDON, ([], []), {}, {})]

    end = at("2026-12-29 07:00")
    waits = {"wait": 30, "waits": [{"from": "23:00", "to": "07:00", "minutes": 0}]}
    assert plan({**NIGHTS, **waits}) == [(at("2026-12-28 23:00"), end)]
    assert plan({**NIGHTS, "start": "22:50", **waits}) == [(at("2026-12-28 23:20"), end)]
    assert plan({**NIGHTS, "join": "or", "second": PLUG_OFF, **waits}) == [(at("2026-12-28 23:00"), end)]
    # Only if its plug is off as well: half an hour after 22:00 at the earliest.
    assert plan({**NIGHTS, "start": "22:00", "join": "and", "second": PLUG_OFF, **waits}) == [
        (at("2026-12-28 22:30"), end)
    ]
    assert describe({**NIGHTS, **waits}, {}).endswith("After a wait of 30 min (0 min from 23:00 to 07:00).")
    assert describe(DAY, {}).endswith("After a wait of 0 min (10 min from 07:00 to 23:00).")
    assert describe({**NIGHTS, "wait": 5}, {}).endswith("After a wait of 5 min.")


def test_the_test_on_the_past_uses_it_too() -> None:
    history = {
        "switch.plug": changes(
            ("2026-12-01 00:00", "on"),
            ("2026-12-23 12:00", "off"),
            ("2026-12-23 12:08", "on"),
            ("2026-12-23 14:00", "off"),
            ("2026-12-23 15:00", "on"),
            ("2026-12-23 23:30", "off"),
            ("2026-12-23 23:38", "on"),
        )
    }
    answer = run(ask(NIGHT), history)
    assert times(answer, "rule", OFF) == [("23 14:10", "23 15:00"), ("23 23:30", "23 23:38")]
    assert times(answer, "rule", MAYBE) == []


# ---------------------------------------------------------------------- the engine


class Tv:
    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer

    async def start(self, rule: dict, text: str) -> None:
        await self.hass.config.async_set_time_zone("Europe/London")
        self.freezer.move_to(at(text))
        install_fake(self.hass)
        self.hass.states.async_set("switch.plug", "on")
        self.tv = await add_fake_entry(self.hass, ["lounge_tv"])
        self.id = device_id(self.hass, "lounge_tv")
        self.od = await add_off_duty(self.hass, {self.id: rule}, boot_delay=0)
        await self.look()

    @property
    def state(self) -> Any:
        return self.od.runtime_data.devices[self.id]

    @property
    def off(self) -> bool:
        assert (self.tv.state is ConfigEntryState.NOT_LOADED) is self.state.off_duty
        return self.state.off_duty

    async def look(self) -> None:
        for _ in range(2):
            await evaluate(self.hass, self.od)

    async def to(self, moment: datetime) -> None:
        self.freezer.move_to(moment)
        await self.look()

    async def plug(self, on: bool) -> None:
        self.hass.states.async_set("switch.plug", "on" if on else "off")
        await self.look()

    async def reload(self) -> None:
        await self.hass.config_entries.async_reload(self.od.entry_id)
        await self.look()


@pytest.fixture
def connect(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> Any:
    """A panel of an administrator. Its token is made now: the one of the fixture is from another year."""

    async def _connect() -> Any:
        refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    return _connect


@pytest.fixture
def tv(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Tv:
    return Tv(hass, freezer)


async def test_by_day_it_waits_and_at_night_it_does_not(tv: Tv) -> None:
    await tv.start(NIGHT, "2026-12-28 14:00")
    await tv.plug(False)
    assert not tv.off and tv.state.waiting_until == at("2026-12-28 14:10")
    await tv.to(at("2026-12-28 14:09"))
    assert not tv.off
    await tv.to(at("2026-12-28 14:10"))
    assert tv.off
    await tv.plug(True)
    await tv.to(at("2026-12-28 23:00"))
    await tv.look()
    assert not tv.off and tv.state.held_wait is None
    await tv.plug(False)
    assert tv.off


async def test_a_wait_that_began_keeps_its_minutes(tv: Tv) -> None:
    """Also when it goes on in hours with another wait, and through a reload in the middle."""
    await tv.start(NIGHT, "2026-12-28 22:55")
    await tv.plug(False)
    assert tv.state.waiting_until == at("2026-12-28 23:05") and tv.state.held_wait == 600
    await tv.to(at("2026-12-28 23:01"))
    assert not tv.off
    await tv.reload()
    assert not tv.off and tv.state.waiting_until == at("2026-12-28 23:05") and tv.state.held_wait == 600
    await tv.to(at("2026-12-28 23:05"))
    assert tv.off


@pytest.mark.parametrize(
    ("begun", "ends", "fold"),
    [("2027-03-28 00:55", "2027-03-28 02:05", 0), ("2026-10-25 01:55", "2026-10-25 01:05", 1)],
)
async def test_a_wait_over_a_clock_change_is_ten_real_minutes(tv: Tv, begun: str, ends: str, fold: int) -> None:
    rule = {**PLUG_OFF, "wait": 10, "waits": [{"from": "03:00", "to": "07:00", "minutes": 0}]}
    await tv.start(rule, begun)
    await tv.plug(False)
    assert tv.state.waiting_until == at(ends, fold) == at(begun) + timedelta(minutes=10)
    await tv.to(at(ends, fold) - timedelta(seconds=1))
    assert not tv.off
    await tv.to(at(ends, fold))
    assert tv.off


async def test_now_ends_it_and_a_reload_does_not_bring_it_back(tv: Tv) -> None:
    """The count is put back so many minutes, into hours with another wait: the minutes it began with stay."""
    await tv.start({**PLUG_OFF, "wait": 60, "waits": [{**AT_ONCE, "minutes": 20}]}, "2026-12-28 23:05")
    await tv.plug(False)
    assert tv.state.waiting_until == at("2026-12-28 23:25")
    await tv.od.runtime_data.async_skip_wait([tv.id])
    assert tv.off and tv.state.held_since == at("2026-12-28 22:45")
    await tv.reload()
    assert tv.off


async def test_other_minutes_saved_meanwhile_count(tv: Tv, connect: Any) -> None:
    await tv.start(NIGHT, "2026-12-28 14:00")
    await tv.plug(False)
    client = await connect()

    async def save(rule: dict) -> None:
        await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": tv.id, "rule": rule})
        assert (await client.receive_json())["success"]
        await tv.hass.async_block_till_done()
        await tv.look()

    # A note is no other wait. Other minutes are, and count from the same moment.
    tv.freezer.move_to(at("2026-12-28 14:05"))
    await save({**NIGHT, "note": "By the window"})
    assert tv.state.waiting_until == at("2026-12-28 14:10")
    await save({**NIGHT, "wait": 30})
    assert tv.state.waiting_until == at("2026-12-28 14:30")
    await save({**PLUG_OFF, "wait": 20})
    assert tv.state.waiting_until == at("2026-12-28 14:20") and tv.state.held_wait is None


@pytest.mark.parametrize(
    ("kept", "until"),
    [
        ({"held_wait": 600.0}, "2026-12-28 23:05"),
        # From an older version, or edited: worked out again from the moment it began.
        ({}, "2026-12-28 23:05"),
        ({"held_wait": "soon"}, "2026-12-28 23:05"),
        ({"held_wait": -5}, "2026-12-28 23:05"),
        ({"held_wait": 9e9}, "2026-12-28 23:05"),
        # Home Assistant was in another time zone when it began: it keeps what it had.
        ({"held_wait": 480.0}, "2026-12-28 23:03"),
    ],
)
async def test_a_restart_in_the_middle(
    hass: HomeAssistant, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory, kept: dict, until: str
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to(at("2026-12-28 23:01"))
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    state = {
        "rule": NIGHT,
        "off_duty": False,
        "checks": [{"off": True, "reason": "Its plug is off (switch.plug)", "below_since": None}],
        "held_since": at("2026-12-28 22:55").isoformat(),
        **kept,
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: state}}}
    hass.states.async_set("switch.plug", "off")
    od = await add_off_duty(hass, {dev: NIGHT})
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].waiting_until == at(until)


async def test_why_not_says_when_that_wait_ends(tv: Tv, connect: Any) -> None:
    await tv.start(NIGHT, "2026-12-28 22:55")
    await tv.plug(False)
    await tv.to(at("2026-12-28 23:01"))
    client = await connect()
    await client.send_json_auto_id({"type": "off_duty/why", "device_id": tv.id})
    assert (await client.receive_json())["success"]
    said = json.dumps((await client.receive_json())["event"])
    assert at("2026-12-28 23:05").isoformat() in said and '"wait"' in said


# ---------------------------------------------------------------------- where it goes


async def test_other_devices_get_them_too(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    install_fake(hass, "fake_cam")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["lake_cam"], domain="fake_cam")
    one, two = device_id(hass, "lounge_tv"), device_id(hass, "lake_cam", "fake_cam")
    od = await add_off_duty(hass, {two: {**PLUG_OFF, "wait": 9}})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": one, "rule": DAY, "also": [two]})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][one] == od.options["devices"][two] == DAY


def test_a_reader_sees_them_and_nothing_more() -> None:
    odd = {**DAY, "waits": [{**BY_DAY, "something_new": "private"}]}
    assert for_reader({"devices": [{"rule": odd}]})["devices"][0]["rule"] == DAY


def test_diagnostics_have_the_numbers_and_nothing_else(hass: HomeAssistant) -> None:
    odd = {**DAY, "waits": [{**BY_DAY, "from": "Marker Street 5", "name": "Marker"}, "Marker"]}
    said = redacted_rule(odd, Aliases(hass))
    assert said["wait"] == 10 and said["wait_else"] == 0
    assert (said["waits"][0]["to"], said["waits"][0]["minutes"]) == ("23:00", 10)
    assert "Marker" not in json.dumps(said)


async def test_the_options_flow_keeps_them(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: DAY})

    async def fill(**fields: Any) -> Any:
        flow = await hass.config_entries.options.async_init(od.entry_id)
        for step in ({"next_step_id": "add_device"}, {"device": dev, "rule": "plug_off"}):
            flow = await hass.config_entries.options.async_configure(flow["flow_id"], step)
        shown = {str(k): (k.description or {}).get("suggested_value") for k in flow["data_schema"].schema}
        await hass.config_entries.options.async_configure(flow["flow_id"], {"entity": "switch.plug", **fields})
        await hass.async_block_till_done()
        return shown["wait"]

    assert await fill() == 0
    assert od.options["devices"][dev] == DAY
    # The wait that is asked for there is the one at all other hours.
    assert await fill(wait=3) == 0
    assert od.options["devices"][dev] == {**DAY, "wait_else": 3}
    assert await fill(wait=30) == 3
    assert od.options["devices"][dev] == {**PLUG_OFF, "wait": 30, "waits": [BY_DAY]}
