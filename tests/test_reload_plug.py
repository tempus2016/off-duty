"""A plug that hangs: after the last try to turn it on, its integration is reloaded once, and only then the alert."""

from __future__ import annotations

from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import DeviceState

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUGS = "fake_plugs"
PLUG = "switch.freezer_plug"
OTHER_PLUG = "switch.fridge_plug"
RELOADED = "Off Duty tried to turn it on and reloaded the integration of its switch, but it is still off."
TRIED = "Off Duty tried to turn it on, but it did not stay on."


class Kitchen:
    """A freezer and a fridge, each on a plug of one integration that Off Duty may reload."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, freezer
        self.sent: list[str] = []
        self.messages: list[str] = []
        self.calls: list[str] = []
        self.reloads: list[str] = []
        # What the plug does when it is asked to turn on, and what a reload does to it.
        self.works = False
        self.error = False
        self.after_reload: str | None = "works"

    async def start(self, on_fail: str | None = "reload", domain: str = PLUGS, both: bool = False) -> None:
        install_fake(self.hass)
        install_fake(self.hass, domain)

        async def notify(call: ServiceCall) -> None:
            self.sent.append(call.data["title"])
            self.messages.append(call.data["message"])

        async def turn(call: ServiceCall) -> None:
            entity = call.data["entity_id"]
            entity = entity[0] if isinstance(entity, list) else entity
            self.calls.append(entity)
            if self.error:
                raise HomeAssistantError("no answer")
            if self.works:
                self.hass.states.async_set(entity, "on")

        self.hass.services.async_register("notify", "mobile_app_pixel", notify)
        await add_fake_entry(self.hass, ["freezer", "fridge"])
        self.plugs = await add_fake_entry(self.hass, ["plug_strip"], domain)
        registry = er.async_get(self.hass)
        for name in ("freezer_plug", "fridge_plug"):
            registry.async_get_or_create("switch", domain, name, config_entry=self.plugs, suggested_object_id=name)
        self.dev = device_id(self.hass, "freezer")
        self.other = device_id(self.hass, "fridge")
        extra = {"on_fail": on_fail} if on_fail else {}
        rules = {self.dev: {"rule": "must_stay_on", "entity": PLUG, "turn_on": "always", **extra}}
        if both:
            rules[self.other] = {"rule": "must_stay_on", "entity": OTHER_PLUG, "turn_on": "always", **extra}
        self.hass.states.async_set(PLUG, "on")
        self.hass.states.async_set(OTHER_PLUG, "on")
        self.od = await add_off_duty(self.hass, rules, notify=["notify.mobile_app_pixel"])
        self.hass.services.async_register("switch", "turn_on", turn)
        await self.wait()

    async def reload(self, entry_id: str) -> bool:
        """What stands in for Home Assistant's reload of the plugs."""
        self.reloads.append(entry_id)
        if self.after_reload == "works":
            self.works = True
        elif self.after_reload == "error":
            raise HomeAssistantError("it hangs")
        elif self.after_reload:
            for entity in (PLUG, OTHER_PLUG):
                if self.hass.states.get(entity).state != "on":
                    self.hass.states.async_set(entity, self.after_reload)
        return True

    async def plug(self, state: str, seconds: float = 0, entity: str = PLUG) -> None:
        self.hass.states.async_set(entity, state)
        await self.wait(seconds)

    async def wait(self, seconds: float = 0) -> None:
        self.clock.tick(timedelta(seconds=seconds))
        await evaluate(self.hass, self.od)
        await evaluate(self.hass, self.od)

    async def fail(self, ticks: int = 7) -> None:
        """Off, and long enough for every try and what follows them: a try after 30, 90 and 150 s."""
        with patch.object(self.hass.config_entries, "async_reload", side_effect=self.reload):
            await self.plug("off")
            for _ in range(ticks):
                await self.wait(30)

    @property
    def log(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.od.runtime_data.log]

    @property
    def state(self) -> DeviceState:
        return self.od.runtime_data.devices[self.dev]


@pytest.fixture
def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Kitchen:
    return Kitchen(hass, freezer)


async def test_a_plug_that_hangs_is_reloaded_and_then_turned_on(home: Kitchen) -> None:
    await home.start()
    await home.fail()
    assert home.reloads == [home.plugs.entry_id]
    # Three tries, and one more after the reload.
    assert home.calls == [PLUG] * 4
    assert home.log == [
        ("turn_on_failed", "Try 3 of 3"),
        ("plug_reloaded", "Turning it on failed 3 times"),
        ("turned_on", "After the reload"),
    ]
    assert home.sent == ["Freezer is on again"]
    await home.wait(600)
    assert home.sent == ["Freezer is on again"]
    assert not home.state.reload_tried and not home.state.turn_on_fails
    assert not home.od.runtime_data.snapshot()["devices"][0]["reloading"]


async def test_the_alert_says_that_a_reload_did_not_help(home: Kitchen) -> None:
    await home.start()
    home.after_reload = None
    await home.fail(8)
    assert home.reloads == [home.plugs.entry_id]
    assert home.calls == [PLUG] * 4
    assert not home.sent
    with patch.object(home.hass.config_entries, "async_reload", side_effect=home.reload):
        await home.wait(60)
        assert home.sent == ["Freezer is switched off"]
        assert home.messages[0].endswith(RELOADED)
        assert home.log[-2:] == [
            ("turn_on_failed", "Still off after the reload"),
            ("switched_off", f"Off for 5 min ({PLUG})"),
        ]
        # An hour later Off Duty tries again, as ever. The reload was for this time it is off: not again.
        for _ in range(10):
            await home.wait(600)
    assert len(home.calls) > 4
    assert len(home.reloads) == 1
    assert home.sent == ["Freezer is switched off"]


async def test_a_plug_that_switches_itself_off_is_never_reloaded(home: Kitchen) -> None:
    """It goes on each time and off again, for safety maybe: a reload would not help, and nothing more is tried."""
    await home.start()
    home.works = True
    with patch.object(home.hass.config_entries, "async_reload", side_effect=home.reload):
        for _ in range(3):
            await home.plug("off")
            await home.wait(61)
            assert home.hass.states.get(PLUG).state == "on"
        await home.plug("off")
        for _ in range(12):
            await home.wait(30)
    assert home.calls == [PLUG] * 3
    assert not home.reloads
    assert home.sent[3:] == ["Freezer is switched off"]
    assert home.messages[3].endswith(TRIED)
    assert "plug_reloaded" not in [action for action, _ in home.log]


async def test_on_and_off_again_before_off_duty_looks_is_not_a_plug_that_hangs(home: Kitchen) -> None:
    await home.start()
    manager = home.od.runtime_data
    with patch.object(home.hass.config_entries, "async_reload", side_effect=home.reload):
        await home.plug("off")
        for _ in range(4):
            await home.wait(30)
        assert home.state.turn_on_fails == 2
        # Between two looks: only the change itself tells.
        home.hass.states.async_set(PLUG, "on")
        home.hass.states.async_set(PLUG, "off")
        await home.hass.async_block_till_done()
        assert home.state.turn_on_fails == 0
        for _ in range(8):
            await home.wait(30)
    assert not home.reloads
    assert manager.devices[home.dev].switched_off


async def test_a_hub_is_never_reloaded(home: Kitchen) -> None:
    await home.start(domain="mqtt")
    await home.fail(12)
    assert not home.reloads
    assert home.calls == [PLUG] * 3
    assert home.sent == ["Freezer is switched off"]
    assert home.messages[0].endswith(TRIED)
    assert home.log[0] == ("turn_on_failed", "Try 3 of 3")


async def test_a_switch_without_an_integration_is_not_reloaded(home: Kitchen) -> None:
    await home.start()
    er.async_get(home.hass).async_remove(PLUG)
    home.hass.states.async_set(PLUG, "on")
    await home.wait()
    await home.fail(12)
    assert not home.reloads
    assert home.sent == ["Freezer is switched off"]


async def test_an_integration_that_is_not_loaded_is_not_reloaded(home: Kitchen) -> None:
    await home.start()
    await home.hass.config_entries.async_unload(home.plugs.entry_id)
    assert home.plugs.state is ConfigEntryState.NOT_LOADED
    await home.fail(12)
    assert not home.reloads
    assert home.sent == ["Freezer is switched off"]


async def test_without_the_setting_nothing_is_reloaded(home: Kitchen) -> None:
    """A rule from before, or one that says "alert at once"."""
    await home.start(on_fail=None)
    await home.fail(12)
    assert not home.reloads
    assert home.calls == [PLUG] * 3
    assert home.messages == [f"It must stay on, but has been off for 5 min. {TRIED}"]
    assert "reload_tried" in home.state.saved() and not home.state.reload_tried


async def test_alert_at_once_reloads_nothing(home: Kitchen) -> None:
    await home.start(on_fail="alert")
    await home.fail(12)
    assert not home.reloads
    assert home.sent == ["Freezer is switched off"]


async def test_one_reload_an_hour_for_an_integration(home: Kitchen) -> None:
    """Two devices on plugs of the same integration: the second one has to do without."""
    await home.start(both=True)
    await home.fail()
    assert len(home.reloads) == 1
    home.works = False
    with patch.object(home.hass.config_entries, "async_reload", side_effect=home.reload):
        await home.plug("off", entity=OTHER_PLUG)
        for _ in range(12):
            await home.wait(30)
        assert home.calls.count(OTHER_PLUG) == 3
        assert len(home.reloads) == 1
        assert home.sent[1:] == ["Fridge is switched off"]
        assert home.messages[1].endswith(TRIED)
        # After the hour it may: the fridge is still off, and its plug never answered.
        for _ in range(7):
            await home.wait(600)
    assert len(home.reloads) == 2
    assert home.sent[1:] == ["Fridge is switched off", "Fridge is on again"]


async def test_nothing_is_reloaded_while_somebody_works_on_it(home: Kitchen) -> None:
    await home.start()
    await home.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": home.dev}, blocking=True)
    await home.fail(12)
    assert not home.reloads and not home.calls and not home.sent


async def test_work_that_starts_after_the_tries_stops_the_reload(home: Kitchen) -> None:
    await home.start()
    await home.fail(5)
    assert len(home.calls) == 3 and not home.reloads
    await home.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": home.dev}, blocking=True)
    await home.fail(12)
    assert not home.reloads and len(home.calls) == 3 and not home.sent
    assert home.state.turn_on_fails == 0


async def test_a_plug_that_is_on_after_the_reload_needs_no_more_try(home: Kitchen) -> None:
    await home.start()
    home.after_reload = "on"
    await home.fail()
    assert home.calls == [PLUG] * 3
    assert home.log[-1] == ("turned_on", "After the reload")
    assert home.sent == ["Freezer is on again"]


async def test_a_plug_that_does_not_come_back_from_the_reload_still_alerts(home: Kitchen) -> None:
    await home.start()
    home.after_reload = "unavailable"
    await home.fail(8)
    assert home.reloads and home.calls == [PLUG] * 3
    assert home.od.runtime_data.snapshot()["devices"][0]["reloading"]
    assert not home.sent
    await home.wait(60)
    assert ("turn_on_failed", "No answer after the reload") in home.log
    assert home.sent == ["Freezer is switched off"]
    assert home.messages[0].endswith(RELOADED)
    # No try after the waiting is over, whenever the plug answers again.
    await home.plug("off", 30)
    assert home.calls == [PLUG] * 3
    await home.plug("on")
    assert home.sent[1:] == ["Freezer is on again"]


async def test_a_reload_that_raises_is_survived(home: Kitchen) -> None:
    await home.start()
    home.after_reload = "error"
    await home.fail(12)
    assert len(home.reloads) == 1
    # The plug still says off, so the one try is made.
    assert home.calls == [PLUG] * 4
    assert home.sent == ["Freezer is switched off"]
    assert home.messages[0].endswith(RELOADED)


async def test_the_alert_waits_for_a_reload_that_is_under_way(hass: HomeAssistant, home: Kitchen) -> None:
    """With a short time before the alert, the reload can still be running when it is due."""
    await home.start()
    hass.config_entries.async_update_entry(home.od, options={**home.od.options, "missing_minutes": 3.5})
    await hass.async_block_till_done()
    home.after_reload = "unavailable"
    await home.fail(7)
    assert home.reloads and home.state.reloading
    assert not home.sent
    await home.wait(30)
    assert not home.sent
    await home.wait(30)
    assert home.sent == ["Freezer is switched off"]


async def test_the_other_device_of_the_plugs_gets_no_alert_from_the_reload(home: Kitchen) -> None:
    """The reload is real here: everything of that integration is unavailable for a moment."""
    await home.start()
    strip = device_id(home.hass, "plug_strip", PLUGS)
    options = {**home.od.options, "devices": {**home.od.options["devices"], strip: {"rule": "must_stay_on"}}}
    home.hass.config_entries.async_update_entry(home.od, options=options)
    await home.hass.async_block_till_done()
    seen: list[str] = []
    home.hass.bus.async_listen("state_changed", lambda e: seen.append(e.data["entity_id"]))
    home.works = False
    await home.plug("off")
    for _ in range(6):
        await home.wait(30)
    home.works = True
    for _ in range(14):
        await home.wait(30)
    assert home.plugs.state is ConfigEntryState.LOADED
    assert "sensor.plug_strip" in seen
    assert home.sent == ["Freezer is on again"]
    assert not home.od.runtime_data.devices[strip].missing
    assert "missing" not in [action for action, _ in home.log]


async def test_a_reload_of_off_duty_keeps_what_was_tried(home: Kitchen) -> None:
    await home.start()
    home.after_reload = None
    await home.fail(8)
    assert home.state.reload_tried
    await home.hass.config_entries.async_reload(home.od.entry_id)
    await home.hass.async_block_till_done()
    assert home.state.reload_tried and home.state.turn_on_fails == 4 and home.state.reloaded_at
    await home.fail(12)
    assert len(home.reloads) == 1


def test_a_store_from_before_still_loads() -> None:
    rule = {"rule": "must_stay_on", "entity": PLUG, "turn_on": "always"}
    state = DeviceState("abc", "Freezer", rule)
    state.restore({"rule": rule, "switched_off": True, "off_since": "2026-12-01T10:00:00.000001+00:00"}, True)
    assert state.switched_off and state.off_since
    assert (state.turn_on_fails, state.reload_tried, state.reloaded_at) == (0, False, None)


async def test_what_the_panel_can_save_and_ask(hass: HomeAssistant, home: Kitchen, hass_ws_client: Any) -> None:
    await home.start(on_fail=None)
    install_fake(hass, "mqtt")
    hub = await add_fake_entry(hass, ["bridge"], "mqtt")
    er.async_get(hass).async_get_or_create("switch", "mqtt", "z", config_entry=hub, suggested_object_id="zigbee_plug")
    client = await hass_ws_client(hass)

    async def save(**rule: Any) -> bool:
        await client.send_json_auto_id(
            {"type": "off_duty/rule/set", "device_id": home.dev, "rule": {"rule": "must_stay_on", **rule}}
        )
        ok = (await client.receive_json())["success"]
        await hass.async_block_till_done()
        return ok

    def stored() -> dict[str, Any]:
        return home.od.options["devices"][home.dev]

    assert await save(entity=PLUG, turn_on="always", on_fail="reload")
    assert stored()["on_fail"] == "reload"
    assert await save(entity=PLUG, turn_on="after_outage", on_fail="alert")
    assert stored()["on_fail"] == "alert"
    # Nothing is turned on, so nothing can fail.
    assert await save(entity=PLUG, on_fail="reload")
    assert "on_fail" not in stored()
    assert await save(on_fail="reload")
    assert "on_fail" not in stored()
    assert not await save(entity=PLUG, turn_on="always", on_fail="restart")

    plugs = [PLUG, "switch.zigbee_plug", "input_boolean.from_yaml"]
    await client.send_json_auto_id({"type": "off_duty/device", "device_id": home.dev, "plugs": plugs})
    assert (await client.receive_json())["result"]["plugs"] == {
        PLUG: "",
        "switch.zigbee_plug": "hub",
        "input_boolean.from_yaml": "no_entry",
    }


async def test_the_options_flow_asks_too(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    hass.states.async_set(PLUG, "on")
    entry = await add_off_duty(hass, {})
    options = hass.config_entries.options

    async def add(**given: Any) -> dict[str, Any]:
        result = await options.async_init(entry.entry_id)
        result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await options.async_configure(result["flow_id"], {"device": dev, "rule": "must_stay_on"})
        await options.async_configure(result["flow_id"], given)
        await hass.async_block_till_done()
        return entry.options["devices"][dev]

    # Not asked for is not done: a reload is chosen, never the default.
    assert await add(entity=PLUG, turn_on="always") == {"rule": "must_stay_on", "entity": PLUG, "turn_on": "always"}
    assert (await add(entity=PLUG, turn_on="always", on_fail="reload"))["on_fail"] == "reload"
    assert "on_fail" not in await add(entity=PLUG, turn_on="never", on_fail="reload")
