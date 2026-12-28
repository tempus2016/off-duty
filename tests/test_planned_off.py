"""An off duty time that is planned once, beside the rule of a device: from one moment to another."""

from __future__ import annotations

import importlib
import json
import re
import subprocess
import sys
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Context, CoreState, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.off_duty import manager as manager_module
from custom_components.off_duty import planned_off
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.planned_off import (
    MAX_PLANNED,
    PlannedOff,
    clipped,
    moment,
    next_change,
    refused,
    restored,
)
from custom_components.off_duty.timeline import build, midnights
from custom_components.off_duty.why_not import WhyNot

from .conftest import device_id
from .test_start_early import EARLY, LOADED, LONDON, NIGHT, NOT_LOADED, PLUG, House, at

HOUR = timedelta(hours=1)
BY_SWITCH = {"rule": "switch"}
TV = "lounge_tv"
CALENDAR = "calendar.off_duty"


class Planned(House):
    """The house of the early starts, with the actions of a planned time."""

    async def do(self, action: str, key: str = TV, **data: Any) -> None:
        await self.hass.services.async_call(
            DOMAIN, action, {"device_id": [device_id(self.hass, key)], **data}, blocking=True
        )
        await self.look()

    async def plan(self, start: str, end: str, key: str = TV, day: int = 12, until_day: int | None = None) -> None:
        """By the clock on the wall, as the panel and an automation say it."""
        last = until_day or day
        await self.do("plan", key, start=f"2026-01-{day:02} {start}", until=f"2026-01-{last:02} {end}")

    @property
    def planned(self) -> list[PlannedOff]:
        return self.state().planned

    @property
    def off(self) -> bool:
        return self.state().off_duty

    async def reload(self) -> None:
        await self.hass.config_entries.async_reload(self.od.entry_id)
        await self.hass.async_block_till_done()
        await self.look()

    async def restart(self, back: datetime) -> None:
        """Home Assistant is off until then. It sets up everything when it starts."""
        await self.hass.config_entries.async_unload(self.od.entry_id)
        await self.hass.async_block_till_done()
        manager_module.unloaded_entries(self.hass).clear()
        if self.tv.state is NOT_LOADED:
            await self.hass.config_entries.async_setup(self.tv.entry_id)
        self.freezer.move_to(back)
        self.moves.clear()
        self.hass.set_state(CoreState.starting)
        await self.hass.config_entries.async_setup(self.od.entry_id)
        await self.hass.async_block_till_done()
        self.hass.set_state(CoreState.running)
        self.hass.bus.async_fire("homeassistant_started")
        await self.hass.async_block_till_done()
        await self.look()

    def besides(self) -> list[dict[str, Any]]:
        return WhyNot(self.hass, device_id(self.hass, TV)).answer(self.od.runtime_data)["besides"]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Planned:
    return Planned(hass, freezer)


# ---------------------------------------------------------------------- one time


def _one(start: str, end: str, begun: bool = False) -> PlannedOff:
    return PlannedOff(dt_util.as_utc(at(start)), dt_util.as_utc(at(end)), begun)


def test_what_is_refused() -> None:
    now = dt_util.as_utc(at("12:00")) + timedelta(seconds=40)
    there = [_one("14:00", "16:00")]

    def said(start: str, end: str, planned: list[PlannedOff] = there) -> str | None:
        one = _one(start, end)
        return refused(planned, one.start, one.end, now)

    assert said("13:00", "14:00") is None and said("16:00", "17:00") is None
    # The minute somebody is in now is not the past yet.
    assert said("12:00", "13:00") is None
    assert said("11:59", "13:00") == "plan_past" and said("10:00", "11:00") == "plan_past"
    assert said("13:00", "13:00") == said("15:00", "13:00") == "plan_end_first"
    for start, end in (("13:00", "14:01"), ("15:59", "17:00"), ("14:30", "15:00"), ("13:00", "17:00")):
        assert said(start, end) == "plan_overlap"
    full = [_one(f"{hour}:00", f"{hour}:30") for hour in range(14, 14 + MAX_PLANNED)]
    assert said("13:00", "14:00", full) == "plan_too_many" and said("13:00", "14:00", full[1:]) is None
    start = now + HOUR
    assert refused([], start, now + timedelta(days=731), now) is None
    assert refused([], start, now + timedelta(days=731, seconds=1), now) == "plan_too_far"


def test_the_moments_of_a_list() -> None:
    planned = [_one("10:00", "12:00", True), _one("14:00", "16:00")]
    assert next_change(planned, dt_util.as_utc(at("11:00"))) == planned[0].end
    assert next_change(planned, dt_util.as_utc(at("12:00"))) == planned[1].start
    assert next_change(planned, dt_util.as_utc(at("16:00"))) is None
    low, high = dt_util.as_utc(at("11:00")), dt_util.as_utc(at("15:00"))
    assert clipped(planned, low, high) == [(low, planned[0].end), (planned[1].start, high)]
    assert clipped(planned, planned[0].end, planned[1].start) == []


def test_the_store_is_only_a_file() -> None:
    good = _one("10:00", "12:00", True)
    assert restored([good.saved()]) == [good]
    late, early = _one("14:00", "16:00"), _one("08:00", "09:00")
    assert restored([late.saved(), early.saved()]) == [early, late]
    naive = {"start": "2026-01-12T10:00:00", "until": "2026-01-12T12:00:00"}
    wrong = [None, 5, "x", {}, {"start": 1, "until": 2}, {"start": "x", "until": "y"}, naive]
    turned = {"start": good.saved()["until"], "until": good.saved()["start"]}
    assert restored([*wrong, turned, good.saved()]) == [good]
    assert restored(None) == restored("text") == restored({"start": 1}) == []
    many = [PlannedOff(good.start + n * 3 * HOUR, good.end + n * 3 * HOUR).saved() for n in range(9)]
    assert len(restored(many)) == MAX_PLANNED


async def test_the_clock_changes(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    # In summer an hour before UTC, and half a second is no part of a planned time.
    assert moment(datetime(2026, 7, 1, 12, 0, 0, 5)) == datetime(2026, 7, 1, 11, tzinfo=UTC)
    # 01:30 is not there on 29 March: the one an hour later. It comes twice on 25 October: the first one.
    assert moment(datetime(2026, 3, 29, 1, 30)) == datetime(2026, 3, 29, 1, 30, tzinfo=UTC)
    assert moment(datetime(2026, 10, 25, 1, 30)) == datetime(2026, 10, 25, 0, 30, tzinfo=UTC)
    # One that says its zone is taken at its word.
    assert moment(datetime(2026, 7, 1, 12, tzinfo=UTC)) == datetime(2026, 7, 1, 12, tzinfo=UTC)


async def test_a_time_over_a_change_of_the_clock(house: Planned) -> None:
    await house.start({TV: BY_SWITCH}, at("20:00", 28, 3))
    await house.do("plan", start="2026-03-28 22:00", until="2026-03-29 10:00")
    (one,) = house.planned
    # 11 hours long, and it ends at 10:00 by the clock on the wall.
    assert one.end - one.start == 11 * HOUR
    await house.to(at("22:01", 28, 3))
    assert house.off and house.state().reason == "Planned until 2026-03-29, 10:00"
    await house.to(at("09:59", 29, 3))
    assert house.off
    await house.to(at("10:01", 29, 3))
    assert not house.off


# ---------------------------------------------------------------------- from its beginning to its end


async def test_off_duty_from_one_moment_to_another(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    assert not house.off and house.tv.state is LOADED
    await house.to(at("07:59", 12))
    assert not house.off
    await house.to(at("08:00", 12) + timedelta(seconds=2))
    # At once, by its own timer.
    assert house.off and house.tv.state is NOT_LOADED
    assert house.sensor().state == "on" and house.sensor().attributes["reason"] == "Planned until 2026-01-12, 10:00"
    await house.to(at("09:59", 12))
    assert house.off and house.moves == ["unload"]
    await house.to(at("10:03", 12))
    assert not house.off and house.tv.state is LOADED and house.moves == ["unload", "set up"]
    # It deleted itself, also from the store.
    assert house.planned == [] and "planned_off" not in house.state().saved()
    assert house.log("planned") == [("planned", "From 2026-01-12, 08:00 until 2026-01-12, 10:00")]
    assert house.log("plan_ended") == [("plan_ended", "Planned until 2026-01-12, 10:00")]


async def test_whatever_the_rule_is(house: Planned) -> None:
    """Also one with hours of its own, one on trial and one that is only marked."""
    later = (at("06:00") + timedelta(days=5)).isoformat()
    rules = {TV: NIGHT, "radio": {**PLUG, "trial_until": later}, "lamp": {**BY_SWITCH, "mark_only": True}}
    await house.start(rules)
    for key in rules:
        await house.plan("08:00", "10:00", key)
    await house.to(at("08:01"))
    assert all(house.state(key).off_duty for key in rules)
    assert house.state("lamp").note
    await house.to(at("10:03"))
    assert not any(house.state(key).off_duty for key in rules)
    # And its own hours do what they always do.
    await house.to(at("23:01"))
    assert house.off and house.state().reason == "Between 23:00 and 07:00"


async def test_the_wait_of_a_rule_does_not_count(house: Planned) -> None:
    await house.start({TV: {**PLUG, "wait": 30}})
    await house.plan("08:00", "10:00")
    await house.to(at("08:01"))
    assert house.off


async def test_several_one_after_the_other(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("10:00", "11:00")
    await house.plan("08:00", "09:00")
    # Two that touch are one stretch for the device: nothing starts in between.
    await house.plan("09:00", "10:00")
    assert [dt_util.as_local(one.start).hour for one in house.planned] == [8, 9, 10]
    await house.to(at("10:30"))
    assert house.off and house.moves == ["unload"] and len(house.planned) == 1
    await house.to(at("11:03"))
    assert not house.off and house.planned == []


async def test_a_device_that_must_stay_on_has_none(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: {"rule": "must_stay_on"}, "radio": BY_SWITCH})
    both = [device_id(hass, key) for key in ("radio", TV)]
    with pytest.raises(ServiceValidationError) as refusal:
        await hass.services.async_call(
            DOMAIN, "plan", {"device_id": both, "start": at("08:00"), "until": at("10:00")}, blocking=True
        )
    assert refusal.value.translation_key == "plan_must_stay_on"
    assert refusal.value.translation_placeholders == {"name": "Lounge Tv"}
    # All of them or none.
    assert house.state("radio").planned == []


# ---------------------------------------------------------------------- what goes first


async def test_a_wake_ends_it_for_good(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.plan("12:00", "13:00")
    await house.to(at("08:30"))
    await house.do("wake")
    assert not house.off and len(house.planned) == 1
    # No later pass undoes it, and neither does a reload. The other time is still planned.
    for _ in range(3):
        await house.look()
    await house.reload()
    await house.to(at("09:59"))
    assert not house.off
    await house.to(at("12:01"))
    assert house.off


async def test_a_wake_for_a_while_only_pauses_it(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("08:30"))
    await house.do("wake", minutes=30)
    assert not house.off
    shown = house.od.runtime_data.snapshot()["devices"][0]
    assert shown["by_hand"] and shown["woken"] and shown["woken_until"]
    await house.to(at("08:59"))
    assert not house.off
    await house.to(at("09:01"))
    assert house.off and house.state().reason == "Planned until 2026-01-12, 10:00"
    await house.to(at("10:03"))
    assert not house.off


async def test_a_wake_for_longer_than_it_lasts(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("09:30"))
    await house.do("wake", minutes=60)
    await house.to(at("11:00"))
    assert not house.off and house.planned == [] and house.moves == ["unload", "set up"]


async def test_one_that_begins_while_the_device_is_awake(house: Planned, hass: HomeAssistant) -> None:
    """A wake without an end lasts until something changes: this is a change. One for a while lasts as long as was said."""
    hass.states.async_set("switch.plug", "off")
    await house.start({TV: PLUG})
    assert house.off
    await house.do("wake")
    assert not house.off
    await house.plan("08:00", "09:00")
    await house.to(at("07:59"))
    assert not house.off
    await house.to(at("08:01"))
    assert house.off and not house.state().woken
    # The rule had it off duty all along, so it stays that way after it.
    await house.to(at("09:01"))
    assert house.off and house.state().reason == "Its plug is off (switch.plug)"

    await house.plan("10:00", "11:00")
    await house.to(at("09:50"))
    await house.do("wake", minutes=30)
    await house.to(at("10:10"))
    assert not house.off
    await house.to(at("10:21"))
    assert house.off and house.state().reason == "Planned until 2026-01-12, 11:00"


async def test_with_something_set_by_hand(house: Planned) -> None:
    """Both say off duty, so it is until the last of them is over."""
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.do("set")
    await house.to(at("08:30"))
    assert house.off and house.state().reason == "Set by hand"
    assert [x for x in house.besides() if x["key"] == "hand"] == [
        {"key": "hand", "reason": "Set by hand"},
        {"key": "hand", "reason": "Planned until 2026-01-12, 10:00"},
    ]
    await house.to(at("10:03"))
    assert house.off and house.planned == [] and house.moves == ["unload"]

    # The other way round: set by hand while it is going on, and that ends first.
    await house.do("clear")
    await house.plan("11:00", "23:00", until_day=14)
    await house.to(at("11:10"))
    await house.do("set", until="2026-01-13")
    assert house.state().reason == "Set by hand until 2026-01-13"
    await house.to(at("00:02", 14))
    assert house.off and house.state().reason == "Planned until 2026-01-14, 23:00"
    assert house.moves == ["unload", "set up", "unload"]


async def test_clear_ends_what_is_going_on_and_keeps_the_rest(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.plan("12:00", "13:00")
    await house.to(at("08:30"))
    # The switch "off duty by hand" is on, and turning it off is the same.
    switch = hass.states.get("switch.off_duty_lounge_tv_off_duty_by_hand") or next(
        state for state in hass.states.async_all("switch") if "planned_until" in state.attributes
    )
    assert switch.state == "on" and switch.attributes["planned_until"] == dt_util.as_utc(at("10:00")).isoformat()
    await hass.services.async_call("switch", "turn_off", {"entity_id": switch.entity_id}, blocking=True)
    await house.look()
    assert not house.off and [dt_util.as_local(one.start).hour for one in house.planned] == [12]
    assert hass.states.get(switch.entity_id).state == "off"


async def test_with_a_holiday(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("07:30"))
    await house.do("start_holiday")
    await house.to(at("08:30"))
    assert house.off and house.state().reason == "On holiday"
    # Its end leaves the planned time as it is.
    await hass.services.async_call(DOMAIN, "end_holiday", {}, blocking=True)
    await house.look()
    assert house.off and house.state().reason == "Planned until 2026-01-12, 10:00"
    # One that lasts longer goes on after it.
    await house.do("start_holiday")
    await house.to(at("10:10"))
    assert house.off and house.state().reason == "On holiday" and house.planned == []
    assert house.moves == ["unload"]


async def test_with_a_loan(house: Planned) -> None:
    """A planned time changes nothing about a device that is lent out, before, during and after it."""
    await house.start({TV: BY_SWITCH})
    manager, dev = house.od.runtime_data, device_id(house.hass, TV)
    await manager.async_lend([dev], "Sim Neighbour", datetime(2026, 2, 1).date())
    lent = manager.overrides[dev]
    await house.plan("08:00", "10:00")
    await house.plan("12:00", "13:00")
    await house.to(at("08:30"))
    assert house.off and house.state().reason == "Set by hand" and manager.overrides[dev] is lent
    await house.to(at("10:03"))
    assert house.off and manager.overrides[dev] is lent and len(house.planned) == 1
    # It is back: the rule decides again, and what is planned for later stays.
    await house.do("clear")
    assert not house.off and len(house.planned) == 1


async def test_nobody_is_asked_whether_the_device_is_still_there(house: Planned) -> None:
    """Off duty for half a year is a question, but not when somebody said until when."""
    await house.start({TV: BY_SWITCH})
    await house.do("plan", start="2026-01-12 08:00", until="2027-01-12 08:00")
    await house.to(at("08:01"))
    house.freezer.move_to(at("08:01") + timedelta(days=200))
    await house.look()
    manager = house.od.runtime_data
    assert house.off and manager.snapshot()["devices"][0]["forgotten"] is None
    await house.do("set")
    await house.do("cancel_plan")
    assert manager.snapshot()["devices"][0]["forgotten"]["days"] >= 199


async def test_during_a_pause(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.plan("12:00", "13:00")
    await hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await house.to(at("08:30"))
    assert not house.off and house.tv.state is LOADED
    # What is left of it begins when the pause ends.
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await house.look()
    assert house.off
    await house.to(at("11:00"))
    house.moves.clear()
    # One that is over by then is not started late.
    await hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await house.to(at("13:30"))
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await house.look()
    assert not house.off and house.moves == [] and house.planned == []


async def test_with_a_rule_that_is_off_as_well(house: Planned) -> None:
    await house.start({TV: NIGHT})
    # Over the end of its hours: one stretch, in which nothing starts.
    await house.plan("23:30", "09:00", until_day=13)
    await house.to(at("22:50"))
    house.moves.clear()
    await house.to(at("23:10"))
    assert house.state().reason == "Between 23:00 and 07:00"
    await house.to(at("08:50", 13))
    assert house.off and house.moves == ["unload"] and house.state().reason == "Planned until 2026-01-13, 09:00"
    # One that ends within them changes nothing at its end.
    await house.plan("22:00", "23:30", day=13)
    await house.to(at("23:40", 13))
    assert house.off and house.moves == ["unload", "set up", "unload"]
    assert house.state().reason == "Between 23:00 and 07:00"


async def test_it_goes_before_an_exception(house: Planned, hass: HomeAssistant) -> None:
    hass.states.async_set("input_boolean.guests", "on")
    guests = {"rule": "entity", "entity": "input_boolean.guests", "state": "on"}
    await house.start({TV: {"rule": "unless", "condition": NIGHT, "unless": [guests]}})
    await house.plan("23:30", "23:50")
    await house.to(at("23:20"))
    assert not house.off
    await house.to(at("23:31"))
    assert house.off
    await house.to(at("23:53"))
    assert not house.off


# ---------------------------------------------------------------------- reload, restart, undo


async def test_it_survives_a_reload(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.reload()
    await house.to(at("08:30"))
    assert house.off
    house.moves.clear()
    await house.reload()
    assert house.off and house.moves == [] and house.planned[0].begun
    await house.to(at("10:03"))
    assert not house.off
    assert [action for action, _ in house.log() if action == "off_duty"] == ["off_duty"]


async def test_a_restart_over_the_beginning(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("07:30"))
    await house.restart(at("08:30"))
    assert house.off and house.tv.state is NOT_LOADED
    await house.to(at("10:03"))
    assert not house.off and house.tv.state is LOADED


async def test_a_restart_over_the_end(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("08:30"))
    await house.restart(at("10:30"))
    await house.to(at("10:33"))
    assert not house.off and house.planned == [] and house.tv.state is LOADED
    # It was seen going on, so it is not one that was missed.
    assert house.log("plan_ended") == [("plan_ended", "Planned until 2026-01-12, 10:00")]


async def test_a_restart_over_all_of_it(house: Planned) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("07:30"))
    await house.restart(at("10:30"))
    # Nothing is started late: it deletes itself, and the log says why.
    assert not house.off and house.planned == [] and house.moves == [] and house.log("off_duty") == []
    assert house.log("plan_ended") == [("plan_ended", "Home Assistant or Off Duty was off all that time")]


@pytest.fixture
def connect(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: Any) -> Any:
    """A panel of an administrator. Its token is made now: the one of the fixture is from another year."""

    async def _connect() -> Any:
        refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
        return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    return _connect


async def _ws(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_removal_and_undo(house: Planned, hass: HomeAssistant, connect: Any) -> None:
    await house.start({TV: BY_SWITCH})
    dev = device_id(hass, TV)
    await house.plan("06:20", "10:00")
    await house.plan("12:00", "13:00")
    await house.to(at("06:30"))
    client = await connect()
    gone = await _ws(client, "rule/remove", device_id=dev)
    await hass.async_block_till_done()
    await house.look()
    assert house.tv.state is LOADED
    assert "planned_off" not in json.dumps(house.od.runtime_data._data())
    assert (await _ws(client, "undo", undo=gone["result"]["undo"]))["success"]
    await hass.async_block_till_done()
    await house.look()
    assert house.off and len(house.planned) == 2


async def test_another_rule_keeps_it_and_must_stay_on_does_not(
    house: Planned, hass: HomeAssistant, connect: Any
) -> None:
    await house.start({TV: BY_SWITCH})
    client = await connect()
    dev = device_id(hass, TV)
    await house.plan("08:00", "10:00")
    assert (await _ws(client, "rule/set", device_id=dev, rule=NIGHT))["success"]
    await hass.async_block_till_done()
    assert len(house.planned) == 1
    assert (await _ws(client, "rule/set", device_id=dev, rule={"rule": "must_stay_on"}))["success"]
    await hass.async_block_till_done()
    assert (await _ws(client, "rule/set", device_id=dev, rule=NIGHT))["success"]
    await hass.async_block_till_done()
    await house.to(at("08:30"))
    assert house.planned == [] and not house.off


def _old_manager(tag: str, tmp_path: Path) -> Any:
    """The manager of an older version, from git. A copy without its tags, as in CI, has none."""
    package = tmp_path / "old_planned"
    package.mkdir()
    asked = ["git", "archive", tag, "custom_components/off_duty"]
    found = subprocess.run(asked, cwd=Path(__file__).parent.parent, capture_output=True, check=False)
    if found.returncode:
        pytest.skip(f"{tag} is not in this copy of the repository")
    subprocess.run(["tar", "-x", "--strip-components=2", "-C", str(package)], input=found.stdout, check=True)
    sys.path.insert(0, str(tmp_path))
    try:
        return importlib.import_module("old_planned.manager")
    finally:
        sys.path.remove(str(tmp_path))


async def test_after_a_downgrade_the_device_is_left_to_its_rule(
    house: Planned, hass_storage: dict[str, Any], tmp_path: Path
) -> None:
    """1.0.1 does not know the key. Nothing of a time that is going on may look to it like an override."""
    old = _old_manager("v1.0.1", tmp_path)
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    await house.to(at("08:30"))
    assert house.off
    await house.hass.config_entries.async_unload(house.od.entry_id)
    await house.hass.async_block_till_done()
    (stored,) = [found["data"] for key, found in hass_storage.items() if key.startswith(DOMAIN)]
    assert stored["overrides"] == {}
    saved = json.loads(json.dumps(stored["states"][device_id(house.hass, TV)]))
    assert len(saved["planned_off"]) == 1
    state = old.DeviceState(device_id(house.hass, TV), "Lounge Tv", BY_SWITCH)
    state.restore(saved, False)
    # What it had is what 1.0.1 thinks of until its first pass. That one goes by the rule, whose switch is off.
    assert not state.switch_on and not state.woken and "planned_off" not in state.saved()


# ---------------------------------------------------------------------- with what else a rule does


async def test_start_early_before_its_end(house: Planned) -> None:
    await house.start({TV: EARLY})
    await house.plan("10:00", "12:00")
    await house.to(at("09:59"))
    house.moves.clear()
    await house.to(at("11:54"))
    assert house.tv.state is NOT_LOADED
    await house.to(at("11:56"))
    assert house.off and house.tv.state is LOADED
    assert house.state().note == "Running early: its rule ends at 12:00"
    await house.to(at("12:01"))
    assert not house.off and house.moves == ["unload", "set up"]
    # Over the end of its hours there is no early start at that end, but at the end of both.
    await house.plan("23:30", "09:00", until_day=13)
    await house.to(at("23:35"))
    house.moves.clear()
    await house.to(at("08:54", 13))
    assert house.moves == []
    await house.to(at("08:56", 13))
    assert house.moves == ["set up"]


async def test_the_scripts_of_a_rule(house: Planned, hass: HomeAssistant) -> None:
    ran: list[str] = []

    async def step(call: Any) -> None:
        ran.append(call.data["which"])

    hass.services.async_register("sim", "step", step)
    config = {
        name: {"sequence": [{"action": "sim.step", "data": {"which": name}}]} for name in ("sim_before", "sim_after")
    }
    assert await async_setup_component(hass, "script", {"script": config})
    await house.start({TV: {**BY_SWITCH, "run_before": "script.sim_before", "run_after": "script.sim_after"}})
    await house.plan("08:00", "10:00")
    await house.to(at("08:01"))
    assert ran == ["sim_before"] and house.tv.state is NOT_LOADED
    await house.to(at("10:05"))
    assert ran == ["sim_before", "sim_after"]


async def test_the_days_for_the_battery_count(house: Planned) -> None:
    await house.start({TV: {**BY_SWITCH, "charge_reminder": 7}})
    await house.do("plan", start="2026-01-12 08:00", until="2026-01-24 08:00")
    await house.to(at("08:01"))
    for _ in range(9):
        house.freezer.tick(timedelta(days=1))
        await house.look()
    assert house.off and house.state().charge.days == 9 and house.state().charge.due


# ---------------------------------------------------------------------- the actions and the panel


@pytest.mark.parametrize(
    ("start", "until", "key"),
    [
        ("2026-01-12 05:00", "2026-01-12 10:00", "plan_past"),
        ("2026-01-12 10:00", "2026-01-12 09:00", "plan_end_first"),
        ("2028-01-12 10:00", "2028-01-14 09:00", "plan_too_far"),
        ("2026-01-12 13:00", "2026-01-12 15:00", "plan_overlap"),
    ],
)
async def test_the_action_and_the_panel_say_why_not(
    house: Planned, hass: HomeAssistant, connect: Any, start: str, until: str, key: str
) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("14:00", "16:00")
    with pytest.raises(ServiceValidationError) as refusal:
        await house.do("plan", start=start, until=until)
    assert refusal.value.translation_key == key
    client = await connect()
    dev = device_id(hass, TV)
    answer = await _ws(client, "plan", device_id=[dev], start=start.replace(" ", "T"), until=until.replace(" ", "T"))
    assert not answer["success"] and answer["error"]["code"] == key
    assert answer["error"]["translation_placeholders"] == {"name": "Lounge Tv"}
    # The same words in both, and the panel has them to translate.
    strings = json.loads((Path(planned_off.__file__).parent / "strings.json").read_text(encoding="utf-8"))
    assert strings["exceptions"][key]["message"] == answer["error"]["message"]
    panel = (Path(planned_off.__file__).parent / "www" / "off-duty-panel.js").read_text(encoding="utf-8")
    assert f'N("{answer["error"]["message"]}")' in panel
    assert len(house.planned) == 1


async def test_taking_it_back(house: Planned, hass: HomeAssistant, connect: Any) -> None:
    await house.start({TV: BY_SWITCH})
    for start, end in (("06:10", "07:00"), ("08:00", "09:00"), ("10:00", "11:00"), ("12:00", "13:00")):
        await house.plan(start, end)
    await house.to(at("06:20"))
    assert house.off
    with pytest.raises(ServiceValidationError) as refusal:
        await house.do("cancel_plan", start="2026-01-12 08:05")
    assert refusal.value.translation_key == "plan_none"
    # The one that is going on ends at once, whatever is planned for later.
    await house.do("cancel_plan", start="2026-01-12 06:10")
    assert not house.off and len(house.planned) == 3
    client = await connect()
    dev = device_id(hass, TV)
    shown = house.od.runtime_data.snapshot()["devices"][0]["planned"]
    assert (await _ws(client, "plan/cancel", device_id=dev, start=shown[0]["start"]))["success"]
    answer = await _ws(client, "plan/cancel", device_id=dev, start=shown[0]["start"])
    assert answer["error"]["code"] == "plan_none"
    assert (await _ws(client, "plan/cancel", device_id="x", start=shown[0]["start"]))["error"]["code"] == "plan_none"
    await house.do("cancel_plan")
    assert house.planned == []
    # Without a start there is nothing to get wrong.
    await house.do("cancel_plan")
    assert len(house.log("plan_removed")) == 4
    await house.to(at("12:30"))
    assert not house.off


async def test_a_device_the_panel_does_not_know(house: Planned, hass: HomeAssistant, connect: Any) -> None:
    await house.start({TV: BY_SWITCH})
    client = await connect()
    dev = device_id(hass, TV)
    answer = await _ws(client, "plan", device_id=[dev, "x"], start="2026-01-12T08:00", until="2026-01-12T09:00")
    assert answer["error"]["code"] == "not_found" and house.planned == []
    # Twice the same one is one, not an overlap with itself.
    twice = await _ws(client, "plan", device_id=[dev, dev], start="2026-01-12T08:00", until="2026-01-12T09:00")
    assert twice["success"] and len(house.planned) == 1


async def test_somebody_who_may_not_control(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: BY_SWITCH}, admins_control=True)
    user = MockUser().add_to_hass(hass)
    for action, data in (("plan", {"start": at("08:00"), "until": at("09:00")}), ("cancel_plan", {})):
        with pytest.raises(ServiceValidationError) as refusal:
            await hass.services.async_call(
                DOMAIN,
                action,
                {"device_id": [device_id(hass, TV)], **data},
                blocking=True,
                context=Context(user_id=user.id),
            )
        assert refusal.value.translation_key == "admins_only"
    assert house.planned == []


# ---------------------------------------------------------------------- who sees it


async def test_who_sees_it(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: BY_SWITCH})
    await house.plan("08:00", "10:00")
    span = {"start": dt_util.as_utc(at("08:00")).isoformat(), "until": dt_util.as_utc(at("10:00")).isoformat()}
    manager = house.od.runtime_data
    # Somebody who only looks sees it too, as the end of what was set by hand.
    assert manager.snapshot()["devices"][0]["planned"] == [span]
    assert for_reader(manager.snapshot())["devices"][0]["planned"] == [span]
    assert log_for_reader(manager.log)[-1]["reason"] == "From 2026-01-12, 08:00 until 2026-01-12, 10:00"
    assert house.besides() == [{"key": "planned", **span}]
    found = await async_get_config_entry_diagnostics(hass, house.od)
    assert span["start"] in json.dumps(found, default=str)
    await house.to(at("08:30"))
    assert house.besides()[0] == {"key": "hand", "reason": "Planned until 2026-01-12, 10:00"}


async def _events(hass: HomeAssistant, start: datetime, end: datetime) -> list[dict[str, Any]]:
    found = await hass.services.async_call(
        "calendar",
        "get_events",
        {"entity_id": CALENDAR, "start_date_time": start, "end_date_time": end},
        blocking=True,
        return_response=True,
    )
    return found[CALENDAR]["events"]


async def test_the_calendar(house: Planned, hass: HomeAssistant) -> None:
    await house.start({TV: BY_SWITCH})
    assert hass.states.get(CALENDAR).state == "off"
    await house.plan("08:00", "10:00")
    await hass.async_block_till_done(wait_background_tasks=True)
    # At once, not at the next full hour. It is worked out in a background task.
    assert hass.states.get(CALENDAR).attributes["start_time"] == "2026-01-12 08:00:00"
    (event,) = await _events(hass, at("00:00"), at("00:00", 14))
    assert event["summary"] == "Lounge Tv" and event["description"] == "Off duty, planned once by hand."
    assert (event["start"], event["end"]) == (at("08:00").isoformat(), at("10:00").isoformat())
    await house.to(at("08:01"))
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(CALENDAR).state == "on"
    await house.do("cancel_plan")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(CALENDAR).state == "off" and await _events(hass, at("00:00"), at("00:00", 14)) == []
    # Further away than any season of a rule.
    await house.do("plan", start="2027-11-01 08:00", until="2027-11-02 08:00")
    await hass.async_block_till_done(wait_background_tasks=True)
    assert hass.states.get(CALENDAR).attributes["start_time"] == "2027-11-01 08:00:00"


def test_the_timeline() -> None:
    now = datetime(2026, 1, 12, 12, 0, tzinfo=LONDON)
    first = midnights(now, LONDON)[0]
    one = PlannedOff(dt_util.as_utc(at("08:00")), dt_util.as_utc(at("22:00", 14)), True)
    device = {"id": "a", "rule": BY_SWITCH, "must": False, "sensors": [("x", (first, "off"))], "planned": [one]}
    answer = build([device], {}, None, now, LONDON, ([], []))
    ((low, high),) = answer["devices"][0]["planned"]
    assert first + low == at("08:00").timestamp()
    # To the end of the days that are shown.
    assert high == answer["days"][-1]
    plain = build([{**device, "planned": []}], {}, None, now, LONDON, ([], []))
    assert "planned" not in plain["devices"][0]


def test_the_panel_and_the_card_know_the_reason() -> None:
    www = Path(planned_off.__file__).parent / "www"
    for name in ("off-duty-panel.js", "off-duty-card.js"):
        assert 'N("Planned until {date}, {time}")' in (www / name).read_text(encoding="utf-8"), name
    panel = (www / "off-duty-panel.js").read_text(encoding="utf-8")
    assert re.search(r'N\("From \{first\}, \{start\} until \{last\}, \{end\}"\)', panel)
