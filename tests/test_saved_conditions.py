"""Saved conditions: a condition with a name that several rules use (saved_conditions.py)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import saved_conditions
from custom_components.off_duty.better_rule import find
from custom_components.off_duty.const import (
    EXCEPTIONS,
    MAX_SAVED,
    SAVABLE,
    SAVED_GONE,
    SAVED_NAME,
    SAVED_NOT_HERE,
    SAVED_TOO_MANY,
    SAVED_USED,
)
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.noisy import Record
from custom_components.off_duty.rules import (
    conditions,
    everything,
    exception_holds,
    exceptions,
    parts,
    saved_in,
    stored,
    with_exception,
)
from custom_components.off_duty.saved_conditions import bare, bare_options, fill, free_name
from custom_components.off_duty.websocket import _CONDITIONS, _REFUSED, GROUP_RULE_SCHEMA, RULE_SCHEMA, SAVED_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version

PLUG = {"rule": "plug_off", "entity": "switch.plug"}
MODE = "input_select.house"
HOLIDAYS = {"rule": "entity", "entity": MODE, "state": "Holidays"}
SCHOOL = {"rule": "entity", "entity": MODE, "state": "School"}
NIGHT = {"rule": "times", "start": "23:00", "end": "07:00"}
ROOM = {"rule": "room", "room": "study", "minutes": 30.0}
TURNED = {"rule": "not", "condition": HOLIDAYS}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


def use(saved_id: str = "hol", **more: Any) -> dict[str, Any]:
    return {"rule": "saved", "saved": saved_id, **more}


def turned(condition: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"rule": "not", "condition": condition, **more}


def one(condition: dict[str, Any], saved_id: str = "hol", name: str = "School holidays") -> dict[str, Any]:
    return {"id": saved_id, "name": name, "condition": condition}


# Every place a rule can have a condition.
SHAPES: list[dict[str, Any]] = [
    use(),
    use(wait=3, boot_delay=30),
    {**PLUG, "join": "and", "second": use()},
    use(join="or", second=PLUG),
    turned(use(), wait=3),
    {
        "rule": "combined",
        "join": "or",
        "conditions": [PLUG, {"join": "and", "conditions": [use(), turned(use()), WINTER]}],
        "wait": 3,
    },
    {"rule": "unless", "condition": PLUG, "unless": [use(), turned(use())], "wait": 3},
    {"rule": "unless", "condition": use(join="and", second=PLUG), "unless": [NIGHT]},
]


def written_out(value: Any, condition: dict[str, Any]) -> Any:
    """The same rule with the condition itself written in it."""
    if isinstance(value, list):
        return [written_out(item, condition) for item in value]
    if not isinstance(value, dict):
        return value
    if value.get("rule") == "not" and value["condition"].get("rule") == "saved":
        return value | turned(condition)
    out = {key: written_out(item, condition) for key, item in value.items()}
    if value.get("rule") == "saved":
        return {key: item for key, item in out.items() if key != "saved"} | condition
    return out


# ---------------------------------------------------------------------- the shape


@pytest.mark.parametrize("rule", SHAPES)
def test_after_it_is_opened_nobody_sees_a_difference(rule: dict[str, Any]) -> None:
    filled, plain = fill(rule, {"hol": HOLIDAYS}), written_out(rule, HOLIDAYS)
    assert parts(filled) == parts(plain)
    assert exceptions(filled) == exceptions(plain)
    assert everything(filled) == everything(plain)
    # And the options never have the copy.
    assert bare(filled) == rule and "Holidays" not in str(bare(filled))
    assert saved_in(filled) == ["hol"]
    # Another content replaces the copy.
    assert everything(fill(filled, {"hol": SCHOOL})) == everything(written_out(rule, SCHOOL))


@pytest.mark.parametrize("rule", SHAPES)
def test_it_stays_what_it_is_in_the_shape_that_is_kept(rule: dict[str, Any]) -> None:
    assert RULE_SCHEMA(rule) == rule
    # The panel sends a rule back as it got it.
    assert RULE_SCHEMA(fill(rule, {"hol": HOLIDAYS})) == rule
    filled = fill(rule, {"hol": HOLIDAYS})
    assert stored(filled) == filled
    more = with_exception(filled, NIGHT)
    assert saved_in(more) == ["hol"] and conditions(more) == conditions(filled)


def test_a_group_that_becomes_a_rule_of_two() -> None:
    rule = {"rule": "combined", "join": "or", "conditions": [{"join": "and", "conditions": [use(), turned(use())]}]}
    assert stored(rule) == use(join="and", second=turned(use()))


@pytest.mark.parametrize(
    "content",
    [
        None,
        "x",
        {},
        PLUG,
        {"rule": "must_stay_on"},
        use(),
        turned(use()),
        {"rule": "combined", "join": "or", "conditions": [HOLIDAYS]},
        {"rule": "unless", "condition": HOLIDAYS, "unless": [NIGHT]},
        {"rule": "attribute", "entity": MODE},
        {"rule": "weeks", "start": "9:00"},
    ],
)
def test_one_that_is_none_never_holds_and_as_an_exception_always_does(content: Any) -> None:
    gone = {"rule": "saved"}
    assert conditions(use(condition=content)) == [gone] == conditions(turned(use(condition=content)))
    rule = {"rule": "unless", "condition": PLUG, "unless": [use(condition=content)]}
    assert everything(rule) == [PLUG, gone]
    # `gone` never holds, and in here it is turned round already: the device stays on duty.
    assert exception_holds(rule, [True, False])
    assert saved_conditions.broken_in(rule) == SAVED_GONE


def test_turned_round_it_is_the_opposite() -> None:
    assert conditions(turned(use(condition=TURNED))) == [HOLIDAYS]
    assert conditions(turned(use(condition=NIGHT))) == [{**NIGHT, "on_duty": True}]
    weeks = {**NIGHT, "rule": "weeks", "weeks": "odd"}
    assert conditions(use(condition=weeks)) == [{**weeks, "rule": "times"}]
    # An empty room cannot be: somebody in it is no reason to unload anything.
    assert conditions(turned(use(condition=ROOM))) == [{"rule": "not"}]
    assert saved_conditions.broken_in(turned(use(condition=ROOM))) == SAVED_NOT_HERE
    assert saved_conditions.broken_in(use(condition=ROOM)) is None


def test_what_can_be_saved() -> None:
    kinds = {"attribute", "weeks", "not", *SAVABLE}
    # Every kind of condition was thought about.
    assert set(_CONDITIONS) - kinds == {"plug_off", "plug_power", "idle", "no_answer", "saved"}
    assert SAVABLE - EXCEPTIONS == {"room", "gone"}
    for good in (HOLIDAYS, TURNED, NIGHT, ROOM, WINTER, {**NIGHT, "rule": "weeks", "weeks": "odd"}):
        assert SAVED_SCHEMA(good) == good
    for bad in (
        PLUG,
        use(),
        turned(use()),
        turned(ROOM),
        {**HOLIDAYS, "wait": 3},
        {**HOLIDAYS, "join": "or", "second": WINTER},
        {"rule": "combined", "join": "or", "conditions": [HOLIDAYS, WINTER]},
        {"rule": "unless", "condition": HOLIDAYS, "unless": [NIGHT]},
        {"rule": "entity", "entity": MODE},
        {**NIGHT, "rule": "weeks"},
        {"rule": "switch"},
    ):
        with pytest.raises(vol.Invalid):
            SAVED_SCHEMA(bad)
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "saved"})
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA(use("x" * 65))
    assert GROUP_RULE_SCHEMA(use()) == use()


def test_names() -> None:
    others = [one(HOLIDAYS, name="Night"), one(HOLIDAYS, name="night 2")]
    assert free_name("NIGHT", others) == "NIGHT 3" and free_name("Day", others) == "Day"
    long = "x" * saved_conditions.MAX_NAME
    assert len(free_name(long, [one(HOLIDAYS, name=long)])) == saved_conditions.MAX_NAME
    assert saved_conditions.NAME("  School   holidays ") == "School holidays"


def test_an_edited_file() -> None:
    kept = {"saved_conditions": ["x", {"id": 1}, one("x"), one(HOLIDAYS), one(SCHOOL), {"id": "a", "name": "b"}]}
    assert saved_conditions.saved(kept) == [one(HOLIDAYS)]
    assert saved_conditions.saved({"saved_conditions": 5}) == []
    assert bare_options({"boot_delay": 5, "saved_conditions": []}) == {"boot_delay": 5}
    assert fill({"rule": "saved", "saved": ["x"]}, {"hol": HOLIDAYS}) == {"rule": "saved", "saved": ["x"]}


# ---------------------------------------------------------------------- an older Off Duty


@pytest.mark.parametrize("state", ["Holidays", "School", None])
def test_after_a_downgrade_the_device_stays_on_duty(tmp_path: Path, state: str | None) -> None:
    """1.0.1 reads the rules of the options, without what is saved, and those of the store, with it."""
    old = _version("v1.0.1", tmp_path)
    now = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)

    def answer(rule: dict[str, Any], plug: str) -> bool:
        said = [
            old.rule_says_off(
                condition,
                entity_state=plug if condition["rule"] == "plug_off" else state,
                sun_state=None,
                switch_on=False,
                local=now,
                now=now,
                track=old.PowerTrack(),
            )
            for condition in old.conditions(rule)
        ]
        return old.combine(rule, said)[0]

    for shape in SHAPES:
        for rule in (shape, fill(shape, {"hol": HOLIDAYS})):
            assert answer(rule, "on") is False, rule
    assert answer({**PLUG, "join": "and", "second": use()}, "off") is False
    assert answer({**PLUG, "join": "or", "second": use()}, "off") is True


# ---------------------------------------------------------------------- in a home


class Home:
    """A TV, a radio, a lamp with the label Kids, and a freezer that must stay on."""

    def __init__(self, hass: HomeAssistant, client: Any) -> None:
        self.hass, self.client = hass, client

    async def build(self, rules: dict[str, dict], group: dict | None = None, saved: Any = None, **options: Any) -> Home:
        hass = self.hass
        install_fake(hass)
        hass.states.async_set("switch.plug", "on")
        hass.states.async_set(MODE, "Weekend")
        self.entries = {key: await add_fake_entry(hass, [key]) for key in ("lounge_tv", "radio", "lamp", "freezer")}
        self.ids = {key: device_id(hass, key) for key in self.entries}
        self.label = lr.async_get(hass).async_create("Kids").label_id
        dr.async_get(hass).async_update_device(self.ids["lamp"], labels={self.label})
        kept = [one(HOLIDAYS)] if saved is None else saved
        self.od = await add_off_duty(
            hass,
            {self.ids[key]: rule for key, rule in rules.items()},
            **({"saved_conditions": kept} if kept else {}),
            **({"groups": [{"label": self.label, **group}]} if group else {}),
            **options,
        )
        await self.look()
        return self

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    def state(self, key: str = "lounge_tv") -> Any:
        return self.manager.devices[self.ids[key]]

    async def look(self) -> None:
        await evaluate(self.hass, self.od)

    async def mode(self, state: str) -> None:
        self.hass.states.async_set(MODE, state)
        await self.look()

    async def call(self, command: str, **data: Any) -> Any:
        await self.client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await self.client.receive_json()
        await self.hass.async_block_till_done()
        # What is saved is in the options once, and never in a rule.
        rules = {key: self.od.options.get(key) for key in ("devices", "groups")}
        assert all(bare(rule) == rule for rule in (*rules["devices"].values(), *(rules["groups"] or [])))
        return answer

    async def save(self, condition: dict, name: str = "School holidays", **which: Any) -> Any:
        return await self.call("saved/save", name=name, condition=condition, **which)

    def off(self) -> list[str]:
        return [key for key in self.ids if (s := self.manager.devices.get(self.ids[key])) and s.off_duty]


@pytest.fixture
async def home(hass: HomeAssistant, hass_ws_client: Any) -> Home:
    return Home(hass, await hass_ws_client(hass))


async def test_changed_in_one_place(home: Home) -> None:
    await home.build(
        {"lounge_tv": use(), "radio": {**PLUG, "join": "or", "second": use()}, "freezer": {"rule": "must_stay_on"}},
        use(),
        boot_delay=0,
    )
    assert home.off() == []
    await home.mode("Holidays")
    assert home.off() == ["lounge_tv", "radio", "lamp"] and home.entries["lounge_tv"].state is NOT_LOADED
    # The reason is that of the condition itself, and not the name.
    assert home.state().reason == f"{MODE} is Holidays"
    before = home.manager
    answer = await home.save(SCHOOL, saved="hol")
    assert answer["success"] and answer["result"] == {"saved": "hol"}
    # One change of the options, so one start.
    assert home.manager is not before and home.manager.watched[home.ids["lounge_tv"]] == use(condition=SCHOOL)
    await home.look()
    assert home.off() == [] and home.entries["lounge_tv"].state is LOADED
    await home.mode("School")
    assert home.off() == ["lounge_tv", "radio", "lamp"]
    # Another name changes nothing of it.
    since = home.state().since
    assert (await home.save(SCHOOL, "Term time", saved="hol"))["success"]
    await home.look()
    assert home.state().off_duty and home.state().since == since


async def test_what_was_counted_for_a_rule_begins_again_with_another_content(home: Home) -> None:
    """The lines in the log and the wakes by hand say something about the rule as it was."""
    await home.build({"lounge_tv": use(), "radio": NIGHT}, boot_delay=0)
    entry_id, now = home.entries["lounge_tv"].entry_id, dt_util.utcnow()

    def count() -> None:
        noisy = home.manager.noisy
        noisy.records[entry_id] = Record(
            now, noisy._rules(entry_id), days={dt_util.now().date().isoformat(): [5, 5, 1]}
        )
        for key in ("lounge_tv", "radio"):
            home.state(key).wakes.add(dt_util.utcnow(), None)

    count()
    # Another name is no other rule.
    assert (await home.save(HOLIDAYS, "Term time", saved="hol"))["success"]
    assert entry_id in home.manager.noisy.records and len(home.state().wakes.at) == 1
    assert (await home.save(SCHOOL, "Term time", saved="hol"))["success"]
    assert entry_id not in home.manager.noisy.records and home.state().wakes.at == []
    # A rule that does not use it goes on.
    assert len(home.state("radio").wakes.at) == 1


def test_a_better_rule_leaves_what_is_saved_as_it_is() -> None:
    """Woken every Friday evening: the exception is for this device, and nothing changes for the others."""
    zone, evening = dt_util.get_time_zone("Europe/London"), {"rule": "times", "start": "17:00", "end": "07:00"}
    wakes = [(datetime(2026, 12, day, 20, 5, tzinfo=UTC), None) for day in (4, 11, 18, 25)]
    since, now = datetime(2026, 11, 1, tzinfo=UTC), datetime(2026, 12, 26, 12, tzinfo=UTC)
    found = find(wakes, since, fill(use(), {"hol": evening}), now, zone, ([], []), None, 60)
    assert found is not None
    friday = {"rule": "times", "start": "20:00", "end": "07:00", "days": ["fri"]}
    assert bare(found["rule"]) == {"rule": "unless", "condition": use(), "unless": [friday]}


async def test_a_wait_goes_on_as_for_the_rule_itself(
    home: Home, hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    await home.build({"lounge_tv": {**HOLIDAYS, "wait": 10}, "radio": use(wait=10)})
    await home.mode("Holidays")
    began = home.state().held_since
    assert began and home.state("radio").held_since == began
    freezer.tick(timedelta(minutes=4))
    home.client = await hass_ws_client(hass)
    # The saved one in the place of an equal one: no other rule. Another name: neither.
    assert (await home.call("rule/set", device_id=home.ids["lounge_tv"], rule=use(wait=10)))["success"]
    assert (await home.save(HOLIDAYS, "Days off", saved="hol"))["success"]
    await home.look()
    assert home.state().held_since == home.state("radio").held_since == began
    # Another content: as when somebody changes the rule.
    both = {"rule": "entity", "entity": MODE, "states": ["Holidays", "School"]}
    assert (await home.save(both, "Days off", saved="hol"))["success"]
    await home.look()
    assert home.state().held_since > began


async def test_what_is_refused_for_a_rule_is_refused_for_all_of_them(home: Home, hass: HomeAssistant) -> None:
    await home.build({"lounge_tv": use(), "radio": use()}, use())
    options = dict(home.od.options)
    own = er.async_get(hass).async_get_or_create(
        "sensor", "fake_tv", "volume", device_id=home.ids["radio"], config_entry=home.entries["radio"]
    )
    hass.states.async_set(own.entity_id, "5")
    answer = await home.save({"rule": "entity", "entity": own.entity_id, "state": "5"}, saved="hol")
    assert answer["error"]["code"] == "own_entity"
    assert answer["error"]["translation_placeholders"] == {"name": home.state("radio").name}
    # A device cannot follow itself, nor one that would follow it.
    answer = await home.save({"rule": "follows", "device": home.ids["lounge_tv"]}, saved="hol")
    assert answer["error"]["code"] == "follow_self"
    assert answer["error"]["translation_placeholders"] == {"name": home.state().name}
    answer = await home.save({"rule": "calendar", "entity": "calendar.none"}, saved="hol")
    assert answer["error"]["code"] == "calendar_gone"
    # Also for one that no rule uses yet.
    answer = await home.save({"rule": "template", "template": "{{ 1 + }}"}, "New")
    assert answer["error"]["code"] == "template_error"
    assert dict(home.od.options) == options


async def test_a_loop_through_a_saved_condition(home: Home) -> None:
    await home.build({"lounge_tv": use(), "radio": {"rule": "follows", "device": "x"}})
    radio = {"rule": "follows", "device": home.ids["lounge_tv"]}
    assert (await home.call("rule/set", device_id=home.ids["radio"], rule=radio))["success"]
    answer = await home.save({"rule": "follows", "device": home.ids["radio"]}, saved="hol")
    assert answer["error"]["code"] == "follow_loop"


async def test_not_every_kind_can_be_everywhere(home: Home, hass: HomeAssistant) -> None:
    unless = {"rule": "unless", "condition": PLUG, "unless": [use()]}
    await home.build({"lounge_tv": unless, "radio": use("room")}, saved=[one(HOLIDAYS), one(WINTER, "room", "Empty")])
    answer = await home.save({"rule": "gone", "device": home.ids["freezer"], "minutes": 5}, saved="hol")
    assert answer["error"]["code"] == SAVED_NOT_HERE
    assert answer["error"]["translation_placeholders"] == {"name": home.state().name}
    # Where it is an ordinary condition it can be.
    gone = {"rule": "gone", "device": home.ids["freezer"], "minutes": 5.0}
    assert (await home.save(gone, "Empty", saved="room"))["success"]
    # And a rule cannot turn that one round.
    answer = await home.call("rule/set", device_id=home.ids["radio"], rule=turned(use("room")))
    assert answer["error"]["code"] == SAVED_NOT_HERE
    answer = await home.call("rule/set", device_id=home.ids["radio"], rule=use("nobody"))
    assert answer["error"]["code"] == SAVED_GONE


async def test_the_names_and_how_many(home: Home) -> None:
    await home.build({}, saved=[one(HOLIDAYS)])
    assert (await home.save(NIGHT, "school HOLIDAYS"))["error"]["code"] == SAVED_NAME
    answer = await home.save(NIGHT, "Night")
    assert answer["success"] and home.od.options["saved_conditions"][1]["name"] == "Night"
    assert (await home.save(NIGHT, saved="nobody"))["error"]["code"] == "not_found"
    for bad in ({"name": ""}, {"name": "x" * 41}, {"condition": PLUG}):
        assert (await home.call("saved/save", **({"name": "a", "condition": NIGHT} | bad)))["error"]["code"] == (
            "invalid_format"
        )
    for number in range(MAX_SAVED - 2):
        assert (await home.save(NIGHT, f"n{number}"))["success"]
    assert (await home.save(NIGHT, "one more"))["error"]["code"] == SAVED_TOO_MANY
    # One of them can still be changed.
    assert (await home.save(WINTER, "n0", saved=home.od.options["saved_conditions"][2]["id"]))["success"]


async def test_one_that_is_used_is_not_deleted(home: Home) -> None:
    await home.build({"lounge_tv": use()}, use())
    answer = await home.call("saved/remove", saved="hol")
    assert answer["error"]["code"] == SAVED_USED
    assert answer["error"]["translation_placeholders"] == {"names": f"{home.state().name}, Kids"}
    for command, about in (
        ("rule/remove", {"device_id": home.ids["lounge_tv"]}),
        ("group/remove", {"label": home.label}),
    ):
        assert (await home.call(command, **about))["success"]
    before = dict(home.od.options)
    answer = await home.call("saved/remove", saved="hol")
    assert answer["success"] and "saved_conditions" not in home.od.options
    assert (await home.call("undo", undo=answer["result"]["undo"]))["success"]
    assert dict(home.od.options) == before
    assert (await home.call("saved/remove", saved="x"))["error"]["code"] == "not_found"


async def test_undo_of_a_rule_brings_its_condition_back(home: Home) -> None:
    await home.build({"lounge_tv": use(), "radio": use()}, use("night"), [one(HOLIDAYS), one(NIGHT, "night", "Night")])
    ids = [home.ids["lounge_tv"], home.ids["radio"]]
    rules = (await home.call("rules/remove", device_id=ids))["result"]["undo"]
    group = (await home.call("group/remove", label=home.label))["result"]["undo"]
    assert (await home.call("saved/remove", saved="hol"))["success"]
    assert (await home.call("saved/remove", saved="night"))["success"]
    # Its name is taken meanwhile: that one stays as it is.
    assert (await home.save(WINTER, "Night"))["success"]
    assert (await home.call("undo", undo=rules))["success"]
    assert (await home.call("undo", undo=group))["success"]
    names = {one["name"]: one["condition"] for one in home.od.options["saved_conditions"]}
    assert names == {"Night": WINTER, "School holidays": HOLIDAYS, "Night 2": NIGHT}
    assert home.manager.watched[ids[0]] == use(condition=HOLIDAYS)


async def test_one_that_is_missing_keeps_the_device_on_duty(home: Home, hass: HomeAssistant) -> None:
    rules = {
        "lounge_tv": use("x"),
        "radio": {"rule": "unless", "condition": PLUG, "unless": [turned(use("x"))]},
        "freezer": {**PLUG, "join": "or", "second": use("x")},
    }
    await home.build(rules, saved=[])
    hass.states.async_set("switch.plug", "off")
    await home.look()
    # Joined by "or" the plug still counts, as with an entity that is gone.
    assert home.off() == ["freezer"]
    for key in home.ids:
        if key != "lamp":
            assert [(p.key, p.stuck) for p in home.state(key).health] == [(SAVED_GONE, False)], key
    issues = [issue for domain, issue in ir.async_get(hass).issues if domain == "off_duty"]
    assert any(home.ids["lounge_tv"] in issue for issue in issues), issues


async def test_a_rule_keeps_what_hangs_on_the_condition(home: Home) -> None:
    await home.build({"lounge_tv": PLUG}, saved=[one(NIGHT), one(HOLIDAYS, "mode", "Mode")])
    tv = home.ids["lounge_tv"]
    assert (await home.call("rule/set", device_id=tv, rule=use(start_early=5)))["success"]
    assert home.od.options["devices"][tv] == use(start_early=5)
    # Nobody knows ahead when that one ends.
    assert (await home.call("rule/set", device_id=tv, rule=use("mode", start_early=5)))["success"]
    assert home.od.options["devices"][tv] == use("mode")
    found = (await home.call("preview", rule=use()))["result"]
    assert found and found["off_at"]
    assert (await home.call("test", device_id=tv, rule=use("x")))["error"]["code"] == SAVED_GONE


async def test_a_trial_made_real_and_a_new_name_of_an_entity(home: Home, hass: HomeAssistant) -> None:
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("binary_sensor", "demo", "holidays").entity_id
    hass.states.async_set(entity, "off")
    until = (dt_util.utcnow() + timedelta(days=5)).isoformat()
    kept = [one({"rule": "entity", "entity": entity, "state": "on"})]
    await home.build({"lounge_tv": use(trial_until=until)}, use(trial_until=until), kept)
    for key in ("lounge_tv", "lamp"):
        assert (await home.call("trial/end", device_id=home.ids[key]))["success"]
    assert home.od.options["devices"][home.ids["lounge_tv"]] == use()
    assert home.od.options["groups"] == [{"label": home.label, **use()}]
    registry.async_update_entity(entity, new_entity_id="binary_sensor.no_school")
    hass.states.async_set("binary_sensor.no_school", "on")
    hass.states.async_remove(entity)
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=3))
    await hass.async_block_till_done()
    assert home.od.options["saved_conditions"][0]["condition"]["entity"] == "binary_sensor.no_school"
    await home.look()
    assert home.off() == ["lounge_tv", "lamp"]
    assert home.od.options["devices"] == {home.ids["lounge_tv"]: use()}
    # The log names every rule it is about.
    assert [line["name"] for line in home.manager.log if line["action"] == "rule_updated"] == ["Lounge Tv", "Kids"]


# ---------------------------------------------------------------------- history and files


async def test_history_is_about_the_rule_and_not_what_is_saved(home: Home) -> None:
    await home.build({"lounge_tv": PLUG})
    tv = home.ids["lounge_tv"]
    assert (await home.call("rule/set", device_id=tv, rule=use()))["success"]
    assert (await home.save(SCHOOL, saved="hol"))["success"]
    assert (await home.call("rule/set", device_id=tv, rule=PLUG))["success"]
    versions = (await home.call("rule/versions", device_id=tv))["result"]
    # The change of what is saved is no version, and the one with it is shown as it would work today.
    assert [one["rule"] for one in versions] == [PLUG, use(condition=SCHOOL), PLUG]
    back = {"device_id": tv, "today": versions[0]["id"], "version": versions[1]["id"]}
    answer = await home.call("rule/back", **back)
    assert answer["success"] and home.od.options["devices"][tv] == use()
    assert (await home.call("undo", undo=answer["result"]["undo"]))["success"]
    assert home.od.options["devices"][tv] == PLUG
    # Deleted since: it is shown as gone, and cannot be used.
    assert (await home.call("saved/remove", saved="hol"))["success"]
    versions = (await home.call("rule/versions", device_id=tv))["result"]
    old = next(one for one in versions if one["rule"]["rule"] == "saved")
    assert "condition" not in old["rule"]
    answer = await home.call("rule/back", device_id=tv, today=versions[0]["id"], version=old["id"])
    assert answer["error"]["code"] == SAVED_GONE and home.od.options["devices"][tv] == PLUG


async def exported(home: Home) -> dict[str, Any]:
    return (await home.call("export"))["result"]


async def test_a_file_brings_them_along(home: Home) -> None:
    await home.build({"lounge_tv": use(), "radio": use("night")}, saved=[one(HOLIDAYS), one(NIGHT, "night", "Night")])
    file = await exported(home)
    assert file["saved_conditions"] == home.od.options["saved_conditions"]
    assert [item["rule"] for item in file["rules"]] == [use(), use("night")]
    # The same here: nothing to import.
    found = (await home.call("import/check", text=json.dumps(file)))["result"]["items"]
    assert [item["status"] for item in found] == ["same", "same"]
    # Changed here since: the one of the file comes beside it, and the one that is here stays.
    assert (await home.save(SCHOOL, saved="hol"))["success"]
    before = dict(home.od.options)
    found = (await home.call("import/check", text=json.dumps(file)))["result"]["items"]
    assert [item["status"] for item in found] == ["replace", "same"]
    assert found[0]["brings"] == [{"name": "School holidays", "as": "School holidays 2"}]
    assert found[0]["rule"]["condition"] == HOLIDAYS
    answer = await home.call("import/apply", text=json.dumps(file), rules=[0])
    assert answer["success"], answer
    kept = home.od.options["saved_conditions"]
    assert [(one["name"], one["condition"]) for one in kept] == [
        ("School holidays", SCHOOL),
        ("Night", NIGHT),
        ("School holidays 2", HOLIDAYS),
    ]
    assert home.od.options["devices"][home.ids["lounge_tv"]] == use(kept[2]["id"])
    assert (await home.call("undo", undo=answer["result"]["undo"]))["success"]
    assert dict(home.od.options) == before


async def test_a_file_of_another_house(home: Home) -> None:
    await home.build({"lounge_tv": PLUG}, saved=[one(NIGHT, "mine", "night"), one(SCHOOL, "hol", "Mine too")])
    file = await exported(home)
    del file["saved_conditions"]
    device = file["rules"][0]["device"]
    follows = {"rule": "follows", "device": "there"}
    file["rules"] = [
        {"device": device, "rule": use("n", join="or", second=use("f"))},
        {"device": {"id": "there", "name": "Radio", "integration": "fake_tv"}, "rule": use("n")},
    ]
    file["saved_conditions"] = [one(NIGHT, "n", "Night"), one(follows, "f", "With"), one(PLUG, "bad", "Bad")]
    dr.async_get(home.hass).async_update_device(home.ids["radio"], name_by_user="Radio")
    answer = await home.call("import/apply", text=json.dumps(file), rules=[0, 1])
    assert answer["success"], answer
    kept = home.od.options["saved_conditions"]
    # An equal one with that name is here: that one is used. The device it follows is the one here.
    assert [one["name"] for one in kept] == ["night", "Mine too", "With"]
    assert kept[2]["condition"] == {"rule": "follows", "device": home.ids["radio"]}
    rules = home.od.options["devices"]
    assert rules[home.ids["radio"]] == use("mine")
    assert rules[home.ids["lounge_tv"]] == use("mine", join="or", second=use(kept[2]["id"]))
    # What is not in the file is never one that happens to be here, and one that is none is none.
    for wrong in ("hol", "bad"):
        file["rules"] = [{"device": device, "rule": use(wrong)}]
        (item,) = (await home.call("import/check", text=json.dumps(file)))["result"]["items"]
        assert (item["status"], item["problem"]) == ("refused", SAVED_GONE)


async def test_a_file_that_is_too_much(home: Home) -> None:
    full = [one(NIGHT, f"i{number}", f"n{number}") for number in range(MAX_SAVED)]
    await home.build({"lounge_tv": PLUG}, saved=full)
    file = await exported(home)
    device = file["rules"][0]["device"]
    file |= {"rules": [{"device": device, "rule": use()}], "saved_conditions": [one(HOLIDAYS)]}
    (item,) = (await home.call("import/check", text=json.dumps(file)))["result"]["items"]
    assert (item["status"], item["problem"]) == ("refused", SAVED_TOO_MANY)
    file["saved_conditions"] = [one({**HOLIDAYS, "states": ["x"] * 5000})]
    (item,) = (await home.call("import/check", text=json.dumps(file)))["result"]["items"]
    assert item["problem"] == SAVED_GONE
    for wrong in ([one(HOLIDAYS)] * (MAX_SAVED + 1), [{"id": "x"}], "x"):
        file["saved_conditions"] = wrong
        assert (await home.call("import/check", text=json.dumps(file)))["error"]["code"] == "import_invalid"


# ---------------------------------------------------------------------- who sees what


async def test_its_name_is_for_administrators(home: Home, hass: HomeAssistant) -> None:
    from custom_components.off_duty.access import for_reader  # noqa: PLC0415

    secret = one({"rule": "calendar", "entity": "calendar.work", "word": "Dentist"}, "secretid", "Secretname")
    hass.states.async_set("calendar.work", "off")
    attribute = {"rule": "attribute", "entity": "climate.x", "attribute": "mode", "state": "Secretstate"}
    hass.states.async_set("climate.x", "heat", {"mode": "Secretstate"})
    saved = [secret, one(attribute, "second", "Secretname two")]
    await home.build({"lounge_tv": use("secretid"), "radio": use("second")}, use("secretid"), saved, show_reason=True)
    assert home.off() == ["radio"]
    snapshot = home.manager.snapshot()
    assert snapshot["saved_conditions"] == saved
    text = json.dumps(for_reader(snapshot))
    for word in ("Secretname", "secretid", "Dentist", "Secretstate", "saved_conditions"):
        assert word not in text, word
    assert '"entity": "calendar.work"' in text
    lines = json.dumps(home.manager.log) + home.entries["radio"].title
    assert "Secretname" not in lines and "secretid" not in lines
    found = json.dumps(await async_get_config_entry_diagnostics(hass, home.od))
    for word in ("Secretname", "secretid", "Dentist", "Secretstate", "calendar.work"):
        assert word not in found, word
    assert '"saved": "saved_1"' in found


def test_every_refusal_has_a_text() -> None:
    from custom_components.off_duty import const  # noqa: PLC0415

    keys = {value for name, value in vars(const).items() if name.startswith("SAVED_") and isinstance(value, str)}
    assert keys <= set(_REFUSED) and len(keys) == 6
