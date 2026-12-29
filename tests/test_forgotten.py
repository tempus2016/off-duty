"""A device that has been off duty for half a year: does anybody still have it? (forgotten.py)"""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util

from custom_components.off_duty.charge import Count
from custom_components.off_duty.forgotten import DAYS, Forgotten, reminder_near, seasonal

from .test_charge import DAY, HOUR, PLUG, START, House
from .test_readers import _call, _connect

RULE = {"rule": "plug_off", "entity": PLUG}
LONG = DAYS * DAY


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


def asked(house: House, key: str = "forgotten") -> dict[str, Any] | None:
    return house.manager._device_snapshot(house.state)[key]


async def set_rule(house: House, rule: dict) -> None:
    options = {**house.od.options, "devices": {house.ids[0]: rule}}
    house.hass.config_entries.async_update_entry(house.od, options=options)
    await house.hass.async_block_till_done()
    await house.look()


# --------------------------------------------------------------------- the days


def test_the_days() -> None:
    found = Forgotten()
    assert not found.look(False, None, START) and not found.due(START)
    assert found.look(True, START - DAY, START) and found.since == START - DAY
    # What it is told later changes nothing: a pause moves when it "went off duty".
    assert not found.look(True, START + 9 * DAY, START + 10 * DAY)
    assert not found.due(START - DAY + LONG - HOUR) and found.due(START - DAY + LONG)
    found.answer(START + LONG, keep=False)
    assert not found.due(START + 2 * LONG - HOUR) and found.due(START + 2 * LONG)
    assert found.look(False, None, START + LONG) and found.since is None


def test_a_moment_from_the_future_is_now() -> None:
    found = Forgotten()
    found.look(True, START + DAY, START)
    assert found.since == START
    unknown = Forgotten()
    unknown.look(True, None, START)
    assert unknown.since == START


@pytest.mark.parametrize("stored", [None, "x", [], {"since": 5, "kept": "yes"}, {"since": "2026-01-01T00:00:00"}])
def test_a_store_that_is_not_right_knows_nothing(stored: Any) -> None:
    assert Forgotten.restored(stored) == Forgotten()


def test_what_is_stored_comes_back() -> None:
    found = Forgotten(START, START + DAY, True, START + 2 * DAY)
    assert Forgotten.restored(json.loads(json.dumps(found.saved()))) == found
    assert Forgotten().saved() == {}


def test_a_season() -> None:
    dates = {"rule": "dates", "start": "01-07", "end": "11-30"}
    assert seasonal(dates) and seasonal({"rule": "unless", "condition": RULE, "unless": [dates]})
    assert not seasonal(RULE)


@pytest.mark.parametrize(
    ("off", "told", "days", "near"),
    [
        (100, 90, 90, False),
        (96, 90, 90, True),  # told 6 days ago
        (84, 0, 90, True),  # comes in 6 days
        (91, 0, 90, True),  # comes at the next look
        (50, 0, 90, False),
        (3, 0, 90, True),  # charged 3 days ago
        (10, 0, 14, True),  # it comes too often to fit in between
    ],
)
def test_the_charge_reminder_is_near(off: int, told: int, days: int, near: bool) -> None:
    assert reminder_near(Count(off=off * DAY, told=told * DAY, at=START), days, START) is near
    assert reminder_near(Count(), days, START)


# --------------------------------------------------------------------- the question


async def test_after_half_a_year_and_not_before(house: House) -> None:
    await house.start(RULE)
    # Long on duty first: that does not count.
    await house.pass_time(100 * DAY, 10 * DAY)
    await house.switch(False)
    await house.pass_time(LONG - DAY, 10 * DAY)
    assert asked(house) is None
    await house.pass_time(DAY)
    assert asked(house) == {"days": 180}
    # Nobody gets a message: it is a suggestion.
    assert house.told() == []
    assert asked(house, "unused") is None
    await house.switch(True)
    assert asked(house) is None and "since" not in house.state.saved()["forgotten"]


async def test_a_wake_is_a_break_and_a_pause_or_a_reload_is_not(house: House) -> None:
    await house.start(RULE)
    await house.do("set", device_id=house.ids)
    await house.pass_time(100 * DAY, 10 * DAY)
    await house.do("pause")
    await house.pass_time(5 * DAY)
    assert not house.state.off_duty
    await house.do("resume")
    await house.reload()
    await house.pass_time(LONG - 105 * DAY, 5 * DAY)
    assert asked(house) == {"days": 180}
    await house.do("wake", device_id=house.ids, minutes=30)
    await house.pass_time(HOUR, HOUR)
    assert house.state.off_duty and asked(house) is None


async def test_a_store_from_before(house: House) -> None:
    """It has when the device last went off duty, and that Off Duty saw itself."""
    await house.start(RULE)
    await house.switch(False)
    state, saved = house.state, house.state.saved()
    del saved["forgotten"]
    state.restore(json.loads(json.dumps(saved)), reloading=False)
    assert state.forgotten.since is None
    house.freezer.tick(LONG)
    await house.look()
    assert asked(house) == {"days": 180} and state.forgotten.since == START


@pytest.mark.parametrize("answer", ["later", "keep"])
async def test_the_answers(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User, answer: str
) -> None:
    await house.start(RULE)
    await house.switch(False)
    await house.pass_time(LONG, 10 * DAY)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    data = {"device_id": house.ids[0], "answer": answer}
    assert not (await _call(client, "suggestions/forgotten", **{**data, "answer": "x"}))["success"]
    assert (await _call(client, "suggestions/forgotten", **data))["success"]
    assert asked(house) is None and house.manager.scanner.snapshot()["ignored"] == 1
    await house.reload()
    await house.pass_time(LONG - DAY, 10 * DAY)
    assert asked(house) is None
    await house.pass_time(2 * DAY)
    assert (asked(house) is None) is (answer == "keep")
    # "Suggest again" in the settings brings it back.
    house.manager.scanner.async_forget_ignored()
    assert asked(house) and house.manager.scanner.snapshot()["ignored"] == 0


async def test_stop_watching_can_be_undone(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start(RULE)
    await house.switch(False)
    await house.pass_time(LONG, 10 * DAY)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    undo = (await _call(client, "rule/remove", device_id=house.ids[0]))["result"]["undo"]
    await hass.async_block_till_done()
    assert (await _call(client, "undo", undo=undo))["success"]
    await hass.async_block_till_done()
    await house.look()
    assert asked(house) == {"days": 180}


# --------------------------------------------------------------------- who is not asked about


async def test_never_asked_about(house: House, hass: HomeAssistant) -> None:
    await house.start(RULE)
    await house.switch(False)
    await house.pass_time(LONG, 10 * DAY)
    assert asked(house)
    manager = house.manager
    for override in (
        {"until": None, "until_seen": False, "holiday": True},
        {"until": None, "until_seen": False, "lent": {"to": "", "back": "2030-01-01"}},
    ):
        manager.overrides[house.ids[0]] = override
        assert asked(house) is None, override
    manager.overrides.clear()
    manager.scanner.ignored.add(house.ids[0])
    assert asked(house) is None
    manager.scanner.ignored.clear()
    assert asked(house)
    # A season comes back by itself.
    await set_rule(house, {"rule": "combined", "join": "or", "conditions": [RULE, {"rule": "sun_down"}, {"rule": "dates", "start": "01-07", "end": "01-06"}]})  # fmt: skip
    assert house.state.off_duty and asked(house) is None
    await set_rule(house, RULE)
    assert asked(house)
    # The setting for suggestions is off.
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "suggestions": False})
    await hass.async_block_till_done()
    await house.look()
    assert house.state.off_duty and asked(house) is None


async def test_not_with_the_rule_of_a_label(house: House, hass: HomeAssistant) -> None:
    await house.start(RULE)
    label = lr.async_get(hass).async_create("Old").label_id
    from homeassistant.helpers import device_registry as dr

    dr.async_get(hass).async_update_device(house.ids[0], labels={label})
    options = {**house.od.options, "devices": {}, "groups": [{"label": label, **RULE}]}
    hass.config_entries.async_update_entry(house.od, options=options)
    await hass.async_block_till_done()
    await house.switch(False)
    await house.pass_time(LONG + DAY, 10 * DAY)
    assert house.state.off_duty and asked(house) is None


# --------------------------------------------------------------------- not twice in a week


async def test_not_in_the_week_of_the_charge_reminder(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 90})
    await house.switch(False)
    told, shown = [], []
    for passed in range(1, 290):
        await house.pass_time(DAY)
        if house.told():
            told.append(passed)
        if asked(house):
            shown.append(passed)
    assert len(told) == 3
    # Between the reminders, and a week away from each.
    assert shown and all(abs(day - reminder) >= 7 for day in shown for reminder in told)
    # Whoever charges it has it.
    house.manager.async_charged(house.ids[0])
    await house.pass_time(60 * DAY)
    assert asked(house) is None


async def test_a_rule_nobody_needs_waits_a_week(house: House) -> None:
    """Off duty by hand all the time, so its rule went unused as well: asked about the one, and then the other."""
    await house.start(RULE)
    await house.do("set", device_id=house.ids)
    await house.pass_time(LONG + DAY, 10 * DAY)
    assert asked(house) and asked(house, "unused") is None
    house.manager.answer_forgotten(house.ids[0], keep=False)
    await house.do("clear", device_id=house.ids)
    await house.pass_time(6 * DAY)
    assert not house.state.off_duty and asked(house, "unused") is None
    await house.pass_time(2 * DAY)
    assert asked(house, "unused")
    assert dt_util.utcnow() - house.state.forgotten.asked >= timedelta(days=7)
