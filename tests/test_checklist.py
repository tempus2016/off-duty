"""The season checklist of a rule: lines for a to-do list when its device goes off duty for long, and when it is back."""

from __future__ import annotations

import json
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.core import Context, HomeAssistant, ServiceCall, SupportsResponse
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.checklist import BACK, GOING, LASTS, MISSED, PUT, SETTLE, TRY_FOR, Season
from custom_components.off_duty.const import RULE_TEXTS
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import DeviceState
from custom_components.off_duty.rules import parts, without_texts
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE
from .test_is_not import _version
from .test_readers import _connect
from .test_scripts import PLUG, House
from .test_transfer import _file

MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
START = datetime(2026, 11, 20, 20, tzinfo=dt_util.UTC)
LIST, HAND = "todo.sim_garden", "input_boolean.sim_in_use"
# Nothing else in a test house is called this.
MARK = "Quillonzz"
DRAIN, STORE, FILL = f"Drain {MARK}", f"Carry {MARK} in", f"Fill {MARK}"
LISTS = {"checklist": LIST, "checklist_off": [DRAIN, STORE], "checklist_back": [FILL]}
PLAIN = {"rule": "plug_off", "entity": PLUG}
RULE = {**PLAIN, **LISTS}
# From tomorrow, in the zone of the tests, to the end of March.
WINTER = {"rule": "dates", "start": "11-21", "end": "03-31", **LISTS}
FIRST, SECOND = [f"Lounge Tv: {DRAIN}", f"Lounge Tv: {STORE}"], [f"Lounge Tv: {FILL}"]


class Home(House):
    """A device on a plug, and a to-do list."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        super().__init__(hass, freezer)
        # Every item somebody still has to do, and what was put on the list, in order.
        self.open: list[str] = []
        self.put: list[str] = []
        self.calls: list[Context] = []
        # How many items it takes before it says no.
        self.takes = 99

    async def start(self, rule: dict = RULE, devices: tuple[str, ...] = ("lounge_tv",), **options: Any) -> None:
        self.freezer.move_to(START)
        both = SupportsResponse.ONLY
        self.hass.services.async_register("todo", "get_items", self._get, supports_response=both)
        self.hass.services.async_register("todo", "add_item", self._add)
        self.hass.states.async_set(LIST, "0")
        self.hass.states.async_set(HAND, "off")
        await super().start(rule, devices, **options)

    async def _get(self, call: ServiceCall) -> dict[str, Any]:
        assert call.data["status"] == ["needs_action"]
        return {LIST: {"items": [{"summary": item, "status": "needs_action"} for item in self.open]}}

    async def _add(self, call: ServiceCall) -> None:
        if len(self.put) >= self.takes:
            raise HomeAssistantError(f"no room for {call.data['item']}")
        self.put.append(call.data["item"])
        self.open.append(call.data["item"])
        self.calls.append(call.context)

    async def wait(self, time: timedelta) -> None:
        await self.later(time.total_seconds())

    async def days(self, days: int) -> None:
        for _ in range(days):
            await self.wait(DAY)

    @property
    def said(self) -> list[tuple[str, str]]:
        return self.lines("checklist_added", "checklist_failed")


@pytest.fixture
def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Home:
    return Home(hass, freezer)


# ------------------------------------------------------------------ one time off duty


def follow(*steps: tuple[timedelta, bool], lasts: bool = False, good: bool = True) -> list[str]:
    """What is due, step by step: each a time since the start, and whether the device is off duty then."""
    season, found = Season(), []
    for at, away in steps:
        season.look(START + at, away, lasts, good)
        found.append(season.now_due)
        if season.now_due:
            season.done(True)
    return found


def test_only_a_time_that_lasts_counts() -> None:
    zero = timedelta(0)
    assert follow((zero, True), (LASTS - MINUTE, True), (LASTS, True), (30 * DAY, True)) == ["", "", GOING, ""]
    # Known ahead: at once, and not a second time when the ten days are over.
    assert follow((zero, True), (LASTS, True), lasts=True) == [GOING, ""]
    # Back: five minutes later, once.
    back = ((zero, True), (LASTS, True), (LASTS + HOUR, False), (LASTS + HOUR + SETTLE, False), (90 * DAY, False))
    assert follow(*back) == ["", GOING, "", BACK, ""]
    # A night, and a weekend: neither.
    assert follow((zero, True), (3 * DAY, True), (3 * DAY + HOUR, False), (4 * DAY, False)) == [""] * 4


def test_a_look_at_it_in_between_is_no_return() -> None:
    steps = ((timedelta(0), True), (LASTS, True), (12 * DAY, False), (12 * DAY + 23 * HOUR, False), (13 * DAY, True))
    assert follow(*steps, good=False) == ["", GOING, "", "", ""]
    # A whole day on duty: that is a return, for whatever reason.
    assert follow(*steps[:3], (13 * DAY, False), good=False) == ["", GOING, "", BACK]
    # A plug that is moved for a minute does not begin the ten days again.
    moved = ((timedelta(0), True), (6 * DAY, False), (6 * DAY + MINUTE, True), (LASTS, True))
    assert follow(*moved) == ["", "", "", GOING]


def test_when_it_is_asked_whether_it_lasts() -> None:
    season = Season()
    assert not season.ask(START)
    season.look(START, True, False, True)
    assert not season.ask(START + MINUTE) and season.ask(START + SETTLE) and not season.ask(START + LASTS)
    season.look(START + HOUR, False, False, False)
    assert not season.ask(START + 2 * HOUR)
    season.look(START + 3 * HOUR, True, True, True)
    # Due, and then done: nothing is left to ask.
    assert season.due == GOING and not season.ask(START + 4 * HOUR)
    season.done(True)
    assert season.going == PUT and not season.ask(START + 4 * HOUR)


def test_what_is_stored_comes_back() -> None:
    assert Season().saved() == {} and Season.restored(None, None) == Season()
    for season in (
        Season(START),
        Season(START, PUT, START + DAY),
        Season(START, "", None, GOING, START),
        Season(due=BACK, due_at=START),
    ):
        assert Season.restored(json.loads(json.dumps(season.saved())), START - DAY) == season
    # Nothing that can be read: a device that is off duty has missed the first list.
    good = Season(START).saved()
    for wrong in (None, {}, [], 5, {**good, "since": "soon"}, {**good, "since": 5}, {**good, "since": "2026-11-20"}):
        assert Season.restored(wrong, START) == Season(START, MISSED), wrong
        assert Season.restored(wrong, None) == Season()


def test_the_season_of_every_device_is_stored_and_a_list_that_is_added_in_one_comes_too_late() -> None:
    state = DeviceState("id", "TV", PLAIN)
    assert "season" not in state.saved()
    state.season = Season(START)
    # Its next start is looked at too (season_start.py), so without a list as well.
    saved = state.saved()
    assert saved["season"]["since"] == START.isoformat()
    for rule, going in ((PLAIN, MISSED), (RULE, MISSED)):
        again = DeviceState("id", "TV", rule)
        again.restore(saved, True)
        assert again.season.since == START and again.season.going == going
    # With a list all the time: nothing was missed.
    again = DeviceState("id", "TV", RULE)
    again.restore({**saved, "rule": RULE}, True)
    assert again.season.since == START and again.season.going == ""
    # One that must stay on has no season.
    state.rule = {"rule": "must_stay_on"}
    assert "season" not in state.saved()


# ------------------------------------------------------------------------ in the house


async def test_known_ahead_it_comes_after_five_minutes(home: Home) -> None:
    await home.start(WINTER)
    await home.wait(4 * HOUR)
    assert home.put == [] and not home.state.off_duty
    await home.wait(8 * HOUR)
    assert home.state.off_duty and home.put == []
    await home.wait(4 * MINUTE)
    assert home.put == []
    await home.wait(MINUTE)
    assert home.put == FIRST and home.said == [("checklist_added", f"Put on {LIST}: 2")]
    await home.days(30)
    assert home.put == FIRST
    # The end of March, and its five minutes.
    await home.days(101)
    await home.wait(HOUR)
    assert not home.state.off_duty and home.put == FIRST + SECOND
    # Without a user: an administrator chose the list, whoever set it off now.
    assert {context.user_id for context in home.calls} == {None}
    await home.days(3)
    assert len(home.put) == 3


async def test_a_plug_says_nothing_ahead_so_it_comes_after_ten_days(home: Home) -> None:
    await home.start()
    await home.off()
    await home.days(9)
    assert home.put == []
    await home.wait(DAY)
    assert home.put == FIRST
    await home.on()
    await home.wait(4 * MINUTE)
    assert home.put == FIRST
    await home.wait(MINUTE)
    assert home.put == FIRST + SECOND


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "times", "start": "18:00", "end": "08:00", "days": ["mon", "tue", "wed", "thu", "fri", "sat", "sun"]},
        {"rule": "dates", "start": "11-21", "end": "11-28"},
    ],
    ids=["night", "week"],
)
async def test_a_short_time_never_puts_anything(home: Home, rule: dict) -> None:
    await home.start({**rule, **LISTS})
    was = set()
    for _ in range(26):
        await home.wait(12 * HOUR)
        await home.wait(10 * MINUTE)
        was.add(home.state.off_duty)
    assert was == {True, False} and home.put == [] and home.said == []


async def test_by_hand_until_a_date_and_lent_out(home: Home) -> None:
    await home.start()
    today = dt_util.now().date()
    await home.do("set", until=(today + timedelta(days=5)).isoformat())
    await home.wait(10 * MINUTE)
    assert home.put == []
    await home.do("set", until=(today + timedelta(days=30)).isoformat())
    await home.wait(HOUR)
    assert home.put == FIRST
    await home.do("clear")
    await home.wait(5 * MINUTE)
    assert home.put == FIRST + SECOND
    home.open.clear()
    # Lent out: back on a date. Without an end nobody knows, so not until the ten days are over.
    await home.manager.async_lend(home.ids, "", date.fromordinal(today.toordinal() + 30))
    await home.look()
    await home.wait(5 * MINUTE)
    assert home.put == FIRST + SECOND + FIRST


async def test_by_hand_without_an_end_comes_after_ten_days(home: Home) -> None:
    await home.start()
    await home.do("set")
    await home.wait(2 * HOUR)
    assert home.put == []
    await home.days(10)
    assert home.put == FIRST


async def test_somebody_who_wakes_it_for_a_look(home: Home) -> None:
    await home.start()
    await home.off()
    await home.days(11)
    await home.do("wake", minutes=600)
    await home.wait(9 * HOUR)
    assert not home.state.off_duty and home.put == FIRST
    await home.wait(2 * HOUR)
    assert home.state.off_duty
    await home.days(12)
    assert home.put == FIRST
    await home.on()
    await home.wait(5 * MINUTE)
    assert home.put == FIRST + SECOND


async def test_an_exception_is_no_return_at_first(home: Home) -> None:
    rule = {"rule": "unless", "condition": PLAIN, "unless": [{"rule": "entity", "entity": HAND, "state": "on"}]}
    await home.start({**rule, **LISTS})
    await home.off()
    await home.days(11)
    home.hass.states.async_set(HAND, "on")
    await home.look()
    await home.wait(10 * HOUR)
    assert not home.state.off_duty and home.put == FIRST
    home.hass.states.async_set(HAND, "off")
    await home.wait(DAY)
    assert home.state.off_duty and home.put == FIRST
    home.hass.states.async_set(HAND, "on")
    await home.wait(MINUTE)
    await home.wait(DAY)
    assert home.put == FIRST + SECOND


async def test_a_pause_changes_nothing(home: Home, hass: HomeAssistant) -> None:
    await home.start()
    await home.off()
    await home.days(8)
    await hass.services.async_call("off_duty", "pause", {}, blocking=True)
    await home.days(3)
    assert home.put == FIRST
    await hass.services.async_call("off_duty", "resume", {}, blocking=True)
    await home.days(1)
    assert home.put == FIRST


async def test_a_trial_puts_nothing_anywhere(home: Home) -> None:
    await home.start({**WINTER, "trial_until": "2099-01-01T00:00:00+00:00"})
    await home.days(12)
    assert home.put == [] and "season" not in home.state.saved()
    # Made real in the middle of it: it goes off duty now.
    await home.reload(devices={home.ids[0]: WINTER})
    await home.wait(5 * MINUTE)
    assert home.put == FIRST


async def test_a_reload_and_a_restart_repeat_nothing(home: Home) -> None:
    await home.start()
    await home.off()
    await home.days(6)
    await home.reload()
    await home.days(4)
    assert home.put == FIRST
    await home.reload()
    await home.days(1)
    await home.on()
    await home.wait(MINUTE)
    # Between its return and its five minutes.
    await home.reload()
    await home.wait(5 * MINUTE)
    assert home.put == FIRST + SECOND
    await home.reload()
    await home.wait(DAY)
    assert len(home.put) == 3


async def test_it_is_written_down_before_the_first_item(home: Home, hass_storage: dict[str, Any]) -> None:
    await home.start()
    found: list[Any] = []

    async def add(_call: ServiceCall) -> None:
        found.append(hass_storage["off_duty"]["data"]["states"][home.ids[0]].get("season"))

    home.hass.services.async_register("todo", "add_item", add)
    await home.off()
    await home.days(10)
    assert [(x["going"], x["due"]) for x in found] == [(PUT, "")] * 2
    found.clear()
    await home.on()
    await home.wait(5 * MINUTE)
    # On duty, and nothing left to do: a crash now costs one line, and never doubles one.
    assert found == [None]


async def test_a_device_that_was_off_duty_already_gets_only_the_second(home: Home) -> None:
    await home.start(PLAIN)
    await home.off()
    await home.days(12)
    await home.reload(devices={home.ids[0]: RULE})
    await home.days(12)
    assert home.put == []
    await home.on()
    await home.wait(5 * MINUTE)
    assert home.put == SECOND


async def test_only_one_of_the_lists_has_lines(home: Home) -> None:
    await home.start({**PLAIN, "checklist": LIST, "checklist_back": [FILL]})
    await home.off()
    await home.days(11)
    assert home.put == [] and home.said == []
    await home.on()
    await home.wait(5 * MINUTE)
    assert home.put == SECOND


async def test_a_line_that_is_still_open_is_not_doubled(home: Home) -> None:
    await home.start()
    home.open = [f"  lounge tv:  {DRAIN.upper()} "]
    await home.off()
    await home.days(10)
    assert home.put == FIRST[1:] and home.said == [("checklist_added", f"Put on {LIST}: 1, still on it: 1")]


# ----------------------------------------------------------------- a list that does not work


async def test_a_list_that_is_silent_is_tried_for_a_day(home: Home) -> None:
    await home.start()
    home.hass.states.async_set(LIST, "unavailable")
    await home.off()
    await home.days(10)
    await home.wait(20 * HOUR)
    assert home.put == [] and home.said == []
    # Off Duty may start again meanwhile.
    await home.reload()
    home.hass.states.async_set(LIST, "0")
    await home.wait(MINUTE)
    assert home.put == FIRST


async def test_a_list_that_stays_silent(home: Home) -> None:
    await home.start()
    home.hass.states.async_set(LIST, "unavailable")
    await home.off()
    await home.days(10)
    await home.wait(TRY_FOR)
    assert home.said == [("checklist_failed", f"Could not put everything on {LIST}")]
    home.hass.states.async_set(LIST, "0")
    await home.days(2)
    assert home.put == [] and len(home.said) == 1
    # It did last, so what to do when it is back comes all the same.
    await home.on()
    await home.wait(5 * MINUTE)
    assert home.put == SECOND


async def test_a_list_that_is_gone(home: Home) -> None:
    await home.start()
    home.hass.states.async_remove(LIST)
    await home.off()
    await home.days(10)
    assert home.said == []
    await home.wait(5 * MINUTE)
    assert home.said == [("checklist_failed", f"Could not put everything on {LIST}")]
    # The rule says so too, and works as before.
    assert [problem.entity for problem in home.state.health] == [LIST] and home.state.off_duty


async def test_a_list_that_takes_only_one(home: Home, caplog: pytest.LogCaptureFixture) -> None:
    await home.start()
    home.takes = 1
    await home.off()
    await home.days(12)
    assert home.put == FIRST[:1] and home.said == [("checklist_failed", f"Could not put everything on {LIST}")]
    assert f"Could not put everything on {LIST}, for Lounge Tv: HomeAssistantError" in caplog.text
    assert MARK not in "".join(
        r.getMessage() for r in caplog.records if r.name.startswith("custom_components.off_duty")
    )


# ------------------------------------------------------------------------------ private


async def test_nobody_who_only_looks_sees_them(home: Home, hass: HomeAssistant) -> None:
    await home.start()
    await home.off()
    await home.days(10)
    assert home.put == FIRST
    home.hass.states.async_remove(LIST)
    await home.wait(HOUR)
    snapshot = json.dumps(home.manager.snapshot(), default=str)
    assert MARK in snapshot and LIST in snapshot
    log = log_for_reader(home.manager.log)
    assert {"checklist_added"} <= {line["action"] for line in log}
    for shown in (for_reader(home.manager.snapshot()), log, home.manager.attributes(home.state)):
        assert MARK not in json.dumps(shown, default=str) and LIST not in json.dumps(shown, default=str)
    # Nor does the log an administrator reads hold what is on the list.
    assert MARK not in json.dumps(home.manager.log)
    data = json.dumps(await async_get_config_entry_diagnostics(hass, home.od), default=str)
    assert MARK not in data and LIST not in data


async def test_another_id_is_followed(home: Home, hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("todo", "sim", "garden", suggested_object_id="sim_garden").entity_id
    assert entity == LIST
    await home.start()
    registry.async_update_entity(LIST, new_entity_id="todo.sim_shed")
    await home.settle()
    await home.wait(3 * MINUTE)
    assert home.od.options["devices"][home.ids[0]]["checklist"] == "todo.sim_shed"


# ----------------------------------------------------------------------------- the rule


def test_what_the_schema_keeps() -> None:
    assert RULE_SCHEMA(RULE) == RULE
    lines = ["  Drain   it ", "", "drain IT", "Cover it"]
    assert RULE_SCHEMA({**PLAIN, "checklist": LIST, "checklist_off": lines}) == {
        **PLAIN,
        "checklist": LIST,
        "checklist_off": ["Drain it", "Cover it"],
    }
    # Half of it says nothing.
    for half in ({"checklist": LIST}, {"checklist_off": ["x"]}, {"checklist": LIST, "checklist_back": [" "]}):
        assert RULE_SCHEMA({**PLAIN, **half}) == PLAIN
    longest = ["ż" * 99 + str(n) for n in range(10)]
    assert RULE_SCHEMA({**PLAIN, "checklist": LIST, "checklist_off": longest})["checklist_off"] == longest


@pytest.mark.parametrize(
    "wrong",
    [
        {"checklist": "light.x"},
        {"checklist": [LIST, "todo.other"]},
        {"checklist": None},
        {"checklist_off": "Drain it"},
        {"checklist_off": [5]},
        {"checklist_off": [None]},
        {"checklist_off": ["x" * 101]},
        {"checklist_back": [str(n) for n in range(11)]},
        {"checklist_back": ["x"] * 300_000},
    ],
)
def test_what_the_schema_refuses(wrong: dict) -> None:
    with pytest.raises(Exception):  # noqa: B017 - whatever the schema calls it
        RULE_SCHEMA({**RULE, **wrong})


def test_which_rules_can_have_them() -> None:
    unless = {"rule": "unless", "condition": PLAIN, "unless": [{"rule": "entity", "entity": HAND, "state": "on"}]}
    both = {
        "rule": "combined",
        "join": "or",
        "conditions": [PLAIN, {"rule": "dates", "start": "11-01", "end": "03-31"}],
    }
    for rule in (PLAIN, {"rule": "manual"}, {"rule": "switch"}, {"rule": "follows", "device": "x"}, unless, both):
        assert RULE_SCHEMA({**rule, **LISTS}).items() >= LISTS.items()
        assert parts({**rule, **LISTS}) == parts(rule)
    with pytest.raises(Exception, match="checklist"):
        RULE_SCHEMA({"rule": "must_stay_on", **LISTS})
    with pytest.raises(Exception, match="checklist"):
        GROUP_RULE_SCHEMA(RULE)


def test_they_are_private_texts_and_stay_with_their_device() -> None:
    assert {"checklist_off", "checklist_back"} <= set(RULE_TEXTS)
    assert without_texts(RULE) == {**PLAIN, "checklist": LIST}
    assert _copied_rule(RULE, {}) == PLAIN
    own = {"checklist": "todo.own", "checklist_back": ["Own"]}
    assert _copied_rule(RULE, {"rule": "manual", **own}) == {**PLAIN, **own}


async def test_a_list_of_its_own_integration_is_refused(
    home: Home, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await home.start(PLAIN)
    own = er.async_get(hass).async_get_or_create(
        "todo", FAKE, "own", config_entry=home.entry, device_id=home.ids[0], suggested_object_id="own"
    )
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    for entity, code in ((own.entity_id, "own_entity"), (LIST, None)):
        await client.send_json_auto_id(
            {"type": "off_duty/rule/set", "device_id": home.ids[0], "rule": {**RULE, "checklist": entity}}
        )
        answer = await client.receive_json()
        assert answer["success"] is (code is None) and (code is None or answer["error"]["code"] == code)
    await hass.async_block_till_done()
    assert home.od.options["devices"][home.ids[0]] == RULE


async def test_an_import_says_that_it_would_put_items_on_it(
    home: Home, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await home.start()
    client = await _connect(hass, hass_ws_client, hass_admin_user)

    async def look(rule: dict) -> dict[str, Any]:
        device = {"id": home.ids[0], "name": "Lounge Tv", "integration": FAKE}
        text = json.dumps(_file([(device, rule)]))
        await client.send_json_auto_id({"type": "off_duty/import/check", "text": text})
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]["items"][0]

    act = {"what": "checklist", "entity": LIST}
    assert (await look({**RULE, "wait": 5}))["acts"] == []
    # The list it uses today, with a line that somebody else wrote.
    assert (await look({**RULE, "checklist_off": ["Something else"]}))["acts"] == [act]
    other = await look({**RULE, "checklist": "todo.not_here"})
    assert other["acts"] == [{**act, "entity": "todo.not_here"}] and other["missing"] == ["todo.not_here"]


async def test_the_options_flow(home: Home, hass: HomeAssistant) -> None:
    await home.start()
    configure = hass.config_entries.options.async_configure

    async def form() -> dict[str, Any]:
        flow = await hass.config_entries.options.async_init(home.od.entry_id)
        flow = await configure(flow["flow_id"], {"next_step_id": "add_device"})
        return await configure(flow["flow_id"], {"device": home.ids[0], "rule": "plug_off"})

    def shown(flow: dict[str, Any]) -> dict[str, Any]:
        found = {str(k): (k.description or {}).get("suggested_value") for k in flow["data_schema"].schema}
        return {key: found[key] for key in LISTS}

    flow = await form()
    assert shown(flow) == LISTS
    long = {**LISTS, "checklist_off": ["x" * 101], "checklist_back": [str(n) for n in range(11)]}
    flow = await configure(flow["flow_id"], {"entity": PLUG, **long})
    assert flow["errors"] == {"checklist_off": "checklist_long", "checklist_back": "checklist_long"}
    assert shown(flow) == long
    await configure(flow["flow_id"], {"entity": PLUG, "checklist": LIST, "checklist_off": [" Cover  it", ""]})
    await hass.async_block_till_done()
    assert home.od.options["devices"][home.ids[0]] == {**PLAIN, "checklist": LIST, "checklist_off": ["Cover it"]}
    # Emptied, or without a list: nothing of it is left.
    flow = await form()
    await configure(flow["flow_id"], {"entity": PLUG, "checklist_off": ["Cover it"]})
    await hass.async_block_till_done()
    assert home.od.options["devices"][home.ids[0]] == PLAIN


async def test_undo_brings_the_time_back(
    home: Home, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await home.start()
    await home.off()
    await home.days(9)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": home.ids[0]})
    answer = await client.receive_json()
    assert answer["success"], answer
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": answer["result"]["undo"]})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    await home.look()
    await home.days(1)
    assert home.put == FIRST


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 takes the keys for a part of the condition, and goes by the plug as before."""
    old = _version("v1.0.1", tmp_path)
    for plug, off in (("on", False), ("off", True)):
        (condition,) = old.conditions(RULE)
        said = old.rule_says_off(
            condition,
            entity_state=plug,
            sun_state=None,
            switch_on=False,
            local=START,
            now=START,
            track=old.PowerTrack(),
        )
        assert old.combine(RULE, [said])[0] is off
