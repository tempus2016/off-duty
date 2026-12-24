"""A rule that was not used for 60 days is suggested for a look (`unused.py`). Nothing is ever removed."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util

from custom_components.off_duty import unused
from custom_components.off_duty.const import DOMAIN

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
DAY = 86400
START = datetime(2026, 1, 10, 9, 0, 0, 123, tzinfo=UTC)


@pytest.fixture(autouse=True)
def a_fixed_day(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to(START)


async def _tv(hass: HomeAssistant, rule: dict = PLUG_OFF, plug: str = "on", **options: Any):
    """A TV with a rule, and a plug that is on: the rule has nothing to do."""
    install_fake(hass)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, **options)
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, days: float) -> None:
    freezer.tick(timedelta(days=days))
    await evaluate(hass, od)


async def _plug(hass: HomeAssistant, od: Any, state: str) -> None:
    hass.states.async_set("switch.plug", state)
    await evaluate(hass, od)


def _shown(od: Any, dev: str) -> dict[str, Any] | None:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)["unused"]


def _ignored(od: Any) -> int:
    return od.runtime_data.snapshot()["suggestions"]["ignored"]


async def _reload(hass: HomeAssistant, od: Any, dev: str):
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)
    return od.runtime_data.devices[dev]


# ---------------------------------------------------------------------- the pure part


def test_which_rules_can_go_unused() -> None:
    assert unused.judged(PLUG_OFF)
    assert unused.judged({"rule": "times", "start": "23:00", "end": "07:00", "mark_only": True})
    for kind in ("manual", "switch", "must_stay_on"):
        assert not unused.judged({"rule": kind})
    # By hand as one of two conditions: still used by choice.
    assert not unused.judged({**PLUG_OFF, "join": "or", "second": {"rule": "manual"}})
    assert not unused.judged({**PLUG_OFF, "trial_until": "2026-02-01T00:00:00+00:00"})


def test_a_rule_with_dates_gets_a_year() -> None:
    dates = {"rule": "dates", "start": "11-01", "end": "03-31"}
    assert unused.days_needed(PLUG_OFF) == 60
    assert unused.days_needed(dates) == 365
    assert unused.days_needed({**PLUG_OFF, "join": "and", "second": dates}) == 365
    combined = {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"join": "and", "conditions": [dates]}]}
    assert unused.days_needed(combined) == 365
    # A calendar rule waits for events as any rule waits for its plug: 60 days.
    assert unused.days_needed({"rule": "calendar", "entity": "calendar.rota"}) == 60


def test_the_time_of_a_pause_is_left_out() -> None:
    now = START + timedelta(days=10)
    assert unused.pause_part(None, START, now) == 0
    assert unused.pause_part(START + timedelta(days=4), START, now) == 6 * DAY
    # Only what falls after the start counts.
    assert unused.pause_part(START - timedelta(days=4), START, now) == 10 * DAY
    assert unused.idle(START, now, 6 * DAY) == timedelta(days=4)


# ---------------------------------------------------------------------- when a rule was last used


async def test_last_used_is_kept_for_a_rule(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    assert state.rule_since == START and state.rule_since_known and state.used_at is None
    await _later(hass, freezer, od, 2)
    await _plug(hass, od, "off")
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert state.used_at == START + timedelta(days=2)
    # While it is off duty the moment moves along, a day at a time, and the end is the last use.
    await _later(hass, freezer, od, 0.5)
    assert state.used_at == START + timedelta(days=2)
    await _later(hass, freezer, od, 0.75)
    assert state.used_at == START + timedelta(days=3.25)
    await _later(hass, freezer, od, 0.5)
    await _plug(hass, od, "on")
    assert not state.off_duty and state.used_at == START + timedelta(days=3.75)


async def test_by_hand_and_a_holiday_are_not_a_use(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    mgr = od.runtime_data
    await mgr.async_set([state.device_id], None, False)
    await hass.async_block_till_done()
    assert state.off_duty and tv.state is ConfigEntryState.NOT_LOADED and state.used_at is None
    await mgr.async_clear([state.device_id])
    await mgr.async_start_holiday([state.device_id], None)
    await hass.async_block_till_done()
    assert state.off_duty and state.used_at is None
    await _later(hass, freezer, od, 3)
    await mgr.async_end_holiday()
    await hass.async_block_till_done()
    assert not state.off_duty and state.used_at is None


async def test_marked_only_and_a_label_rule_count_as_use(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["fountain"])
    tv, fountain = device_id(hass, "lounge_tv"), device_id(hass, "fountain")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(fountain, labels={label})
    od = await add_off_duty(hass, {tv: {**PLUG_OFF, "mark_only": True}}, groups=[{"label": label, **PLUG_OFF}])
    await evaluate(hass, od)
    devices = od.runtime_data.devices
    assert devices[tv].off_duty and devices[tv].used_at == START
    assert devices[fountain].off_duty and devices[fountain].used_at == START


# ---------------------------------------------------------------------- the suggestion


async def test_suggested_after_60_days_not_after_59(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _tv(hass)
    await _plug(hass, od, "off")
    await _later(hass, freezer, od, 1)
    await _plug(hass, od, "on")
    assert _shown(od, state.device_id) is None
    await _later(hass, freezer, od, 59)
    assert _shown(od, state.device_id) is None
    await _later(hass, freezer, od, 1)
    assert _shown(od, state.device_id) == {"days": 60, "used": True, "known": True, "need": 60, "plug": "switch.plug"}
    await _later(hass, freezer, od, 14)
    assert _shown(od, state.device_id)["days"] == 74
    # Nothing is removed, and the rule works as ever: once used, the suggestion is gone.
    assert od.options["devices"][state.device_id] == PLUG_OFF
    await _plug(hass, od, "off")
    assert tv.state is ConfigEntryState.NOT_LOADED and _shown(od, state.device_id) is None
    await _plug(hass, od, "on")
    assert _shown(od, state.device_id) is None


async def test_a_rule_that_was_never_used(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass)
    await _later(hass, freezer, od, 59.9)
    assert _shown(od, state.device_id) is None
    await _later(hass, freezer, od, 14.1)
    assert _shown(od, state.device_id) == {"days": 74, "used": False, "known": True, "need": 60, "plug": "switch.plug"}


async def test_not_while_off_duty_or_while_the_rule_holds(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass, {**PLUG_OFF, "wait": 30})
    mgr = od.runtime_data
    await _later(hass, freezer, od, 61)
    assert _shown(od, state.device_id)
    # Its plug is off and the rule is waiting: about to be used.
    await _plug(hass, od, "off")
    assert state.waiting_until and _shown(od, state.device_id) is None
    await _plug(hass, od, "on")
    assert _shown(od, state.device_id)
    # Off duty by hand: on duty is what the suggestion is about.
    await mgr.async_set([state.device_id], None, False)
    await hass.async_block_till_done()
    assert _shown(od, state.device_id) is None
    await mgr.async_clear([state.device_id])
    await hass.async_block_till_done()
    assert _shown(od, state.device_id)


async def test_turning_suggestions_off_turns_it_off(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass, suggestions=False)
    await _later(hass, freezer, od, 61)
    assert _shown(od, state.device_id) is None and _ignored(od) == 0


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "manual"},
        {"rule": "switch"},
        {"rule": "must_stay_on"},
        {**PLUG_OFF, "trial_until": "2026-06-01T00:00:00+00:00"},
        {**PLUG_OFF, "join": "or", "second": {"rule": "manual"}},
    ],
)
async def test_never_for_by_hand_a_switch_a_trial_or_must_stay_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, rule: dict
) -> None:
    _, od, state = await _tv(hass, rule)
    await _later(hass, freezer, od, 400)
    assert _shown(od, state.device_id) is None


async def test_a_trial_that_was_made_real_counts_from_there(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _, od, state = await _tv(hass, {**PLUG_OFF, "trial_until": "2026-01-20T00:00:00+00:00"})
    dev = state.device_id
    await _later(hass, freezer, od, 50)
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: PLUG_OFF}})
    await hass.async_block_till_done(wait_background_tasks=True)
    state = od.runtime_data.devices[dev]
    assert state.rule_since == START + timedelta(days=50) and state.rule_since_known
    await _later(hass, freezer, od, 59)
    assert _shown(od, dev) is None
    await _later(hass, freezer, od, 1)
    assert _shown(od, dev)["days"] == 60


async def test_never_for_a_device_with_the_rule_of_its_label(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["fountain"])
    fountain = device_id(hass, "fountain")
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(fountain, labels={label})
    od = await add_off_duty(hass, {}, groups=[{"label": label, **PLUG_OFF}])
    await evaluate(hass, od)
    await _later(hass, freezer, od, 400)
    assert od.runtime_data.devices[fountain].source is not None
    assert _shown(od, fountain) is None


async def test_a_rule_with_dates_is_suggested_after_a_year(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    # Off duty in July, when its plug is off as well: the plug never is.
    rule = {"rule": "dates", "start": "07-01", "end": "07-31", "join": "and", "second": PLUG_OFF}
    _, od, state = await _tv(hass, rule)
    await _later(hass, freezer, od, 250)
    assert not state.off_duty and _shown(od, state.device_id) is None
    await _later(hass, freezer, od, 114)
    assert _shown(od, state.device_id) is None
    await _later(hass, freezer, od, 1)
    # Two conditions: Off Duty does not guess at the why.
    assert _shown(od, state.device_id) == {"days": 365, "used": False, "known": True, "need": 365, "plug": None}


# ---------------------------------------------------------------------- the pause


async def test_the_time_off_duty_was_paused_does_not_count(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass)
    mgr = od.runtime_data
    await _later(hass, freezer, od, 20)
    await mgr.async_pause()
    assert mgr.paused_since == START + timedelta(days=20)
    await _later(hass, freezer, od, 45)
    # 65 days, 45 of them paused, and the pause goes on.
    assert _shown(od, state.device_id) is None
    state = await _reload(hass, od, state.device_id)
    mgr = od.runtime_data
    assert mgr.paused and mgr.paused_since == START + timedelta(days=20)
    await mgr.async_resume()
    assert state.unused_paused == 45 * DAY and mgr.paused_since is None
    await _later(hass, freezer, od, 39)
    assert _shown(od, state.device_id) is None
    await _later(hass, freezer, od, 1)
    # The days are what the calendar says; only the count to 60 left the pause out.
    assert _shown(od, state.device_id)["days"] == 105
    # A use starts the count again.
    await _plug(hass, od, "off")
    await _plug(hass, od, "on")
    assert state.unused_paused == 0


async def test_a_rule_that_held_during_a_pause_gets_no_why(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass)
    mgr = od.runtime_data
    await mgr.async_pause()
    await _plug(hass, od, "off")
    assert state.paused_off and not state.off_duty and state.used_at is None and state.unused_held
    await _plug(hass, od, "on")
    await mgr.async_resume()
    await _later(hass, freezer, od, 61)
    # The plug was off once, so "is never off" would not be true.
    assert _shown(od, state.device_id) == {"days": 61, "used": False, "known": True, "need": 60, "plug": None}


# ---------------------------------------------------------------------- the why in brackets


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "entity", "entity": "switch.plug", "state": "off"},
        {"rule": "times", "start": "03:00", "end": "04:00"},
        {**PLUG_OFF, "join": "and", "second": {"rule": "entity", "entity": "switch.plug", "state": "off"}},
    ],
)
async def test_the_why_is_only_said_for_a_single_plug(hass: HomeAssistant, rule: dict) -> None:
    _, od, state = await _tv(hass, rule)
    assert not state.off_duty
    # Not ticked through 74 days: the rule with times would be used every night.
    state.rule_since = dt_util.utcnow() - timedelta(days=74)
    found = _shown(od, state.device_id)
    assert found and found["plug"] is None


async def test_no_why_for_a_plug_that_is_not_on(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass)
    await _later(hass, freezer, od, 74)
    assert _shown(od, state.device_id)["plug"] == "switch.plug"
    # Unavailable keeps the last answer of the rule, and says nothing about the plug.
    await _plug(hass, od, "unavailable")
    assert _shown(od, state.device_id)["plug"] is None
    # A plug that is gone is a rule that cannot work: that is pointed out, and not this as well.
    hass.states.async_remove("switch.plug")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    assert _shown(od, state.device_id) is None


# ---------------------------------------------------------------------- keep it


async def test_keep_it_hides_the_suggestion_for_60_more_days(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_ws_client: Any
) -> None:
    _, od, state = await _tv(hass)
    dev = state.device_id
    client = await hass_ws_client(hass)

    async def keep() -> None:
        await client.send_json_auto_id({"type": "off_duty/suggestions/keep", "device_id": dev})
        assert (await client.receive_json())["success"]

    # Nothing to keep yet: nothing is written.
    await keep()
    assert state.unused_kept_at is None
    await _later(hass, freezer, od, 74)
    assert _shown(od, dev) and _ignored(od) == 0
    await keep()
    assert _shown(od, dev) is None and _ignored(od) == 1
    assert od.options["devices"][dev] == PLUG_OFF
    # It outlives a reload.
    state = await _reload(hass, od, dev)
    assert state.unused_kept_at == START + timedelta(days=74) and _shown(od, dev) is None
    await _later(hass, freezer, od, 59)
    assert _shown(od, dev) is None and _ignored(od) == 1
    await _later(hass, freezer, od, 1)
    assert _shown(od, dev)["days"] == 134 and _ignored(od) == 0
    # "Suggest again" in Settings brings a kept one back at once.
    await keep()
    assert _shown(od, dev) is None and _ignored(od) == 1
    od.runtime_data.scanner.async_forget_ignored()
    assert _shown(od, dev)["days"] == 134 and _ignored(od) == 0
    # And a use forgets that it was kept.
    await keep()
    await _plug(hass, od, "off")
    await _plug(hass, od, "on")
    assert state.unused_kept_at is None and _ignored(od) == 0


# ---------------------------------------------------------------------- the store


def _stored(dev: str, log: list[dict[str, Any]] | None = None, **state: Any) -> dict[str, Any]:
    """What an Off Duty from before this wrote: no `rule_since`, no `used_at`."""
    old = {
        "rule": PLUG_OFF,
        "off_duty": False,
        "reason": "",
        "since": None,
        "checks": [{"off": False, "reason": "", "below_since": None}],
        "held_since": None,
        **state,
    }
    return {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"states": {dev: old}, "log": log or []}}


async def _upgraded(hass: HomeAssistant, hass_storage: dict[str, Any], rule: dict = PLUG_OFF, **stored: Any):
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    hass_storage[DOMAIN] = _stored(dev, **stored)
    od = await add_off_duty(hass, {dev: rule})
    await evaluate(hass, od)
    return od, od.runtime_data.devices[dev]


async def test_a_store_from_before_loads_and_counts_from_the_update(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    od, state = await _upgraded(hass, hass_storage)
    dev = state.device_id
    # The rule is older than this, and Off Duty says so.
    assert state.rule_since == START and not state.rule_since_known and state.used_at is None
    await _later(hass, freezer, od, 59)
    assert _shown(od, dev) is None
    state = await _reload(hass, od, dev)
    assert state.rule_since == START and not state.rule_since_known
    await _later(hass, freezer, od, 1)
    assert _shown(od, dev) == {"days": 60, "used": False, "known": False, "need": 60, "plug": "switch.plug"}
    saved = hass_storage[DOMAIN]["data"]["states"][dev]
    assert saved["rule_since"] == START.isoformat() and saved["rule_since_known"] is False
    assert saved["used_at"] is None and saved["unused_kept_at"] is None and saved["unused_held"] is False


async def test_an_update_reads_the_last_use_from_the_log(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    used = START - timedelta(days=20)

    def line(dev: str | None, days: int, action: str, reason: str) -> dict[str, Any]:
        at = (START - timedelta(days=days)).isoformat()
        return {"at": at, "device_id": dev, "name": "TV", "action": action, "reason": reason}

    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    log = [
        line(dev, 30, "off_duty", "Its plug is off (switch.plug)"),
        line(dev, 20, "off_duty", "Its plug is off (switch.plug)"),
        line("other", 15, "off_duty", "Its plug is off (switch.plug)"),
        line(dev, 12, "on_duty", "Rule no longer applies"),
        line(dev, 10, "off_duty", "Set by hand"),
        line(dev, 5, "off_duty", "On holiday until 2026-01-08"),
    ]
    hass_storage[DOMAIN] = _stored(dev, log)
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert state.used_at == used and not state.rule_since_known
    await _later(hass, freezer, od, 39)
    assert _shown(od, dev) is None
    await _later(hass, freezer, od, 1)
    assert _shown(od, dev) == {"days": 60, "used": True, "known": False, "need": 60, "plug": "switch.plug"}


async def test_an_update_while_off_duty_is_a_use(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    hass_storage[DOMAIN] = _stored(dev, off_duty=True, reason="Its plug is off (switch.plug)")
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].used_at == START


async def test_other_conditions_start_the_count_again(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _, od, state = await _tv(hass)
    dev = state.device_id
    await _plug(hass, od, "off")
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 50)

    async def save(rule: dict):
        hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: rule}})
        await hass.async_block_till_done(wait_background_tasks=True)
        return od.runtime_data.devices[dev]

    # What is not a condition leaves it alone.
    state = await save({**PLUG_OFF, "boot_delay": 90})
    assert state.rule_since == START and state.used_at == START
    hass.states.async_set("switch.other", "on")
    state = await save({"rule": "plug_off", "entity": "switch.other"})
    assert state.rule_since == START + timedelta(days=50) and state.rule_since_known and state.used_at is None
    await _later(hass, freezer, od, 59)
    assert _shown(od, dev) is None
    await _later(hass, freezer, od, 1)
    assert _shown(od, dev) == {"days": 60, "used": False, "known": True, "need": 60, "plug": "switch.other"}


async def test_a_device_that_must_stay_on_keeps_no_such_times(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass, {"rule": "must_stay_on"})
    assert "used_at" not in state.saved() and "rule_since" not in state.saved()
