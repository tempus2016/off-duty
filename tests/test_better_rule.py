"""A rule somebody has to correct by hand every week: a better one is offered (`better_rule.py`). Nothing is changed."""

from __future__ import annotations

import json
import random
from datetime import UTC, datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.homeassistant.exposed_entities import async_expose_entity
from homeassistant.core import Context, HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import intent
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockUser

from custom_components.off_duty.better_rule import ALL, EACH, KEEP, Wakes, async_by_person, find, limit
from custom_components.off_duty.const import DOMAIN, STORAGE_KEY
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.intent import INTENT_WAKE
from custom_components.off_duty.rules import windows
from custom_components.off_duty.sun import sun_events
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

LONDON = ZoneInfo("Europe/London")
NIGHTS = {"rule": "times", "start": "19:00", "end": "07:00"}
NO_SUN: Any = ([], [])
LONG_AGO = datetime(2025, 1, 1, tzinfo=UTC)


def _at(text: str) -> datetime:
    """A moment by the clock in London."""
    return datetime.fromisoformat(text).replace(tzinfo=LONDON).astimezone(UTC)


def _find(rule: dict, *wakes: Any, now: str, since: datetime = LONG_AGO, early: float = 60, **more: Any) -> Any:
    given = [(_at(w), None) if isinstance(w, str) else (_at(w[0]), _at(w[1])) for w in wakes]
    found = find(given, since, rule, _at(now), LONDON, more.get("sun", NO_SUN), more.get("public"), early)
    if found:
        RULE_SCHEMA(found["rule"])
    return found


FRIDAYS = ("2026-12-04 19:58", "2026-12-11 20:05", "2026-12-18 20:10", "2026-12-25 20:02")
AFTER = "2026-12-26 12:00"


# ---------------------------------------------------------------------- the habit


def test_every_friday_evening() -> None:
    found = _find({**NIGHTS, "start": "17:00"}, *FRIDAYS, now=AFTER)
    assert {k: v for k, v in found.items() if k != "rule"} == {
        "days": ["fri"],
        "about": "20:05",
        "hits": 4,
        "of": 4,
        "since": LONG_AGO.isoformat(),
    }
    assert found["rule"] == {
        "rule": "unless",
        "condition": {**NIGHTS, "start": "17:00"},
        "unless": [{"rule": "times", "start": "19:45", "end": "07:00", "days": ["fri"]}],
    }


def test_three_of_four_and_not_two() -> None:
    assert _find(NIGHTS, FRIDAYS[0], FRIDAYS[2], FRIDAYS[3], now=AFTER)["hits"] == 3
    assert _find(NIGHTS, FRIDAYS[0], FRIDAYS[3], now=AFTER) is None
    # Three of the last five are two of the last four.
    assert _find(NIGHTS, "2026-11-27 20:00", FRIDAYS[0], FRIDAYS[3], now=AFTER) is None
    # Nobody woke it on the last two: it is over.
    assert _find(NIGHTS, *FRIDAYS, now="2027-01-09 12:00") is None


def test_within_an_hour_of_each_other() -> None:
    days = ("2026-12-11", "2026-12-18", "2026-12-25")
    assert _find(NIGHTS, *(f"{d} {c}" for d, c in zip(days, ("20:00", "20:30", "21:00"), strict=True)), now=AFTER)
    assert not _find(NIGHTS, *(f"{d} {c}" for d, c in zip(days, ("20:00", "20:30", "21:01"), strict=True)), now=AFTER)


def test_two_wakes_on_one_day_are_one() -> None:
    assert _find(NIGHTS, FRIDAYS[2], FRIDAYS[3], "2026-12-25 20:20", "2026-12-25 20:40", now=AFTER) is None
    assert _find(NIGHTS, *FRIDAYS, "2026-12-25 20:20", now=AFTER)["hits"] == 4


def test_today_counts_once_it_was_woken_or_the_hour_is_over() -> None:
    three = FRIDAYS[:3]
    assert _find(NIGHTS, *three, now="2026-12-25 19:00")["of"] == 4  # the 27th of November too
    assert _find(NIGHTS, *three, now="2026-12-25 20:30")["of"] == 4
    assert [_find(NIGHTS, *three, now=n, since=_at("2026-12-01"))["of"] for n in ("2026-12-25 20:30", AFTER)] == [3, 4]
    assert _find(NIGHTS, *FRIDAYS, now="2026-12-25 20:02", since=_at("2026-12-01"))["hits"] == 4


def test_only_days_that_were_counted() -> None:
    found = _find(NIGHTS, *FRIDAYS[1:], now=AFTER, since=_at("2026-12-10"))
    assert (found["hits"], found["of"]) == (3, 3)
    # On the day the counting began, after that hour.
    found = _find(NIGHTS, *FRIDAYS[1:], now=AFTER, since=_at("2026-12-04 22:00"))
    assert (found["hits"], found["of"]) == (3, 3)


def test_weekdays_with_the_same_hour_are_one_habit() -> None:
    days = [datetime(2026, 12, 7) + timedelta(days=n) for n in range(19)]
    wakes = [f"{d:%Y-%m-%d} 20:0{d.weekday()}" for d in days if d.weekday() < 5]
    found = _find({**NIGHTS, "start": "17:00"}, *wakes, now=AFTER, since=_at("2026-12-07"))
    assert (found["days"], found["hits"], found["of"]) == (["mon", "tue", "wed", "thu", "fri"], 15, 15)
    assert found["rule"]["unless"][0]["days"] == ["mon", "tue", "wed", "thu", "fri"]


def test_around_midnight() -> None:
    wakes = ("2026-12-04 23:50", "2026-12-12 00:10", "2026-12-18 23:55", "2026-12-25 23:55")
    found = _find(NIGHTS, *wakes, now="2026-12-27 12:00")
    assert (found["days"], found["about"], found["hits"]) == (["fri"], "23:55", 4)
    assert found["rule"]["unless"] == [{"rule": "times", "start": "23:45", "end": "07:00", "days": ["fri"]}]
    # After midnight it is Saturday, and so is the exception.
    late = [f"2026-12-{day} 00:40" for day in ("05", "12", "19", "26")]
    found = _find(NIGHTS, *late, now="2026-12-27 12:00")
    assert (found["days"], found["rule"]["unless"][0]["days"]) == (["sat"], ["sat"])


@pytest.mark.parametrize(
    ("wakes", "now"),
    [
        # The clocks go back on 25 October 2026, and forward on 29 March.
        (("2026-10-09 20:00", "2026-10-16 20:00", "2026-10-23 20:00", "2026-10-30 20:00"), "2026-10-31 12:00"),
        (("2026-03-13 20:00", "2026-03-20 20:00", "2026-03-27 20:00", "2026-04-03 20:00"), "2026-04-04 12:00"),
        (("2026-03-08 01:30", "2026-03-15 01:30", "2026-03-22 01:30", "2026-03-29 02:10"), "2026-03-30 12:00"),
    ],
)
def test_by_the_clock_when_the_clocks_change(wakes: tuple[str, ...], now: str) -> None:
    found = _find({**NIGHTS, "start": "17:00"}, *wakes, now=now)
    assert (found["hits"], found["of"]) == (4, 4)


# ---------------------------------------------------------------------- the rule


def test_shortly_after_it_began_the_day_is_left_out() -> None:
    assert _find(NIGHTS, *FRIDAYS, now=AFTER)["rule"] == {**NIGHTS, "start": "19:00"} | {
        "days": ["mon", "tue", "wed", "thu", "sat", "sun"]
    }
    # What belongs to the rule stays.
    kept = {"days": ["fri", "sat"], "boot_delay": 90, "note": "x"}
    assert _find({**NIGHTS, **kept}, *FRIDAYS, now=AFTER)["rule"] == {**NIGHTS, **kept, "days": ["sat"]}


def test_a_rule_that_would_have_nothing_left() -> None:
    assert _find({**NIGHTS, "days": ["fri"]}, *FRIDAYS, now=AFTER) is None


def test_on_all_its_days_it_ends_earlier() -> None:
    mornings = [f"{datetime(2026, 12, 5) + timedelta(days=n):%Y-%m-%d} 06:20" for n in range(21)]
    found = _find(NIGHTS, *mornings, now=AFTER, since=_at("2026-12-05"))
    assert found["rule"] == {**NIGHTS, "end": "06:15"}
    assert len(found["days"]) == 7
    # Only on some of them it gets an exception.
    found = _find(NIGHTS, *(f"{d[:10]} 06:20" for d in FRIDAYS), now=AFTER)
    assert found["rule"]["unless"] == [{"rule": "times", "start": "06:15", "end": "07:00", "days": ["fri"]}]


def test_it_is_back_in_time() -> None:
    ends = [_find({**NIGHTS, "start": "17:00"}, *FRIDAYS, now=AFTER, early=s)["rule"]["unless"][0] for s in (0, 900)]
    assert [one["start"] for one in ends] == ["19:45", "19:30"]


def test_wakes_with_an_end() -> None:
    wakes = [(w, f"{w[:10]} 22:{w[-2:]}") for w in FRIDAYS]
    found = _find(NIGHTS, *wakes, now=AFTER)
    # It begins with the rule: off duty at 19:00 for less than an hour is no use.
    assert found["rule"]["unless"] == [{"rule": "times", "start": "19:00", "end": "23:00", "days": ["fri"]}]
    # One without an end: the rest of the night.
    assert "unless" not in _find(NIGHTS, *wakes[1:], FRIDAYS[0], now=AFTER)["rule"]


def test_a_season_only_with_an_end() -> None:
    winter = {"rule": "dates", "start": "11-01", "end": "03-31"}
    assert _find(winter, *FRIDAYS, now=AFTER) is None
    found = _find(winter, *((w, f"{w[:10]} 21:30") for w in FRIDAYS), now=AFTER)
    assert found["rule"]["unless"] == [{"rule": "times", "start": "19:45", "end": "21:30", "days": ["fri"]}]


def test_three_exceptions_is_the_most() -> None:
    other = {"rule": "times", "start": "12:00", "end": "13:00"}
    rule = {"rule": "unless", "condition": {**NIGHTS, "start": "17:00"}, "unless": [other], "wait": 5}
    found = _find(rule, *FRIDAYS, now=AFTER)["rule"]
    assert found["unless"][0] == other
    assert len(found["unless"]) == 2
    assert found["wait"] == 5
    assert _find({**rule, "unless": [other] * 3}, *FRIDAYS, now=AFTER) is None


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "plug_off", "entity": "switch.plug"},
        {"rule": "away"},
        {**NIGHTS, "join": "or", "second": {"rule": "plug_off", "entity": "switch.plug"}},
        {**NIGHTS, "join": "and", "second": {"rule": "away"}},
        {"rule": "manual"},
        {"rule": "switch"},
        # The rule does not hold then by what is known now.
        {"rule": "times", "start": "23:00", "end": "07:00"},
    ],
)
def test_no_offer_for_a_rule_nobody_can_look_ahead_for(rule: dict) -> None:
    assert _find(rule, *FRIDAYS, now=AFTER) is None


def test_on_duty_hours_get_an_exception() -> None:
    rule = {"rule": "times", "start": "08:00", "end": "17:00", "on_duty": True}
    found = _find(rule, *FRIDAYS, now=AFTER)["rule"]
    assert found["unless"] == [{"rule": "times", "start": "19:45", "end": "08:00", "days": ["fri"]}]


def test_the_sun_has_another_time_every_day(hass: HomeAssistant) -> None:
    hass.config.latitude, hass.config.longitude = 51.5, 0
    sun = sun_events(hass, _at(AFTER), 3, 34)
    found = _find({"rule": "sun_down"}, *FRIDAYS, now=AFTER, sun=sun)["rule"]
    assert found["unless"] == [{"rule": "times", "start": "19:45", "end": "12:00", "days": ["fri"]}]


def test_what_is_offered_fits_any_rule() -> None:
    """Never more off duty than before, on duty at every wake, and a rule the editor can save."""
    rand, offered = random.Random(76), 0
    for _ in range(400):
        rule: dict[str, Any] = {
            "rule": "times",
            "start": f"{rand.randrange(24):02}:{rand.choice((0, 15, 30)):02}",
            "end": f"{rand.randrange(24):02}:{rand.choice((0, 15, 30)):02}",
        }
        if rand.random() < 0.3:
            rule["on_duty"] = True
        if rand.random() < 0.5:
            rule["days"] = rand.sample(["mon", "tue", "wed", "thu", "fri", "sat", "sun"], rand.randint(1, 6))
        now = _at("2026-04-08 12:00") + timedelta(minutes=rand.randrange(400_000))
        hour = rand.randrange(1440)
        some = rand.sample(range(7), rand.randint(1, 7))
        wakes = []
        for back in range(28):
            if back % 7 in some and rand.random() < 0.9:
                day = (now - timedelta(days=back)).astimezone(LONDON).replace(hour=0, minute=0, tzinfo=None)
                at = (day + timedelta(minutes=hour + rand.randrange(60))).replace(tzinfo=LONDON).astimezone(UTC)
                if at <= now:
                    wakes.append((at, at + timedelta(hours=2) if rand.random() < 0.2 else None))
        found = find(
            sorted(wakes, key=lambda w: w[0]), LONG_AGO, rule, now, LONDON, NO_SUN, None, rand.choice((0, 60, 600))
        )
        if not found:
            continue
        offered += 1
        assert found["hits"] >= 3
        RULE_SCHEMA(found["rule"])
        low, high = now - timedelta(days=20), now + timedelta(days=20)
        before, after = (windows(r, low, high, LONDON)[0] for r in (rule, found["rule"]))
        assert after != before
        assert all(any(a <= b and c <= d for a, d in before) for b, c in after)
    assert offered > 100


# ---------------------------------------------------------------------- the list


def test_the_store_can_say_anything(freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-12-26 12:00:00.123456+00:00")
    now = dt_util.utcnow()
    old, new = int((now - KEEP).timestamp()) - 5, int(now.timestamp())
    since = "2026-12-01T00:00:00.5+00:00"
    good = {"since": since, "at": [[new - 60, 0], [new - 90, new]], "ignored": True}
    wakes = Wakes.restored(good)
    assert wakes.saved() == {
        **good,
        "at": [[new - 90, new], [new - 60, 0]],
        "since": "2026-12-01T00:00:00.500000+00:00",
    }
    for saved in (None, [], "x", {}, {"since": 5}, {"since": "2026-12-01"}, {"since": "2027-01-01T00:00:00+00:00"}):
        assert Wakes.restored(saved).saved() == {"since": now.isoformat()}
    bad = [None, 5, [new], [new, "x"], [True, 0], [10**20, 0], [new, 10**20], [new + 60, 0], [old, 0], [1.5, 0]]
    assert Wakes.restored({"since": since, "at": bad, "ignored": 1}).at == []
    assert Wakes.restored({"since": since, "at": {"a": 1}}).at == []
    assert len(Wakes.restored({"since": since, "at": [[new - n, 0] for n in range(5000)]}).at) == EACH


def test_there_are_never_too_many(freezer: FrozenDateTimeFactory) -> None:
    now = dt_util.utcnow()
    lists = [Wakes(now) for _ in range(30)]
    for n in range(EACH + 20):
        for wakes in lists:
            wakes.add(now + timedelta(minutes=n), None)
    assert {len(wakes.at) for wakes in lists} == {EACH}
    limit(lists)
    assert ALL - 30 <= sum(len(wakes.at) for wakes in lists) <= ALL
    assert all(wakes.at[-1][0] == now + timedelta(minutes=EACH + 19) for wakes in lists)


# ---------------------------------------------------------------------- in Home Assistant


@pytest.fixture
async def tv(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> tuple[Any, str]:
    """A TV that is off duty every night, on a Friday evening."""
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-11-27 12:00:00.5+00:00")
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: {**NIGHTS, "start": "17:00"}})
    return od, dev


async def _wake(hass: HomeAssistant, freezer: Any, od: Any, dev: str, at: str, user: str | None, **data: Any) -> None:
    freezer.move_to(_at(f"{at[:10]} 12:00") + timedelta(microseconds=5))
    await evaluate(hass, od)
    freezer.move_to(_at(at) + timedelta(microseconds=5))
    await evaluate(hass, od)
    await hass.services.async_call(
        DOMAIN, "wake", {"device_id": dev, **data}, blocking=True, context=Context(user_id=user)
    )
    await hass.async_block_till_done()


def _shown(od: Any, dev: str) -> dict[str, Any] | None:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)["better"]


def _count(od: Any, dev: str) -> int:
    return len(od.runtime_data.devices[dev].wakes.at)


async def _habit(hass: HomeAssistant, freezer: Any, od: Any, dev: str, user: MockUser) -> None:
    for at in FRIDAYS:
        await _wake(hass, freezer, od, dev, at, user.id)


async def test_offered_ignored_and_brought_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any, hass_ws_client: Any
) -> None:
    od, dev = tv
    await _habit(hass, freezer, od, dev, hass_admin_user)
    found = _shown(od, dev)
    assert (found["hits"], found["of"], found["days"]) == (4, 4, ["fri"])
    snapshot = od.runtime_data.snapshot()["suggestions"]
    # No suggestion that the weekly summary counts, or the guide offers.
    assert snapshot["items"] == []
    assert snapshot["ignored"] == 0
    # A restart or a reload keeps it, and nothing was changed.
    before = dict(od.options)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _shown(od, dev) == found
    # The token of the fixture is weeks old by now.
    (refresh, *_) = hass_admin_user.refresh_tokens.values()
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))

    async def call(command: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": f"off_duty/suggestions/{command}", **data})
        return await client.receive_json()

    # Ignoring the boot delay is something else.
    assert (await call("ignore", device_id=dev))["success"]
    assert _shown(od, dev) == found
    assert (await call("ignore", device_id=dev, about="rule"))["success"]
    assert _shown(od, dev) is None
    assert od.runtime_data.snapshot()["suggestions"]["ignored"] == 1
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _shown(od, dev) is None
    await call("reset")
    assert _shown(od, dev) == found
    assert dict(od.options) == before


async def test_another_rule_starts_the_counting_again(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any
) -> None:
    od, dev = tv
    await _habit(hass, freezer, od, dev, hass_admin_user)

    async def save(rule: dict) -> None:
        hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: rule}})
        await hass.async_block_till_done()

    # A boot delay or a note says nothing about when.
    rule = {**NIGHTS, "start": "17:00", "boot_delay": 30, "note": "x"}
    await save(rule)
    assert _count(od, dev) == 4
    await save({**rule, "wait": 5})
    assert _count(od, dev) == 0
    assert od.runtime_data.devices[dev].wakes.since == dt_util.utcnow()


async def test_only_people_and_only_against_the_rule(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any
) -> None:
    od, dev = tv
    manager = od.runtime_data
    app = await hass.auth.async_create_system_user("An app")
    assert await async_by_person(hass, Context(user_id=hass_admin_user.id))
    for context in (None, Context(), Context(user_id=app.id), Context(user_id="gone")):
        assert not await async_by_person(hass, context)
    # An automation, and an app of Home Assistant.
    await _wake(hass, freezer, od, dev, "2026-12-04 20:00", None)
    await _wake(hass, freezer, od, dev, "2026-12-05 20:00", app.id)
    assert _count(od, dev) == 0
    # On duty: there is nothing to correct.
    await _wake(hass, freezer, od, dev, "2026-12-06 13:00", hass_admin_user.id)
    assert _count(od, dev) == 0
    # Off duty because somebody set it, or for a holiday.
    freezer.move_to(_at("2026-12-07 13:00"))
    await manager.async_set([dev], None, False)
    await hass.services.async_call(
        DOMAIN, "wake", {"device_id": dev}, blocking=True, context=Context(user_id=hass_admin_user.id)
    )
    assert _count(od, dev) == 0
    # A wake for a while, made longer, and its end.
    await _wake(hass, freezer, od, dev, "2026-12-08 20:00", hass_admin_user.id, minutes=30)
    await hass.services.async_call(
        DOMAIN, "wake", {"device_id": dev, "minutes": 60}, blocking=True, context=Context(user_id=hass_admin_user.id)
    )
    ((at, until),) = manager.devices[dev].wakes.at
    assert until - at == timedelta(minutes=60)
    freezer.move_to(_at("2026-12-08 21:30"))
    await evaluate(hass, od)
    assert manager.devices[dev].off_duty
    assert _count(od, dev) == 1


@pytest.mark.parametrize("at", ["2026-12-04 13:00", "2026-12-04 20:00"])
@pytest.mark.parametrize("looked", [True, False])
async def test_a_wake_from_a_mode_says_nothing_about_the_rule(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any, at: str, looked: bool
) -> None:
    """Also when the rule holds as well, and when the mode was turned on a moment ago."""
    od, dev = tv
    mode = {"id": "closed", "name": "Workshop closed", "icon": "mdi:hammer", "does": "off_duty", "devices": [dev]}
    hass.config_entries.async_update_entry(od, options={**od.options, "modes": [mode]})
    await hass.async_block_till_done()
    manager = od.runtime_data
    freezer.move_to(_at(at))
    await evaluate(hass, od)
    manager.mode_turned(manager.modes.get("closed"), True)
    if looked:
        await manager.async_evaluate()
        assert manager.devices[dev].off_duty
    await manager.async_wake([dev], person=True)
    assert _count(od, dev) == 0


async def test_the_button_counts_too(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any
) -> None:
    od, dev = tv
    for user, count in ((None, 0), (hass_admin_user.id, 1)):
        freezer.move_to(_at("2026-12-04 12:00") + timedelta(days=count))
        await evaluate(hass, od)
        freezer.move_to(_at("2026-12-04 20:00") + timedelta(days=count))
        await evaluate(hass, od)
        button = "button.off_duty_lounge_tv_wake"
        context = Context(user_id=user)
        await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True, context=context)
        await hass.async_block_till_done()
        assert _count(od, dev) == count


async def test_not_on_trial_not_must_stay_on_and_not_when_turned_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any
) -> None:
    od, dev = tv
    await _habit(hass, freezer, od, dev, hass_admin_user)
    hass.config_entries.async_update_entry(od, options={**od.options, "suggestions": False})
    await hass.async_block_till_done()
    assert _shown(od, dev) is None
    hass.config_entries.async_update_entry(od, options={**od.options, "suggestions": True})
    await hass.async_block_till_done()
    assert _shown(od, dev)
    until = (dt_util.utcnow() + timedelta(days=5)).isoformat()
    rule = {**NIGHTS, "start": "17:00", "trial_until": until}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: rule}})
    await hass.async_block_till_done()
    assert _shown(od, dev) is None
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: {"rule": "must_stay_on"}}})
    await hass.async_block_till_done()
    assert _shown(od, dev) is None
    assert "wakes" not in od.runtime_data.devices[dev].saved()


async def test_the_rule_of_a_room_stays_as_it_is(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any
) -> None:
    od, dev = tv
    area = ar.async_get(hass).async_create("Lounge")
    dr.async_get(hass).async_update_device(dev, area_id=area.id)
    group = {"area": area.id, **NIGHTS, "start": "17:00"}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}, "groups": [group]})
    await hass.async_block_till_done()
    await _habit(hass, freezer, od, dev, hass_admin_user)
    # A rule of its own for this device, with nothing of the room in it.
    assert _shown(od, dev)["rule"]["condition"] == {**NIGHTS, "start": "17:00"}
    assert not {"area", "label"} & set(_shown(od, dev)["rule"])


async def test_when_somebody_wakes_it_is_private(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    hass_admin_user: MockUser,
    tv: Any,
    hass_storage: dict[str, Any],
) -> None:
    od, dev = tv
    await _habit(hass, freezer, od, dev, hass_admin_user)
    manager = od.runtime_data
    await manager._save_now()
    stored = hass_storage[STORAGE_KEY]["data"]["states"][dev]["wakes"]
    assert len(stored["at"]) == 4
    # Not who it was.
    assert hass_admin_user.id not in json.dumps(stored)
    data = await async_get_config_entry_diagnostics(hass, od)
    (device,) = data["devices"]
    assert device["wakes"] == {"count": 4, "ignored": False}
    moments = [str(at) for at, _ in stored["at"]]
    text = json.dumps(data, default=str)
    assert not any(moment in text for moment in moments)
    assert "about" not in json.dumps(manager.log)


async def test_by_voice(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_admin_user: MockUser, tv: Any
) -> None:
    """Said to a satellite or by a user. An automation can start a conversation too, and has neither."""
    od, dev = tv
    assert await async_setup_component(hass, "homeassistant", {})
    assert await async_setup_component(hass, "intent", {})
    await hass.async_block_till_done()
    entity = "binary_sensor.off_duty_lounge_tv"
    async_expose_entity(hass, "conversation", entity, True)
    ways: list[tuple[dict[str, Any], int]] = [
        ({"context": Context()}, 0),
        ({"context": Context(), "satellite_id": "assist_satellite.sim_kitchen"}, 1),
        ({"context": Context(user_id=hass_admin_user.id)}, 2),
    ]
    for day, (how, count) in enumerate(ways):
        freezer.move_to(_at("2026-12-04 12:00") + timedelta(days=day))
        await evaluate(hass, od)
        freezer.move_to(_at("2026-12-04 20:00") + timedelta(days=day))
        await evaluate(hass, od)
        slots = {"name": {"value": "Lounge Tv"}}
        await intent.async_handle(hass, "test", INTENT_WAKE, slots, assistant="conversation", **how)
        await hass.async_block_till_done()
        assert not od.runtime_data.devices[dev].off_duty
        assert _count(od, dev) == count, how
