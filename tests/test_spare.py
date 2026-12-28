"""A spare for a device that must stay on: turned on once when the device is gone, and never off again."""

from __future__ import annotations

import asyncio
import json
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.off_duty import manager as manager_module
from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.spare import PENDING, TURNED_ON, WAS_ON, Spare, refused_spare
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA

from .conftest import FAKE, evaluate
from .test_disturb import CAN_WAIT
from .test_escalation import EVE, Second
from .test_is_not import _version
from .test_power import TITLE
from .test_seen import ALEX, MUST, PLUG, WORKING

SPARE = "switch.spare_pump"
WITH = {**MUST, "spare": SPARE}
ON = "spare pump was turned on in place of Freezer."
ALREADY = "spare pump, the spare for Freezer, is on already."
FAILED = "spare pump, the spare for Freezer, could not be turned on."
STILL = "spare pump was turned on in place of Freezer, and is still on. Off Duty does not switch it off."
GONE = "It must stay on, but has been unavailable for 5 min."
KINDS = {"spare_on", "spare_was_on", "spare_failed"}


class Spares(Second):
    """The house, with switches that say what was asked of them."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        super().__init__(hass, clock)
        self.on: list[str] = []
        self.off: list[str] = []
        # "works", "silent" (the call is fine, the state stays off), "fails" or "hangs".
        self.how = "works"
        self.go_on = asyncio.Event()

    async def switches(self) -> None:
        # First the ones of Home Assistant itself: set up later, they would take these actions over.
        for domain in ("switch", "light", "input_boolean"):
            assert await async_setup_component(self.hass, domain, {})
            self.hass.services.async_register(domain, "turn_on", self._turn_on)
            self.hass.services.async_register(domain, "turn_off", self._turn_off)
        self.hass.states.async_set(SPARE, "off")

    async def _turn_on(self, call: ServiceCall) -> None:
        self.on.extend([call.data["entity_id"]] if isinstance(call.data["entity_id"], str) else call.data["entity_id"])
        if self.how == "fails":
            raise HomeAssistantError("no route to the plug")
        if self.how == "hangs":
            await self.go_on.wait()
        if self.how != "silent":
            self.hass.states.async_set(self.on[-1], "on")

    async def _turn_off(self, call: ServiceCall) -> None:
        self.off.append(call.data["entity_id"])

    async def away(self, rule: dict[str, Any] | None = None, **options: Any) -> None:
        """The freezer is missing, and has a spare."""
        await self.open({"freezer": {**WITH, **(rule or {})}}, **{"escalate_to": [], **options})
        await self.gone("freezer")

    async def in_the_middle(self) -> asyncio.Task[None]:
        """Five minutes later the spare is asked to go on, and that is as far as it is."""
        self.clock.tick(300)
        waiting = asyncio.create_task(evaluate(self.hass, self.od))
        for _ in range(200):
            await asyncio.sleep(0)
        return waiting

    def texts(self, place: str = ALEX) -> list[str]:
        return [call["message"] for call in self.sent[place]]

    @property
    def spare_log(self) -> list[tuple[str, str]]:
        return [line for line in self.log if line[0] in KINDS]


@pytest.fixture
async def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]) -> Spares:
    house = Spares(hass, freezer)
    house.storage = hass_storage
    await house.switches()
    return house


# ---------------------------------------------------------------------- an outage


async def test_turned_on_once_and_never_off(house: Spares) -> None:
    await house.open({"freezer": WITH}, escalate_to=[])
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.wait()
    await house.wait(4)
    # Not before the alert.
    assert house.on == []
    await house.wait(1)
    assert house.on == [SPARE]
    assert house.titles(ALEX) == ["Freezer is missing"] and house.texts() == [f"{GONE}\n{ON}"]
    assert house.spare_log == [("spare_on", SPARE)]
    # Somebody switches it off: that is up to them.
    house.hass.states.async_set(SPARE, "off")
    await house.hours(30)
    assert house.on == [SPARE] and len(house.sent[ALEX]) == 1
    house.hass.states.async_set(SPARE, "on")
    await house.back("freezer")
    assert house.titles(ALEX) == ["Freezer is missing", "Freezer is back online"]
    assert house.texts()[1].split("\n")[-1] == STILL
    assert house.off == [] and house.state("freezer").spare is None
    assert "spare" not in house.state("freezer").saved()

    # The next outage is another one, and the spare is on from the one before.
    house.clear()
    await house.gone("freezer")
    assert house.on == [SPARE] and house.texts() == [f"{GONE}\n{ALREADY}"]


@pytest.mark.parametrize("spare", ["light.lamp", "input_boolean.spare"])
async def test_a_light_or_a_helper(house: Spares, spare: str) -> None:
    house.hass.states.async_set(spare, "off")
    await house.away({"spare": spare})
    assert house.on == [spare] and house.spare_log == [("spare_on", spare)]


async def test_a_short_outage_turns_nothing_on(house: Spares) -> None:
    await house.open({"freezer": WITH})
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.wait()
    await house.wait(4)
    await house.back("freezer")
    await house.wait(10)
    assert house.on == [] and house.sent[ALEX] == []


async def test_switched_off_counts_too(house: Spares) -> None:
    house.hass.states.async_set(PLUG, "on")
    await house.open({"freezer": {**WITH, "entity": PLUG}}, escalate_to=[])
    await house.set(PLUG, "off", 5)
    assert house.on == [SPARE]
    assert house.titles(ALEX) == ["Freezer is switched off"] and house.texts()[0].split("\n")[1] == ON
    # Then it is missing as well: the same outage.
    house.hass.states.async_set(PLUG, "unavailable")
    await house.gone("freezer")
    assert house.on == [SPARE] and house.titles(ALEX)[-1] == "Freezer is missing"
    assert house.texts()[-1].split("\n")[1] == ON


async def test_its_own_switch_is_tried_first(house: Spares) -> None:
    house.hass.states.async_set(PLUG, "on")
    await house.open({"freezer": {**WITH, "entity": PLUG, "turn_on": "always"}}, escalate_to=[])
    await house.set(PLUG, "off")
    for _ in range(10):
        await house.wait(1)
    # That worked, so there is nothing to replace.
    assert house.on == [PLUG] and house.spare_log == []
    house.hass.services.async_register("switch", "turn_on", _only(house, SPARE))
    await house.set(PLUG, "off")
    for _ in range(8):
        await house.wait(1)
    assert SPARE in house.on and house.spare_log == [("spare_on", SPARE)]
    assert house.on.index(SPARE) > 1 and house.on.count(SPARE) == 1


def _only(house: Spares, works: str) -> Any:
    async def turn_on(call: ServiceCall) -> None:
        house.on.append(call.data["entity_id"])
        if call.data["entity_id"] == works:
            house.hass.states.async_set(works, "on")

    return turn_on


async def test_no_warning_turns_it_on(house: Spares) -> None:
    house.hass.states.async_set("sensor.temperature", "4")
    rule = {**WITH, "value_entity": "sensor.temperature", "value_above": 10, "value_minutes": 5}
    await house.open({"freezer": rule})
    await house.set("sensor.temperature", "20", 5)
    assert len(house.sent[ALEX]) == 1 and house.on == []


# ---------------------------------------------------------------------- how the spare takes it


async def test_on_already(house: Spares) -> None:
    house.hass.states.async_set(SPARE, "on")
    await house.away()
    assert house.on == [] and house.texts() == [f"{GONE}\n{ALREADY}"]
    assert house.state("freezer").spare.result == WAS_ON
    assert house.spare_log == [("spare_was_on", SPARE)]
    # Somebody else turned it on, so there is nothing to say about it at the end.
    await house.back("freezer")
    assert "spare" not in house.texts()[-1]


@pytest.mark.parametrize("value", ["unavailable", None])
async def test_a_spare_that_is_not_there(house: Spares, value: str | None) -> None:
    if value:
        house.hass.states.async_set(SPARE, value)
    else:
        house.hass.states.async_remove(SPARE)
    await house.away()
    assert house.on == []
    name = "spare pump" if value else SPARE
    assert house.texts() == [f"{GONE}\n{name}, the spare for Freezer, could not be turned on."]
    assert house.spare_log == [("spare_failed", f"The spare {SPARE} does not answer")]
    # Hours later somebody may be busy with it: not tried again.
    house.hass.states.async_set(SPARE, "off")
    await house.hours(3)
    assert house.on == []


async def test_one_that_does_not_say_how_it_is_gets_a_try(house: Spares) -> None:
    house.hass.states.async_set(SPARE, "unknown")
    await house.away()
    assert house.on == [SPARE] and house.texts() == [f"{GONE}\n{ON}"]


@pytest.mark.parametrize("how", ["fails", "silent", "hangs"])
async def test_a_spare_that_does_not_go_on(house: Spares, how: str) -> None:
    house.how = how
    await house.open({"freezer": WITH}, escalate_to=[])
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.wait()
    waiting = await house.in_the_middle()
    assert house.on == [SPARE] and (how == "fails" or house.sent[ALEX] == [])
    # The clock of the test stands still, so this is what ends the wait.
    house.clock.tick(manager_module.WAKE_SWITCH_SECONDS + 1)
    await waiting
    await house.wait()
    # The alert itself never fails with it.
    assert house.titles(ALEX) == ["Freezer is missing"] and house.texts() == [f"{GONE}\n{FAILED}"]
    said = f"{SPARE}: no route to the plug" if how == "fails" else f"The spare {SPARE} does not answer"
    assert house.spare_log == [("spare_failed", said)]
    await house.hours(3)
    assert house.on == [SPARE]
    await house.back("freezer")
    assert "spare" not in house.texts()[-1]


async def test_two_devices_with_the_same_spare(house: Spares) -> None:
    await house.open({"freezer": WITH, "leak": WITH}, escalate_to=[])
    await house.gone("freezer", "leak")
    assert house.on == [SPARE]
    assert sorted(text.split("\n")[1] for text in house.texts()) == [ON, ON.replace("Freezer", "Leak")]


# ---------------------------------------------------------------------- once, whatever happens


async def test_once_through_a_reload_and_a_restart(house: Spares) -> None:
    await house.away()
    house.hass.states.async_set(SPARE, "off")
    assert house.state("freezer").saved()["spare"]["result"] == TURNED_ON
    await house.options(notify_repeat=0, missing_minutes=5)
    await house.hass.config_entries.async_reload(house.od.entry_id)
    await house.wait(10)
    assert house.state("freezer").missing and house.on == [SPARE]
    await house.restart()
    await house.wait(10)
    await house.hours(2)
    assert house.state("freezer").missing and house.on == [SPARE]
    assert [line for line in house.log if line[0] == "spare_on"] == [("spare_on", SPARE)]


async def test_it_is_in_the_store_before_it_is_done(house: Spares) -> None:
    stored: list[Any] = []

    async def turn_on(call: ServiceCall) -> None:
        stored.append(house.store["states"][house.ids["freezer"]].get("spare"))
        house.hass.states.async_set(SPARE, "on")

    house.hass.services.async_register("switch", "turn_on", turn_on)
    await house.away()
    assert len(stored) == 1 and stored[0]["at"] and stored[0]["result"] == PENDING


@pytest.mark.parametrize("on", [True, False])
async def test_a_crash_in_the_middle(house: Spares, on: bool) -> None:
    """It is not tried again. How the spare is now says how it went."""
    await house.away()
    await house.hass.config_entries.async_unload(house.od.entry_id)
    house.store["states"][house.ids["freezer"]]["spare"] |= {"result": PENDING, "told": False}
    house.hass.states.async_set(SPARE, "on" if on else "off")
    house.clear()
    await house.restart()
    await house.wait(6)
    await house.wait(1)
    assert house.on == [SPARE]
    assert house.titles(ALEX) == ["Spare device"] and house.texts() == [ON if on else FAILED]
    assert house.spare_log[-1][0] == ("spare_on" if on else "spare_failed")


async def test_not_in_the_first_minutes_after_a_start(house: Spares) -> None:
    await house.open({"freezer": WITH}, escalate_to=[], missing_minutes=1)
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.restart()
    await house.wait(2)
    assert house.state("freezer").missing and house.titles(ALEX) == ["Freezer is missing"]
    assert house.on == [] and "spare" not in house.texts()[0]
    await house.wait(4)
    await house.wait()
    assert house.on == [SPARE]
    # The alert was sent already, so this is a message of its own.
    assert house.titles(ALEX) == ["Freezer is missing", "Spare device"] and house.texts()[1] == ON


async def test_back_before_the_first_minutes_are_over(house: Spares) -> None:
    await house.open({"freezer": WITH}, escalate_to=[], missing_minutes=1)
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.restart()
    await house.wait(2)
    await house.back("freezer")
    await house.hours(1)
    assert house.on == []


async def test_a_reload_while_it_is_being_turned_on(house: Spares) -> None:
    house.how = "hangs"
    await house.open({"freezer": WITH}, escalate_to=[])
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.wait()
    waiting = await house.in_the_middle()
    assert house.on == [SPARE] and house.sent[ALEX] == []
    await house.hass.config_entries.async_reload(house.od.entry_id)
    assert house.state("freezer").spare.result == PENDING
    house.go_on.set()
    await waiting
    await house.hass.async_block_till_done(wait_background_tasks=True)
    await house.wait()
    assert house.on == [SPARE] and house.state("freezer").spare.result == TURNED_ON
    assert house.spare_log == [("spare_on", SPARE)]
    assert [text.split("\n")[-1] for text in house.texts()] == [ON]


async def test_stopping_leaves_nothing_waiting(house: Spares) -> None:
    await house.open({"freezer": WITH})
    house.manager.spares.begin(house.state("freezer"), dt_util.utcnow())
    assert house.hass.data[DOMAIN]["spares"]
    await house.hass.config_entries.async_unload(house.od.entry_id)
    assert not house.hass.data[DOMAIN].get("spares") and house.on == []


async def test_maintenance_in_between_is_the_same_outage(house: Spares) -> None:
    await house.away()
    house.hass.states.async_set(SPARE, "off")
    await house.click(ALEX, WORKING)
    assert house.state("freezer").maintenance and not house.state("freezer").missing
    await house.wait(30)
    assert house.on == [SPARE]
    await house.manager.async_end_maintenance([house.ids["freezer"]])
    await house.wait(10)
    await house.wait(10)
    assert house.state("freezer").missing and house.on == [SPARE]


async def test_none_during_maintenance(house: Spares) -> None:
    await house.open({"freezer": WITH})
    await house.manager.async_start_maintenance([house.ids["freezer"]])
    await house.gone("freezer")
    await house.hours(3)
    assert house.on == []


async def test_a_spare_that_is_chosen_during_the_outage(house: Spares) -> None:
    await house.open({"freezer": MUST}, escalate_to=[])
    await house.gone("freezer")
    assert house.texts() == [GONE]
    rules = {house.ids["freezer"]: WITH}
    await house.options(devices=rules)
    await house.wait()
    assert house.on == [SPARE] and house.titles(ALEX)[1:] == ["Spare device"]
    # Another one in its place is turned on too: it was chosen to be.
    house.hass.states.async_set("switch.other", "off")
    await house.options(devices={house.ids["freezer"]: {**MUST, "spare": "switch.other"}})
    await house.wait()
    assert house.on == [SPARE, "switch.other"]
    await house.options(devices={house.ids["freezer"]: MUST})
    await house.wait()
    assert house.state("freezer").spare is None and house.on == [SPARE, "switch.other"]


async def test_another_entity_id_is_the_same_spare(house: Spares) -> None:
    registry = er.async_get(house.hass)
    house.hass.states.async_remove(SPARE)
    entity = registry.async_get_or_create("switch", "elsewhere", "1", suggested_object_id="spare_pump")
    assert entity.entity_id == SPARE
    house.hass.states.async_set(SPARE, "off")
    await house.away()
    registry.async_update_entity(SPARE, new_entity_id="switch.pump_two")
    house.hass.states.async_set("switch.pump_two", "off")
    await house.hass.async_block_till_done()
    await house.wait(20)
    assert house.od.options["devices"][house.ids["freezer"]]["spare"] == "switch.pump_two"
    assert house.on == [SPARE]


async def test_a_deleted_rule_that_is_put_back(house: Spares, hass_ws_client: Any) -> None:
    await house.away(at="")
    house.hass.states.async_set(SPARE, "off")
    client = await hass_ws_client(house.hass)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": house.ids["freezer"]})
    token = (await client.receive_json())["result"]["undo"]
    await house.hass.async_block_till_done()
    assert not house.manager.devices
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": token})
    assert (await client.receive_json())["success"]
    await house.hass.async_block_till_done()
    await house.wait(10)
    assert house.state("freezer").spare.result == TURNED_ON and house.on == [SPARE]


def test_what_the_store_can_have() -> None:
    saved = Spare(SPARE, dt_util.utcnow(), TURNED_ON, True).saved()
    assert Spare.restored(json.loads(json.dumps(saved)), SPARE).saved() == saved
    assert Spare.restored(saved, "switch.other") is None and Spare.restored(saved, None) is None
    for broken in (
        None,
        "x",
        {},
        {"key": SPARE},
        {**saved, "at": 5},
        {**saved, "result": "odd"},
        {**saved, "result": []},
    ):
        assert Spare.restored(broken, SPARE) is None


# ---------------------------------------------------------------------- who is told, and when


async def test_do_not_disturb_does_not_stop_it(house: Spares) -> None:
    rules = {"freezer": {**CAN_WAIT, "spare": SPARE}}
    await house.open(rules, escalate_to=[], do_not_disturb=True)
    await house.at("23:00")
    await house.gone("freezer")
    assert house.on == [SPARE] and house.sent[ALEX] == []
    await house.wait(60)
    assert house.sent[ALEX] == []
    house.clear()
    await house.at("07:00")
    await house.wait(1)
    assert house.titles(ALEX) == ["Freezer is missing"] and house.texts()[0].split("\n")[1] == ON


async def test_back_during_the_night(house: Spares) -> None:
    """Nobody was told, and in the morning the spare is still on."""
    await house.open({"freezer": {**CAN_WAIT, "spare": SPARE}}, escalate_to=[], do_not_disturb=True)
    await house.at("23:00")
    await house.gone("freezer")
    await house.back("freezer")
    await house.wait(30)
    assert house.on == [SPARE] and house.sent[ALEX] == []
    await house.at("07:00")
    await house.wait(1)
    assert [text.split("\n")[-1] for text in house.texts()] == [STILL]


async def test_several_that_waited_are_one_message(house: Spares) -> None:
    rule = {**CAN_WAIT, "spare": SPARE}
    await house.open({"freezer": rule, "leak": rule}, escalate_to=[], do_not_disturb=True)
    await house.at("23:00")
    await house.gone("freezer", "leak")
    await house.at("07:00")
    await house.wait(1)
    assert len(house.sent[ALEX]) == 1
    lines = house.texts()[0].split("\n")
    assert ON in lines and ON.replace("Freezer", "Leak") in lines
    assert house.on == [SPARE]


async def test_nobody_to_tell(house: Spares) -> None:
    await house.away(notify=[])
    await house.hours(1)
    assert house.on == [SPARE] and house.state("freezer").spare.told
    await house.options(notify=[ALEX])
    await house.wait(5)
    assert "Spare device" not in house.titles(ALEX)


async def test_an_alert_that_is_sent_on_or_repeated(house: Spares) -> None:
    await house.away(escalate_to=[EVE], notify_repeat=1)
    house.hass.states.async_set(SPARE, "off")
    await house.wait(15)
    lines = house.texts(EVE)[0].split("\n")
    assert lines[1] == "spare pump, the spare for Freezer, is off now." and lines[2].startswith("Nobody has reacted")
    house.hass.states.async_set(SPARE, "on")
    await house.wait(60)
    assert house.texts()[-1].split("\n")[1] == ON
    await house.back("freezer")
    assert house.texts(EVE)[-1].split("\n")[-1] == house.texts()[-1].split("\n")[-1] == STILL


async def test_a_shared_cause(house: Spares) -> None:
    """One alert for all of them, and one message about the spares."""
    house.hass.states.async_set("switch.spare_two", "off")
    rules = {"freezer": WITH, "leak": {**MUST, "spare": "switch.spare_two"}, "alarm": MUST}
    await house.begin(rules, hub=True, notify=[ALEX], do_not_disturb=False, notify_repeat=1)
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.gone("freezer", "leak", "alarm")
    await house.wait(1)
    assert sorted(house.on) == [SPARE, "switch.spare_two"]
    assert len(house.sent[ALEX]) == 2 and house.titles(ALEX)[1] == "Spare device"
    assert sorted(house.texts()[1].split("\n")) == [ON, "spare two was turned on in place of Leak."]
    # The alert about all of them says it when it comes again.
    await house.wait(60)
    assert ON in house.texts()[-1].split("\n") and len(house.sent[ALEX]) == 3
    await house.back("freezer", "leak", "alarm")
    house.hass.states.async_set("sensor.hub", "42")
    await house.wait(1)
    assert house.titles(ALEX).count("Spare device") == 2
    assert STILL in house.texts()[[i for i, t in enumerate(house.titles(ALEX)) if t == "Spare device"][-1]]


async def test_the_internet(house: Spares) -> None:
    house.cloud = ("freezer", "leak", "alarm")
    await house.begin(dict.fromkeys(house.cloud, WITH), notify=[ALEX], do_not_disturb=False)
    await house.gone(*house.cloud)
    await house.wait(1)
    # They may work and only be out of reach: that is said where the spare is chosen.
    assert house.on == [SPARE] and house.titles(ALEX)[-1] == "Spare device"


async def test_a_power_cut(house: Spares) -> None:
    await house.begin({"freezer": WITH, "leak": MUST, "tv": MUST}, notify=[ALEX], do_not_disturb=False)
    await house.passes(5)
    await house.down(20)
    await house.up("freezer", "leak", "tv")
    await house.passes(4.5)
    assert house.titles(ALEX) == [TITLE] and house.on == []
    await house.passes(2)
    assert house.on == [SPARE]
    assert house.titles(ALEX) == [TITLE, "Spare device"] and house.texts()[1] == ON


# ---------------------------------------------------------------------- which switch can be one


async def test_what_is_refused(house: Spares, hass_ws_client: Any) -> None:
    hass = house.hass
    await house.open(
        {"freezer": MUST, "tv": {"rule": "manual"}, "marked": {"rule": "manual", "mark_only": True}}, at=""
    )
    registry = er.async_get(hass)
    entries = {entry.title: entry for entry in hass.config_entries.async_entries(FAKE)}

    def switch(key: str) -> str:
        return registry.async_get_or_create("switch", FAKE, f"{key}_9", config_entry=entries[key]).entity_id

    own, theirs, marked = switch("freezer"), switch("tv"), switch("marked")
    ours = registry.async_get_or_create("switch", DOMAIN, "x", config_entry=house.od).entity_id
    client = await hass_ws_client(hass)

    async def save(rule: dict[str, Any]) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/rule/set", "device_id": house.ids["freezer"], "rule": rule})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return answer

    for rule, code in (
        ({**WITH, "entity": SPARE}, "spare_plug"),
        ({**MUST, "spare": own}, "spare_same"),
        ({**MUST, "spare": theirs}, "spare_unloads"),
        ({**MUST, "spare": ours}, "spare_own"),
    ):
        answer = await save(rule)
        assert not answer["success"] and answer["error"]["code"] == code, rule
        assert answer["error"]["message"]
    # That integration is only marked, and never unloaded.
    assert (await save({**MUST, "spare": marked}))["success"]
    # Used by another rule: fine, a plug may have more than one task.
    hass.config_entries.async_update_entry(
        house.od,
        options={
            **house.od.options,
            "devices": {**house.od.options["devices"], house.ids["tv"]: {"rule": "plug_off", "entity": SPARE}},
        },
    )
    await hass.async_block_till_done()
    assert (await save(WITH))["success"]
    assert house.od.options["devices"][house.ids["freezer"]] == WITH
    assert refused_spare(hass, house.ids["freezer"], MUST, {}) is None


@pytest.mark.parametrize("spare", ["script.start", "sensor.x", "", "switch", ["switch.a", "switch.b"], None])
def test_what_it_can_be(spare: Any) -> None:
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({**MUST, "spare": spare})


def test_only_a_device_that_must_stay_on_has_one() -> None:
    assert RULE_SCHEMA(dict(WITH)) == WITH
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "manual", "spare": SPARE})
    with pytest.raises(vol.Invalid):
        GROUP_RULE_SCHEMA({"rule": "manual", "spare": SPARE})


async def test_a_file_says_what_it_would_do(house: Spares, hass_ws_client: Any) -> None:
    await house.open({"freezer": MUST}, at="")
    client = await hass_ws_client(house.hass)

    async def send(kind: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": f"off_duty/{kind}", **data})
        return await client.receive_json()

    file = (await send("export"))["result"]

    async def look(spare: str) -> dict[str, Any]:
        file["rules"][0]["rule"] = {**MUST, "spare": spare}
        return (await send("import/check", text=json.dumps(file)))["result"]["items"][0]

    found = await look("switch.not_here")
    assert found["acts"] == [{"what": "spare", "entity": "switch.not_here"}, {"what": "stay_on"}]
    assert found["missing"] == ["switch.not_here"]
    entry = next(e for e in house.hass.config_entries.async_entries(FAKE) if e.title == "freezer")
    own = er.async_get(house.hass).async_get_or_create("switch", FAKE, "9", config_entry=entry)
    found = await look(own.entity_id)
    assert found["status"] == "refused" and found["problem"] == "spare_same"
    await look(SPARE)
    assert (await send("import/apply", text=json.dumps(file), rules=[0]))["success"]
    await house.hass.async_block_till_done()
    assert house.od.options["devices"][house.ids["freezer"]]["spare"] == SPARE
    # It is in the next file, and nothing new here.
    file = (await send("export"))["result"]
    assert file["rules"][0]["rule"]["spare"] == SPARE
    assert not (await look(SPARE)).get("acts")


async def test_an_earlier_rule_is_used_again(house: Spares, hass_ws_client: Any) -> None:
    """With the same checks as when somebody saves the rule."""
    await house.open({"freezer": WITH, "tv": {"rule": "manual"}}, at="")
    entry = next(e for e in house.hass.config_entries.async_entries(FAKE) if e.title == "tv")
    theirs = er.async_get(house.hass).async_get_or_create("switch", FAKE, "9", config_entry=entry).entity_id
    client = await hass_ws_client(house.hass)
    freezer = house.ids["freezer"]

    async def send(kind: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": f"off_duty/rule/{kind}", "device_id": freezer, **data})
        answer = await client.receive_json()
        await house.hass.async_block_till_done()
        return answer

    assert (await send("set", rule=MUST))["success"]
    today, earlier = (await send("versions"))["result"]
    assert earlier["acts"] == [{"what": "spare", "entity": SPARE}, {"what": "stay_on"}] and today["acts"] == []
    house.hass.states.async_remove(SPARE)
    assert (await send("versions"))["result"][1]["missing"] == [SPARE]
    answer = await send("back", version=earlier["id"], today=today["id"])
    assert not answer["success"] and answer["error"]["translation_placeholders"] == {"entity": SPARE}
    assert house.od.options["devices"][freezer] == MUST

    # It is there again, but by now Off Duty may unload what it belongs to.
    house.hass.states.async_set(SPARE, "off")
    with patch.dict(WITH, {"spare": theirs}):
        assert refused_spare(house.hass, freezer, WITH, house.manager.rules) == "spare_unloads"
    with patch("custom_components.off_duty.websocket.refused_spare", return_value="spare_unloads"):
        answer = await send("back", version=earlier["id"], today=today["id"])
        assert answer["error"]["code"] == "spare_unloads"
    assert (await send("back", version=earlier["id"], today=today["id"]))["success"]
    assert house.od.options["devices"][freezer] == WITH


async def test_the_options_flow(house: Spares) -> None:
    await house.open({"freezer": MUST})
    options = house.hass.config_entries.options

    async def fill(**fields: Any) -> tuple[dict[str, Any], dict[str, Any]]:
        flow = await options.async_init(house.od.entry_id)
        await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await options.async_configure(flow["flow_id"], {"device": house.ids["freezer"], "rule": "must_stay_on"})
        shown = {str(key): (key.description or {}).get("suggested_value") for key in flow["data_schema"].schema}
        done = await options.async_configure(flow["flow_id"], fields)
        await house.hass.async_block_till_done()
        return shown, done

    shown, done = await fill(entity=SPARE, spare=SPARE)
    assert "spare" in shown and done["errors"] == {"spare": "spare_plug"}
    await fill(spare=SPARE)
    assert house.od.options["devices"][house.ids["freezer"]]["spare"] == SPARE
    shown, _ = await fill()
    assert shown["spare"] == SPARE
    assert "spare" not in house.od.options["devices"][house.ids["freezer"]]


async def test_a_spare_that_is_gone_is_a_problem_of_the_rule(house: Spares) -> None:
    await house.open({"freezer": WITH})
    assert house.state("freezer").health == []
    house.hass.states.async_remove(SPARE)
    await house.wait(6)
    await house.wait(6)
    assert [problem.entity for problem in house.state("freezer").health] == [SPARE]
    assert f"missing_{house.ids['freezer']}" not in house.issues and len(house.issues) == 1
    # Who only looks is not told which switch it is.
    assert SPARE in json.dumps(house.manager.snapshot(), default=str)
    assert SPARE not in json.dumps(for_reader(house.manager.snapshot()), default=str)
    house.hass.states.async_set(SPARE, "off")
    await house.wait()
    assert house.state("freezer").health == []


async def test_a_download_for_a_bug_report_names_it_not(house: Spares) -> None:
    await house.away()
    text = json.dumps(await async_get_config_entry_diagnostics(house.hass, house.od), default=str)
    assert "spare_pump" not in text and '"result": "turned_on"' in text


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 knows no spares: the device is watched as before, and nothing is turned on."""
    old = _version("v1.0.1", tmp_path)
    assert [c["rule"] for c in old.conditions(WITH)] == [c["rule"] for c in old.conditions(MUST)] == ["must_stay_on"]


async def test_a_store_from_before(house: Spares) -> None:
    """No key for it, in the middle of an outage: the spare is turned on, once."""
    await house.away({"spare": "switch.none_yet"})
    await house.hass.config_entries.async_unload(house.od.entry_id)
    house.store["states"][house.ids["freezer"]].pop("spare")
    house.hass.config_entries.async_update_entry(
        house.od, options={**house.od.options, "devices": {house.ids["freezer"]: WITH}}
    )
    await house.restart()
    await house.wait(6)
    await house.wait(1)
    assert house.on == [SPARE]
