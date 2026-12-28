"""A boot delay that gets longer by itself when the starts of the device ask for it (`boot_auto`)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry

from custom_components.off_duty import boot
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import Boot, DeviceState, unloaded_entries
from custom_components.off_duty.rules import conditions, parts
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_boot import FAIL, PLUG_OFF, _asleep, _late_start, _later, _noted, _plug, _shown, _sleep, _starts

RULE = {**PLUG_OFF, "boot_auto": True}


def _changes(od: Any) -> list[str]:
    return [line["reason"] for line in od.runtime_data.log if line["action"] == "boot_changed"]


def _auto(od: Any, state: DeviceState) -> dict[str, Any] | None:
    return _shown(od, state.device_id)["boot_auto"]


async def _learned(hass: HomeAssistant, rule: dict = RULE, **options: Any):
    """A device that needed about 95 s three times, so its boot delay of 60 s became 120 s."""
    tv, od, state = await _asleep(hass, rule, **options)
    state.starts = _starts(95, 90, 100)
    await evaluate(hass, od)
    assert od.runtime_data._delay(state) == 120
    return tv, od, state


async def _options(hass: HomeAssistant, od: MockConfigEntry, dev: str, rule: dict, **more: Any) -> DeviceState:
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: rule}, **more})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    return od.runtime_data.devices[dev]


# ---------------------------------------------------------------------- how long


@pytest.mark.parametrize(
    ("starts", "delay", "found"),
    [
        # Three late starts, as the suggestion: a quarter more than usual, and never less than the longest.
        (_starts(95, 90, 100), 60, (120, 95)),
        (_starts(61, 62, 119), 60, (120, 62)),
        # Two are not enough, and neither are starts that were ready in time.
        (_starts(95, 90), 60, None),
        (_starts(60, 60, 60, 60, measured=False), 60, None),
        ([*_starts(95, 90), *_starts(60, 60, 60, measured=False)], 60, None),
        # Never shorter: what fits is left alone, however much longer it is.
        (_starts(95, 90, 100), 120, None),
        (_starts(10, 10, 10), 900, None),
        # One that took far longer than the others does not decide.
        (_starts(95, 95, 880), 60, (210, 95)),
        # From nothing at all, and never over 15 minutes.
        (_starts(3, 3, 4), 0, (10, 3)),
        (_starts(800, 850, 890), 60, (900, 850)),
        (_starts(890, 895, 899), 900, None),
    ],
)
def test_how_long_it_gets(starts: list, delay: int, found: tuple[int, int] | None) -> None:
    assert boot.longer(starts, delay) == found


@pytest.mark.parametrize("needs", [4, 61, 95, 130, 400, 899])
@pytest.mark.parametrize("begin", [0, 5, 60, 300])
def test_it_comes_to_rest(needs: int, begin: int) -> None:
    """The delay only ever gets longer, stops once it covers the device, and never makes a start late by itself."""
    delay, changes, starts = begin, [], []
    for day in range(200):
        late = needs > delay
        # Every third start is a bit slower, and one in a long while takes very long.
        took = needs + (day % 3) * 5
        took = 880 if day % 50 == 49 else min(took, 900)
        late = took > delay
        starts = [*starts, boot.start(dt_util.utcnow(), took if late else delay, late)][-boot.KEEP :]
        if found := boot.longer(starts, delay):
            assert found[0] > delay
            delay = found[0]
            changes.append(delay)
    assert len(changes) <= 3
    assert begin <= delay <= boot.LONGEST and delay >= min(needs, begin) and delay <= max(begin, needs * 2 + 30)


# ---------------------------------------------------------------------- in Home Assistant


async def test_three_late_starts_make_it_longer(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, RULE)
    assert _auto(od, state) == {"seconds": 60, "start": 60, "at": None}
    for number in range(3):
        assert od.runtime_data._delay(state) == 60 and not _changes(od)
        await _late_start(hass, freezer, od, tv, 95)
        if number < 2:
            await _sleep(hass, od, tv)
    assert _changes(od) == ["60 s to 120 s: it needed about 95 s"]
    assert _auto(od, state) == {"seconds": 120, "start": 60, "at": state.boot_learned_at.isoformat()}
    # Nothing to suggest any more, and the rule itself is as it was.
    assert _shown(od, state.device_id)["boot"]["suggest"] is None and not _shown(od, state.device_id)["boot"]["card"]
    assert od.options["devices"][state.device_id] == RULE

    # The next start waits that long, works at once, and changes nothing.
    await _sleep(hass, od, tv)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 100)
    assert tv.state is ConfigEntryState.NOT_LOADED
    await _later(hass, freezer, od, 21)
    assert tv.state is ConfigEntryState.LOADED and _noted(state)[-1] == (120, False)
    assert len(_changes(od)) == 1


async def test_a_rule_that_did_not_ask_for_it_is_only_suggested_one(hass: HomeAssistant) -> None:
    _tv, od, state = await _asleep(hass)
    state.starts = _starts(95, 90, 100)
    await evaluate(hass, od)
    assert od.runtime_data._delay(state) == 60 and not _changes(od) and state.boot_learned == 0
    assert _auto(od, state) is None and _shown(od, state.device_id)["boot"]["suggest"] == 120


async def test_once_a_day_at_most(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, state = await _learned(hass)
    state.starts = _starts(200, 210, 220)
    await _later(hass, freezer, od, 86_000)
    assert od.runtime_data._delay(state) == 120 and len(_changes(od)) == 1
    # Until then there is nothing to press either.
    assert _shown(od, state.device_id)["boot"]["suggest"] is None
    await _later(hass, freezer, od, 401)
    assert od.runtime_data._delay(state) == 270
    assert _changes(od)[-1] == "120 s to 270 s: it needed about 210 s"
    assert _auto(od, state)["start"] == 60


async def test_not_in_the_middle_of_a_start(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, RULE)
    await _plug(hass, od, "on")
    state.starts = _starts(95, 90, 100)
    await _later(hass, freezer, od, 30)
    assert not _changes(od)
    await _later(hass, freezer, od, 31)
    assert tv.state is ConfigEntryState.LOADED and len(_changes(od)) == 1


async def test_a_start_that_was_tried_sooner_teaches_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Its device answered on the network, or somebody woke it: the later tries came sooner as well."""
    tv, od, state = await _asleep(hass, RULE)
    # An early answer of another device on the same integration, the shape of `_arrived`.
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    info = unloaded_entries(hass)[tv.entry_id]
    assert isinstance(info["boot"], Boot)
    info["setup_at"] = dt_util.utcnow() + timedelta(seconds=10)
    await _later(hass, freezer, od, 11)
    assert state.boot_tried is not None and tv.state is ConfigEntryState.SETUP_RETRY
    hass.data.pop(FAIL)
    freezer.tick(timedelta(seconds=80))
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED and state.starts == [] and state.boot_from is None

    # Woken in the middle of its boot delay.
    await _sleep(hass, od, tv)
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 10)
    await od.runtime_data.async_wake([state.device_id])
    await hass.async_block_till_done()
    hass.data.pop(FAIL)
    freezer.tick(timedelta(seconds=80))
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED and state.starts == [] and state.boot_from is None


# ---------------------------------------------------------------------- keeping it


async def test_it_survives_a_reload_and_a_restart(hass: HomeAssistant, hass_storage: dict[str, Any]) -> None:
    tv, od, state = await _learned(hass)
    at = state.boot_learned_at
    state = await _options(hass, od, state.device_id, RULE, missing_minutes=6)
    assert od.runtime_data._delay(state) == 120 and state.boot_learned_at == at

    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    stored = hass_storage[DOMAIN]["data"]["states"][state.device_id]
    assert stored["boot_learned"] == {"seconds": 120, "from": 60, "at": at.isoformat()}
    hass.data[DOMAIN].pop("unloaded", None)
    await hass.config_entries.async_setup(tv.entry_id)
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    assert od.runtime_data._delay(state) == 120 and len(_changes(od)) == 1


async def test_undo_brings_it_back(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _tv, od, state = await _learned(hass)
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": state.device_id})
    token = (await client.receive_json())["result"]["undo"]
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": token})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    assert od.runtime_data._delay(state) == 120 and len(_changes(od)) == 1


async def test_another_boot_delay_begins_again(hass: HomeAssistant) -> None:
    _tv, od, state = await _learned(hass)
    # One that covers its starts is used as it is, also a shorter one than was learned.
    state = await _options(hass, od, state.device_id, {**RULE, "boot_delay": 100})
    assert od.runtime_data._delay(state) == 100 and state.boot_learned == 0
    assert _auto(od, state) == {"seconds": 100, "start": 100, "at": None}
    # One that does not is too short for the starts it has seen, so it is longer again at once.
    state = await _options(hass, od, state.device_id, {**RULE, "boot_delay": 20})
    assert od.runtime_data._delay(state) == 120
    assert _changes(od)[-1] == "20 s to 120 s: it needed about 95 s"


async def test_the_default_of_the_settings_is_where_a_rule_without_one_begins(hass: HomeAssistant) -> None:
    _tv, od, state = await _learned(hass)
    state = await _options(hass, od, state.device_id, RULE, boot_delay=300)
    assert od.runtime_data._delay(state) == 300 and state.boot_learned == 0


async def test_turned_off_it_is_the_boot_delay_of_the_rule(hass: HomeAssistant) -> None:
    _tv, od, state = await _learned(hass)
    state = await _options(hass, od, state.device_id, PLUG_OFF)
    assert od.runtime_data._delay(state) == 60 and state.boot_learned == 0 and _auto(od, state) is None
    assert state.saved()["boot_learned"] is None


async def test_both_keys_in_a_stored_rule(hass: HomeAssistant) -> None:
    """Written by hand: the boot delay ends when the device answers, and nothing is learned."""
    _tv, od, state = await _asleep(hass, {**RULE, "boot_answer": True})
    state.starts = _starts(95, 90, 100)
    await evaluate(hass, od)
    assert od.runtime_data._delay(state) == 60 and _auto(od, state) is None


@pytest.mark.parametrize(
    "stored",
    [None, 120, "x", {}, {"seconds": 0}, {"seconds": 4, "from": 60}, {"seconds": 901, "from": 60}, {"seconds": True}],
)
def test_a_store_with_something_else(stored: Any) -> None:
    state = DeviceState("tv", "TV", dict(RULE))
    state.restore({"boot_learned": stored}, True)
    assert (state.boot_learned, state.boot_learned_from, state.boot_learned_at) == (0, 0, None)


async def test_a_moment_in_the_future_does_not_stop_it(hass: HomeAssistant) -> None:
    """The clock was wrong when it last changed."""
    _tv, od, state = await _learned(hass)
    state.boot_learned_at = dt_util.utcnow() + timedelta(days=4000)
    state.starts = _starts(200, 210, 220)
    await evaluate(hass, od)
    assert od.runtime_data._delay(state) == 270


async def test_the_test_on_the_past_uses_it(hass: HomeAssistant) -> None:
    _tv, od, state = await _learned(hass)
    manager = od.runtime_data
    assert manager.delay_of(state.device_id, RULE) == 120
    assert manager.delay_of(state.device_id, PLUG_OFF) == 60
    assert manager.delay_of(state.device_id, {**RULE, "boot_delay": 30}) == 30
    assert manager.delay_of("another", RULE) == 60


# ---------------------------------------------------------------------- the key itself


def test_what_a_rule_may_say() -> None:
    assert RULE_SCHEMA(RULE)["boot_auto"] is True
    assert "boot_auto" not in RULE_SCHEMA({**RULE, "boot_auto": False})
    assert RULE_SCHEMA({**RULE, "boot_answer": False}) == RULE_SCHEMA(RULE)
    assert conditions(RULE) == conditions(PLUG_OFF) and parts(RULE) == parts(PLUG_OFF)
    for schema, rule in (
        (RULE_SCHEMA, {**RULE, "boot_answer": True}),
        (RULE_SCHEMA, {**RULE, "boot_auto": "auto"}),
        (RULE_SCHEMA, {"rule": "must_stay_on", "boot_auto": True}),
        (GROUP_RULE_SCHEMA, RULE),
    ):
        with pytest.raises(vol.Invalid):
            schema(rule)


def test_a_copy_for_another_device_has_its_own() -> None:
    assert "boot_auto" not in _copied_rule(RULE, {})
    kept = _copied_rule({**PLUG_OFF, "boot_answer": True}, RULE)
    assert kept["boot_auto"] is True and "boot_answer" not in kept


async def test_a_file_with_both_is_left_out(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: RULE})
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/export"})
    file = (await client.receive_json())["result"]
    # What was learned is about this house: only the key is in the file.
    assert file["rules"][0]["rule"] == RULE and "learned" not in json.dumps(file)
    file["rules"][0]["rule"]["boot_answer"] = True
    await client.send_json_auto_id({"type": "off_duty/import/check", "text": json.dumps(file)})
    item = (await client.receive_json())["result"]["items"][0]
    assert item["status"] == "refused" and "not both" in json.dumps(item)
    assert od.options["devices"][dev] == RULE


async def test_the_options_flow(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    hass.config_entries.async_update_entry(tv, data={**tv.data, "host": "192.168.77.40"})
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def form() -> Any:
        flow = await options.async_init(od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        return await options.async_configure(flow["flow_id"], {"device": dev, "rule": "plug_off"})

    flow = await form()
    both = {"entity": "switch.plug", "boot_auto": True, "boot_answer": True}
    flow = await options.async_configure(flow["flow_id"], both)
    assert flow["errors"] == {"boot_auto": "answer_and_auto"}
    await options.async_configure(flow["flow_id"], {**both, "boot_answer": False})
    assert od.options["devices"][dev]["boot_auto"] is True and "boot_answer" not in od.options["devices"][dev]
    # A rule that is changed here keeps it, and it can be turned off.
    for typed, kept in (({}, True), ({"boot_auto": False}, None)):
        flow = await form()
        await options.async_configure(flow["flow_id"], {"entity": "switch.plug", **typed})
        assert od.options["devices"][dev].get("boot_auto") is kept
