"""The test alert: a sample of a real one, of which only a press on a button tells that it arrived."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant

from custom_components.off_duty.buttons import EVENT
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.sample import samples

from .conftest import evaluate
from .test_seen import ALEX, MAIL, MUST, PLUG, SAM, House

NAME = "TEST: Freezer is switched off"
ARRIVED = "It arrived"


class Sampled(House):
    """The house, and the panel that sends a test."""

    async def open(self, ws: Any, rules: dict[str, dict[str, Any]] | None = None, **options: Any) -> None:
        # The panel first: its login is only good for the time the clock shows.
        await self.start(rules or {"freezer": MUST}, **options)
        self.client = await ws(self.hass)

    async def test(self, *places: str) -> dict[str, Any]:
        await self.client.send_json_auto_id({"type": "off_duty/notify/test", "notify": list(places)})
        answer = await self.client.receive_json()
        await self.hass.async_block_till_done()
        return answer

    async def send(self, text: str) -> None:
        self.hass.bus.async_fire(EVENT, {"action": text})
        await self.hass.async_block_till_done()

    @property
    def shown(self) -> dict[str, Any]:
        return self.manager.snapshot()["tests"]


@pytest.fixture
def tested(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Sampled:
    return Sampled(hass, freezer)


async def test_it_looks_like_a_real_one(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client, {"freezer": {**MUST, "entity": PLUG}})
    assert (await tested.test(ALEX))["success"]
    assert tested.sent[SAM] == tested.sent[MAIL] == []
    sample = tested.sent[ALEX].pop()
    tested.hass.states.async_set(PLUG, "off")
    await tested.wait()
    await tested.wait(5)
    real = tested.sent[ALEX].pop()
    assert (sample["title"], real["title"]) == (NAME, "Freezer is switched off")
    assert sample["message"] == f"{real['message']}\nThis is how a real alert looks. Nothing is wrong."
    # The same but for the one that says it arrived, which Android has no room for beside three others.
    buttons, others = (
        [{k: v for k, v in b.items() if k != "action"} for b in x["data"]["actions"]] for x in (sample, real)
    )
    assert buttons == [{"title": ARRIVED}, *others[:2]]
    assert sample["data"].keys() == real["data"].keys() and sample["data"]["tag"] == "off_duty_test"
    assert (sample["data"]["url"], sample["data"]["clickAction"]) == (real["data"]["url"], real["data"]["clickAction"])


async def test_sent_is_not_arrived(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)
    await tested.test(ALEX)
    at = datetime.now(UTC).isoformat()
    assert tested.shown == {ALEX: {"at": at, "buttons": True, "seen_after": None}}
    tested.clock.tick(timedelta(seconds=4))
    texts = tested.buttons(ALEX)
    await tested.send(texts[ARRIVED])
    assert tested.shown[ALEX]["seen_after"] == 4.0
    # The answer takes its place on that phone, and on no other.
    assert tested.titles(ALEX) == [NAME, "TEST: it arrived"] and tested.titles(SAM) == []
    assert tested.sent[ALEX][1]["data"]["tag"] == "off_duty_test" and "actions" not in tested.sent[ALEX][1]["data"]
    # Once: a second press, or another button of it, changes nothing.
    tested.clock.tick(timedelta(seconds=30))
    for text in texts.values():
        await tested.send(text)
        await tested.send(text)
    assert tested.shown[ALEX]["seen_after"] == 4.0 and len(tested.sent[ALEX]) == 2


async def test_only_a_phone_can_tell(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)
    await tested.test(MAIL)
    assert tested.titles(MAIL) == [NAME] and "data" not in tested.sent[MAIL][0]
    assert tested.shown[MAIL]["buttons"] is False


async def test_without_buttons_on_alerts_it_has_none(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client, alert_buttons=False)
    await tested.test(ALEX)
    assert "actions" not in tested.sent[ALEX][0]["data"] and tested.shown[ALEX]["buttons"] is False


@pytest.mark.parametrize("button", ["Turn on again", "I am on it", "It is off on purpose"])
async def test_no_button_does_anything_to_a_device(tested: Sampled, hass_ws_client: Any, button: str) -> None:
    """Also while that very alert is open for a real freezer."""
    calls: list[Any] = []

    async def turn_on(call: Any) -> None:
        calls.append(call)

    tested.hass.states.async_set(PLUG, "on")
    options = {"notify_repeat": 1} if button == "I am on it" else {"notify_repeat": 0, "notify": [ALEX]}
    await tested.open(hass_ws_client, {"freezer": {**MUST, "entity": PLUG}}, **options)
    tested.hass.services.async_register("switch", "turn_on", turn_on)
    tested.hass.states.async_set(PLUG, "off")
    await tested.wait()
    await tested.wait(5)
    real = tested.buttons(ALEX)
    tested.clear()
    # Asked for once before: that notes which day it is.
    assert tested.shown == {}
    saved = tested.manager._data()  # noqa: SLF001
    log, issues = tested.log, tested.issues
    await tested.test(ALEX)
    assert button in tested.buttons(ALEX) and not set(tested.buttons(ALEX).values()) & set(real.values())
    await tested.send(tested.buttons(ALEX)[button])
    assert tested.shown[ALEX]["seen_after"] == 0
    state = tested.state("freezer")
    assert calls == [] and state.switched_off and not state.seen and not state.maintenance
    # Nothing is stored, logged or counted.
    after = tested.manager._data()  # noqa: SLF001
    assert [key for key in after if after[key] != saved[key]] == []
    assert (tested.log, tested.issues) == (log, issues)
    # The buttons of the real one still work.
    await tested.send(real[button])
    assert calls or tested.state("freezer").seen or tested.state("freezer").maintenance


async def test_ten_seconds_between_two(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)
    assert (await tested.test(ALEX))["success"]
    tested.clock.tick(timedelta(seconds=9))
    # Not one of them is sent when one has to wait.
    answer = await tested.test(SAM, ALEX)
    assert answer["error"] == {"code": "too_soon", "message": "Wait 10 seconds between two tests."}
    assert tested.sent[SAM] == [] and len(tested.sent[ALEX]) == 1
    # Another place does not wait for this one.
    assert (await tested.test(SAM))["success"] and len(tested.sent[SAM]) == 1
    tested.clock.tick(timedelta(seconds=1))
    old = tested.buttons(ALEX)[ARRIVED]
    assert (await tested.test(ALEX))["success"]
    # The buttons of the one before it are gone with it.
    await tested.send(old)
    assert tested.shown[ALEX]["seen_after"] is None and len(tested.sent[ALEX]) == 2


async def test_a_notifier_that_fails(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)

    async def fail(call: Any) -> None:
        raise RuntimeError("no network")

    tested.hass.services.async_register("notify", ALEX.split(".")[1], fail)
    log = tested.log
    answer = await tested.test(ALEX)
    assert answer["error"] == {"code": "notify_failed", "message": f"{ALEX}: no network"}
    assert tested.shown == {} and tested.log == log


async def test_do_not_disturb_does_not_hold_it_back(tested: Sampled, hass_ws_client: Any) -> None:
    now = datetime.now(UTC)
    await tested.hass.config.async_set_time_zone("UTC")
    hours = [(now + timedelta(hours=add)).strftime("%H:%M") for add in (-2, 2)]
    options = {"do_not_disturb": True, "do_not_disturb_from": hours[0], "do_not_disturb_to": hours[1]}
    await tested.open(hass_ws_client, **options)
    assert tested.manager.alerts.quiet_window
    await tested.test(ALEX)
    await tested.send(tested.buttons(ALEX)[ARRIVED])
    assert tested.titles(ALEX) == [NAME, "TEST: it arrived"]


async def test_it_outlives_a_reload_and_is_for_a_day(tested: Sampled, hass_ws_client: Any) -> None:
    """A place is tested before it is saved, and saving reloads Off Duty."""
    await tested.open(hass_ws_client, notify=[SAM])
    await tested.test(ALEX)
    await tested.hass.config_entries.async_reload(tested.od.entry_id)
    await tested.hass.async_block_till_done()
    tested.clock.tick(timedelta(seconds=70))
    await tested.send(tested.buttons(ALEX)[ARRIVED])
    assert tested.shown[ALEX]["seen_after"] == 70
    tested.clock.tick(timedelta(hours=24))
    await evaluate(tested.hass, tested.od)
    assert tested.shown == {}
    # And with the next one it is forgotten.
    await tested.test(SAM)
    assert list(samples(tested.hass)) == [SAM]


async def test_a_press_when_off_duty_is_turned_off(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)
    await tested.test(ALEX)
    await tested.hass.config_entries.async_unload(tested.od.entry_id)
    await tested.send(tested.buttons(ALEX)[ARRIVED])
    assert len(tested.sent[ALEX]) == 1
    assert (await tested.test(SAM))["error"]["code"] == "not_loaded"
    assert tested.od.state is ConfigEntryState.NOT_LOADED


async def test_the_panel_hears_of_a_press(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)
    await tested.client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await tested.client.receive_json())["success"]
    assert (await tested.client.receive_json())["event"]["tests"] == {}
    await tested.client.send_json_auto_id({"type": "off_duty/notify/test", "notify": [ALEX]})
    # The update is there before the answer.
    assert (await tested.client.receive_json())["event"]["tests"][ALEX]["seen_after"] is None
    assert (await tested.client.receive_json())["success"]
    await tested.send(tested.buttons(ALEX)[ARRIVED])
    assert (await tested.client.receive_json())["event"]["tests"][ALEX]["seen_after"] is not None


async def test_the_diagnostics_do_not_name_a_place(tested: Sampled, hass_ws_client: Any) -> None:
    await tested.open(hass_ws_client)
    await tested.test(ALEX)
    assert "alex" not in json.dumps(await async_get_config_entry_diagnostics(tested.hass, tested.od))
