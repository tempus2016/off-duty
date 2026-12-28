"""Waking a device can turn its plug on first (`wake_switch`): only on, only when woken, never when a rule ends."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import manager as manager_module
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.rules import conditions, parts

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.tv_plug"
OWN_PLUG = {"rule": "plug_off", "entity": PLUG, "wake_switch": PLUG}
# Holds all year round, so nothing but a wake ends it.
ALWAYS = {"rule": "dates", "start": "01-01", "end": "12-31", "wake_switch": PLUG}
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED


class Plugs:
    """The switches of the house: what was asked of them, and how they take it."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        self.on: list[str] = []
        self.off: list[str] = []
        self.contexts: list[Context] = []
        # "works", "silent" (the call is fine, the state stays off), "fails" or "hangs".
        self.how = "works"
        self.go_on = asyncio.Event()
        hass.services.async_register("switch", "turn_on", self._turn_on)
        hass.services.async_register("switch", "turn_off", self._turn_off)

    async def _turn_on(self, call: ServiceCall) -> None:
        self.on.append(call.data["entity_id"])
        if self.how == "fails":
            raise HomeAssistantError("no route to the plug")
        if self.how == "hangs":
            await self.go_on.wait()
        if self.how != "silent":
            self.hass.states.async_set(call.data["entity_id"], "on")

    async def _turn_off(self, call: ServiceCall) -> None:
        self.off.append(call.data["entity_id"])


@pytest.fixture
async def plugs(hass: HomeAssistant) -> Plugs:
    # First the switches of Home Assistant itself: set up later, they would take these actions over.
    assert await async_setup_component(hass, "switch", {})
    return Plugs(hass)


async def _tv(hass: HomeAssistant, rule: dict, plug: str = "off", **options: Any) -> tuple[Any, Any, Any]:
    install_fake(hass)
    hass.states.async_set(PLUG, plug)
    entry = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, **options)
    await evaluate(hass, od)
    return entry, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _wake(hass: HomeAssistant, *devices: str, **data: Any) -> None:
    await hass.services.async_call(DOMAIN, "wake", {"device_id": list(devices), **data}, blocking=True)
    await hass.async_block_till_done()


async def _pass(hass: HomeAssistant, freezer: FrozenDateTimeFactory, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()


def _lines(od: Any) -> list[tuple[str, str]]:
    return [(line["action"], line["reason"]) for line in od.runtime_data.log]


# ---------------------------------------------------------------------- the wake


@pytest.mark.parametrize("rule", [OWN_PLUG, ALWAYS], ids=["the plug of its rule", "another rule"])
async def test_the_plug_goes_on_and_the_integration_follows_after_the_boot_delay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs, rule: dict
) -> None:
    entry, od, state = await _tv(hass, rule)
    assert state.off_duty and entry.state is NOT_LOADED
    seen = len(od.runtime_data.log)

    await _wake(hass, state.device_id)
    assert plugs.on == [PLUG]
    assert not state.off_duty and entry.state is NOT_LOADED
    assert not state.switching
    setup_at = od.runtime_data.attributes(state)["setup_at"]
    assert setup_at == (dt_util.utcnow() + timedelta(seconds=60)).isoformat()
    # The passes in between change nothing about that.
    await _pass(hass, freezer, 30)
    await evaluate(hass, od)
    assert entry.state is NOT_LOADED and od.runtime_data.attributes(state)["setup_at"] == setup_at

    await _pass(hass, freezer, 31)
    assert entry.state is LOADED
    await _pass(hass, freezer, 3600)
    # Set up once, and the plug was asked once.
    assert _lines(od)[seen:] == [
        ("on_duty", "Woken by hand"),
        ("turned_on", "Woken by hand"),
        ("set_up", "Back on duty"),
    ]
    assert plugs.on == [PLUG] and plugs.off == []
    assert not state.off_duty and not state.not_back


async def test_a_plug_that_is_on_already_is_a_wake_as_ever(hass: HomeAssistant, plugs: Plugs) -> None:
    entry, _od, state = await _tv(hass, ALWAYS, plug="on")
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and plugs.on == []


async def test_without_the_key_nothing_is_switched(hass: HomeAssistant, plugs: Plugs) -> None:
    entry, _od, state = await _tv(hass, {"rule": "plug_off", "entity": PLUG})
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and plugs.on == []


async def test_a_rule_that_ends_by_itself_switches_nothing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    freezer.move_to("2026-06-01 12:00:00+00:00")
    rule = {"rule": "times", "start": "00:00", "end": "23:00", "wake_switch": PLUG}
    await hass.config.async_set_time_zone("UTC")
    entry, od, state = await _tv(hass, rule)
    assert state.off_duty
    freezer.move_to("2026-06-01 23:05:00+00:00")
    await evaluate(hass, od)
    await _pass(hass, freezer, 61)
    assert not state.off_duty and entry.state is LOADED
    # Nor does the end of something set by hand, of a holiday, or of a pause.
    for service, data in (
        ("set", {"device_id": [state.device_id]}),
        ("clear", {"device_id": [state.device_id]}),
        ("start_holiday", {"device_id": [state.device_id]}),
        ("end_holiday", {}),
        ("pause", {}),
        ("resume", {}),
    ):
        await hass.services.async_call(DOMAIN, service, data, blocking=True)
        await _pass(hass, freezer, 61)
    assert plugs.on == []


async def test_the_end_of_a_wake_for_a_while_leaves_the_plug_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    entry, _od, state = await _tv(hass, ALWAYS)
    await _wake(hass, state.device_id, minutes=30)
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED
    await _pass(hass, freezer, 30 * 60)
    assert state.off_duty and entry.state is NOT_LOADED
    assert hass.states.get(PLUG).state == "on" and plugs.off == []


async def test_a_wake_for_a_while_ends_when_its_own_plug_comes_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    """Its rule has ended, so there is nothing to go back to after 30 minutes."""
    entry, od, state = await _tv(hass, OWN_PLUG)
    await _wake(hass, state.device_id, minutes=30)
    assert not state.woken
    await _pass(hass, freezer, 61)
    await _pass(hass, freezer, 3600)
    assert not state.off_duty and entry.state is LOADED
    assert [action for action, _ in _lines(od)].count("set_up") == 1


async def test_now_does_not_wait_for_the_rest_of_the_boot_delay(hass: HomeAssistant, plugs: Plugs) -> None:
    """The button on a device that is waking up. Also when the plug never said that it is on."""
    plugs.how = "silent"
    entry, _od, state = await _tv(hass, ALWAYS)
    with pytest.MonkeyPatch.context() as patch:
        patch.setattr(manager_module, "WAKE_SWITCH_SECONDS", 0.05)
        await _wake(hass, state.device_id)
    assert entry.state is NOT_LOADED
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and plugs.on == [PLUG]


async def test_now_turns_the_plug_on_again_when_it_went_off_since(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    """What an earlier wake did says nothing about today."""
    entry, od, state = await _tv(hass, {**OWN_PLUG, "boot_delay": 60})
    await _wake(hass, state.device_id)
    await _pass(hass, freezer, 61)
    hass.states.async_set(PLUG, "off")
    await evaluate(hass, od)
    assert state.off_duty and entry.state is NOT_LOADED
    # Its plug comes on and goes off again before the boot delay is over: off duty, and woken once more.
    hass.states.async_set(PLUG, "on")
    await evaluate(hass, od)
    hass.states.async_set(PLUG, "off")
    await _wake(hass, state.device_id)
    assert plugs.on == [PLUG, PLUG] and entry.state is NOT_LOADED
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED


async def test_without_a_boot_delay_it_is_set_up_once_the_plug_is_on(hass: HomeAssistant, plugs: Plugs) -> None:
    entry, od, state = await _tv(hass, {**OWN_PLUG, "boot_delay": 0})
    plugs.how = "hangs"
    waking = hass.async_create_task(od.runtime_data.async_wake([state.device_id]))
    for _ in range(20):
        await asyncio.sleep(0)
    await od.runtime_data.async_evaluate()
    # On duty, and waiting for its plug: not one start that fails.
    assert not state.off_duty and state.switching and entry.state is NOT_LOADED
    plugs.go_on.set()
    await waking
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=1))
    await hass.async_block_till_done()
    assert entry.state is LOADED and [action for action, _ in _lines(od)].count("set_up") == 1


# ---------------------------------------------------------------------- a plug that does not do it


async def test_a_call_that_fails_is_logged_and_the_wake_goes_on(hass: HomeAssistant, plugs: Plugs) -> None:
    plugs.how = "fails"
    entry, od, state = await _tv(hass, OWN_PLUG)
    await _wake(hass, state.device_id)
    assert ("turn_on_failed", "no route to the plug") in _lines(od)
    # As a wake without a plug: at once, and until the rule next changes.
    assert entry.state is LOADED and state.woken and not state.off_duty


@pytest.mark.parametrize("how", ["silent", "hangs"])
async def test_a_plug_that_does_not_answer_holds_nothing_up(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs, how: str
) -> None:
    plugs.how = how
    entry, od, state = await _tv(hass, OWN_PLUG)
    waking = hass.async_create_task(od.runtime_data.async_wake([state.device_id]))
    for _ in range(20):
        await asyncio.sleep(0)
    assert plugs.on == [PLUG] and not waking.done()
    # The clock of the test stands still, so this is what ends the wait.
    freezer.tick(timedelta(seconds=manager_module.WAKE_SWITCH_SECONDS + 1))
    await waking
    await hass.async_block_till_done()
    assert ("turn_on_failed", "Its plug does not answer") in _lines(od)
    assert not state.off_duty and state.woken and not state.switching
    # It may have come on all the same: the boot delay first.
    assert entry.state is NOT_LOADED
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED
    # A call that hung was ended: it turns nothing on later.
    plugs.go_on.set()
    await hass.async_block_till_done()
    assert hass.states.get(PLUG).state == "off"


@pytest.mark.parametrize("plug", ["unavailable", "unknown", None])
async def test_a_plug_that_is_not_there_is_not_asked(hass: HomeAssistant, plugs: Plugs, plug: str | None) -> None:
    entry, od, state = await _tv(hass, ALWAYS)
    if plug is None:
        hass.states.async_remove(PLUG)
    else:
        hass.states.async_set(PLUG, plug)
    await _wake(hass, state.device_id)
    assert plugs.on == [] and ("turn_on_failed", "Its plug does not answer") in _lines(od)
    assert entry.state is LOADED


async def test_a_switch_of_a_kind_that_is_not_loaded(hass: HomeAssistant) -> None:
    hass.states.async_set("light.lamp", "off")
    entry, od, state = await _tv(hass, {**ALWAYS, "wake_switch": "light.lamp"})
    await _wake(hass, state.device_id)
    assert entry.state is LOADED and _lines(od)[-2][0] == "turn_on_failed"


# ---------------------------------------------------------------------- more than one


async def test_devices_on_one_plug_turn_it_on_once(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "off")
    entries = [await add_fake_entry(hass, [key]) for key in ("lounge_tv", "speakers", "lamp")]
    tv, speakers, lamp = (device_id(hass, key) for key in ("lounge_tv", "speakers", "lamp"))
    od = await add_off_duty(
        hass, {tv: OWN_PLUG, speakers: {**ALWAYS, "boot_delay": 120}, lamp: {"rule": "plug_off", "entity": PLUG}}
    )
    await evaluate(hass, od)
    await _wake(hass, tv, speakers, tv)
    assert plugs.on == [PLUG]
    # The third one hangs on the same plug: its rule ended, as when anybody turns that plug on.
    assert od.runtime_data.off_duty_count == 0
    await _pass(hass, freezer, 61)
    assert [entry.state for entry in entries] == [LOADED, NOT_LOADED, LOADED]
    await _pass(hass, freezer, 60)
    assert entries[1].state is LOADED


async def test_a_second_wake_while_the_plug_is_being_turned_on(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    entry, od, state = await _tv(hass, OWN_PLUG)
    plugs.how = "hangs"
    first = hass.async_create_task(od.runtime_data.async_wake([state.device_id]))
    for _ in range(20):
        await asyncio.sleep(0)
    await od.runtime_data.async_wake([state.device_id])
    assert plugs.on == [PLUG] and entry.state is NOT_LOADED
    plugs.go_on.set()
    await first
    await hass.async_block_till_done()
    assert entry.state is NOT_LOADED
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED


async def test_off_duty_starts_again_in_the_middle_of_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    entry, od, state = await _tv(hass, ALWAYS)
    plugs.how = "hangs"
    waking = hass.async_create_task(od.runtime_data.async_wake([state.device_id]))
    for _ in range(20):
        await asyncio.sleep(0)
    await hass.config_entries.async_reload(od.entry_id)
    plugs.go_on.set()
    await waking
    await hass.async_block_till_done()
    assert od.runtime_data.devices[state.device_id].woken
    assert entry.state is NOT_LOADED
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED and plugs.on == [PLUG]


async def test_automations_wait_for_the_integration(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    film = {"id": "film", "alias": "Film", "triggers": [], "actions": []}
    assert await async_setup_component(hass, "automation", {"automation": [film]})
    entry, od, state = await _tv(hass, {**ALWAYS, "automations": ["automation.film"]})
    await evaluate(hass, od)
    assert hass.states.get("automation.film").state == "off"
    await _wake(hass, state.device_id)
    assert entry.state is NOT_LOADED and hass.states.get("automation.film").state == "off"
    await _pass(hass, freezer, 61)
    assert entry.state is LOADED and hass.states.get("automation.film").state == "on"


# ---------------------------------------------------------------------- other rules and moments


async def test_a_rule_on_trial_switches_nothing_until_it_is_set_by_hand(hass: HomeAssistant, plugs: Plugs) -> None:
    until = (dt_util.utcnow() + timedelta(days=3)).isoformat()
    _entry, _od, state = await _tv(hass, {**ALWAYS, "trial_until": until})
    assert not state.off_duty
    await _wake(hass, state.device_id)
    assert plugs.on == []
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    assert state.off_duty
    await _wake(hass, state.device_id)
    assert plugs.on == [PLUG]


async def test_a_device_that_is_only_marked(hass: HomeAssistant, plugs: Plugs) -> None:
    entry, _od, state = await _tv(hass, {**OWN_PLUG, "mark_only": True})
    assert state.off_duty and entry.state is LOADED
    await _wake(hass, state.device_id)
    assert plugs.on == [PLUG] and not state.off_duty and entry.state is LOADED


async def test_the_key_says_nothing_about_when() -> None:
    assert conditions(OWN_PLUG) == [{"rule": "plug_off", "entity": PLUG}]
    assert parts(ALWAYS) == parts({k: v for k, v in ALWAYS.items() if k != "wake_switch"})


# ---------------------------------------------------------------------- who, and what they are told


async def test_who_may_not_control_can_wake_and_turns_on_that_plug_only(
    hass: HomeAssistant, hass_owner_user: Any, plugs: Plugs
) -> None:
    _entry, od, state = await _tv(hass, OWN_PLUG, admins_control=True)
    user = Context(user_id=(await hass.auth.async_create_user("Sim Person", group_ids=[GROUP_ID_USER])).id)
    button = er.async_get(hass).async_get_entity_id("button", DOMAIN, f"{state.device_id}_wake")
    await hass.services.async_call("button", "press", {"entity_id": button}, blocking=True, context=user)
    await hass.async_block_till_done()
    assert plugs.on == [PLUG]
    # Nothing a user can send names a switch.
    with pytest.raises(Exception, match="wake_switch|extra keys"):
        await hass.services.async_call(
            DOMAIN, "wake", {"device_id": [state.device_id], "wake_switch": "switch.oven"}, blocking=True, context=user
        )
    assert plugs.on == [PLUG]
    assert od.runtime_data.attributes(state).keys().isdisjoint({"wake_switch"})


async def test_who_only_looks_is_not_told_which_plug(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    registry = er.async_get(hass)
    entity = registry.async_get_or_create("switch", "sim", "1", suggested_object_id="tv_plug")
    assert entity.entity_id == PLUG
    _entry, od, state = await _tv(hass, ALWAYS)
    plugs.how = "fails"
    await _wake(hass, state.device_id)
    plugs.how = "works"
    await hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await _wake(hass, state.device_id)
    # It gets another id: the rule follows, and the log says so to administrators.
    registry.async_update_entity(PLUG, new_entity_id="switch.renamed_plug")
    await _pass(hass, freezer, 3)
    manager = od.runtime_data
    assert od.options["devices"][state.device_id]["wake_switch"] == "switch.renamed_plug"
    assert ("rule_updated", f"{PLUG} is now switch.renamed_plug") in _lines(od)
    seen = json.dumps([for_reader(manager.snapshot()), log_for_reader(manager.log)], default=str)
    assert "_plug" not in seen and "no route" not in seen
    assert "rule_updated" in seen and "turned_on" in seen
    assert "wake_switch" in json.dumps(manager.snapshot(), default=str)


async def test_a_rename_of_what_the_rule_reads_is_still_told(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, plugs: Plugs
) -> None:
    registry = er.async_get(hass)
    registry.async_get_or_create("switch", "sim", "1", suggested_object_id="tv_plug")
    _entry, od, _state = await _tv(hass, OWN_PLUG)
    registry.async_update_entity(PLUG, new_entity_id="switch.renamed_plug")
    await _pass(hass, freezer, 3)
    line = next(line for line in log_for_reader(od.runtime_data.log) if line["action"] == "rule_updated")
    assert line["reason"] == f"{PLUG} is now switch.renamed_plug"


async def test_the_download_has_no_name_of_it(hass: HomeAssistant, plugs: Plugs) -> None:
    _entry, od, _state = await _tv(hass, ALWAYS)
    data = await async_get_config_entry_diagnostics(hass, od)
    assert data["devices"][0]["rule"]["wake_switch"].endswith("entity_1")
    assert "tv_plug" not in json.dumps(data, default=str)


# ---------------------------------------------------------------------- saving it


async def _send(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_saving_it_and_what_is_refused(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    hass.states.async_set(PLUG, "on")
    await add_fake_entry(hass, ["lounge_tv", "speakers"])
    await add_fake_entry(hass, ["lamp"])
    tv, lamp = device_id(hass, "lounge_tv"), device_id(hass, "lamp")
    fake = hass.config_entries.async_entries("fake_tv")[0]
    registry = er.async_get(hass)
    own = registry.async_get_or_create("switch", "fake_tv", "9", config_entry=fake, suggested_object_id="tv_power")
    od = await add_off_duty(hass, {lamp: {**ALWAYS, "wake_switch": "switch.lamp_plug"}})
    client = await hass_ws_client(hass)

    for kind in (
        {"rule": "plug_off", "entity": PLUG},
        {"rule": "switch"},
        {"rule": "manual"},
        {"rule": "combined", "join": "or", "conditions": [{"rule": "plug_off", "entity": PLUG}] * 3},
    ):
        answer = await _send(client, "rule/set", device_id=tv, rule={**kind, "wake_switch": PLUG})
        assert answer["success"], answer
        await hass.async_block_till_done()
        assert od.options["devices"][tv]["wake_switch"] == PLUG

    for rule, code in (
        ({**ALWAYS, "wake_switch": own.entity_id}, "own_entity"),
        ({**ALWAYS, "wake_switch": "switch.off_duty_lamp_manual"}, "off_duty_entity"),
        ({**ALWAYS, "wake_switch": "script.anything"}, "invalid_format"),
        ({**ALWAYS, "wake_switch": ""}, "invalid_format"),
        ({"rule": "must_stay_on", "wake_switch": PLUG}, "invalid_format"),
    ):
        answer = await _send(client, "rule/set", device_id=tv, rule=rule)
        assert not answer["success"] and answer["error"]["code"] == code, rule

    # Another device that gets the rule keeps its own switch, or has none.
    answer = await _send(client, "rule/set", device_id=tv, rule=OWN_PLUG, also=[lamp, device_id(hass, "speakers")])
    assert answer["success"], answer
    await hass.async_block_till_done()
    rules = od.options["devices"]
    assert rules[tv]["wake_switch"] == PLUG and rules[lamp]["wake_switch"] == "switch.lamp_plug"
    assert "wake_switch" not in rules[device_id(hass, "speakers")]

    label = lr.async_get(hass).async_create("Seasonal").label_id
    answer = await _send(client, "group/set", label=label, rule=ALWAYS)
    assert answer["error"]["code"] == "invalid_format"


async def test_a_file_with_it_is_not_ticked(hass: HomeAssistant, hass_ws_client: Any) -> None:
    entry, od, state = await _tv(hass, {k: v for k, v in ALWAYS.items() if k != "wake_switch"})
    own = er.async_get(hass).async_get_or_create("switch", "fake_tv", "9", config_entry=entry)
    client = await hass_ws_client(hass)
    file = (await _send(client, "export"))["result"]

    async def look(rule: dict) -> dict[str, Any]:
        file["rules"][0]["rule"] = rule
        return (await _send(client, "import/check", text=json.dumps(file)))["result"]["items"][0]

    found = await look({**ALWAYS, "wake_switch": "switch.not_here"})
    assert found["acts"] == [{"what": "wake_switch", "entity": "switch.not_here"}]
    assert found["missing"] == ["switch.not_here"]
    found = await look({**ALWAYS, "wake_switch": own.entity_id})
    assert found["status"] == "refused" and found["problem"] == "own_entity"
    # It does that today already: nothing new.
    await look(ALWAYS)
    assert (await _send(client, "import/apply", text=json.dumps(file), rules=[0]))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][state.device_id]["wake_switch"] == PLUG
    assert (await look({**ALWAYS, "boot_delay": 5}))["acts"] == []


async def test_the_options_flow(hass: HomeAssistant) -> None:
    entry, od, state = await _tv(hass, {"rule": "manual"})
    own = er.async_get(hass).async_get_or_create("switch", "fake_tv", "9", config_entry=entry)
    options = hass.config_entries.options

    async def fill(wake_switch: str) -> dict[str, Any]:
        flow = await options.async_init(od.entry_id)
        await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        await options.async_configure(flow["flow_id"], {"device": state.device_id, "rule": "plug_off"})
        return await options.async_configure(flow["flow_id"], {"entity": PLUG, "wake_switch": wake_switch})

    assert (await fill(own.entity_id))["errors"] == {"wake_switch": "own_entity"}
    await fill(PLUG)
    await hass.async_block_till_done()
    assert od.options["devices"][state.device_id]["wake_switch"] == PLUG
