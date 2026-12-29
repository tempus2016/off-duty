"""The interface for other integrations (api.py). What is held here is promised in docs/for-developers.md.

A test that fails here because a name, a parameter or a code is another one means that other integrations break.
"""

from __future__ import annotations

import inspect
import json
import re
import types
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import HANDLERS, ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.dispatcher import DATA_DISPATCHER
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    MockModule,
    mock_integration,
    mock_platform,
)

from custom_components.off_duty import api, const
from custom_components.off_duty.rules import closed

from .conftest import FakeFlow, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.plug"
PLUG_OFF = {"rule": "plug_off", "entity": PLUG}
SENSOR = "binary_sensor.off_duty_lounge_tv"
PAGE = (Path(__file__).parent.parent / "docs/for-developers.md").read_text()
PROMISED = {
    "away", "by_hand", "calendar", "dates", "entity", "follows", "gone", "holiday", "idle", "maintenance", "mode", "no_answer",
    "number", "other", "planned", "plug_off", "plug_power", "room", "sun_down", "switch", "template", "times",
}  # fmt: skip


async def _tv(hass: HomeAssistant, rule: dict = PLUG_OFF, keys: tuple[str, ...] = ("lounge_tv",), plug: str = "on"):
    install_fake(hass)
    hass.states.async_set(PLUG, plug)
    await add_fake_entry(hass, list(keys))
    dev = device_id(hass, keys[0])
    od = await add_off_duty(hass, {dev: rule})
    await evaluate(hass, od)
    return od, dev


async def _plug(hass: HomeAssistant, od: MockConfigEntry, state: str) -> None:
    hass.states.async_set(PLUG, state)
    await evaluate(hass, od)


async def _rules(hass: HomeAssistant, od: MockConfigEntry, rules: dict[str, dict]) -> None:
    """Off Duty reloads for this."""
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": rules})
    await hass.async_block_till_done()
    await evaluate(hass, od)


def _listeners(hass: HomeAssistant) -> int:
    return sum(len(targets) for targets in hass.data.get(DATA_DISPATCHER, {}).values())


# ---------------------------------------------------------------------- the promise


def test_the_names_and_what_goes_in_and_out() -> None:
    assert sorted(api.__all__) == ["REASONS", "async_listen", "is_off_duty", "why"]
    signatures = {name: str(inspect.signature(getattr(api, name))) for name in api.__all__ if name != "REASONS"}
    assert signatures == {
        "is_off_duty": "(hass: 'HomeAssistant', device_id: 'str') -> 'bool'",
        "why": "(hass: 'HomeAssistant', device_id: 'str') -> 'str | None'",
        "async_listen": (
            "(hass: 'HomeAssistant', device_id: 'str', changed: 'Callable[[bool], None]') -> 'CALLBACK_TYPE'"
        ),
    }
    # In the event loop, and not in a thread.
    assert not any(inspect.iscoroutinefunction(getattr(api, name)) for name in signatures)
    assert all(getattr(api, name).__doc__ for name in signatures)


def test_no_code_goes_away() -> None:
    """A new one is added here and in the docs. One that is missing breaks others."""
    assert set(api.REASONS) == PROMISED and len(api.REASONS) == len(PROMISED)
    table = PAGE.split("{ #why }")[1].split("\n## ")[0]
    rows = [line.split("|")[1] for line in table.splitlines() if line.startswith("| `")]
    assert set(re.findall(r"`(\w+)`", " ".join(rows))) == PROMISED


def test_every_kind_of_rule_has_a_code() -> None:
    kinds = {value for name, value in vars(const).items() if name.startswith("RULE_") and isinstance(value, str)}
    assert {"plug_off", "weeks", "unless"} <= kinds
    assert set(api._CODES) == kinds, "a new kind of rule needs a code in api.py"
    assert set(api._CODES.values()) <= PROMISED


# ---------------------------------------------------------------------- is it off duty


async def test_before_and_without_off_duty(hass: HomeAssistant) -> None:
    heard: list[bool] = []
    assert api.is_off_duty(hass, "nobody") is False and api.why(hass, "nobody") is None
    end = api.async_listen(hass, "nobody", heard.append)
    end()
    assert heard == []


async def test_it_says_what_the_sensor_says(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od, dev = await _tv(hass)

    async def says(off: bool) -> None:
        await evaluate(hass, od)
        assert api.is_off_duty(hass, dev) is off is (hass.states.get(SENSOR).state == "on")
        assert (api.why(hass, dev) is not None) is off

    await says(False)
    await _plug(hass, od, "off")
    await says(True)
    await od.runtime_data.async_pause()
    await says(False)
    await od.runtime_data.async_resume()
    await says(True)
    await od.runtime_data.async_wake([dev])
    await says(False)
    await _plug(hass, od, "on")
    await _plug(hass, od, "off")
    await says(True)
    # The boot delay: on duty, and not there yet.
    await _plug(hass, od, "on")
    await says(False)
    await _plug(hass, od, "off")
    await _rules(hass, od, {dev: {**PLUG_OFF, "mark_only": True}})
    await says(True)
    await _rules(hass, od, {dev: {**PLUG_OFF, "trial_until": (dt_util.utcnow() + timedelta(days=7)).isoformat()}})
    await says(False)
    assert api.is_off_duty(hass, "nobody") is False


async def test_a_must_stay_on_device_only_while_somebody_works_on_it(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass, {"rule": "must_stay_on", "entity": PLUG}, plug="off")
    state = od.runtime_data.devices[dev]
    state.missing = state.switched_off = True
    assert api.is_off_duty(hass, dev) is False and api.why(hass, dev) is None
    await od.runtime_data.async_start_maintenance([dev])
    await evaluate(hass, od)
    assert hass.states.get(SENSOR).state == "on"
    assert api.is_off_duty(hass, dev) is True and api.why(hass, dev) == "maintenance"


async def test_devices_that_follow(hass: HomeAssistant) -> None:
    whole = {**PLUG_OFF, "whole_integration": True}
    od, tv = await _tv(hass, whole, ("lounge_tv", "lounge_amp", "lounge_sub"), plug="off")
    amp, sub = device_id(hass, "lounge_amp"), device_id(hass, "lounge_sub")
    assert api.is_off_duty(hass, sub) and api.why(hass, sub) == "plug_off"
    # It follows two now, and one of them is on duty.
    hass.states.async_set("switch.other", "on")
    await _rules(hass, od, {tv: whole, amp: {**whole, "entity": "switch.other"}})
    assert api.is_off_duty(hass, tv) and not api.is_off_duty(hass, sub) and api.why(hass, sub) is None
    hass.states.async_set("switch.other", "off")
    await evaluate(hass, od)
    assert api.is_off_duty(hass, sub)


# ---------------------------------------------------------------------- why


async def test_what_was_asked_for_goes_before_the_rule(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass, plug="off")
    manager, now = od.runtime_data, dt_util.utcnow()
    assert api.why(hass, dev) == "plug_off"
    await manager.async_plan([dev], now - timedelta(minutes=1), now + timedelta(hours=2))
    await evaluate(hass, od)
    assert api.why(hass, dev) == "planned"
    await manager.async_set([dev], None, False)
    await evaluate(hass, od)
    assert api.why(hass, dev) == "by_hand"
    await manager.async_clear([dev])
    await manager.async_start_holiday([dev], None)
    await evaluate(hass, od)
    assert api.why(hass, dev) == "holiday"


async def test_nothing_private_in_it(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass, {"rule": "template", "template": "{{ 'SECRET' == 'SECRET' }}", "note": "SECRET"})
    assert api.why(hass, dev) == "template"
    await od.runtime_data.async_lend([dev], "SECRET", (dt_util.now() + timedelta(days=3)).date())
    await evaluate(hass, od)
    # Not that it is lent, either.
    assert api.why(hass, dev) == "by_hand"


@pytest.mark.parametrize(
    ("join", "second", "code"),
    [("or", "on", "entity"), ("and", "on", "plug_off")],
)
async def test_the_condition_that_counts(hass: HomeAssistant, join: str, second: str, code: str) -> None:
    hass.states.async_set("sensor.mode", second)
    rule = {**PLUG_OFF, "join": join, "second": {"rule": "entity", "entity": "sensor.mode", "state": "on"}}
    od, dev = await _tv(hass, rule, plug="on" if join == "or" else "off")
    assert api.is_off_duty(hass, dev) and api.why(hass, dev) == code


@pytest.mark.parametrize(
    ("condition", "code"),
    [
        ({"rule": "entity", "entity": "sensor.mode", "state": "eco", "attribute": "level"}, "entity"),
        ({"rule": "number", "entity": "sensor.mode", "below": 5, "minutes": 0, "attribute": "low"}, "number"),
        ({"rule": "entity", "entity": "sensor.mode", "state": "off", "negate": True}, "entity"),
    ],
)
async def test_a_condition_that_is_kept_as_another_kind(hass: HomeAssistant, condition: dict, code: str) -> None:
    hass.states.async_set("sensor.mode", "on", {"level": "eco", "low": 3})
    _, dev = await _tv(hass, closed(condition))
    assert api.is_off_duty(hass, dev) and api.why(hass, dev) == code


# ---------------------------------------------------------------------- listening


async def test_a_listener_hears_each_change_once(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    od, dev = await _tv(hass)
    heard: list[tuple[bool, bool, str | None, str]] = []

    @callback
    def changed(off: bool) -> None:
        # What it is told is what it can ask at that moment, and before the integration is unloaded.
        tv = hass.states.get("sensor.lounge_tv").state
        heard.append((off, api.is_off_duty(hass, dev), api.why(hass, dev), tv))

    end = api.async_listen(hass, dev, changed)
    for _ in range(3):
        freezer.tick(15)
        await evaluate(hass, od)
    assert heard == []
    await _plug(hass, od, "off")
    for _ in range(3):
        freezer.tick(15)
        await evaluate(hass, od)
    assert heard == [(True, True, "plug_off", "42")]
    await _plug(hass, od, "on")
    assert [one[0] for one in heard] == [True, False]
    end()
    await _plug(hass, od, "off")
    assert len(heard) == 2


async def test_it_goes_on_through_a_reload_and_does_not_hear_it(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass, plug="off")
    heard: list[bool] = []
    api.async_listen(hass, dev, heard.append)
    first = od.runtime_data
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert od.runtime_data is not first and heard == []
    await _plug(hass, od, "on")
    assert heard == [False]
    # The answer is another one after a reload: the rule is deleted, and is there again.
    await _plug(hass, od, "off")
    await _rules(hass, od, {})
    assert heard == [False, True, False]
    await _rules(hass, od, {dev: PLUG_OFF})
    assert heard == [False, True, False, True]


async def test_turned_off_and_on_again(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass, plug="off")
    heard: list[bool] = []
    api.async_listen(hass, dev, heard.append)
    await hass.config_entries.async_set_disabled_by(od.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    assert heard == [False]
    assert api.is_off_duty(hass, dev) is False and api.why(hass, dev) is None
    await hass.config_entries.async_set_disabled_by(od.entry_id, None)
    await hass.async_block_till_done()
    assert heard == [False, True]


async def test_removed_and_added_again(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass, plug="off")
    heard: list[bool] = []
    api.async_listen(hass, dev, heard.append)
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert heard == [False] and api.is_off_duty(hass, dev) is False
    again = MockConfigEntry(domain=const.DOMAIN, options=dict(od.options))
    again.add_to_hass(hass)
    assert await hass.config_entries.async_setup(again.entry_id)
    await hass.async_block_till_done()
    await evaluate(hass, again)
    assert heard == [False, True]


async def test_it_does_not_start_after_a_reload(hass: HomeAssistant, monkeypatch: pytest.MonkeyPatch) -> None:
    od, dev = await _tv(hass, plug="off")
    heard: list[bool] = []
    api.async_listen(hass, dev, heard.append)

    async def fails(_self: Any) -> None:
        raise ValueError("broken")

    with monkeypatch.context() as broken:
        broken.setattr("custom_components.off_duty.manager.OffDutyManager.async_start", fails)
        await hass.config_entries.async_reload(od.entry_id)
        await hass.async_block_till_done()
    assert od.state is ConfigEntryState.SETUP_ERROR and heard == [False]
    assert api.is_off_duty(hass, dev) is False


async def test_listening_before_off_duty_is_there(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    heard: list[bool] = []
    api.async_listen(hass, dev, heard.append)
    await add_off_duty(hass, {dev: PLUG_OFF})
    assert heard == [True]


async def test_nothing_is_left_behind(hass: HomeAssistant) -> None:
    _, dev = await _tv(hass)
    before = _listeners(hass)
    end = api.async_listen(hass, dev, lambda off: None)
    assert _listeners(hass) > before
    end()
    end()
    assert _listeners(hass) == before


async def test_an_error_in_one_harms_nobody(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    od, dev = await _tv(hass)
    heard: list[bool] = []

    def broken(off: bool) -> None:
        raise ValueError("not my day")

    api.async_listen(hass, dev, broken)
    api.async_listen(hass, dev, heard.append)
    await _plug(hass, od, "off")
    assert heard == [True] and api.is_off_duty(hass, dev)
    assert od.runtime_data.devices[dev].unloaded
    assert caplog.text.count("ValueError: not my day") == 1


async def test_ended_by_another_one_in_the_same_moment(hass: HomeAssistant) -> None:
    od, dev = await _tv(hass)
    heard: list[bool] = []
    ends: list[Any] = []
    api.async_listen(hass, dev, lambda off: ends[0]())
    ends.append(api.async_listen(hass, dev, heard.append))
    await _plug(hass, od, "off")
    assert heard == []


# ---------------------------------------------------------------------- the example in the documentation


async def test_the_example_works(hass: HomeAssistant, caplog: pytest.LogCaptureFixture) -> None:
    caplog.set_level("INFO")
    od, dev = await _tv(hass)
    manifest = json.loads(re.search(r"```json\n(.*?)```", PAGE, re.S)[1])
    code = re.findall(r"```python\n(.*?)```", PAGE, re.S)
    assert len(code) == 2 and manifest["after_dependencies"] == [const.DOMAIN]
    short: dict[str, Any] = {"hass": hass, "device_id": dev, "changed": lambda off: None}
    exec(code[0], short)  # noqa: S102 - our own documentation
    assert short["api"] is api

    module = types.ModuleType("my_watcher")
    exec(code[1], module.__dict__)  # noqa: S102
    mock_integration(
        hass,
        MockModule(
            manifest["domain"],
            async_setup_entry=module.async_setup_entry,
            async_unload_entry=module.async_unload_entry,
            partial_manifest={"after_dependencies": manifest["after_dependencies"]},
        ),
        built_in=False,
    )
    mock_platform(hass, "my_watcher.config_flow", None)
    HANDLERS["my_watcher"] = FakeFlow
    entry = MockConfigEntry(domain="my_watcher", data={"device_id": dev})
    entry.add_to_hass(hass)
    assert await hass.config_entries.async_setup(entry.entry_id)

    assert module.may_alert(hass, dev) is True
    await _plug(hass, od, "off")
    assert module.may_alert(hass, dev) is False and "Not watching it: plug_off" in caplog.text
    await _plug(hass, od, "on")
    assert module.may_alert(hass, dev) is True and caplog.text.count("Watching it again") == 1
    assert await hass.config_entries.async_unload(entry.entry_id)
    await _plug(hass, od, "off")
    assert caplog.text.count("Not watching it") == 1


def test_the_example_without_off_duty(monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.setitem(__import__("sys").modules, "custom_components.off_duty", None)
    module = types.ModuleType("my_watcher")
    exec(re.findall(r"```python\n(.*?)```", PAGE, re.S)[1], module.__dict__)  # noqa: S102
    assert module.off_duty is None and module.may_alert(None, "any") is True
