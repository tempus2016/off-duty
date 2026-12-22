"""The switch of a must-stay-on device: the alert when it is off, and turning it on again."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import issue_registry as ir

from custom_components.off_duty.const import DOMAIN

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.freezer_plug"
SENSOR = "sensor.freezer"


class Freezer:
    """A freezer on a plug, and everything Off Duty does about it."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, freezer
        self.sent: list[str] = []
        self.messages: list[str] = []
        self.calls = 0
        self.works = True
        self.error = False

    async def start(self, turn_on: str | None = None, **options: Any) -> None:
        install_fake(self.hass)

        async def notify(call: ServiceCall) -> None:
            self.sent.append(call.data["title"])
            self.messages.append(call.data["message"])

        async def turn(call: ServiceCall) -> None:
            assert call.data["entity_id"] in (PLUG, [PLUG])
            self.calls += 1
            if self.error:
                raise HomeAssistantError("no answer")
            if self.works:
                self.hass.states.async_set(PLUG, "on")

        self.hass.services.async_register("notify", "mobile_app_pixel", notify)
        await add_fake_entry(self.hass, ["freezer"])
        self.dev = device_id(self.hass, "freezer")
        rule = {"rule": "must_stay_on", "entity": PLUG, **({"turn_on": turn_on} if turn_on else {})}
        self.hass.states.async_set(PLUG, "on")
        self.od = await add_off_duty(self.hass, {self.dev: rule}, notify=["notify.mobile_app_pixel"], **options)
        # After Off Duty: its own switches bring the real action along.
        self.hass.services.async_register("switch", "turn_on", turn)
        await self.plug("on")

    async def plug(self, state: str, seconds: float = 0) -> None:
        self.hass.states.async_set(PLUG, state)
        await self.wait(seconds)

    async def wait(self, seconds: float = 0) -> None:
        self.clock.tick(timedelta(seconds=seconds))
        await evaluate(self.hass, self.od)
        await evaluate(self.hass, self.od)

    @property
    def issue(self) -> bool:
        return ir.async_get(self.hass).async_get_issue(DOMAIN, f"switched_off_{self.dev}") is not None

    @property
    def missing(self) -> str:
        return next(s.state for s in self.hass.states.async_all("binary_sensor") if s.entity_id.endswith("missing"))

    @property
    def actions(self) -> list[str]:
        return [line["action"] for line in self.od.runtime_data.log]


@pytest.fixture
def cold(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


async def test_switched_off_is_told_after_the_wait(cold: Freezer) -> None:
    await cold.start()
    events: list[bool] = []
    cold.hass.bus.async_listen("off_duty_switched_off", lambda e: events.append(e.data["switched_off"]))
    await cold.plug("off", 1)
    await cold.wait(290)
    assert not cold.sent
    await cold.wait(20)
    assert cold.sent == ["Freezer is switched off"]
    assert cold.messages == ["It must stay on, but has been off for 5 min."]
    assert cold.issue
    assert cold.missing == "on"
    assert cold.od.runtime_data.snapshot()["devices"][0]["switched_off"]
    await cold.plug("on")
    assert cold.sent[1:] == ["Freezer is on again"]
    assert not cold.issue
    assert cold.missing == "off"
    assert events == [True, False]
    assert cold.calls == 0


async def test_turned_on_after_an_outage(cold: Freezer) -> None:
    await cold.start("after_outage")
    await cold.plug("unavailable", 600)
    await cold.plug("off")
    assert cold.calls == 0
    await cold.wait(11)
    assert cold.calls == 1
    assert cold.sent == ["Freezer is on again"]
    assert cold.messages == ["It was off after it had been unavailable, so Off Duty turned it on."]
    assert cold.actions == ["turned_on"]


async def test_after_an_outage_leaves_what_somebody_switched_off(cold: Freezer) -> None:
    await cold.start("after_outage")
    await cold.plug("off", 30)
    await cold.wait(60)
    # Off by hand before the outage: it stays off after it as well.
    await cold.plug("unavailable", 60)
    await cold.plug("off", 30)
    await cold.wait(301)
    assert cold.calls == 0
    assert cold.sent == ["Freezer is switched off"]


async def test_always_turns_it_on_but_not_for_ever(cold: Freezer) -> None:
    await cold.start("always")
    for _ in range(3):
        await cold.plug("off")
        await cold.wait(61)
    assert cold.calls == 3
    assert cold.sent == ["Freezer is on again"] * 3
    assert cold.messages[0] == "It was switched off, so Off Duty turned it on."
    await cold.plug("off")
    await cold.wait(61)
    await cold.wait(301)
    assert cold.calls == 3
    assert cold.sent[3:] == ["Freezer is switched off"]
    # An hour later it may try again.
    await cold.wait(3600)
    assert cold.calls == 4


async def test_a_plug_that_does_not_listen_is_told(cold: Freezer) -> None:
    await cold.start("always")
    cold.works = False
    await cold.plug("off")
    for _ in range(12):
        await cold.wait(30)
    assert cold.calls == 3
    assert cold.sent == ["Freezer is switched off"]
    assert cold.messages[0].endswith("Off Duty tried to turn it on, but it did not stay on.")
    # Switched on by somebody else, long after the last try.
    await cold.plug("on")
    assert cold.messages[-1] == "It was switched on again."


async def test_an_error_is_logged_and_tried_again(cold: Freezer) -> None:
    await cold.start("always")
    cold.error = True
    await cold.plug("off")
    await cold.wait(11)
    assert "turn_on_failed" in cold.actions
    cold.error = False
    await cold.wait(61)
    assert cold.calls == 2
    assert cold.sent == ["Freezer is on again"]


async def test_on_before_a_restart_and_off_after_it(cold: Freezer) -> None:
    await cold.start("after_outage")
    await cold.hass.config_entries.async_unload(cold.od.entry_id)
    cold.hass.states.async_set(PLUG, "off")
    cold.hass.set_state(CoreState.starting)
    await cold.hass.config_entries.async_setup(cold.od.entry_id)
    await cold.wait(20)
    assert cold.calls == 0
    cold.hass.set_state(CoreState.running)
    cold.hass.bus.async_fire("homeassistant_started")
    await cold.hass.async_block_till_done()
    await cold.wait(1)
    await cold.wait(11)
    assert cold.calls == 1


async def test_a_reload_is_not_an_outage_and_keeps_the_alert(cold: Freezer) -> None:
    await cold.start("after_outage")
    await cold.plug("off", 1)
    await cold.wait(301)
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.wait(30)
    assert cold.calls == 0
    assert cold.issue
    assert cold.sent == ["Freezer is switched off"]


async def test_a_plug_without_power_gives_one_alert(cold: Freezer) -> None:
    """The plug is off, so what is behind it is unavailable too."""
    await cold.start()
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.plug("off", 1)
    await cold.wait(301)
    await cold.wait(301)
    assert cold.sent == ["Freezer is switched off"]
    # Its sensor gets the usual time to come back.
    await cold.plug("on")
    await cold.wait(200)
    assert cold.sent[1:] == ["Freezer is on again"]
    await cold.wait(101)
    assert cold.sent[2:] == ["Freezer is missing"]


async def test_switched_off_and_then_gone(cold: Freezer) -> None:
    await cold.start()
    await cold.plug("off", 1)
    await cold.wait(301)
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.plug("unavailable", 1)
    await cold.wait(301)
    assert cold.sent == ["Freezer is switched off", "Freezer is missing"]
    assert not cold.issue


async def test_rules_the_panel_can_save(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)

    async def save(**rule: Any) -> bool:
        await client.send_json_auto_id(
            {"type": "off_duty/rule/set", "device_id": dev, "rule": {"rule": "must_stay_on", **rule}}
        )
        ok = (await client.receive_json())["success"]
        await hass.async_block_till_done()
        return ok

    assert await save(entity=PLUG, turn_on="always")
    assert od.options["devices"][dev]["turn_on"] == "always"
    assert await save(entity=PLUG)
    assert not await save(entity=PLUG, turn_on="sometimes")
    assert not await save(entity="lock.door")
