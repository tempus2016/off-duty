"""Who may control Off Duty: everybody, or administrators only (the option `admins_control`)."""

from __future__ import annotations

import json
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.core import Context, HomeAssistant
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.off_duty.access import admins_control
from custom_components.off_duty.const import CONF_ADMINS_CONTROL, DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.websocket import NOT_IN_A_FILE

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

OPEN = {"wake"}
TAG = "0f3c2a1b-sim-tag"


@pytest.fixture(autouse=True)
def somebody_owns_the_house(hass_owner_user: User) -> None:
    """Or the first user a test makes would be the owner, who is an administrator whatever the groups say."""


async def _user(hass: HomeAssistant, group: str = GROUP_ID_USER) -> Context:
    return Context(user_id=(await hass.auth.async_create_user("Sim Person", group_ids=[group])).id)


class House:
    """A TV with a plug, a radio with the rule "a switch says so" and a freezer that must stay on."""

    async def build(self, hass: HomeAssistant, **options: Any) -> House:
        self.hass = hass
        install_fake(hass)
        hass.states.async_set("switch.plug", "on")
        names = ["lounge_tv", "radio", "freezer"]
        for name in names:
            await add_fake_entry(hass, [name])
        self.tv, self.radio, self.freezer = (device_id(hass, name) for name in names)
        modes = [{"id": "m1", "name": "Guests", "icon": "mdi:sofa", "does": "on_duty", "devices": [self.tv]}]
        self.od = await add_off_duty(hass, {}, **{"modes": modes, **options})
        rules = {
            self.tv: {"rule": "plug_off", "entity_id": "switch.plug"},
            self.radio: {"rule": "switch"},
            self.freezer: {"rule": "must_stay_on"},
        }
        hass.config_entries.async_update_entry(self.od, options={**self.od.options, "devices": rules})
        await hass.async_block_till_done()
        await evaluate(hass, self.od)
        return self

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    def calls(self) -> dict[str, dict[str, Any]]:
        """Every action Off Duty has, with what it needs, in an order in which each of them works."""
        soon = dt_util.now() + timedelta(days=1)
        return {
            "plan": {"device_id": [self.tv], "start": soon, "until": soon + timedelta(hours=2)},
            "cancel_plan": {"device_id": [self.tv]},
            "set": {"device_id": [self.tv]},
            "wake": {"device_id": [self.tv]},
            "clear": {"device_id": [self.tv]},
            "start_holiday": {"device_id": [self.tv]},
            "end_holiday": {},
            "pause": {},
            "resume": {},
            "start_maintenance": {"device_id": [self.freezer]},
            "end_maintenance": {"device_id": [self.freezer]},
            "seen": {"device_id": [self.freezer]},
        }

    async def add_tag(self, freezer: FrozenDateTimeFactory) -> None:
        self.freezer_clock = freezer
        assert await async_setup_component(self.hass, "tag", {})
        await self.hass.data["tag"].async_create_item({"tag_id": TAG, "name": "Sim tag"})
        await self.hass.async_block_till_done()

    async def scan_ready(self, does: str, off: bool) -> None:
        """The tag does this now, the TV is off duty by hand or on duty, and the last scan is long ago."""
        entity = er.async_get(self.hass).async_get_entity_id("tag", "tag", TAG)
        link = {"tag": er.async_get(self.hass).async_get(entity).id, "device": self.tv, "does": does}
        self.hass.config_entries.async_update_entry(self.od, options={**self.od.options, "tags": [link]})
        await self.hass.async_block_till_done()
        await self.manager.async_clear([self.tv])
        if off:
            await self.manager.async_set([self.tv], None, False)
        self.freezer_clock.tick(60)
        await self.hass.async_block_till_done()

    def switches(self) -> list[str]:
        registry = er.async_get(self.hass)
        return [
            entry.entity_id
            for entry in er.async_entries_for_config_entry(registry, self.od.entry_id)
            if entry.domain == "switch"
        ]

    async def call(self, service: str, data: dict[str, Any], context: Context | None, domain: str = DOMAIN) -> bool:
        """Whether an action did not turn this user away."""
        try:
            await self.hass.services.async_call(domain, service, data, blocking=True, context=context)
        except ServiceValidationError as err:
            assert err.translation_key == ("ask_to_wake" if domain == DOMAIN and service == "wake" else "admins_only")
            return False
        finally:
            await self.hass.async_block_till_done()
        return True


async def test_everybody_may_until_an_administrator_chooses_otherwise(hass: HomeAssistant) -> None:
    house = await House().build(hass)
    user = await _user(hass)
    assert admins_control(hass) is False
    # Every action is in the list here: a new one has to be decided.
    assert set(hass.services.async_services_for_domain(DOMAIN)) == set(house.calls())
    for service, data in house.calls().items():
        assert await house.call(service, data, user), service
    for switch in house.switches():
        assert await house.call("turn_on", {"entity_id": switch}, user, "switch"), switch
        assert await house.call("turn_off", {"entity_id": switch}, user, "switch"), switch


async def test_a_user_is_refused_and_nothing_changes(hass: HomeAssistant) -> None:
    house = await House().build(hass, admins_control=True)
    user = await _user(hass)
    for service, data in house.calls().items():
        assert await house.call(service, data, user) is (service in OPEN), service
    assert not house.manager.paused and not house.manager.on_holiday
    assert "manual" not in str(house.manager.overrides)
    assert not house.manager.devices[house.freezer].maintenance

    # The switches do the same things: pause, holiday, a mode, by hand for two devices, and the one of a rule.
    switches = house.switches()
    assert len(switches) == 6
    house.manager.remember_holiday_devices([house.tv])
    for switch in switches:
        for service in ("turn_on", "toggle"):
            assert not await house.call(service, {"entity_id": switch}, user, "switch"), switch
        assert hass.states.get(switch).state == "off"
        # Nor off again, once an administrator turned it on.
        assert await house.call("turn_on", {"entity_id": switch}, None, "switch")
        assert hass.states.get(switch).state == "on", switch
        assert not await house.call("turn_off", {"entity_id": switch}, user, "switch"), switch
        assert hass.states.get(switch).state == "on", switch
        assert await house.call("turn_off", {"entity_id": switch}, None, "switch")


async def test_a_user_can_still_wake_a_device(hass: HomeAssistant) -> None:
    house = await House().build(hass, admins_control=True)
    user = await _user(hass)
    button = next(e.entity_id for e in er.async_get(hass).entities.values() if e.unique_id == f"{house.tv}_wake")
    for service, data, domain in (
        ("wake", {"device_id": [house.tv]}, DOMAIN),
        ("press", {"entity_id": button}, "button"),
    ):
        assert await house.call("set", {"device_id": [house.tv]}, None)
        assert house.manager.devices[house.tv].off_duty
        assert await house.call(service, data, user, domain)
        assert not house.manager.devices[house.tv].off_duty


async def test_with_ask_to_wake_nothing_is_open_to_a_user(hass: HomeAssistant) -> None:
    """The option on top of it: then `OPEN` is empty. What they do instead is in test_asking.py."""
    house = await House().build(hass, admins_control=True, ask_to_wake=True)
    user = await _user(hass)
    assert await house.call("set", {"device_id": [house.tv]}, None)
    for service, data in house.calls().items():
        assert not await house.call(service, data, user), service
    assert house.manager.devices[house.tv].off_duty
    # Somebody who was deleted, or whose account is turned off, does not get further.
    assert not await house.call("wake", house.calls()["wake"], Context(user_id="gone"))


@pytest.mark.parametrize("ask", [False, True])
async def test_administrators_and_automations_are_never_refused(hass: HomeAssistant, ask: bool) -> None:
    house = await House().build(hass, admins_control=True, ask_to_wake=ask)
    for context in (await _user(hass, GROUP_ID_ADMIN), Context(), None):
        for service, data in house.calls().items():
            assert await house.call(service, data, context), service
        for switch in house.switches():
            assert await house.call("turn_on", {"entity_id": switch}, context, "switch")
            assert await house.call("turn_off", {"entity_id": switch}, context, "switch")
    # Somebody who was deleted is no administrator.
    assert not await house.call("pause", {}, Context(user_id="gone"))


async def _scans(house: House, context: Context) -> list[bool]:
    """What a scan of a tag does for this user: whether it wakes the TV, sets it off duty, and does either in turn."""
    done = []
    for does, start in (("wake", True), ("off", False), ("switch", True), ("switch", False)):
        await house.scan_ready(does, start)
        house.hass.bus.async_fire("tag_scanned", {"tag_id": TAG, "device_id": None}, context=context)
        await house.hass.async_block_till_done()
        done.append(house.manager.devices[house.tv].off_duty is not start)
    return done


@pytest.mark.parametrize(
    ("options", "user", "nobody"),
    [
        ({}, [True] * 4, [True] * 4),
        ({"ask_to_wake": True}, [True] * 4, [True] * 4),
        ({"admins_control": True}, [True, False, True, False], [False] * 4),
        ({"admins_control": True, "ask_to_wake": True}, [False] * 4, [False] * 4),
    ],
)
async def test_the_scan_of_a_tag_is_a_way_in_as_well(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    options: dict[str, bool],
    user: list[bool],
    nobody: list[bool],
) -> None:
    """The user who scanned needs what the action needs. Unlike an action, a scan nobody stands for is refused."""
    house = await House().build(hass, **options)
    await house.add_tag(freezer)
    person, admin, off = await _user(hass), await _user(hass, GROUP_ID_ADMIN), await _user(hass, GROUP_ID_ADMIN)
    assert await _scans(house, person) == user
    assert await _scans(house, admin) == [True] * 4
    assert await _scans(house, Context()) == nobody
    # Never by somebody who was deleted or whose account is turned off, also when everybody may.
    await hass.auth.async_deactivate_user(await hass.auth.async_get_user(off.user_id))
    assert await _scans(house, off) == [False] * 4
    assert await _scans(house, Context(user_id="gone")) == [False] * 4


async def test_an_automation_set_off_by_a_user_works_and_a_script_they_start_does_not(hass: HomeAssistant) -> None:
    house = await House().build(hass, admins_control=True)
    user = await _user(hass)
    pause = [{"action": "off_duty.pause"}]
    assert await async_setup_component(
        hass,
        "automation",
        {"automation": {"triggers": {"trigger": "state", "entity_id": "light.sim", "to": "on"}, "actions": pause}},
    )
    assert await async_setup_component(hass, "script", {"script": {"sim_pause": {"sequence": pause}}})
    await hass.async_block_till_done()

    with pytest.raises(ServiceValidationError):
        await hass.services.async_call("script", "sim_pause", {}, blocking=True, context=user)
    await hass.async_block_till_done()
    assert not house.manager.paused

    hass.states.async_set("light.sim", "on", context=user)
    await hass.async_block_till_done()
    assert house.manager.paused


async def test_it_is_a_setting_that_the_card_can_see_and_a_file_never_carries(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    house = await House().build(hass)
    client = await hass_ws_client(hass)

    async def ask(command: str, **data: Any) -> dict[str, Any]:
        await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return answer

    assert house.manager.snapshot()["admins_control"] is False
    assert hass.states.get("switch.off_duty_holiday").attributes["admins_only"] is False
    assert (await ask("settings", boot_delay=60, missing_minutes=5, admins_control=True))["success"]
    assert house.od.options[CONF_ADMINS_CONTROL] is True
    assert house.manager.snapshot()["admins_control"] is True
    assert hass.states.get("switch.off_duty_holiday").attributes["admins_only"] is True
    assert (await async_get_config_entry_diagnostics(hass, house.od))["settings"][CONF_ADMINS_CONTROL] is True

    assert CONF_ADMINS_CONTROL in NOT_IN_A_FILE
    file = (await ask("export"))["result"]
    assert CONF_ADMINS_CONTROL not in file["settings"]
    # Importing a file cannot open it again.
    file["settings"]["show_reason"] = True
    assert (await ask("import/apply", text=json.dumps(file), settings=True))["success"]
    assert house.od.options[CONF_ADMINS_CONTROL] is True
    file["settings"][CONF_ADMINS_CONTROL] = False
    assert not (await ask("import/check", text=json.dumps(file)))["success"]
