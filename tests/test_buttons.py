"""Buttons on the alerts that go to a phone: what they do, and that nobody else can press them."""

from __future__ import annotations

import json
import re
from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import issue_registry as ir

from custom_components.off_duty.buttons import EVENT, KEEP, PREFIX, Buttons, buttons
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import DeviceState

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG = "switch.freezer_plug"
SENSOR = "sensor.freezer"
PHONE = "notify.mobile_app_pixel"
TURN_ON, ON_PURPOSE, WORKING = "Turn on again", "It is off on purpose", "Working on it"
# Only where alerts are repeated, or go to more than one place: see test_seen.py.
SEEN = "I am on it"


class Freezer:
    """A freezer on a plug that must stay on, a phone that gets its alerts, and a finger."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, clock
        self.sent: list[dict[str, Any]] = []
        self.others: dict[str, list[dict[str, Any]]] = {"family": [], "persistent_notification": []}
        self.calls = 0
        self.works = True

    async def start(self, turn_on: str | None = None, notify: list[str] | None = None, **options: Any) -> None:
        install_fake(self.hass)

        async def phone(call: ServiceCall) -> None:
            self.sent.append(dict(call.data))

        def other(name: str) -> Any:
            async def record(call: ServiceCall) -> None:
                self.others[name].append(dict(call.data))

            return record

        async def turn(call: ServiceCall) -> None:
            assert call.data["entity_id"] in (PLUG, [PLUG])
            self.calls += 1
            if self.works:
                self.hass.states.async_set(PLUG, "on")

        self.hass.services.async_register("notify", "mobile_app_pixel", phone)
        for name in self.others:
            self.hass.services.async_register("notify", name, other(name))
        await add_fake_entry(self.hass, ["freezer"])
        self.dev = device_id(self.hass, "freezer")
        rule = {"rule": "must_stay_on", "entity": PLUG, **({"turn_on": turn_on} if turn_on else {})}
        self.hass.states.async_set(PLUG, "on")
        self.od = await add_off_duty(self.hass, {self.dev: rule}, notify=notify or [PHONE], **options)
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

    async def alert(self) -> dict[str, str]:
        """Switch the plug off and wait for the alert. The buttons under it: what each sends back, by its text."""
        await self.plug("off", 1)
        await self.wait(301)
        assert self.titles[-1] == "Freezer is switched off"
        return ids(self.sent[-1])

    async def press(self, text: Any) -> None:
        self.hass.bus.async_fire(EVENT, {"action": text})
        await self.hass.async_block_till_done()
        await self.wait()

    @property
    def state(self) -> DeviceState:
        return self.od.runtime_data.devices[self.dev]

    @property
    def titles(self) -> list[str]:
        return [call["title"] for call in self.sent]

    @property
    def log(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.od.runtime_data.log]

    @property
    def issue(self) -> bool:
        return ir.async_get(self.hass).async_get_issue(DOMAIN, f"switched_off_{self.dev}") is not None


def ids(call: dict[str, Any]) -> dict[str, str]:
    return {action["title"]: action["action"] for action in call["data"].get("actions", [])}


@pytest.fixture
def cold(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


# ---------------------------------------------------------------------- what is sent


async def test_only_a_phone_gets_buttons(cold: Freezer) -> None:
    await cold.start(notify=[PHONE, "notify.family", "notify.persistent_notification"])
    await cold.alert()
    title, message = "Freezer is switched off", "It must stay on, but has been off for 5 min."
    # The others get what they always got, to the letter.
    assert cold.others["family"] == [{"title": title, "message": message}]
    assert cold.others["persistent_notification"] == [
        {"title": title, "message": message, "data": {"notification_id": f"off_duty_{cold.dev}"}}
    ]
    data = cold.sent[0]["data"]
    assert {key: data[key] for key in ("tag", "url", "clickAction")} == {
        "tag": f"off_duty_{cold.dev}",
        "url": "/off-duty",
        "clickAction": "/off-duty",
    }
    assert (cold.sent[0]["title"], cold.sent[0]["message"]) == (title, message)
    # Three: Android shows no more.
    assert [(a["title"], a.get("authenticationRequired"), a.get("destructive")) for a in data["actions"]] == [
        (TURN_ON, None, None),
        (SEEN, True, None),
        (ON_PURPOSE, True, True),
    ]
    for action in data["actions"]:
        # Nothing of the device in what comes back, and nothing to guess.
        assert re.fullmatch(r"OFF_DUTY_[0-9a-f]{32}" + ("_0" if action["title"] == SEEN else ""), action["action"])
        assert cold.dev not in action["action"]
        assert set(action) <= {"action", "title", "authenticationRequired", "destructive"}
    assert len({a["action"] for a in data["actions"]}) == 3


async def test_the_buttons_can_be_turned_off(cold: Freezer) -> None:
    await cold.start(alert_buttons=False)
    await cold.plug("off")
    await cold.wait(301)

    # The alert is sent all the same.
    assert len(cold.sent) == 1 and "is switched off" in cold.sent[0]["title"]
    assert "actions" not in cold.sent[0]["data"]
    assert buttons(cold.hass)._tickets == {}


async def test_buttons_already_sent_do_nothing_once_turned_off(cold: Freezer) -> None:
    await cold.start()
    await cold.plug("off")
    await cold.wait(301)
    sent = ids(cold.sent[0])
    assert len(sent) == 3
    cold.hass.config_entries.async_update_entry(cold.od, options={**cold.od.options, "alert_buttons": False})
    await cold.hass.async_block_till_done()

    for text in sent.values():
        cold.hass.bus.async_fire(EVENT, {"action": text})
        await cold.hass.async_block_till_done()

    assert cold.calls == 0 and len(cold.sent) == 1
    assert cold.od.runtime_data.devices[cold.dev].maintenance is False


async def test_the_setting_is_saved_by_the_panel_and_the_options_flow(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    assert cold.od.runtime_data.snapshot()["alert_buttons"] is True
    client = await hass_ws_client(cold.hass)
    await client.send_json_auto_id(
        {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "alert_buttons": False}
    )
    assert (await client.receive_json())["success"]
    await cold.hass.async_block_till_done()
    assert cold.od.runtime_data.snapshot()["alert_buttons"] is False

    flow = cold.hass.config_entries.options
    result = await flow.async_init(cold.od.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    assert result["data_schema"]({})["alert_buttons"] is False
    await flow.async_configure(result["flow_id"], {**result["data_schema"]({}), "alert_buttons": True})
    await cold.hass.async_block_till_done()
    assert cold.od.options["alert_buttons"] is True


async def test_no_phone_no_tickets(cold: Freezer) -> None:
    await cold.start(notify=["notify.family"])
    await cold.plug("off", 1)
    await cold.wait(301)
    assert len(cold.others["family"]) == 1
    assert not buttons(cold.hass)._tickets


async def test_no_turning_on_without_a_switch_that_is_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, cold: Freezer
) -> None:
    """A device that is missing: Off Duty has nothing to turn on."""
    await cold.start()
    hass.states.async_set(SENSOR, "unavailable")
    await cold.wait()
    await cold.wait(301)
    assert cold.titles == ["Freezer is missing"]
    assert list(ids(cold.sent[0])) == [ON_PURPOSE, WORKING]


async def test_a_device_that_did_not_come_back_has_one_button(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    sent: list[dict[str, Any]] = []

    async def phone(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_pixel", phone)
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    rule = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 0}
    od = await add_off_duty(hass, {dev: rule}, notify=[PHONE])
    await evaluate(hass, od)
    hass.data[f"{FAKE}_fail"] = True
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=10, seconds=2))
    await evaluate(hass, od)
    assert [c["title"] for c in sent] == ["Lounge Tv did not come back"]
    found = ids(sent[0])
    assert list(found) == [ON_PURPOSE]

    hass.bus.async_fire(EVENT, {"action": found[ON_PURPOSE]})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    manager = od.runtime_data
    state = manager.devices[dev]
    # Off duty by hand until somebody wakes it: its rule is as it was, and the alert is over.
    assert state.off_duty and state.reason == "Set by hand"
    assert manager.overrides[dev] == {"until": None, "until_seen": False}
    assert od.options["devices"][dev] == rule
    assert not state.not_back
    assert tv.state is ConfigEntryState.NOT_LOADED
    assert ("button", "It is off on purpose") in [(line["action"], line["reason"]) for line in manager.log]
    assert (sent[-1]["title"], sent[-1]["message"]) == (
        "Lounge Tv is off on purpose",
        "It is off duty now, set by hand. Wake it in Off Duty when it is on again.",
    )
    assert sent[-1]["data"]["tag"] == f"off_duty_{dev}"
    assert "actions" not in sent[-1]["data"]


async def test_the_buttons_are_in_the_language_of_home_assistant(cold: Freezer) -> None:
    await cold.start()
    await cold.hass.config.async_update(language="de")
    await cold.plug("off", 1)
    await cold.wait(301)
    assert list(ids(cold.sent[-1])) == ["Wieder einschalten", "Es ist absichtlich aus", "Ich arbeite daran"]


# ---------------------------------------------------------------------- turn on again


async def test_turn_on_again_goes_through_off_duty_and_works_once(cold: Freezer) -> None:
    await cold.start()
    found = await cold.alert()
    assert cold.calls == 0
    await cold.press(found[TURN_ON])
    assert cold.calls == 1
    assert cold.hass.states.get(PLUG).state == "on"
    assert cold.log[-2:] == [("button", "Turn on again"), ("turned_on", "It was switched off")]
    # The usual message takes the place of the alert, and nothing overtakes it.
    assert cold.titles[1:] == ["Freezer is on again"]
    assert cold.sent[-1]["message"] == "It was switched off, so Off Duty turned it on."
    assert not cold.issue

    # Somebody switches it off, and the old button is pressed once more: nothing.
    await cold.plug("off", 1)
    await cold.press(found[TURN_ON])
    assert cold.calls == 1
    assert cold.hass.states.get(PLUG).state == "off"
    assert cold.titles[2:] == ["Freezer: already handled"]
    # And a third time: not even an answer.
    await cold.press(found[TURN_ON])
    assert cold.calls == 1 and len(cold.sent) == 3
    # Beside what else there is about the freezer, not in its place.
    assert cold.sent[-1]["data"]["tag"] == f"off_duty_{cold.dev}_button"
    assert "actions" not in cold.sent[-1]["data"]
    # The other buttons of that alert went with it.
    await cold.press(found[WORKING])
    assert not cold.state.maintenance


async def test_a_press_is_a_try_and_the_other_buttons_stay(cold: Freezer) -> None:
    await cold.start()
    cold.works = False
    found = await cold.alert()
    await cold.press(found[TURN_ON])
    assert cold.calls == 1
    assert len(cold.state.turn_ons) == 1
    assert (cold.sent[-1]["title"], cold.sent[-1]["data"]["tag"]) == ("Freezer is still off", f"off_duty_{cold.dev}")
    left = ids(cold.sent[-1])
    assert left == {ON_PURPOSE: found[ON_PURPOSE], WORKING: found[WORKING]}
    await cold.press(found[TURN_ON])
    assert cold.calls == 1
    await cold.press(left[WORKING])
    assert cold.state.maintenance


async def test_three_tries_an_hour_also_with_the_button(cold: Freezer) -> None:
    await cold.start("always", notify_repeat=1)
    cold.works = False
    await cold.plug("off", 1)
    for _ in range(6):
        await cold.wait(61)
    assert cold.calls == 3
    assert cold.titles == ["Freezer is switched off"]
    await cold.press(ids(cold.sent[-1])[TURN_ON])
    assert cold.calls == 3
    assert cold.log[-1] == ("button", "Turn on again: not done, 3 tries in the last hour already")
    assert cold.sent[-1]["title"] == "Freezer was not turned on"
    assert cold.sent[-1]["message"].startswith("Off Duty tried 3 times in the last hour already")
    assert list(ids(cold.sent[-1])) == [SEEN, ON_PURPOSE]
    assert cold.state.switched_off


async def test_the_button_alone_gets_three_tries_an_hour(cold: Freezer) -> None:
    """Also for a device Off Duty never turns on by itself."""
    await cold.start(notify_repeat=0.25)
    cold.works = False
    found = await cold.alert()
    for tries in (1, 2, 3):
        await cold.press(found[TURN_ON])
        assert cold.calls == tries
        await cold.wait(901)
        assert cold.titles[-1] == "Freezer is switched off"
        # The alert says that it was tried.
        assert "Off Duty tried to turn it on" in cold.sent[-1]["message"]
        found = ids(cold.sent[-1])
    await cold.press(found[TURN_ON])
    assert cold.calls == 3
    assert cold.titles[-1] == "Freezer was not turned on"
    # An hour after the first try one is free again.
    await cold.wait(901)
    await cold.press(ids(cold.sent[-1])[TURN_ON])
    assert cold.calls == 4


# ---------------------------------------------------------------------- off on purpose, working on it


async def test_off_on_purpose_until_it_is_back(cold: Freezer) -> None:
    await cold.start("always")
    cold.works = False
    found = await cold.alert()
    calls = cold.calls
    await cold.press(found[ON_PURPOSE])
    state = cold.state
    # Still a device that must stay on. It is not watched for this once.
    assert cold.od.options["devices"][cold.dev]["rule"] == "must_stay_on"
    assert state.maintenance and state.maintenance_until_back and state.maintenance_until is None
    assert not state.switched_off and not cold.issue
    assert cold.log[-2:] == [("button", "It is off on purpose"), ("maintenance_started", "Until it is back")]
    assert (cold.sent[-1]["title"], cold.sent[-1]["message"]) == (
        "Freezer is off on purpose",
        "No alerts and no turning on until it is back. Then Off Duty watches it again.",
    )
    assert cold.sent[-1]["data"]["tag"] == f"off_duty_{cold.dev}"
    assert "actions" not in cold.sent[-1]["data"]
    assert cold.od.runtime_data.snapshot()["devices"][0]["maintenance"]["until_back"] is True
    count = len(cold.sent)
    await cold.wait(3600)
    assert cold.calls == calls
    assert len(cold.sent) == count

    # Through a reload of Off Duty.
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.wait()
    assert cold.state.maintenance_until_back

    await cold.plug("on")
    assert not cold.state.maintenance and not cold.state.maintenance_until_back
    assert cold.log[-1] == ("maintenance_ended", "It is back")
    # Watched as before: the next time it is off there is an alert again.
    await cold.plug("off", 1)
    await cold.wait(301)
    assert cold.titles[-1] == "Freezer is switched off"


async def test_off_on_purpose_reminds_after_a_day(cold: Freezer) -> None:
    """Nobody forgets a freezer for ever, whatever was pressed."""
    await cold.start()
    found = await cold.alert()
    await cold.press(found[ON_PURPOSE])
    await cold.wait(24 * 3600 + 1)
    assert cold.titles[-1] == "Freezer is still marked as being worked on"


async def test_working_on_it(cold: Freezer) -> None:
    await cold.start()
    found = await cold.alert()
    await cold.press(found[WORKING])
    state = cold.state
    assert state.maintenance and not state.maintenance_until_back and state.maintenance_until is None
    assert cold.log[-2:] == [("button", "Working on it"), ("maintenance_started", "Until you say it is done")]
    assert cold.sent[-1]["title"] == "Freezer is being worked on"
    assert "actions" not in cold.sent[-1]["data"]
    # Not over by itself when the plug is on again.
    await cold.plug("on")
    assert cold.state.maintenance
    assert cold.od.runtime_data.snapshot()["devices"][0]["maintenance"]["until_back"] is False


async def test_work_from_the_panel_does_not_end_by_itself(cold: Freezer) -> None:
    await cold.start()
    found = await cold.alert()
    await cold.press(found[ON_PURPOSE])
    # Somebody moves the end in the panel: that is what counts from then on.
    await cold.od.runtime_data.async_start_maintenance([cold.dev])
    assert not cold.state.maintenance_until_back
    await cold.plug("on")
    assert cold.state.maintenance


def test_a_store_from_before_has_no_until_back() -> None:
    state = DeviceState("d", "Freezer", {"rule": "must_stay_on"})
    state.restore({"maintenance": {"since": "2026-12-01T10:00:00.000001+00:00", "until": None}}, True)
    assert state.maintenance and not state.maintenance_until_back
    assert "until_back" not in state.saved()["maintenance"]
    state.restore({"maintenance": {"since": "2026-12-01T10:00:00.000001+00:00", "until_back": True}}, True)
    assert state.saved()["maintenance"]["until_back"] is True
    state.restore({"maintenance": {"since": "2026-12-01T10:00:00.000001+00:00", "until_back": "yes"}}, True)
    assert not state.maintenance_until_back


# ---------------------------------------------------------------------- who may press


@pytest.mark.parametrize(
    "text",
    [
        "OFF_DUTY_" + "0" * 32,
        "OFF_DUTY_",
        "OFF_DUTY_turn_on",
        "off_duty_{id}",
        "{id}",
        "ALARM",
        None,
        7,
        ["OFF_DUTY_{id}"],
        {"action": "OFF_DUTY_{id}"},
    ],
)
async def test_a_text_that_is_no_ticket_does_nothing(cold: Freezer, text: Any) -> None:
    await cold.start()
    found = await cold.alert()
    real = found[TURN_ON].removeprefix(PREFIX)
    if isinstance(text, str):
        text = text.replace("{id}", real)
    count = len(cold.sent)
    await cold.press(text)
    assert cold.calls == 0
    assert cold.hass.states.get(PLUG).state == "off"
    assert not cold.state.maintenance
    assert len(cold.sent) == count
    assert "button" not in [action for action, _ in cold.log]
    # And the real one still works.
    await cold.press(found[TURN_ON])
    assert cold.calls == 1


async def test_the_device_id_and_the_name_are_no_ticket(cold: Freezer) -> None:
    await cold.start()
    await cold.alert()
    for text in (cold.dev, "turn_on", "switched_off", "Freezer"):
        await cold.press(f"{PREFIX}{text}")
        await cold.press(f"{PREFIX}{cold.dev}_{text}")
    assert cold.calls == 0 and not cold.state.maintenance and len(cold.sent) == 1


async def test_a_button_of_an_alert_that_is_over_does_nothing(cold: Freezer) -> None:
    await cold.start()
    found = await cold.alert()
    await cold.plug("on")
    assert cold.titles[-1] == "Freezer is on again"
    # Off again, but not long enough for an alert: the old buttons belong to the old one.
    await cold.plug("off", 1)
    for text in found.values():
        await cold.press(text)
    assert cold.calls == 0
    assert not cold.state.maintenance
    assert cold.titles[2:] == ["Freezer: already handled"] * 3


async def test_the_manager_looks_at_the_alert_itself(cold: Freezer) -> None:
    """Whatever the tickets say: without the alert nothing is done."""
    await cold.start()
    manager = cold.od.runtime_data
    await cold.plug("off", 1)
    for kind in ("switched_off", "missing", "not_back", "battery_low", "maintenance", "must_stay_on", "name"):
        for action in ("turn_on", "on_purpose", "working", "delete"):
            assert await manager.async_asked(cold.dev, kind, action) == "handled"
    assert await manager.async_asked("nobody", "switched_off", "turn_on") == "handled"
    assert cold.calls == 0 and not cold.state.maintenance
    await cold.wait(301)
    assert await manager.async_asked(cold.dev, "missing", "working") == "handled"
    assert await manager.async_asked(cold.dev, "switched_off", "delete") == "handled"
    assert not cold.state.maintenance


async def test_a_button_ends_after_a_day(cold: Freezer) -> None:
    await cold.start()
    cold.works = False
    found = await cold.alert()
    cold.clock.tick(KEEP - timedelta(minutes=10))
    await cold.press(found[TURN_ON])
    assert cold.calls == 1
    cold.clock.tick(timedelta(minutes=11))
    await cold.press(found[WORKING])
    assert not cold.state.maintenance
    assert cold.titles[-1] == "Freezer: already handled"


async def test_an_alert_that_is_sent_again_has_new_buttons(cold: Freezer) -> None:
    await cold.start(notify_repeat=1)
    first = await cold.alert()
    await cold.wait(3601)
    assert cold.titles == ["Freezer is switched off"] * 2
    second = ids(cold.sent[-1])
    assert set(first.values()).isdisjoint(second.values())
    # The first notification is gone from the phone. Its buttons are worth nothing, and are not answered.
    await cold.press(first[ON_PURPOSE])
    assert not cold.state.maintenance and len(cold.sent) == 2
    assert len(buttons(cold.hass)._tickets) == 3
    await cold.press(second[ON_PURPOSE])
    assert cold.state.maintenance


async def test_a_ticket_is_for_one_device(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    sent: list[dict[str, Any]] = []

    async def phone(call: ServiceCall) -> None:
        sent.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_pixel", phone)
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    await add_fake_entry(hass, ["fridge"])
    one, two = device_id(hass, "freezer"), device_id(hass, "fridge")
    od = await add_off_duty(hass, {one: {"rule": "must_stay_on"}, two: {"rule": "must_stay_on"}}, notify=[PHONE])
    await evaluate(hass, od)
    hass.states.async_set("sensor.freezer", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=3))
    hass.states.async_set("sensor.fridge", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=3))
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=3))
    await evaluate(hass, od)
    by_tag = {call["data"]["tag"]: ids(call) for call in sent}
    assert set(by_tag) == {f"off_duty_{one}", f"off_duty_{two}"}
    hass.bus.async_fire(EVENT, {"action": by_tag[f"off_duty_{one}"][WORKING]})
    await hass.async_block_till_done()
    devices = od.runtime_data.devices
    assert devices[one].maintenance and not devices[two].maintenance and devices[two].missing


# ---------------------------------------------------------------------- reload and restart


async def test_the_buttons_go_on_through_a_reload_of_off_duty(cold: Freezer) -> None:
    await cold.start()
    found = await cold.alert()
    await cold.hass.config_entries.async_reload(cold.od.entry_id)
    await cold.wait()
    assert cold.state.switched_off and len(cold.sent) == 1
    await cold.press(found[TURN_ON])
    assert cold.calls == 1
    assert cold.titles[-1] == "Freezer is on again"


async def test_a_press_while_off_duty_is_not_loaded_is_not_lost(cold: Freezer) -> None:
    await cold.start()
    found = await cold.alert()
    await cold.hass.config_entries.async_unload(cold.od.entry_id)
    cold.hass.bus.async_fire(EVENT, {"action": found[TURN_ON]})
    await cold.hass.async_block_till_done()
    assert cold.calls == 0
    await cold.hass.config_entries.async_setup(cold.od.entry_id)
    await cold.wait()
    await cold.press(found[TURN_ON])
    assert cold.calls == 1


async def test_a_restart_forgets_the_buttons(cold: Freezer) -> None:
    """They are in memory only: nothing of them is written to the store."""
    await cold.start()
    found = await cold.alert()
    stored = json.dumps(cold.od.runtime_data._data())
    for text in found.values():
        assert text.removeprefix(PREFIX) not in stored
    assert "OFF_DUTY_" not in stored
    # What Home Assistant has after a restart: a new, empty set.
    assert not Buttons(cold.hass)._tickets
    assert buttons(cold.hass) is buttons(cold.hass)


async def test_the_tickets_do_not_pile_up(cold: Freezer) -> None:
    await cold.start(notify_repeat=1)
    await cold.alert()
    for _ in range(30):
        await cold.wait(3601)
    assert len(cold.sent) == 31
    assert len(buttons(cold.hass)._tickets) == 3
