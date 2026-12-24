"""The template rule: a device is off duty while a template of Home Assistant gives true."""

from __future__ import annotations

import logging
import re
import time
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty import templates
from custom_components.off_duty.const import MAX_TEMPLATE_LENGTH
from custom_components.off_duty.names import why
from custom_components.off_duty.rules import PowerTrack, combine, rule_says_off
from custom_components.off_duty.websocket import _REFUSED

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 24, 12, 0, tzinfo=UTC)
AWAY = "input_boolean.house_away"
COLD = "sensor.outside_temperature"
TEXT = "{{ is_state('input_boolean.house_away', 'on') and states('sensor.outside_temperature') | float(0) < 2 }}"
RULE = {"rule": "template", "template": TEXT}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
# The entity of the fake integration's device, which a rule for that device must not read.
OWN = "sensor.garden_fountain"
PANEL = (Path(__file__).parent.parent / "custom_components/off_duty/www/off-duty-panel.js").read_text(encoding="utf-8")


def _house(hass: HomeAssistant, away: str = "off", degrees: str = "8") -> None:
    hass.states.async_set(AWAY, away)
    hass.states.async_set(COLD, degrees)


async def _fountain(hass: HomeAssistant, rule: dict[str, Any] | None, **options: Any):
    install_fake(hass)
    fountain = await add_fake_entry(hass, ["garden_fountain"])
    dev = device_id(hass, "garden_fountain")
    od = await add_off_duty(hass, {dev: rule} if rule else {}, boot_delay=0, **options)
    return fountain, od, dev


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _settle(hass: HomeAssistant) -> None:
    """Let Home Assistant work the templates out, and Off Duty act on them.

    Off Duty acts at once, unless it did so less than a second ago: then at the end of that second.
    """
    await hass.async_block_till_done()
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1.5))
    await hass.async_block_till_done()


def _renders(od: MockConfigEntry, dev: str, index: int = 0) -> int:
    return od.runtime_data.templates._templates[(dev, index)]._renders


# ---------------------------------------------------------------------- the pure check


def test_the_rule_is_off_duty_while_its_template_is_true() -> None:
    says = {"entity_state": None, "sun_state": None, "switch_on": False, "local": NOW, "now": NOW}
    assert rule_says_off(RULE, **says, track=PowerTrack(), template_true=True) == (True, "Its template is true")
    assert rule_says_off(RULE, **says, track=PowerTrack(), template_true=False) == (False, "")
    assert rule_says_off(RULE, **says, track=PowerTrack()) == (False, "")
    both = {**PLUG_OFF, "join": "and", "second": RULE}
    answers = [(True, "Its plug is off (switch.plug)"), (True, "Its template is true")]
    assert combine(both, answers) == (True, "Its plug is off (switch.plug) and its template is true")


# ---------------------------------------------------------------------- off duty and back


async def test_true_is_off_duty_at_once_and_false_is_back_on_duty(hass: HomeAssistant) -> None:
    """Home Assistant works the template out when an entity it reads changes: nothing waits for the 15 second pass."""
    _house(hass)
    fountain, od, dev = await _fountain(hass, RULE)
    state = od.runtime_data.devices[dev]
    assert not state.off_duty and not state.problem
    assert fountain.state is ConfigEntryState.LOADED

    hass.states.async_set(AWAY, "on")
    await _settle(hass)
    assert not state.off_duty, "away, but not cold"
    hass.states.async_set(COLD, "1.5")
    await _settle(hass)
    assert state.off_duty and state.reason == "Its template is true"
    assert fountain.state is ConfigEntryState.NOT_LOADED
    assert od.runtime_data.attributes(state)["rule"] == "template"

    hass.states.async_set(AWAY, "off")
    await _settle(hass)
    assert not state.off_duty
    # The boot delay is 0 here, and the debouncer holds a second pass back for a second.
    await evaluate(hass, od)
    assert fountain.state is ConfigEntryState.LOADED
    assert [line["action"] for line in od.runtime_data.log] == ["off_duty", "unloaded", "on_duty", "set_up"]


async def test_the_pass_every_15_seconds_does_not_work_the_template_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _house(hass, "on")
    _fountain_entry, od, dev = await _fountain(hass, RULE)
    before = _renders(od, dev)
    for _ in range(8):
        freezer.tick(timedelta(seconds=15))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert _renders(od, dev) == before
    hass.states.async_set("sensor.something_else", "1")
    await _settle(hass)
    assert _renders(od, dev) == before, "it reads two entities, and listens to those only"
    hass.states.async_set(COLD, "7")
    await _settle(hass)
    assert _renders(od, dev) > before


async def test_a_template_with_the_clock_is_worked_out_every_minute(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-24 12:00:30+00:00")
    rule = {"rule": "template", "template": "{{ now().minute >= 2 }}"}
    fountain, od, dev = await _fountain(hass, rule)
    state = od.runtime_data.devices[dev]
    assert not state.off_duty
    for _ in range(2):
        freezer.tick(timedelta(minutes=1))
        async_fire_time_changed(hass)
        await _settle(hass)
    assert state.off_duty
    assert fountain.state is ConfigEntryState.NOT_LOADED


async def test_as_second_condition(hass: HomeAssistant) -> None:
    _house(hass, "on", "1")
    hass.states.async_set("switch.plug", "on")
    fountain, od, dev = await _fountain(hass, {**PLUG_OFF, "join": "and", "second": RULE})
    state = od.runtime_data.devices[dev]
    assert not state.off_duty, "true, but its plug is on"
    hass.states.async_set("switch.plug", "off")
    await _settle(hass)
    assert state.off_duty and state.reason == "Its plug is off (switch.plug) and its template is true"
    hass.states.async_set(COLD, "5")
    await _settle(hass)
    assert not state.off_duty
    assert od.runtime_data.templates.answer(dev, 1) is not None
    assert od.runtime_data.templates.answer(dev, 0) is None
    assert fountain.state is ConfigEntryState.NOT_LOADED, "set up again on the next pass"


async def test_every_light_is_fine_for_a_device_without_lights(hass: HomeAssistant) -> None:
    hass.states.async_set("light.hall", "on")
    hass.states.async_set("light.porch", "off")
    rule = {"rule": "template", "template": "{{ states.light | selectattr('state', 'eq', 'on') | list | count == 0 }}"}
    fountain, od, dev = await _fountain(hass, rule)
    state = od.runtime_data.devices[dev]
    assert not state.off_duty and not state.problem
    hass.states.async_set("light.hall", "off")
    await _settle(hass)
    assert state.off_duty
    assert fountain.state is ConfigEntryState.NOT_LOADED


# ---------------------------------------------------------------------- nothing is unloaded by accident


@pytest.mark.parametrize(
    "text",
    [
        "{{ states('sensor.outside_temperature') | float < 2 }}",  # not a number, and no default
        "{{ is_state('input_boolean.house_away', 'on') or no_such_name < 2 }}",  # a name it does not know
        "{{ states.sensor.not_there.state == 'on' or is_state('input_boolean.house_away', 'off') }}",
        "{{ is_state('input_boolean.house_away', 'off' }}",  # does not compile
    ],
)
async def test_a_template_with_an_error_leaves_the_device_on_duty(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture, text: str
) -> None:
    _house(hass, "off", "warm")
    caplog.set_level(logging.DEBUG)
    fountain, od, dev = await _fountain(hass, {"rule": "template", "template": text})
    state = od.runtime_data.devices[dev]
    for _ in range(4):
        freezer.tick(timedelta(seconds=15))
        async_fire_time_changed(hass)
        await hass.async_block_till_done()
    assert not state.off_duty and state.problem == "template_error"
    assert od.runtime_data.snapshot()["devices"][0]["problem"] == "template_error"
    assert fountain.state is ConfigEntryState.LOADED
    # The rule shows the error. The log of Home Assistant stays as it is, at the start and on every pass.
    about = [r for r in caplog.records if re.search(r"template|off_duty|helpers\.event", r.name)]
    assert [r.getMessage() for r in about if r.levelno >= logging.WARNING] == []


async def test_an_error_keeps_the_last_answer(hass: HomeAssistant) -> None:
    _house(hass, "on", "1")
    text = "{{ is_state('input_boolean.house_away', 'on') and states('sensor.outside_temperature') | float < 2 }}"
    fountain, od, dev = await _fountain(hass, {"rule": "template", "template": text})
    state = od.runtime_data.devices[dev]
    assert state.off_duty and fountain.state is ConfigEntryState.NOT_LOADED

    hass.states.async_set(COLD, "broken")
    await _settle(hass)
    assert state.off_duty and state.problem == "template_error", "the sensor's fault says nothing about the fountain"
    hass.states.async_set(COLD, "9")
    await _settle(hass)
    assert not state.off_duty and not state.problem


@pytest.mark.parametrize("gone", ["unavailable", "unknown", None])
async def test_an_entity_without_a_state_keeps_the_last_answer(hass: HomeAssistant, gone: str | None) -> None:
    """With float(0) a thermometer that is unavailable reads as 0 degrees: true, but not an answer."""
    _house(hass, "on", "8")
    fountain, od, dev = await _fountain(hass, RULE)
    state = od.runtime_data.devices[dev]
    assert not state.off_duty

    if gone:
        hass.states.async_set(COLD, gone)
    else:
        hass.states.async_remove(COLD)
    await _settle(hass)
    assert od.runtime_data.templates.answer(dev, 0).true is True
    assert not state.off_duty and not state.problem
    assert fountain.state is ConfigEntryState.LOADED

    hass.states.async_set(COLD, "1")
    await _settle(hass)
    assert state.off_duty
    hass.states.async_set(COLD, "unavailable")
    hass.states.async_set(AWAY, "unavailable")
    await _settle(hass)
    assert od.runtime_data.templates.answer(dev, 0).true is False
    assert state.off_duty, "off duty until the entities say otherwise"
    assert fountain.state is ConfigEntryState.NOT_LOADED


@pytest.mark.parametrize(("text", "off"), [("banana", False), ("", False), ("3", True), ("0", False), ("on", True)])
async def test_only_yes_counts_as_true(hass: HomeAssistant, text: str, off: bool) -> None:
    """As Home Assistant reads the result of a template everywhere: a text that is not yes or no is no."""
    hass.states.async_set("input_text.answer", text)
    _fountain_entry, od, dev = await _fountain(
        hass, {"rule": "template", "template": "{{ states('input_text.answer') }}"}
    )
    state = od.runtime_data.devices[dev]
    assert state.off_duty is off and not state.problem


async def test_off_duty_stays_off_duty_over_a_restart(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    install_fake(hass)
    fountain = await add_fake_entry(hass, ["garden_fountain"])
    dev = device_id(hass, "garden_fountain")
    saved = {
        "rule": RULE,
        "off_duty": True,
        "reason": "Its template is true",
        "since": "2026-12-23T22:00:00.000123+00:00",
        "checks": [{"off": True, "reason": "Its template is true", "below_since": None}],
    }
    hass_storage["off_duty"] = {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}
    # The helpers the template reads are not there yet while Home Assistant starts.
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: RULE})
    state = od.runtime_data.devices[dev]
    await evaluate(hass, od)
    assert state.off_duty and not state.problem
    assert state.since == datetime(2026, 12, 23, 22, 0, 0, 123, tzinfo=UTC)

    _house(hass, "on", "1")
    hass.set_state(CoreState.running)
    od.runtime_data._started_cb(hass)
    await _settle(hass)
    assert state.off_duty and fountain.state is ConfigEntryState.NOT_LOADED
    assert [line["action"] for line in od.runtime_data.log] == ["unloaded"], "not logged as off duty again"


async def test_a_reload_starts_the_templates_again_and_stops_the_old_ones(hass: HomeAssistant) -> None:
    _house(hass, "on", "1")
    fountain, od, dev = await _fountain(hass, RULE)
    old = od.runtime_data
    assert fountain.state is ConfigEntryState.NOT_LOADED
    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 9})
    await hass.async_block_till_done()
    assert od.runtime_data is not old
    assert old.templates._trackers == [] and old.templates._templates == {}
    assert od.runtime_data.devices[dev].off_duty
    assert fountain.state is ConfigEntryState.NOT_LOADED
    assert [line["action"] for line in od.runtime_data.log] == ["off_duty", "unloaded"]

    last = od.runtime_data
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    assert last.templates._trackers == []


# ---------------------------------------------------------------------- what a template may read


@pytest.mark.parametrize(
    ("text", "refused", "about"),
    [
        (f"{{{{ is_state('{OWN}', 'unavailable') }}}}", "template_own_entity", OWN),
        (
            f"{{{{ states.sensor.garden_fountain.state | int(0) > 3 or is_state('{AWAY}', 'on') }}}}",
            "template_own_entity",
            OWN,
        ),
        (
            f"{{{{ expand('{OWN}', '{AWAY}') | selectattr('state', 'eq', 'on') | list | count > 0 }}}}",
            "template_own_entity",
            OWN,
        ),
        ("{{ states.sensor | selectattr('state', 'eq', '42') | list | count > 0 }}", "template_own_domain", "sensor"),
        ("{{ states | selectattr('state', 'eq', 'on') | list | count > 3 }}", "template_all_states", ""),
        (
            "{{ is_state('binary_sensor.off_duty_lounge_tv', 'on') }}",
            "template_off_duty_entity",
            "binary_sensor.off_duty_lounge_tv",
        ),
        ("{{ true }}", "template_nothing", ""),
        ("on", "template_nothing", ""),
        ("{{ 1 > }}", "template_error", "unexpected"),
        ("{{ states('sensor.outside_temperature') | float < 2 }}", "template_error", "ValueError"),
        ("{{ nothing_like_this }}", "template_error", "undefined"),
    ],
)
async def test_what_is_refused_when_a_rule_is_saved(
    hass: HomeAssistant, hass_ws_client: Any, text: str, refused: str, about: str
) -> None:
    hass.states.async_set(COLD, "warm")
    hass.states.async_set(AWAY, "off")
    hass.states.async_set("switch.plug", "on")
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    _fountain_entry, od, dev = await _fountain(hass, None)
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {tv: PLUG_OFF}})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)

    for rule in (
        {"rule": "template", "template": text},
        {**PLUG_OFF, "join": "or", "second": {"rule": "template", "template": text}},
    ):
        result = await _call(client, "rule/set", device_id=dev, rule=rule)
        assert result["error"]["code"] == refused
        assert result["error"]["message"] == _REFUSED[refused]
        key = "error" if refused == "template_error" else "entity"
        placeholders = result["error"].get("translation_placeholders") or {}
        assert about in placeholders.get(key, "") and (bool(about) or not placeholders)
    assert list(od.options["devices"]) == [tv]

    # The rule editor says the same while somebody types.
    said = (await _call(client, "device", device_id=dev, templates=[text]))["result"]["templates"][text.strip()]
    assert said["refused"] == refused and about in said["about"]
    assert said["error"] if refused == "template_error" else not said["error"]


async def test_too_long_or_empty_is_refused(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _house(hass)
    _fountain_entry, od, dev = await _fountain(hass, None)
    client = await hass_ws_client(hass)
    pad = " " * 3
    long = f"{{{{ is_state('{AWAY}', 'on') }}}}" + "{# #}" * 1000
    assert len(long) > MAX_TEMPLATE_LENGTH
    for text in (long, "", "   ", None, ["{{ 1 }}"]):
        rule = {"rule": "template", "template": text}
        assert (await _call(client, "rule/set", device_id=dev, rule=rule))["error"]["code"] == "invalid_format"
        assert (await _call(client, "device", device_id=dev, templates=[text]))["error"]["code"] == "invalid_format"
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "template"}))["error"][
        "code"
    ] == "invalid_format"
    # As many as a rule can have conditions, and no more.
    assert (await _call(client, "device", device_id=dev, templates=[TEXT] * 6))["success"]
    assert (await _call(client, "device", device_id=dev, templates=[TEXT] * 7))["error"]["code"] == "invalid_format"
    assert od.options["devices"] == {}

    fits = long[:MAX_TEMPLATE_LENGTH]
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "template", "template": pad + fits + pad}))[
        "success"
    ]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == {"rule": "template", "template": fits}, "kept without the spaces around it"


async def test_the_rule_is_checked_for_every_device_it_is_saved_for(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """A template that is fine for the fountain reads the TV's own entity."""
    hass.states.async_set("switch.plug", "on")
    install_fake(hass)
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["office_printer"])
    tv, printer = device_id(hass, "lounge_tv"), device_id(hass, "office_printer")
    _fountain_entry, od, dev = await _fountain(hass, None)
    client = await hass_ws_client(hass)
    rule = {"rule": "template", "template": "{{ states('sensor.lounge_tv') | int(0) > 50 }}"}

    result = await _call(client, "rule/set", device_id=dev, rule=rule, also=[printer, tv])
    assert result["error"]["code"] == "template_own_entity"
    assert result["error"]["translation_placeholders"] == {"entity": "sensor.lounge_tv", "name": "Lounge Tv"}
    assert od.options["devices"] == {}, "all of them are saved, or none"

    assert (await _call(client, "rule/set", device_id=dev, rule=rule, also=[printer]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"] == {dev: rule, printer: rule}
    assert od.runtime_data.templates.answer(printer, 0).true is False


async def test_a_template_that_comes_to_read_its_own_integration_leaves_the_device_on_duty(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    """A template chooses what it reads while it runs. This one only looks at the fountain's sensor when the helper is on."""
    hass.states.async_set(AWAY, "off")
    text = f"{{{{ is_state('{AWAY}', 'on') and states('{OWN}') != 'never' }}}}"
    fountain, od, dev = await _fountain(hass, None)
    client = await hass_ws_client(hass)
    assert (await _call(client, "rule/set", device_id=dev, rule={"rule": "template", "template": text}))["success"]
    await hass.async_block_till_done()
    state = od.runtime_data.devices[dev]
    assert not state.off_duty and not state.problem

    hass.states.async_set(AWAY, "on")
    await _settle(hass)
    assert od.runtime_data.templates.answer(dev, 0).true is True
    assert not state.off_duty and state.problem == "template_own_entity"
    assert fountain.state is ConfigEntryState.LOADED, "unloaded, its own sensor could never make the template false"
    assert od.runtime_data.log == []

    hass.states.async_set(AWAY, "off")
    await _settle(hass)
    assert not state.off_duty and not state.problem


async def test_what_it_listens_to_is_looked_at_even_when_the_result_stays_the_same(hass: HomeAssistant) -> None:
    """Home Assistant only tells when the result changes. Here it stays true while the template starts to read every entity."""
    hass.states.async_set(AWAY, "on")
    hass.states.async_set("input_boolean.wide", "off")
    text = (
        "{% if is_state('input_boolean.wide', 'on') %}{{ states | list | count > 0 }}"
        f"{{% else %}}{{{{ is_state('{AWAY}', 'on') }}}}{{% endif %}}"
    )
    fountain, od, dev = await _fountain(hass, {"rule": "template", "template": text})
    state = od.runtime_data.devices[dev]
    assert state.off_duty and fountain.state is ConfigEntryState.NOT_LOADED

    hass.states.async_set("input_boolean.wide", "on")
    await _settle(hass)
    assert od.runtime_data.templates.answer(dev, 0).true is True
    assert not state.off_duty and state.problem == "template_all_states"
    assert od.runtime_data.log[-1]["reason"] == "Its rule no longer works"


async def test_the_template_of_a_hub_may_read_its_own_entities(hass: HomeAssistant, hass_ws_client: Any) -> None:
    """A hub is never unloaded, so nothing is taken away from the template."""
    install_fake(hass, "mqtt")
    await add_fake_entry(hass, ["bridge"], "mqtt")
    dev = device_id(hass, "bridge", "mqtt")
    od = await add_off_duty(hass, {})
    rule = {"rule": "template", "template": "{{ states('sensor.bridge') | int(0) == 42 }}"}
    assert (await _call(await hass_ws_client(hass), "rule/set", device_id=dev, rule=rule))["success"]
    await hass.async_block_till_done()
    state = od.runtime_data.devices[dev]
    assert state.off_duty and not state.problem


async def test_a_slow_template_is_refused(
    hass: HomeAssistant, hass_ws_client: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    """It is worked out in a thread first, with a time limit: afterwards it runs in the event loop of Home Assistant."""
    _house(hass)
    _fountain_entry, od, dev = await _fountain(hass, None)
    monkeypatch.setattr(templates, "TIMEOUT", 0.05)
    # Slow, and it lets go of the thread from time to time so that it can be stopped.
    slow = (
        "{% for i in range(99999) %}{% for j in range(99999) %}{% endfor %}{% endfor %}"
        "{{ is_state('input_boolean.house_away', 'on') }}"
    )
    started = time.monotonic()
    result = await _call(
        await hass_ws_client(hass), "rule/set", device_id=dev, rule={"rule": "template", "template": slow}
    )
    assert result["error"]["code"] == "template_slow"
    assert time.monotonic() - started < 5
    assert od.options["devices"] == {}


# ---------------------------------------------------------------------- the rule editor


async def test_the_rule_editor_is_told_what_a_template_gives(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _house(hass, "on", "8")
    hass.states.async_set("light.hall", "on")
    _fountain_entry, _od, dev = await _fountain(hass, None)
    client = await hass_ws_client(hass)
    lights = "{{ states.light | selectattr('state', 'eq', 'on') | list | count }}"
    clock = "{{ now().hour >= 0 and is_state('input_boolean.house_away', 'unavailable') }}"

    found = (await _call(client, "device", device_id=dev, templates=[f"  {TEXT}\n", lights]))["result"]["templates"]
    assert found[TEXT] == {
        "true": False,
        "result": "False",
        "plain": True,
        "error": "",
        "refused": "",
        "about": "",
        "count": 2,
        "entities": [AWAY, COLD],
        "domains": [],
        "time": False,
        "unseen": [],
    }
    assert found[lights] | {"result": "1", "true": True, "count": 0, "domains": ["light"]} == found[lights]

    hass.states.async_set(COLD, "unavailable")
    found = (await _call(client, "device", device_id=dev, templates=[TEXT, clock]))["result"]["templates"]
    assert found[TEXT]["true"] is True and found[TEXT]["unseen"] == [COLD]
    assert found[clock]["time"] is True and found[clock]["entities"] == [AWAY]

    text = "{{ states('input_boolean.house_away') }} or so"
    said = (await _call(client, "device", device_id=dev, templates=[text]))["result"]["templates"][text]
    assert said["true"] is False and said["result"] == "on or so" and said["plain"] is False

    assert (await _call(client, "device", device_id=dev))["result"]["templates"] == {}


async def test_only_an_administrator_may_work_a_template_out(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    _house(hass)
    _fountain_entry, od, dev = await _fountain(hass, None)
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "device", device_id=dev, templates=[TEXT]))["error"]["code"] == "unauthorized"
    assert (await _call(client, "rule/set", device_id=dev, rule=RULE))["error"]["code"] == "unauthorized"
    assert od.options["devices"] == {}


def test_the_panel_has_the_words_of_every_refusal() -> None:
    """The server says why in English, and the panel translates that text."""
    keys = [key for key in _REFUSED if key.startswith("template_")]
    assert len(keys) == 7
    for key in keys:
        assert f'{key}: N("{_REFUSED[key]}")' in PANEL
    assert int(re.search(r"const TEMPLATE_LENGTH = (\d+);", PANEL)[1]) == MAX_TEMPLATE_LENGTH


# ---------------------------------------------------------------------- Home Assistant's own form, and the name


async def test_options_flow_adds_a_template_rule(hass: HomeAssistant) -> None:
    _house(hass)
    _fountain_entry, od, dev = await _fountain(hass, None)
    flow = await hass.config_entries.options.async_init(od.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"device": dev, "rule": "template"})
    assert flow["step_id"] == "rule"

    own = f"{{{{ is_state('{OWN}', 'on') }}}}"
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"template": own})
    assert result["errors"] == {"template": "template_own_entity"}
    assert result["description_placeholders"]["entity"] == OWN
    result = await hass.config_entries.options.async_configure(
        flow["flow_id"], {"template": "{{ states | map(attribute='state') | list | count > 1 }}"}
    )
    assert result["errors"] == {"template": "template_all_states"}
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"template": "{{ oops }}"})
    assert result["errors"] == {"template": "template_error"}
    assert "oops" in result["description_placeholders"]["error"]
    long = TEXT + "{# #}" * 1000
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"template": long})
    assert result["errors"] == {"template": "template_long"}
    result = await hass.config_entries.options.async_configure(flow["flow_id"], {"template": f"\n{TEXT}  "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == RULE


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    assert await why(hass, [RULE], None) == "its template is true"
    assert await why(hass, [PLUG_OFF, RULE], None) == "its plug is off, its template is true"


async def test_the_entity_of_another_integration_that_off_duty_unloaded_keeps_the_answer(hass: HomeAssistant) -> None:
    """The fountain's template reads the TV's sensor. With the TV unloaded that sensor is unavailable: no answer."""
    hass.states.async_set("switch.plug", "on")
    install_fake(hass)
    tv_entry = await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    install_fake(hass, "fake_pump")
    fountain = await add_fake_entry(hass, ["garden_fountain"], "fake_pump")
    dev = device_id(hass, "garden_fountain", "fake_pump")
    rule = {"rule": "template", "template": "{{ states('sensor.lounge_tv') | int(0) < 10 }}"}
    od = await add_off_duty(hass, {tv: PLUG_OFF, dev: rule}, boot_delay=0)
    state = od.runtime_data.devices[dev]
    assert not state.off_duty, "the TV's sensor reads 42"

    hass.states.async_set("switch.plug", "off")
    await _settle(hass)
    assert tv_entry.state is ConfigEntryState.NOT_LOADED
    assert er.async_get(hass).async_get("sensor.lounge_tv") is not None
    assert hass.states.get("sensor.lounge_tv").state == "unavailable"
    await evaluate(hass, od)
    assert not state.off_duty and fountain.state is ConfigEntryState.LOADED
