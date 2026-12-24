"""A Wake button and an "off duty by hand" switch for each device with an off-duty rule."""

from __future__ import annotations

import re
from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import causes, health
from custom_components.off_duty.const import DOMAIN, NEVER_UNLOAD, TEMPLATE_OFF_DUTY_ENTITY
from custom_components.off_duty.devices import device_entities, refused_entity
from custom_components.off_duty.templates import async_check, refused_template

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

ROOT = Path(__file__).parents[1] / "custom_components/off_duty"
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 0}
MANUAL = {"rule": "manual", "boot_delay": 0}
SENSOR = "binary_sensor.off_duty_lounge_tv"
WAKE = "button.off_duty_lounge_tv_wake"
BY_HAND = "switch.off_duty_lounge_tv_manual"
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


async def _tv(hass: HomeAssistant, rule: dict = PLUG_OFF, plug: str = "on", domain: str = "fake"):
    install_fake(hass, domain)
    hass.states.async_set("switch.plug", plug)
    tv = await add_fake_entry(hass, ["lounge_tv"], domain)
    dev = device_id(hass, "lounge_tv", domain)
    od = await add_off_duty(hass, {dev: rule})
    await evaluate(hass, od)
    return tv, od, od.runtime_data.devices[dev]


async def _do(hass: HomeAssistant, domain: str, service: str, **data: Any) -> None:
    await hass.services.async_call(domain, service, data, blocking=True)
    await hass.async_block_till_done()


async def _press(hass: HomeAssistant, entity_id: str = WAKE) -> None:
    await _do(hass, "button", "press", entity_id=entity_id)


async def _turn(hass: HomeAssistant, on: bool, entity_id: str = BY_HAND) -> None:
    await _do(hass, "switch", "turn_on" if on else "turn_off", entity_id=entity_id)


async def _settle(hass: HomeAssistant) -> None:
    """Let the timer of the boot delay (0 s here) set the integration up again."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()


def _log(od: Any) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in od.runtime_data.log]


def _state(hass: HomeAssistant, entity_id: str) -> str:
    return hass.states.get(entity_id).state


# ---------------------------------------------------------------------- which devices have them


async def test_a_device_with_a_rule_has_both_beside_its_sensor(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass)
    registry = er.async_get(hass)
    sensor, wake, by_hand = (registry.async_get(entity_id) for entity_id in (SENSOR, WAKE, BY_HAND))
    assert (wake.unique_id, by_hand.unique_id) == (f"{state.device_id}_wake", f"{state.device_id}_manual")
    assert wake.platform == by_hand.platform == DOMAIN
    assert wake.config_entry_id == by_hand.config_entry_id == od.entry_id
    # On the Off Duty service device, as every entity of Off Duty: never on the device they are about.
    assert wake.device_id == by_hand.device_id == sensor.device_id != state.device_id
    assert wake.disabled_by is None and by_hand.disabled_by is None
    assert wake.has_entity_name and by_hand.has_entity_name
    assert hass.states.get(WAKE).name == "Off Duty Lounge Tv wake"
    assert hass.states.get(BY_HAND).name == "Off Duty Lounge Tv off duty by hand"
    assert hass.states.get(WAKE).attributes["device_id"] == state.device_id
    assert hass.states.get(BY_HAND).attributes["device_id"] == state.device_id
    assert _state(hass, BY_HAND) == "off"


async def test_a_device_that_must_stay_on_has_neither(hass: HomeAssistant) -> None:
    await _tv(hass, {"rule": "must_stay_on"})
    assert hass.states.get(WAKE) is None and hass.states.get(BY_HAND) is None
    assert not [e for e in er.async_get(hass).entities.values() if e.unique_id.endswith(("_wake", "_manual"))]


async def test_they_go_with_the_rule_and_come_back_with_it(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass)
    registry = er.async_get(hass)
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}})
    await hass.async_block_till_done()
    assert hass.states.get(WAKE) is None and hass.states.get(BY_HAND) is None
    assert registry.async_get(WAKE) is None and registry.async_get(BY_HAND) is None

    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: PLUG_OFF}})
    await hass.async_block_till_done()
    assert _state(hass, WAKE) == "unknown" and _state(hass, BY_HAND) == "off"

    # A device that must stay on from now: it keeps its off-duty sensor (for maintenance), and loses these two.
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {state.device_id: {"rule": "must_stay_on"}}}
    )
    await hass.async_block_till_done()
    assert registry.async_get(WAKE) is None and registry.async_get(BY_HAND) is None
    assert registry.async_get(SENSOR) is not None


async def test_they_live_through_a_reload_of_off_duty(hass: HomeAssistant) -> None:
    tv, od, _ = await _tv(hass)
    await _turn(hass, True)
    assert _state(hass, BY_HAND) == "on" and tv.state is NOT_LOADED
    before = {e: er.async_get(hass).async_get(e).id for e in (WAKE, BY_HAND)}

    assert await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert {e: er.async_get(hass).async_get(e).id for e in (WAKE, BY_HAND)} == before
    assert _state(hass, BY_HAND) == "on" and tv.state is NOT_LOADED
    assert _state(hass, WAKE) != "unavailable"


async def test_they_are_only_unavailable_while_off_duty_itself_is_not_loaded(hass: HomeAssistant) -> None:
    tv, od, _ = await _tv(hass, plug="off")
    # The device's integration is unloaded, and its own sensor is gone with it. These two are Off Duty's.
    assert tv.state is NOT_LOADED and _state(hass, "sensor.lounge_tv") == "unavailable"
    assert _state(hass, WAKE) == "unknown" and _state(hass, BY_HAND) == "off"

    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    assert _state(hass, WAKE) == "unavailable" and _state(hass, BY_HAND) == "unavailable"


# ---------------------------------------------------------------------- the button


async def test_a_press_wakes_as_the_action_does(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="off")
    assert state.off_duty and tv.state is NOT_LOADED

    await _press(hass)
    assert not state.off_duty and state.woken and tv.state is LOADED
    assert _state(hass, SENSOR) == "off"
    pressed = _log(od)

    # The same again through the action: the same lines in the log, so the same thing was done.
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert state.off_duty and tv.state is NOT_LOADED
    od.runtime_data.log.clear()
    await _do(hass, DOMAIN, "wake", device_id=[state.device_id])
    assert not state.off_duty and tv.state is LOADED
    assert [line for line in pressed if line in _log(od)] == _log(od)


async def test_a_press_ends_what_was_set_by_hand(hass: HomeAssistant) -> None:
    tv, _, state = await _tv(hass, MANUAL)
    await _turn(hass, True)
    assert state.off_duty and tv.state is NOT_LOADED

    await _press(hass)
    assert not state.off_duty and tv.state is LOADED and _state(hass, BY_HAND) == "off"


async def test_a_press_for_a_device_on_duty_changes_nothing_and_is_no_error(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)
    before = (_log(od), hass.states.get(SENSOR).state, hass.states.get(SENSOR).attributes)

    await _press(hass)
    assert not state.off_duty and tv.state is LOADED
    assert (_log(od), hass.states.get(SENSOR).state, hass.states.get(SENSOR).attributes) == before

    # And the rule still works afterwards: the press did not keep the device awake.
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert state.off_duty and tv.state is NOT_LOADED


# ---------------------------------------------------------------------- the switch


async def test_on_sets_off_duty_by_hand_and_off_gives_it_back_to_its_rule(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass)

    await _turn(hass, True)
    assert od.runtime_data.overrides == {state.device_id: {"until": None, "until_seen": False}}
    assert state.off_duty and state.reason == "Set by hand" and tv.state is NOT_LOADED
    assert _state(hass, BY_HAND) == "on" and _state(hass, SENSOR) == "on"
    shown = next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == state.device_id)
    assert shown["by_hand"] is True

    await _turn(hass, False)
    await _settle(hass)
    assert od.runtime_data.overrides == {}
    assert not state.off_duty and tv.state is LOADED
    assert _state(hass, BY_HAND) == "off" and _state(hass, SENSOR) == "off"


async def test_it_does_what_the_actions_set_and_clear_do(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass)
    await _turn(hass, True)
    await _turn(hass, False)
    await _settle(hass)
    switched = _log(od)
    od.runtime_data.log.clear()

    await _do(hass, DOMAIN, "set", device_id=[state.device_id])
    assert _state(hass, BY_HAND) == "on"
    await _do(hass, DOMAIN, "clear", device_id=[state.device_id])
    await _settle(hass)
    assert _state(hass, BY_HAND) == "off"
    assert _log(od) == switched


async def test_it_is_off_while_the_rule_has_the_device_off_duty(hass: HomeAssistant) -> None:
    tv, od, state = await _tv(hass, plug="off")
    assert state.off_duty and _state(hass, BY_HAND) == "off"

    # By hand on top of the rule: off gives it back to the rule, which still says off duty.
    await _turn(hass, True)
    assert _state(hass, BY_HAND) == "on" and state.reason == "Set by hand"
    await _turn(hass, False)
    assert _state(hass, BY_HAND) == "off" and state.off_duty and tv.state is NOT_LOADED
    assert state.reason == "Its plug is off (switch.plug)"


async def test_on_keeps_an_end_that_was_set_elsewhere(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass)
    until = dt_util.now().date() + timedelta(days=3)
    await _do(hass, DOMAIN, "set", device_id=[state.device_id], until=until)
    assert hass.states.get(BY_HAND).attributes["until"] == until.isoformat()

    await _turn(hass, True)
    assert od.runtime_data.overrides[state.device_id]["until"] == until.isoformat()

    await _do(hass, DOMAIN, "set", device_id=[state.device_id], until_seen=True)
    assert hass.states.get(BY_HAND).attributes == {
        "device_id": state.device_id,
        "until": None,
        "until_seen": True,
        "friendly_name": "Off Duty Lounge Tv off duty by hand",
    }


async def test_a_holiday_is_not_by_hand_and_is_not_ended_from_the_switch(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass)
    await _do(hass, DOMAIN, "start_holiday", device_id=[state.device_id])
    assert state.off_duty and state.reason == "On holiday"
    assert _state(hass, BY_HAND) == "off"

    await _turn(hass, False)
    assert state.off_duty and od.runtime_data.on_holiday == [state.device_id]

    # Turned on, it is by hand from now, and the end of the holiday leaves it off duty.
    await _turn(hass, True)
    assert _state(hass, BY_HAND) == "on" and state.reason == "Set by hand"
    await _do(hass, DOMAIN, "end_holiday")
    assert state.off_duty and _state(hass, BY_HAND) == "on"


async def test_it_stays_on_while_a_wake_for_a_while_pauses_it(hass: HomeAssistant) -> None:
    tv, _, state = await _tv(hass, MANUAL)
    await _turn(hass, True)
    await _do(hass, DOMAIN, "wake", device_id=[state.device_id], minutes=30)
    assert not state.off_duty and tv.state is LOADED
    assert _state(hass, BY_HAND) == "on"
    assert hass.states.get(SENSOR).attributes["woken_until"] is not None


@pytest.mark.parametrize("domain", ["mqtt"])
async def test_a_hub_is_only_marked(hass: HomeAssistant, domain: str) -> None:
    assert domain in NEVER_UNLOAD
    hub, _, state = await _tv(hass, MANUAL, domain=domain)

    await _turn(hass, True)
    assert state.off_duty and not state.unloaded and hub.state is LOADED
    assert _state(hass, SENSOR) == "on" and hass.states.get(SENSOR).attributes["unloaded"] is False

    await _press(hass)
    assert not state.off_duty and hub.state is LOADED and _state(hass, BY_HAND) == "off"


async def test_the_sensor_keeps_what_shepherd_reads(hass: HomeAssistant) -> None:
    _, _, state = await _tv(hass)
    await _turn(hass, True)
    attributes = hass.states.get(SENSOR).attributes
    assert attributes["device_id"] == state.device_id
    assert attributes["rule"] == "plug_off" and attributes["reason"] == "Set by hand"
    assert attributes["since"] and attributes["included_devices"] == []
    assert date.fromisoformat(attributes["since"][:10])


# ---------------------------------------------------------------------- Off Duty does not look at its own entities


def test_every_look_at_the_entities_of_a_device_leaves_off_duty_out() -> None:
    """One function lists the entities of a device, without Off Duty's own: nothing else asks the registry."""
    asking = {
        path.name: len(re.findall(r"async_entries_for_device\(", path.read_text(encoding="utf-8")))
        for path in ROOT.glob("*.py")
    }
    assert {name: count for name, count in asking.items() if count} == {"devices.py": 1}


async def _moved(hass: HomeAssistant, od: Any, state: Any) -> None:
    """Put both on the watched device itself: the worst case, which somebody could make in the registry."""
    registry = er.async_get(hass)
    for entity_id in (WAKE, BY_HAND):
        registry.async_update_entity(entity_id, device_id=state.device_id)
    await hass.async_block_till_done()
    await evaluate(hass, od)


async def test_they_are_not_entities_of_the_device(hass: HomeAssistant) -> None:
    _, od, state = await _tv(hass)
    registry = er.async_get(hass)
    assert [e.entity_id for e in device_entities(registry, state.device_id)] == ["sensor.lounge_tv"]
    await _moved(hass, od, state)
    assert {e.entity_id for e in er.async_entries_for_device(registry, state.device_id)} > {WAKE, BY_HAND}
    assert [e.entity_id for e in device_entities(registry, state.device_id)] == ["sensor.lounge_tv"]


async def test_seen_again_does_not_take_them_for_the_device(hass: HomeAssistant) -> None:
    """Set by hand "until it is seen again": the switch and the button are always there, the device is not."""
    tv, od, state = await _tv(hass, MANUAL)
    await _moved(hass, od, state)
    # The device is switched off. Its integration stays loaded, so that Off Duty sees it come back.
    hass.states.async_set("sensor.lounge_tv", "unavailable")
    await _do(hass, DOMAIN, "set", device_id=[state.device_id], until_seen=True)
    for _ in range(3):
        await evaluate(hass, od)
    assert tv.state is LOADED and _state(hass, BY_HAND) == "on" and _state(hass, WAKE) != "unavailable"
    assert state.off_duty and state.reason == "Set by hand until it is seen again"

    hass.states.async_set("sensor.lounge_tv", "42")
    await evaluate(hass, od)
    assert not state.off_duty and _state(hass, BY_HAND) == "off"


async def _freezer(hass: HomeAssistant):
    """A TV with a rule and a freezer that must stay on, with the TV's button and switch put on the freezer."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["freezer"])
    tv, cold = device_id(hass, "lounge_tv"), device_id(hass, "freezer")
    od = await add_off_duty(hass, {tv: PLUG_OFF, cold: {"rule": "must_stay_on", "quiet_hours": 1}})
    await _moved(hass, od, od.runtime_data.devices[cold])
    return od, od.runtime_data.devices[cold]


async def test_a_missing_device_is_missing_whatever_they_say(hass: HomeAssistant, freezer: Any) -> None:
    od, cold = await _freezer(hass)
    hass.states.async_set("sensor.freezer", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    # Both are there and say something. The freezer is still gone.
    assert _state(hass, BY_HAND) == "off" and _state(hass, WAKE) != "unavailable"
    assert cold.missing and _state(hass, "binary_sensor.off_duty_freezer_missing") == "on"


async def test_the_quiet_check_and_the_shared_cause_do_not_read_them(hass: HomeAssistant) -> None:
    _, cold = await _freezer(hass)
    assert [e.entity_id for e in health._entities(hass, cold.device_id)] == ["sensor.freezer"]
    found = causes._states(hass, er.async_get(hass), cold.device_id)
    assert [e.entity_id for e, _ in found] == ["sensor.freezer"]


async def test_suggestions_do_not_judge_a_device_by_them(hass: HomeAssistant) -> None:
    """A device without a rule is offline when its own entities are: the scanner asks only those."""
    od, cold = await _freezer(hass)
    scanner = od.runtime_data.scanner
    registry = er.async_get(hass)
    assert list(scanner._judged_by(registry, cold.device_id)) == ["sensor.freezer"]
    hass.states.async_set("sensor.freezer", "unavailable")
    judged = scanner._judged_by(registry, cold.device_id)
    # Gone, with a moment since when: learned times need every judged entity to be gone.
    assert list(judged) == ["sensor.freezer"] and None not in judged.values()


async def test_a_rule_cannot_read_them(hass: HomeAssistant) -> None:
    _, _, state = await _tv(hass)
    for entity_id in (BY_HAND, WAKE):
        assert refused_entity(hass, state.device_id, entity_id) == "off_duty_entity"
        assert refused_entity(hass, state.device_id, entity_id, unloads=False) == "off_duty_entity"


async def test_a_template_cannot_read_them(hass: HomeAssistant) -> None:
    _, _, state = await _tv(hass)
    for entity_id in (BY_HAND, WAKE):
        checked = await async_check(hass, "{{ is_state('" + entity_id + "', 'on') }}")
        assert refused_template(hass, state.device_id, checked) == (TEMPLATE_OFF_DUTY_ENTITY, entity_id)


async def test_the_switch_is_never_suggested_as_a_plug(hass: HomeAssistant) -> None:
    _, od, _ = await _tv(hass)
    plugs = od.runtime_data.scanner._plugs(er.async_get(hass))
    assert "switch.plug" in plugs
    assert BY_HAND not in plugs and "switch.off_duty_paused" not in plugs
