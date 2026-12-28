"""The scripts of a rule: `run_before` when its device goes off duty, `run_after` when it is back. Each once."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import Context, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty import scripts
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import DeviceState
from custom_components.off_duty.rules import parts
from custom_components.off_duty.scripts import AWAY, HERE, LEAVING, RETURNING, next_turn
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake
from .test_is_not import _version

NOW = dt_util.utcnow()
LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
PLUG = "switch.tv_plug"
BEFORE, AFTER = "script.sim_before", "script.sim_after"
BOTH = {"run_before": BEFORE, "run_after": AFTER}
RULE = {"rule": "plug_off", "entity": PLUG, **BOTH}


class House:
    """A TV on a plug, and the two scripts of its rule: what they did, and how the integration was at that moment."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.ran: list[tuple[str, ConfigEntryState]] = []
        self.contexts: list[Context] = []
        # "works", "fails" or "hangs" (until `go_on`).
        self.how = "works"
        self.go_on = asyncio.Event()

    async def _step(self, call: ServiceCall) -> None:
        self.ran.append((call.data["which"], self.entry.state))
        self.contexts.append(call.context)
        if self.how == "fails":
            raise HomeAssistantError("secret reason of another integration")
        if self.how == "hangs":
            await self.go_on.wait()

    async def start(self, rule: dict = RULE, devices: tuple[str, ...] = ("lounge_tv",), **options: Any) -> None:
        self.hass.services.async_register("sim", "step", self._step)
        config = {
            which: {"mode": "parallel", "sequence": [{"action": "sim.step", "data": {"which": which}}]}
            for which in ("sim_before", "sim_after")
        }
        assert await async_setup_component(self.hass, "script", {"script": config})
        install_fake(self.hass)
        self.plug(True)
        self.entry = await add_fake_entry(self.hass, list(devices))
        self.ids = [device_id(self.hass, key) for key in devices]
        self.od = await add_off_duty(self.hass, {i: rule for i in self.ids}, **options)
        await self.look()

    def plug(self, on: bool) -> None:
        self.hass.states.async_set(PLUG, "on" if on else "off")

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def state(self) -> DeviceState:
        return self.manager.devices[self.ids[0]]

    @property
    def names(self) -> list[str]:
        return [which for which, _ in self.ran]

    async def settle(self) -> None:
        for _ in range(100):
            await asyncio.sleep(0)
        if self.how != "hangs" or self.go_on.is_set():
            # Home Assistant waits for the steps of a script here as well.
            await self.hass.async_block_till_done()

    async def look(self) -> None:
        """Two passes: a script that is done at once lets the second one unload."""
        for _ in range(2):
            await self.manager.async_evaluate()
            await self.settle()

    async def later(self, seconds: float) -> None:
        self.freezer.tick(timedelta(seconds=seconds))
        async_fire_time_changed(self.hass)
        await self.settle()
        await self.look()

    async def off(self) -> None:
        self.plug(False)
        await self.look()

    async def on(self) -> None:
        self.plug(True)
        await self.look()

    async def do(self, action: str, **data: Any) -> None:
        await self.hass.services.async_call(DOMAIN, action, {"device_id": [self.ids[0]], **data}, blocking=True)
        await self.look()

    async def reload(self, **options: Any) -> None:
        if options:
            self.hass.config_entries.async_update_entry(self.od, options={**self.od.options, **options})
        else:
            await self.hass.config_entries.async_reload(self.od.entry_id)
        await self.settle()
        await self.look()

    def lines(self, *actions: str) -> list[tuple[str, str]]:
        return [(x["action"], x["reason"]) for x in self.manager.log if not actions or x["action"] in actions]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


# --------------------------------------------------------------------- the turns


@pytest.mark.parametrize(
    ("turn", "off_duty", "paused_off", "on_trial", "then"),
    [
        (HERE, True, False, False, LEAVING),
        (HERE, False, False, False, HERE),
        # A pause is neither going nor coming back.
        (HERE, False, True, False, HERE),
        (AWAY, False, True, False, AWAY),
        (AWAY, True, False, False, AWAY),
        (AWAY, False, False, False, RETURNING),
        # Its rule was put on trial: that brings nothing back.
        (AWAY, False, False, True, HERE),
        # Off duty again before it was back.
        (RETURNING, True, False, False, AWAY),
        (RETURNING, False, False, False, RETURNING),
        # On duty again before anything was done about going.
        (LEAVING, False, False, False, HERE),
        (LEAVING, True, False, False, LEAVING),
    ],
)
def test_the_turns(turn: str, off_duty: bool, paused_off: bool, on_trial: bool, then: str) -> None:
    assert next_turn(turn, off_duty, paused_off, on_trial) == then


# --------------------------------------------------------- once, and at the right time


async def test_each_runs_once_for_each_time_it_goes_and_comes_back(house: House) -> None:
    await house.start()
    assert house.ran == []
    for _ in range(2):
        house.ran.clear()
        await house.off()
        # While the device could still be used.
        assert house.ran == [("sim_before", LOADED)] and house.entry.state is NOT_LOADED
        await house.later(3600)
        await house.on()
        assert house.names == ["sim_before"]
        await house.later(61)
        assert house.ran == [("sim_before", LOADED), ("sim_after", LOADED)]
        await house.later(3600)
        assert len(house.ran) == 2
    assert house.lines("script_started")[:2] == [
        ("script_started", f"Before it goes off duty: {BEFORE}"),
        ("script_started", f"Now that it is back: {AFTER}"),
    ]
    order = [a for a, _ in house.lines("off_duty", "script_started", "unloaded", "on_duty", "set_up")]
    assert order[:6] == ["off_duty", "script_started", "unloaded", "on_duty", "set_up", "script_started"]


async def test_without_the_keys_nothing_runs(house: House) -> None:
    await house.start({"rule": "plug_off", "entity": PLUG})
    await house.off()
    await house.on()
    await house.later(61)
    assert house.ran == [] and house.lines("script_started", "script_failed") == []


async def test_a_reload_of_off_duty_starts_nothing(house: House) -> None:
    await house.start()
    await house.off()
    for _ in range(2):
        await house.reload()
        assert house.names == ["sim_before"] and house.entry.state is NOT_LOADED
    await house.on()
    # In the middle of the boot delay: it is still to come, and comes once.
    await house.reload()
    assert house.names == ["sim_before"]
    await house.later(61)
    await house.reload()
    assert house.names == ["sim_before", "sim_after"]


@pytest.mark.parametrize("reloading", [True, False], ids=["reload", "restart"])
def test_what_the_store_brings_back(reloading: bool) -> None:
    def back(off_duty: bool, turn: str | None) -> str:
        state = DeviceState("id", "TV", RULE)
        state.restore({"rule": RULE, "off_duty": off_duty, **({"turn": turn} if turn else {})}, reloading)
        return state.turn

    # A store from before the scripts: nothing is due.
    assert back(True, None) == AWAY and back(False, None) == HERE
    assert back(True, "nonsense") == AWAY
    # Its return was not over: the script after is still to come, also after a restart.
    assert back(False, RETURNING) == RETURNING
    # Off duty for a pause.
    assert back(False, AWAY) == AWAY
    # After a restart it is too late for the script before.
    assert back(True, LEAVING) == (LEAVING if reloading else AWAY)


def test_only_an_unusual_turn_is_stored() -> None:
    state = DeviceState("id", "TV", RULE)
    assert "turn" not in state.saved()
    state.off_duty, state.turn = True, AWAY
    assert "turn" not in state.saved()
    state.off_duty = False
    assert state.saved()["turn"] == AWAY


async def test_it_is_written_down_before_the_script_starts(
    house: House, hass: HomeAssistant, hass_storage: dict[str, Any]
) -> None:
    await house.start()
    found: list[Any] = []

    async def step(_call: ServiceCall) -> None:
        saved = hass_storage["off_duty"]["data"]["states"][house.ids[0]]
        found.append((saved["off_duty"], saved.get("turn")))

    hass.services.async_register("sim", "step", step)
    await house.off()
    await house.on()
    await house.later(61)
    # A crash at that moment finds nothing that is still to be done.
    assert found == [(True, None), (False, None)]


async def test_off_again_during_the_boot_delay_was_no_return(house: House) -> None:
    await house.start()
    await house.off()
    await house.on()
    await house.later(20)
    await house.off()
    await house.later(300)
    assert house.names == ["sim_before"] and house.entry.state is NOT_LOADED
    await house.on()
    await house.later(61)
    assert house.names == ["sim_before", "sim_after"]


async def test_a_rule_that_ends_while_the_script_before_runs(house: House) -> None:
    await house.start()
    house.how = "hangs"
    await house.off()
    assert house.names == ["sim_before"] and house.entry.state is LOADED
    await house.on()
    # Not at the same time: first the one that runs has its time.
    assert house.names == ["sim_before"] and house.entry.state is LOADED
    house.how = "works"
    house.go_on.set()
    await house.settle()
    await house.look()
    assert house.names == ["sim_before", "sim_after"] and house.entry.state is LOADED
    assert house.lines("unloaded", "set_up") == []


async def test_a_wake_and_its_end(house: House) -> None:
    await house.start()
    await house.off()
    await house.do("wake", minutes=30)
    assert house.ran == [("sim_before", LOADED), ("sim_after", LOADED)]
    # Another end for the same wake is no second return.
    await house.do("wake", minutes=10)
    assert len(house.ran) == 2
    await house.later(601)
    assert house.names == ["sim_before", "sim_after", "sim_before"] and house.entry.state is NOT_LOADED


async def test_by_hand_and_a_holiday(house: House) -> None:
    await house.start()
    await house.do("set")
    assert house.names == ["sim_before"]
    # Off duty already: a holiday and a rule that begins to hold change nothing about that.
    await house.do("start_holiday")
    await house.off()
    assert house.names == ["sim_before"]
    await house.do("clear")
    assert house.names == ["sim_before"]
    await house.on()
    await house.later(61)
    assert house.names == ["sim_before", "sim_after"]


async def test_a_pause_is_neither_going_nor_coming_back(house: House, hass: HomeAssistant) -> None:
    await house.start()
    await house.off()
    await hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await house.look()
    assert house.entry.state is LOADED
    await house.later(120)
    await house.reload()
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await house.look()
    assert house.names == ["sim_before"] and house.entry.state is NOT_LOADED

    # Its rule ends during a pause: that is a return.
    await hass.services.async_call(DOMAIN, "pause", {}, blocking=True)
    await house.look()
    await house.on()
    assert house.names == ["sim_before", "sim_after"]
    # And it begins to hold in one: it goes when the pause ends.
    await house.off()
    assert len(house.ran) == 2
    await hass.services.async_call(DOMAIN, "resume", {}, blocking=True)
    await house.look()
    assert house.names == ["sim_before", "sim_after", "sim_before"]


async def test_a_trial_starts_nothing(house: House, freezer: FrozenDateTimeFactory) -> None:
    await house.start({**RULE, "trial_until": "2099-01-01T00:00:00+00:00"})
    await house.off()
    await house.on()
    await house.later(61)
    assert house.ran == []
    # What somebody does by hand is done for real, on trial or not.
    await house.do("set")
    assert house.names == ["sim_before"]


async def test_a_rule_that_is_put_on_trial_while_it_holds(house: House) -> None:
    await house.start()
    await house.off()
    trial = {**RULE, "trial_until": "2099-01-01T00:00:00+00:00"}
    await house.reload(devices={house.ids[0]: trial})
    await house.later(61)
    assert house.entry.state is LOADED and house.names == ["sim_before"]


async def test_a_wait_comes_first(house: House) -> None:
    await house.start({**RULE, "wait": 5})
    await house.off()
    assert house.ran == []
    await house.on()
    await house.off()
    await house.later(301)
    assert house.names == ["sim_before"]


async def test_after_an_early_start_only_at_the_real_end(house: House, freezer: FrozenDateTimeFactory) -> None:
    freezer.move_to("2026-01-10 12:00:00+00:00")
    times = {"rule": "times", "start": "12:30", "end": "13:30", "start_early": 5, **BOTH}
    await house.start(times)
    await house.hass.config.async_set_time_zone("UTC")
    await house.later(31 * 60)
    assert house.names == ["sim_before"] and house.entry.state is NOT_LOADED
    await house.later(55 * 60)
    assert house.entry.state is LOADED and house.state.off_duty
    assert house.names == ["sim_before"]
    await house.later(5 * 60)
    assert not house.state.off_duty and house.names == ["sim_before", "sim_after"]


async def test_an_integration_that_does_not_start(house: House, hass: HomeAssistant) -> None:
    await house.start()
    await house.off()
    hass.data[f"{FAKE}_fail"] = "error"
    await house.on()
    await house.later(61)
    await house.later(61)
    assert house.entry.state is not LOADED and house.names == ["sim_before"]
    hass.data[f"{FAKE}_fail"] = False
    await house.later(121)
    assert house.ran == [("sim_before", LOADED), ("sim_after", LOADED)]


async def test_after_waits_for_the_device_but_not_for_ever(house: House, hass: HomeAssistant) -> None:
    await house.start({**RULE, "mark_only": True})
    await house.off()
    # Only marked: both run all the same.
    assert house.ran == [("sim_before", LOADED)]
    sensor = "sensor.lounge_tv"
    hass.states.async_set(sensor, "unavailable")
    await house.on()
    await house.later(30)
    assert house.names == ["sim_before"]
    hass.states.async_set(sensor, "42")
    await house.look()
    assert house.names == ["sim_before", "sim_after"]

    await house.off()
    hass.states.async_set(sensor, "unavailable")
    await house.on()
    await house.later(50)
    assert len(house.ran) == 3
    # It may be the script that switches the device on.
    await house.later(11)
    assert len(house.ran) == 4


async def test_a_script_that_was_added_while_it_is_off_duty(house: House) -> None:
    await house.start({"rule": "plug_off", "entity": PLUG})
    await house.off()
    await house.reload(devices={house.ids[0]: RULE})
    assert house.ran == []
    await house.on()
    await house.later(61)
    assert house.names == ["sim_after"]


async def test_a_rule_that_is_deleted_starts_nothing(house: House) -> None:
    await house.start()
    await house.off()
    await house.reload(devices={})
    assert house.entry.state is LOADED and house.names == ["sim_before"]


async def test_several_devices_on_one_integration(house: House) -> None:
    await house.start({"rule": "manual", **BOTH}, ("lounge_tv", "sound_bar"))
    await house.do("set")
    # One of them is still in use: only marked.
    assert house.names == ["sim_before"] and house.entry.state is LOADED
    house.how = "hangs"
    await house.do("set", device_id=[house.ids[1]])
    assert house.names == ["sim_before"] * 2 and house.entry.state is LOADED
    house.go_on.set()
    await house.settle()
    await house.look()
    assert house.entry.state is NOT_LOADED
    house.how = "works"
    await house.do("clear")
    await house.later(61)
    # The other one is still off duty.
    assert house.names == ["sim_before", "sim_before", "sim_after"] and house.entry.state is LOADED


# ------------------------------------------------------------------- time and trouble


async def test_a_script_that_takes_long_does_not_stop_the_unload(house: House, monkeypatch: Any) -> None:
    monkeypatch.setattr(scripts, "BEFORE_SECONDS", 0.05)
    await house.start()
    house.how = "hangs"
    await house.off()
    assert house.entry.state is LOADED and house.state.off_duty
    # A reload in between does not cut its time short.
    await house.hass.config_entries.async_reload(house.od.entry_id)
    assert house.entry.state is LOADED
    waiting = list(scripts.held(house.hass).values())
    house.freezer.tick(1)
    await asyncio.wait(waiting, timeout=2)
    await house.look()
    assert house.entry.state is NOT_LOADED and house.names == ["sim_before"]
    # It was left alone, and may finish.
    assert house.hass.states.get(BEFORE).state == "on"
    house.go_on.set()
    await house.settle()
    assert house.hass.states.get(BEFORE).state == "off"
    assert house.lines("script_failed") == []


async def test_other_devices_do_not_wait(house: House, hass: HomeAssistant) -> None:
    await house.start()
    install_fake(hass, "fake_lamp")
    lamp = await add_fake_entry(hass, ["lamp"], "fake_lamp")
    lamp_id = device_id(hass, "lamp", "fake_lamp")
    await house.reload(devices={house.ids[0]: RULE, lamp_id: {"rule": "plug_off", "entity": PLUG}})
    house.how = "hangs"
    await house.off()
    assert lamp.state is NOT_LOADED and house.entry.state is LOADED
    house.go_on.set()
    await house.settle()


async def test_a_script_that_fails_costs_one_line_and_nothing_else(house: House) -> None:
    await house.start()
    house.how = "fails"
    await house.off()
    await house.later(600)
    assert house.entry.state is NOT_LOADED and house.names == ["sim_before"]
    assert house.lines("script_failed") == [("script_failed", f"{BEFORE} stopped with an error")]
    # What went wrong is in the trace of the script: never in this log.
    assert "secret reason" not in json.dumps(house.manager.log)


@pytest.mark.parametrize("how", ["gone", "disabled", "broken"])
async def test_a_script_that_cannot_run(house: House, hass: HomeAssistant, how: str) -> None:
    await house.start()
    ent_reg = er.async_get(hass)
    if how == "gone":
        ent_reg.async_remove(BEFORE)
    elif how == "disabled":
        ent_reg.async_update_entity(BEFORE, disabled_by=er.RegistryEntryDisabler.USER)
    else:
        hass.states.async_set(BEFORE, "unavailable")
    await house.settle()
    await house.off()
    assert house.entry.state is NOT_LOADED and house.ran == []
    assert house.lines("script_started", "script_failed") == [("script_failed", f"Could not start {BEFORE}")]
    await house.later(301)
    found = [(p.key, p.index, p.entity) for p in house.state.health]
    assert found == ([] if how == "broken" else [(f"entity_{how}", -1, BEFORE)])
    # The rule itself works as before.
    assert house.state.off_duty and house.state.problem == ""
    await house.on()
    await house.later(61)
    assert house.names == ["sim_after"]


# ------------------------------------------------------------- who, and what is told


async def test_it_runs_without_a_user_and_the_activity_says_who_did_it(
    house: House, hass: HomeAssistant, hass_admin_user: Any
) -> None:
    await house.start()
    events = async_capture_events(hass, "off_duty_script")
    user = await hass.auth.async_create_user("Sam", group_ids=[GROUP_ID_USER])
    await house.off()
    await hass.services.async_call(
        DOMAIN, "wake", {"device_id": house.ids}, blocking=True, context=Context(user_id=user.id)
    )
    await house.look()
    # Whoever may wake the device starts its script, and cannot say which.
    assert house.names == ["sim_before", "sim_after"]
    assert [c.user_id for c in house.contexts] == [None, None]
    assert [e.context.id for e in events] == [c.id for c in house.contexts]
    assert [e.data["when"] for e in events] == ["before", "after"]

    from custom_components.off_duty.logbook import async_describe_events

    told: dict[str, Any] = {}
    async_describe_events(hass, lambda domain, event, describe: told.update({event: describe}))
    said = [told["off_duty_script"](event) for event in events]
    assert said == [
        {"name": "Off Duty", "message": f"started {BEFORE} because Lounge Tv goes off duty"},
        {"name": "Off Duty", "message": f"started {AFTER} because Lounge Tv is back"},
    ]


async def test_nobody_who_only_looks_sees_them(house: House, hass: HomeAssistant) -> None:
    await house.start()
    er.async_get(hass).async_remove(BEFORE)
    await house.off()
    await house.later(301)
    await house.on()
    await house.later(61)
    assert "script" in json.dumps(house.manager.snapshot(), default=str)
    assert "sim_" not in json.dumps(for_reader(house.manager.snapshot()), default=str)
    assert "sim_" not in json.dumps(log_for_reader(house.manager.log))
    assert "sim_" not in json.dumps(house.manager.attributes(house.state), default=str)
    data = await async_get_config_entry_diagnostics(hass, house.od)
    assert "sim_before" not in json.dumps(data, default=str)
    rule = data["devices"][0]["rule"]
    assert rule["run_before"].startswith("script.entity_") and rule["run_after"].startswith("script.entity_")


async def test_another_id_is_followed(house: House, hass: HomeAssistant) -> None:
    await house.start()
    er.async_get(hass).async_update_entity(BEFORE, new_entity_id="script.sim_other_name")
    await house.settle()
    await house.later(3)
    assert house.od.options["devices"][house.ids[0]]["run_before"] == "script.sim_other_name"
    await house.off()
    assert house.names == ["sim_before"]


# ------------------------------------------------------------------------ the rule


@pytest.mark.parametrize("key", ["run_before", "run_after"])
@pytest.mark.parametrize(
    "what", ["automation.x", "switch.x", "script", "", "{{ x }}", ["script.a", "script.b"], {"action": "x"}]
)
def test_only_a_script_can_be_chosen(key: str, what: Any) -> None:
    with pytest.raises(Exception):  # noqa: B017 - whatever the schema calls it
        RULE_SCHEMA({"rule": "plug_off", "entity": PLUG, key: what})


def test_which_rules_can_have_them() -> None:
    for rule in (
        {"rule": "plug_off", "entity": PLUG},
        {"rule": "manual"},
        {"rule": "switch"},
        {"rule": "unless", "condition": {"rule": "manual"}, "unless": []},
    ):
        if rule["rule"] == "unless":
            rule = {
                "rule": "unless",
                "condition": {"rule": "plug_off", "entity": PLUG},
                "unless": [{"rule": "entity", "entity": "light.x", "state": "on"}],
            }
        assert RULE_SCHEMA({**rule, **BOTH}).items() >= BOTH.items()
        assert parts({**rule, **BOTH}) == parts(rule)
    with pytest.raises(Exception, match="run_"):
        RULE_SCHEMA({"rule": "must_stay_on", "run_before": BEFORE})
    with pytest.raises(Exception, match="run_"):
        GROUP_RULE_SCHEMA({"rule": "plug_off", "entity": PLUG, "run_after": AFTER})


def test_a_copy_leaves_them_out_and_keeps_its_own() -> None:
    assert _copied_rule(RULE, {}).keys().isdisjoint(BOTH)
    assert _copied_rule(RULE, {"rule": "manual", "run_after": "script.own"})["run_after"] == "script.own"


async def test_an_import_says_what_it_would_start(house: House, hass: HomeAssistant, hass_ws_client: Any) -> None:
    await house.start({"rule": "plug_off", "entity": PLUG, "run_after": AFTER})
    client = await hass_ws_client(hass)

    async def look(rule: dict) -> dict[str, Any]:
        device = {"id": house.ids[0], "name": "Lounge Tv", "integration": FAKE}
        content = {"format": "off_duty_rules", "version": 1, "rules": [{"device": device, "rule": rule}], "groups": [], "settings": {}}
        await client.send_json_auto_id({"type": "off_duty/import/check", "text": json.dumps(content)})
        answer = await client.receive_json()
        assert answer["success"], answer
        return answer["result"]["items"][0]

    found = await look({**RULE, "run_before": "script.not_here"})
    # The one it starts today is nothing new.
    assert found["acts"] == [{"what": "run_before", "entity": "script.not_here"}]
    assert found["missing"] == ["script.not_here"]


async def test_the_options_flow_keeps_and_empties_them(house: House, hass: HomeAssistant) -> None:
    await house.start()

    async def fill(**fields: Any) -> dict[str, Any]:
        flow = await hass.config_entries.options.async_init(house.od.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await hass.config_entries.options.async_configure(
            flow["flow_id"], {"device": house.ids[0], "rule": "plug_off"}
        )
        suggested = {str(k): (k.description or {}).get("suggested_value") for k in flow["data_schema"].schema}
        await hass.config_entries.options.async_configure(flow["flow_id"], {"entity": PLUG, **fields})
        await hass.async_block_till_done()
        return suggested

    assert (await fill(run_after=AFTER)).items() >= BOTH.items()
    rule = house.od.options["devices"][house.ids[0]]
    assert rule["run_after"] == AFTER and "run_before" not in rule


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 takes the keys for a part of the condition, and goes by the plug as before."""
    old = _version("v1.0.1", tmp_path)
    for plug, off in (("on", False), ("off", True)):
        (condition,) = old.conditions(RULE)
        said = old.rule_says_off(
            condition, entity_state=plug, sun_state=None, switch_on=False, local=NOW, now=NOW, track=old.PowerTrack()
        )
        assert old.combine(RULE, [said])[0] is off
