"""A rule as an automation to copy: Home Assistant accepts it, and it does what the rule does.

Off Duty and the automation run side by side here, with the same entities and the same clock. After each step the helper
of the automation has to be on exactly when Off Duty says that the device is off duty.
"""

from __future__ import annotations

import asyncio
import random
from datetime import datetime, timedelta
from typing import Any
from zoneinfo import ZoneInfo

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.automation.config import async_validate_config_item
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import parse_yaml
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty import copy_yaml
from custom_components.off_duty.const import RULES
from custom_components.off_duty.copy_yaml import NEVER, NOTES, REASONS, TELLS, Refused, automation
from custom_components.off_duty.rules import everything
from custom_components.off_duty.websocket import RULE_SCHEMA

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

HELPER = "input_boolean.lounge_tv_off_duty"
ZONE = ZoneInfo("Europe/London")
GONE = "unavailable"


@pytest.fixture
async def tv(hass: HomeAssistant) -> str:
    await hass.config.async_update(time_zone="Europe/London", latitude=57.5, longitude=-4.2)
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    return device_id(hass, "lounge_tv")


async def _ask(client: Any, **target: str) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/yaml", **target})
    return await client.receive_json()


def _of(hass: HomeAssistant, rule: dict[str, Any], name: str = "Lounge TV") -> dict[str, Any]:
    """The automation as somebody pastes it: through its text and back."""
    made, notes = automation(hass, RULE_SCHEMA(rule), name, HELPER)
    assert set(notes) <= set(NOTES)
    return parse_yaml(copy_yaml.text(made))


async def _pasted(hass: HomeAssistant, config: dict[str, Any]) -> None:
    """Home Assistant takes it as it is, and it runs."""
    assert await async_validate_config_item(hass, "made", config)
    assert await async_setup_component(
        hass, "input_boolean", {"input_boolean": {HELPER.partition(".")[2]: {"initial": False}}}
    )
    assert await async_setup_component(hass, "automation", {"automation": [{**config, "id": "made"}]})
    await hass.async_block_till_done()
    states = hass.states.async_all("automation")
    assert [state.state for state in states] == ["on"], "Home Assistant refused the automation"
    # The event of the editor's save button.
    hass.bus.async_fire("automation_reloaded")
    await _settle(hass)


async def _settle(hass: HomeAssistant) -> None:
    """Let what is running run until it waits. Not `async_block_till_done`: that waits for a run that waits itself."""
    for _ in range(60):
        await asyncio.sleep(0)


async def _side_by_side(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    tv: str,
    rule: dict[str, Any],
    steps: list[Any],
    start: datetime,
) -> list[bool]:
    """Take the steps: a dict of states, or a time that passes. Gives what Off Duty said after each of them."""
    freezer.move_to(start)
    first, *rest = steps
    for entity, state in first.items():
        _put(hass, entity, state)
    od = await add_off_duty(hass, {tv: RULE_SCHEMA(rule)})
    await _pasted(hass, _of(hass, rule))
    said = []
    for at, step in enumerate([{}, *rest]):
        if isinstance(step, timedelta):
            freezer.tick(step)
            async_fire_time_changed(hass, dt_util.utcnow())
        else:
            for entity, state in step.items():
                _put(hass, entity, state)
        await _settle(hass)
        await od.runtime_data.async_evaluate()
        await _settle(hass)
        off = od.runtime_data.devices[tv].off_duty
        assert hass.states.get(HELPER).state == ("on" if off else "off"), (at, step, dt_util.now())
        said.append(off)
    # Nothing of it may go on after the test.
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)
    return said


def _put(hass: HomeAssistant, entity: str, state: Any) -> None:
    said, attributes = state if isinstance(state, tuple) else (state, {})
    if entity.startswith("person."):
        attributes = {"device_trackers": [f"device_tracker.{entity[7:]}"], **attributes}
    hass.states.async_set(entity, said, attributes)


def _m(minutes: float) -> timedelta:
    return timedelta(minutes=minutes)


PLUG = {"rule": "plug_off", "entity": "switch.plug"}
NIGHT = {"rule": "times", "start": "22:00", "end": "07:00"}
# Each rule, and the steps to take. The first step is what there is before Off Duty and the automation start.
SAME: dict[str, tuple[dict[str, Any], list[Any]]] = {
    "plug_off": (
        PLUG,
        [
            {"switch.plug": "on"},
            *({"switch.plug": s} for s in ("off", GONE, "off", GONE, "on", GONE, "unknown", "off")),
        ],
    ),
    "plug_power": (
        {"rule": "plug_power", "entity": "sensor.power", "watts": 5, "minutes": 10},
        [
            {"sensor.power": "3"},
            *(_m(6), {"sensor.power": "4"}, _m(5), {"sensor.power": "5"}, {"sensor.power": "2"}, _m(9)),
            *({"sensor.power": GONE}, _m(2), {"sensor.power": "1"}, {"sensor.power": GONE}, {"sensor.power": "80"}),
            *(
                _m(1),
                {"sensor.power": "4.9"},
                _m(9),
                {"sensor.power": "6"},
                _m(1),
                {"sensor.power": "4"},
                _m(9.5),
                _m(1),
            ),
        ],
    ),
    "plug_power_at_once": (
        {"rule": "plug_power", "entity": "sensor.power", "watts": 5, "minutes": 0},
        [{"sensor.power": "30"}, *({"sensor.power": s} for s in ("4", "5", "4.99", GONE, "2", "oops", "7", "1"))],
    ),
    "times": (NIGHT, [{}, *([_m(60)] * 30)]),
    "times_of_a_day": ({**NIGHT, "start": "09:00", "end": "17:30"}, [{}, *([_m(30)] * 50)]),
    "times_on_duty": ({**NIGHT, "on_duty": True}, [{}, *([_m(60)] * 30)]),
    "times_on_some_days": ({**NIGHT, "days": ["fri", "sun"]}, [{}, *([_m(60)] * 24 * 8)]),
    "times_all_day": ({**NIGHT, "start": "07:00", "days": ["tue", "sun"]}, [{}, *([_m(60)] * 24 * 8)]),
    "times_always": ({**NIGHT, "start": "07:00"}, [{}, *([_m(60)] * 30)]),
    "times_of_a_weekday": ({**NIGHT, "start": "08:00", "end": "12:00", "days": ["mon"]}, [{}, *([_m(60)] * 24 * 8)]),
    "dates": ({"rule": "dates", "start": "03-12", "end": "03-14"}, [{}, *([_m(360)] * 24)]),
    "dates_over_new_year": ({"rule": "dates", "start": "11-01", "end": "03-11"}, [{}, *([_m(360)] * 12)]),
    "sun_down": (
        {"rule": "sun_down"},
        [{"sun.sun": "above_horizon"}, {"sun.sun": "below_horizon"}, {"sun.sun": GONE}, {"sun.sun": "above_horizon"}],
    ),
    "sun_below": (
        {"rule": "sun_down", "below": -3.5},
        [{"sun.sun": ("above_horizon", {"elevation": 10})}]
        + [{"sun.sun": ("below_horizon", {"elevation": e})} for e in (-3, -3.5, -3.6, -20, -3.4)],
    ),
    "entity": (
        {"rule": "entity", "entity": "sensor.mode", "state": "Eco"},
        [{"sensor.mode": "Eco"}, *({"sensor.mode": s} for s in ("on", GONE, "eco", "heat", "Eco", GONE, "on"))],
    ),
    "entity_states": (
        {"rule": "entity", "entity": "sensor.mode", "states": ["off", "stand by", "no"]},
        [{"sensor.mode": "on"}, *({"sensor.mode": s} for s in ("off", "no", "on", "stand by", "unknown", "on"))],
    ),
    "number": (
        {"rule": "number", "entity": "sensor.lux", "above": 40, "minutes": 0},
        [{"sensor.lux": "3"}, *({"sensor.lux": s} for s in ("40", "40.5", "none", "39", GONE, "50"))],
    ),
    "number_for_a_while": (
        {"rule": "number", "entity": "sensor.lux", "above": 40, "minutes": 2.5},
        [{"sensor.lux": "3"}, {"sensor.lux": "41"}, _m(2), {"sensor.lux": "60"}, _m(1), {"sensor.lux": "40"}, _m(3)],
    ),
    "attribute": (
        {"rule": "attribute", "entity": "climate.x", "attribute": "current temperature", "below": 18, "minutes": 0},
        [{"climate.x": ("heat", {"current temperature": 20})}]
        + [{"climate.x": ("heat", {"current temperature": t})} for t in (18, 17.5, None, 21, 3)]
        + [{"climate.x": ("heat", {})}, {"climate.x": ("off", {"current temperature": 30})}],
    ),
    "not": (
        {"rule": "not", "condition": {"rule": "entity", "entity": "sensor.mode", "state": "home"}},
        [{"sensor.mode": "home"}, *({"sensor.mode": s} for s in ("away", GONE, "home", "unknown", "away"))],
    ),
    "away": (
        {"rule": "away", "person": "person.alex", "minutes": 5},
        [{"person.alex": "home"}]
        + [{"person.alex": "not_home"}, _m(3), {"person.alex": "Work"}, _m(3), {"person.alex": GONE}, _m(3)]
        + [{"person.alex": "home"}, {"person.alex": "Work"}, _m(1), {"person.alex": "home"}, _m(9)],
    ),
    "everybody_away": (
        {"rule": "away", "minutes": 5},
        [{"person.alex": "home", "person.sam": "Work"}]
        + [{"person.alex": "not_home"}, _m(6), {"person.sam": GONE}, {"person.alex": "home"}, {"person.alex": "Work"}]
        + [_m(6), {"person.sam": "Work"}, _m(4), {"person.sam": "home"}, {"person.sam": "Work"}, _m(6)],
    ),
    "calendar": (
        {"rule": "calendar", "entity": "calendar.trips"},
        [{"calendar.trips": "off"}, *({"calendar.trips": s} for s in ("on", GONE, "off", "on"))],
    ),
    "combined": (
        {
            "rule": "combined",
            "join": "or",
            "conditions": [
                {"join": "and", "conditions": [PLUG, NIGHT]},
                {"rule": "entity", "entity": "input_select.mode", "state": "Away"},
            ],
        },
        [{"switch.plug": "off", "input_select.mode": "Home"}, _m(700), {"switch.plug": "on"}]
        + [{"input_select.mode": "Away"}, {"switch.plug": "off"}, {"input_select.mode": "Home"}, _m(600)],
    ),
    "unless": (
        {
            "rule": "unless",
            "condition": {**PLUG, "join": "or", "second": NIGHT},
            "unless": [
                {"rule": "calendar", "entity": "calendar.films"},
                {"rule": "times", "start": "02:00", "end": "03:00", "on_duty": False},
            ],
        },
        [{"switch.plug": "off", "calendar.films": "off"}, {"calendar.films": "on"}, {"calendar.films": "off"}]
        + [{"switch.plug": "on"}, *([_m(60)] * 18), {"switch.plug": "off"}],
    ),
}


@pytest.mark.parametrize("which", SAME)
async def test_it_does_what_the_rule_does(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str, which: str
) -> None:
    rule, steps = SAME[which]
    # A Wednesday, in winter time.
    said = await _side_by_side(hass, freezer, tv, rule, steps, datetime(2026, 3, 11, 10, 0, tzinfo=ZONE))
    assert which == "times_always" or set(said) == {True, False}


@pytest.mark.parametrize("seed", range(6))
async def test_any_order_of_things(hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str, seed: int) -> None:
    """Whatever happens in whatever order: with a power sensor, which has the most to get wrong."""
    pick = random.Random(seed)
    says = lambda: {"sensor.power": pick.choice(["1", "4", "5", "9", GONE])}  # noqa: E731
    steps = [{"sensor.power": "9"}, *(says() if pick.random() < 0.5 else _m(pick.randint(1, 7)) for _ in range(120))]
    rule = {"rule": "plug_power", "entity": "sensor.power", "watts": 5, "minutes": 10}
    assert True in await _side_by_side(hass, freezer, tv, rule, steps, datetime(2026, 3, 11, 10, 0, tzinfo=ZONE))


@pytest.mark.parametrize("day", ["2026-03-20", "2026-06-20", "2026-12-20"])
async def test_the_sun_with_minutes(hass: HomeAssistant, freezer: FrozenDateTimeFactory, tv: str, day: str) -> None:
    rule = {"rule": "sun_down", "start_offset": 45, "end_offset": -20}
    start = datetime.fromisoformat(f"{day}T12:00").replace(tzinfo=ZONE)
    said = await _side_by_side(hass, freezer, tv, rule, [{"sun.sun": "above_horizon"}, *([_m(7)] * 210)], start)
    assert set(said) == {True, False}


async def test_a_sun_that_is_on_another_day(hass: HomeAssistant, tv: str) -> None:
    """Sunset and four hours is after midnight in summer: Home Assistant's condition would go by the wrong sunset."""
    for fields in ({"start_offset": 240}, {"start_offset": -5, "end_offset": -300}):
        assert _reason(hass, {"rule": "sun_down", **fields}) == "sun"
    await hass.config.async_update(latitude=70.0)
    assert _reason(hass, {"rule": "sun_down", "start_offset": 5}) == "sun"
    assert _of(hass, {"rule": "sun_down"})


def _reason(hass: HomeAssistant, rule: dict[str, Any]) -> str:
    with pytest.raises(Refused) as refused:
        automation(hass, rule, "Lounge TV", HELPER)
    assert refused.value.reason in REASONS
    return refused.value.reason


LAST = {"rule": "plug_power", "entity": "sensor.x", "watts": 5, "minutes": 5}


@pytest.mark.parametrize(
    ("rule", "reason"),
    [
        ({"rule": "switch"}, "by_hand"),
        ({"rule": "manual"}, "by_hand"),
        ({"rule": "must_stay_on", "entity": "switch.x"}, "stays_on"),
        ({"rule": "follows", "device": "x"}, "follows"),
        ({"rule": "idle", "entity": "light.x", "hours": 5}, "idle"),
        ({"rule": "room", "room": "attic", "minutes": 10}, "room"),
        ({"rule": "gone", "device": "x", "minutes": 10}, "gone"),
        ({"rule": "no_answer", "host": "192.0.2.7"}, "no_answer"),
        ({"rule": "template", "template": "{{ true }}"}, "template"),
        ({**NIGHT, "rule": "weeks", "weeks": "odd"}, "weeks"),
        ({**NIGHT, "rule": "weeks", "public_holidays": "skip"}, "public_holidays"),
        ({"rule": "calendar", "entity": "calendar.x", "word": "bin"}, "word"),
        ({"rule": "attribute", "entity": "media_player.x", "attribute": "source", "state": "TV"}, "attribute"),
        ({"rule": "attribute", "entity": "climate.x", "attribute": "it's", "above": 5, "minutes": 0}, "attribute"),
        ({**LAST, "join": "and", "second": NIGHT}, "minutes"),
        ({**NIGHT, "join": "or", "second": {"rule": "away"}}, "minutes"),
        ({"rule": "not", "condition": {"rule": "away", "person": "person.x"}}, "minutes"),
        ({"rule": "away"}, "nobody"),
        ({"rule": "entity", "entity": "sensor.x", "state": "input_text.secret"}, "text"),
        # One condition that cannot be told is enough, also in an exception.
        ({**PLUG, "join": "or", "second": {"rule": "switch"}}, "by_hand"),
        (
            {
                "rule": "unless",
                "condition": PLUG,
                "unless": [{"rule": "calendar", "entity": "calendar.x", "word": "a"}],
            },
            "word",
        ),
    ],
)
async def test_a_reason_and_no_half_automation(hass: HomeAssistant, rule: dict[str, Any], reason: str) -> None:
    assert _reason(hass, rule if rule.get("second", {}).get("rule") == "switch" else RULE_SCHEMA(rule)) == reason


def test_every_kind_was_decided_on() -> None:
    """A new kind of rule fails here. Until somebody decides it is refused: see the next test."""
    shapes = {"combined", "unless", "not", "attribute", "weeks"}
    assert set(TELLS) | set(NEVER) | shapes >= set(RULES)
    assert not set(TELLS) & set(NEVER)
    tried = {condition["rule"] for rule, _ in SAME.values() for condition in everything(rule)}
    assert tried == set(TELLS), "every kind that is told is held against Off Duty above"


async def test_what_nobody_decided_on_is_refused(hass: HomeAssistant) -> None:
    for rule in (
        {"rule": "something_new"},
        {**PLUG, "join": "and", "second": {"rule": "something_new"}},
        {**PLUG, "a_new_key": 5},
        {**NIGHT, "end": "a quarter past"},
        {"rule": "not"},
        {"rule": "attribute"},
        {"rule": "weeks"},
        {"rule": "plug_off", "entity": "nothing"},
        {"rule": "number", "entity": "sensor.x", "minutes": 0, "above": float("nan")},
        {"rule": "unless"},
        {},
    ):
        assert _reason(hass, rule) == "kind", rule


NASTY = "Bob's \"TV\": {{ 1 / 0 }}\n- !secret x # no: 'yes'\u2028&a *b %"


async def test_texts_of_a_user_stay_texts(hass: HomeAssistant, tv: str) -> None:
    """A name or a state can be anything. It is read back as it was, and nothing in it is a template or a tag."""
    for state in (NASTY.replace("\n", " "), "off", "Yes", "1", "1:30", "null", "~", "{{ states }}", "- x", "é☃"):
        config = _of(hass, {"rule": "entity", "entity": "sensor.x", "state": state}, NASTY)
        assert config["alias"] == f"Off Duty: {NASTY}"
        found = config["actions"][-1]["if"][0]["state"]
        found = [found] if isinstance(found, str) else found
        assert state in found and len(found) == len(set(found))
        assert await async_validate_config_item(hass, "made", config)


async def test_only_modern_keys(hass: HomeAssistant, tv: str) -> None:
    _put(hass, "person.alex", "home")
    for rule, _ in SAME.values():
        config = _of(hass, rule)
        assert list(config)[:5] == ["alias", "triggers", "actions", "mode", "max"]
        assert "&id" not in copy_yaml.text(automation(hass, RULE_SCHEMA(rule), "Lounge TV", HELPER)[0])
        written = str(config)
        assert not any(f"'{old}':" in written for old in ("platform", "service", "trigger_", "data_template"))


async def test_the_command(hass: HomeAssistant, tv: str, hass_ws_client: Any) -> None:
    """What the panel gets: the text, what is not in it, and the one that asks Off Duty. Nothing private."""
    label = lr.async_get(hass).async_create("Seasonal").label_id
    room = ar.async_get(hass).async_create("Attic").id
    rule = {
        **PLUG,
        "wait": 12,
        "automations": ["automation.private_one"],
        "run_before": "script.private_two",
        "checklist": "todo.private_six",
        "checklist_off": ["private seven"],
        "note": "private three",
        "stored_at": "private four",
        "trial_until": "2099-01-01T00:00:00+00:00",
    }
    groups = [{"label": label, **NIGHT}, {"area": room, "rule": "template", "template": "{{ 'private five' }}"}]
    od = await add_off_duty(hass, {tv: rule}, groups=groups)
    before = dict(od.options)
    client = await hass_ws_client(hass)
    answer = (await _ask(client, device_id=tv))["result"]
    assert (answer["name"], answer["helper"], answer["wait"]) == ("Lounge Tv", HELPER, 12)
    assert answer["notes"] == ["wait", "acts", "trial"] and "refused" not in answer
    assert parse_yaml(answer["yaml"])["triggers"][0] == {"trigger": "state", "entity_id": "switch.plug", "to": None}
    seasonal = (await _ask(client, label=label))["result"]
    assert seasonal["helper"] == "input_boolean.seasonal_off_duty" and seasonal["notes"] == []
    assert parse_yaml(seasonal["beside"])["triggers"][0]["target"] == {"label_id": label}
    attic = (await _ask(client, area=room))["result"]
    assert attic["refused"] == "template" and "yaml" not in attic
    assert "private" not in str([answer, seasonal, attic])
    assert (await _ask(client, device_id="other"))["error"]["code"] == "not_found"
    assert (await _ask(client, label="other"))["error"]["code"] == "not_found"
    assert dict(od.options) == before


async def test_only_for_administrators(
    hass: HomeAssistant, tv: str, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {tv: PLUG})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _ask(client, device_id=tv))["error"]["code"] == "unauthorized"


@pytest.mark.parametrize("target", ["device", "label"])
async def test_the_one_beside_off_duty(hass: HomeAssistant, tv: str, hass_ws_client: Any, target: str) -> None:
    """It says when the device goes off duty and when it is back, whatever its rule is."""
    hass.states.async_set("switch.plug", "on")
    rule = {"rule": "template", "template": "{{ is_state('switch.plug', 'off') }}"}
    label = lr.async_get(hass).async_create("Seasonal").label_id
    if target == "label":
        dr.async_get(hass).async_update_device(tv, labels={label})
        od = await add_off_duty(hass, {}, groups=[{"label": label, **rule}])
        answer = await _ask(await hass_ws_client(hass), label=label)
    else:
        od = await add_off_duty(hass, {tv: rule})
        answer = await _ask(await hass_ws_client(hass), device_id=tv)
        assert "entity_id: binary_sensor.off_duty_lounge_tv" in answer["result"]["beside"]
    assert "&id" not in answer["result"]["beside"]
    config = parse_yaml(answer["result"]["beside"])
    assert await async_validate_config_item(hass, "made", config)
    calls = async_capture_events(hass, "call_service")
    assert await async_setup_component(hass, "persistent_notification", {})
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    for state in ("off", "on"):
        hass.states.async_set("switch.plug", state)
        await hass.async_block_till_done()
        await evaluate(hass, od)
        await _settle(hass)
    said = [e.data["service_data"]["message"] for e in calls if e.data["domain"] == "persistent_notification"]
    assert said == ["Lounge Tv went off duty", "Lounge Tv came back on duty"]
    await hass.services.async_call("automation", "turn_off", {"entity_id": "all"}, blocking=True)


async def test_the_one_of_a_device_that_must_stay_on(hass: HomeAssistant, tv: str, hass_ws_client: Any) -> None:
    await add_off_duty(hass, {tv: {"rule": "must_stay_on", "entity": "switch.plug"}})
    answer = (await _ask(await hass_ws_client(hass), device_id=tv))["result"]
    assert answer["refused"] == "stays_on"
    config = parse_yaml(answer["beside"])
    assert [t["trigger"] for t in config["triggers"]] == ["off_duty.went_missing", "off_duty.was_switched_off"]
    assert config["triggers"][0]["target"] == {"entity_id": "binary_sensor.off_duty_lounge_tv_missing"}
    assert await async_validate_config_item(hass, "made", config)
