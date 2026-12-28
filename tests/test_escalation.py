"""An alert nobody reacts to goes to a second list of places, once for each outage."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import Context, CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import issue_registry as ir

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.escalation import Step
from custom_components.off_duty.websocket import NOT_IN_A_FILE, SETTINGS

from .conftest import device_id
from .test_disturb import CAN_WAIT, NIGHT, WAITED
from .test_power import FOUR, TITLE, Cut
from .test_seen import ALEX, CLOUD, HUB, MAIL, MUST, ON_PURPOSE, PLUG, SAM, SEEN, TURN_ON, WORKING

EVE, SIREN = "notify.mobile_app_eve", "notify.siren"
NOBODY = "Nobody has reacted to this for 15 min."


class Second(Cut):
    """The house, with places that only get what nobody reacts to."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        super().__init__(hass, clock)
        self.sent |= {EVE: [], SIREN: []}

    async def open(self, rules: dict[str, dict[str, Any]] | None = None, **options: Any) -> None:
        settings = {"notify": [ALEX], "escalate_to": [EVE], "do_not_disturb": False, **options}
        await self.begin(rules or {"freezer": MUST}, **settings)

    async def missing(self, *keys: str, **options: Any) -> None:
        """The devices are missing, and Alex was told."""
        await self.open(dict.fromkeys(keys or ("freezer",), MUST), **options)
        await self.gone(*(keys or ("freezer",)))

    async def gone(self, *keys: str) -> None:
        for key in keys:
            self.hass.states.async_set(f"sensor.{key}", "unavailable")
        await self.wait()
        await self.wait(5)

    async def click(self, place: str, button: str) -> None:
        self.hass.bus.async_fire("mobile_app_notification_action", {"action": self.buttons(place)[button]})
        await self.hass.async_block_till_done()
        await self.wait()

    @property
    def sent_on(self) -> list[str]:
        return [reason for action, reason in self.log if action == "sent_on"]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]) -> Second:
    house = Second(hass, freezer)
    house.storage = hass_storage
    return house


# ---------------------------------------------------------------------- once, after the minutes


async def test_it_goes_on_once_with_the_same_buttons(house: Second) -> None:
    await house.missing()
    first = house.buttons(ALEX)
    await house.wait(14)
    assert house.sent[EVE] == []
    await house.wait(1)
    assert house.titles(EVE) == ["Freezer is missing"] and len(house.sent[ALEX]) == 1
    alert = house.sent[EVE][0]
    assert alert["message"] == f"It must stay on, but has been unavailable for 20 min.\n{NOBODY}"
    # In the place of the alert, should that phone ever get another one.
    assert alert["data"]["tag"] == house.sent[ALEX][0]["data"]["tag"] == f"off_duty_{house.ids['freezer']}"
    assert list(house.buttons(EVE)) == list(first) == [SEEN, ON_PURPOSE, WORKING]
    assert house.sent_on == ["Nobody reacted for 15 min"]
    assert house.log[-1][0] == "sent_on"
    await house.hours(30)
    assert len(house.sent[EVE]) == 1 and len(house.sent_on) == 1

    await house.back("freezer")
    assert house.titles(EVE)[-1] == house.titles(ALEX)[-1] == "Freezer is back online"
    assert house.state("freezer").steps == {}
    # The next outage is another one.
    house.clear()
    await house.gone("freezer")
    await house.wait(15)
    assert house.titles(EVE) == ["Freezer is missing"]


async def test_off_until_a_place_is_chosen(house: Second) -> None:
    await house.missing(escalate_to=[])
    await house.hours(5)
    assert house.sent[EVE] == [] and house.sent_on == []
    assert "steps" not in house.state("freezer").saved()


async def test_turned_on_in_the_middle_it_counts_from_then(house: Second) -> None:
    await house.missing(escalate_to=[])
    await house.hours(5)
    await house.options(escalate_to=[EVE], escalate_minutes=30)
    await house.wait(29)
    assert house.sent[EVE] == []
    await house.wait(1)
    assert "for 30 min." in house.sent[EVE][0]["message"].split("\n")[1]


async def test_a_device_that_is_back_in_time(house: Second) -> None:
    await house.missing()
    await house.wait(14)
    await house.back("freezer")
    await house.wait(30)
    assert house.sent[EVE] == [] and house.titles(ALEX)[-1] == "Freezer is back online"


@pytest.mark.parametrize("kind", ["switched_off", "value_wrong", "stuck"])
async def test_every_alert_that_cannot_wait(house: Second, kind: str) -> None:
    house.hass.states.async_set(PLUG, "on")
    house.hass.states.async_set("sensor.temperature", "4")
    rule = {
        "switched_off": {"entity": PLUG},
        "value_wrong": {"value_entity": "sensor.temperature", "value_above": 10, "value_minutes": 5},
        "stuck": {"stuck_entity": "sensor.temperature", "stuck_hours": 1},
    }[kind]
    await house.open({"freezer": {**MUST, **rule}})
    if kind == "switched_off":
        await house.set(PLUG, "off", 5)
    elif kind == "value_wrong":
        await house.set("sensor.temperature", "20", 5)
    else:
        await house.wait(60)
    assert len(house.sent[ALEX]) == 1 and SEEN in house.buttons(ALEX)
    await house.wait(15)
    assert house.titles(EVE) == house.titles(ALEX)
    assert house.sent[EVE][0]["message"].endswith(NOBODY)
    # And it hears how it ends.
    if kind == "switched_off":
        await house.set(PLUG, "on")
    else:
        await house.set("sensor.temperature", "5")
    assert len(house.sent[EVE]) == 2 and house.titles(EVE) == house.titles(ALEX)
    assert house.sent[EVE][1]["message"] == house.sent[ALEX][1]["message"]


async def test_a_warning_is_never_sent_on(house: Second) -> None:
    await house.open({"leak": {**MUST, "battery_below": 15}})
    house.battery("leak")
    await house.set("sensor.leak_battery", "5")
    assert house.titles(ALEX) == ["Leak has a low battery"]
    # Nor is there a button that would do nothing.
    assert house.buttons(ALEX) == {}
    await house.hours(24)
    assert house.sent[EVE] == []


async def test_off_and_then_missing_is_one_outage(house: Second) -> None:
    house.hass.states.async_set(PLUG, "on")
    await house.open({"freezer": {**MUST, "entity": PLUG}}, escalate_minutes=10)
    await house.set(PLUG, "off", 5)
    # The plug goes too, before the time is up.
    house.hass.states.async_set(PLUG, "unavailable")
    await house.gone("freezer")
    assert house.titles(ALEX) == ["Freezer is switched off", "Freezer is missing"]
    assert house.sent[EVE] == []
    await house.wait(5)
    assert house.titles(EVE) == ["Freezer is missing"]
    await house.hours(3)
    assert len(house.sent[EVE]) == 1


# ---------------------------------------------------------------------- a reaction


@pytest.mark.parametrize("how", ["seen", "ignored", "on_purpose", "working", "maintenance", "service"])
async def test_a_reaction_stops_it(house: Second, how: str) -> None:
    await house.missing()
    await house.wait(14)
    if how == "ignored":
        ir.async_ignore_issue(house.hass, DOMAIN, f"missing_{house.ids['freezer']}", True)
    elif how == "maintenance":
        await house.manager.async_start_maintenance([house.ids["freezer"]])
    elif how == "service":
        data = {"device_id": [house.ids["freezer"]]}
        await house.hass.services.async_call(DOMAIN, "seen", data, blocking=True, context=Context())
    else:
        await house.click(ALEX, {"seen": SEEN, "on_purpose": ON_PURPOSE, "working": WORKING}[how])
    await house.hours(20)
    assert house.sent[EVE] == [] and house.sent_on == []


async def test_not_solved_after_a_day_it_counts_again(house: Second) -> None:
    await house.missing()
    await house.click(ALEX, SEEN)
    await house.hours(24)
    assert house.titles(ALEX) == ["Freezer is missing"] * 2 and house.sent[EVE] == []
    await house.wait(15)
    assert house.titles(EVE) == ["Freezer is missing"]


async def test_sent_on_already_it_is_not_again_after_a_day(house: Second) -> None:
    await house.missing()
    await house.wait(15)
    await house.click(EVE, SEEN)
    # The others are told, not whoever pressed.
    assert house.titles(ALEX)[-1] == "Freezer: somebody is on it" and len(house.sent[EVE]) == 1
    await house.hours(26)
    assert house.titles(ALEX)[-1] == "Freezer is missing" and len(house.sent[EVE]) == 1


@pytest.mark.parametrize("works", [True, False])
async def test_turn_on_again(house: Second, works: bool) -> None:
    """A press is a reaction, but when the switch stays off somebody else is told after all."""
    house.hass.states.async_set(PLUG, "on")
    await house.open({"freezer": {**MUST, "entity": PLUG}})

    async def turn_on(call: Any) -> None:
        if works:
            house.hass.states.async_set(PLUG, "on")

    house.hass.services.async_register("switch", "turn_on", turn_on)
    await house.set(PLUG, "off", 5)
    await house.wait(14)
    await house.click(ALEX, TURN_ON)
    await house.wait(14)
    assert house.sent[EVE] == []
    await house.wait(1)
    assert house.titles(EVE) == ([] if works else ["Freezer is switched off"])


# ---------------------------------------------------------------------- who hears what


@pytest.mark.parametrize("place", [ALEX, EVE])
async def test_the_buttons_work_on_every_phone(house: Second, place: str) -> None:
    await house.missing()
    pressed = house.buttons(ALEX)
    await house.wait(15)
    # What is under the first message still works: nobody looks which of the two is newer.
    assert house.buttons(ALEX) == pressed
    alex, eve = pressed[SEEN], house.buttons(EVE)[SEEN]
    assert alex != eve and alex.rsplit("_", 1)[0] == eve.rsplit("_", 1)[0]
    before = {one: len(house.sent[one]) for one in (ALEX, EVE)}
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": {ALEX: alex, EVE: eve}[place]})
    await house.hass.async_block_till_done()
    other = EVE if place == ALEX else ALEX
    assert len(house.sent[place]) == before[place]
    assert house.titles(other)[-1] == "Freezer: somebody is on it"
    # A second press is answered where it was made, also when that is one of the second places.
    house.hass.bus.async_fire("mobile_app_notification_action", {"action": {ALEX: alex, EVE: eve}[place]})
    await house.hass.async_block_till_done()
    assert house.titles(place)[-1] == "Freezer: already handled"
    assert len(house.sent[other]) == before[other] + 1


async def test_what_is_answered_goes_to_everybody(house: Second) -> None:
    await house.missing()
    await house.wait(15)
    await house.click(EVE, WORKING)
    assert house.state("freezer").maintenance
    assert house.titles(ALEX)[-1] == house.titles(EVE)[-1] and len(house.sent[EVE]) == 2


async def test_a_repeat_is_not_for_the_second_places(house: Second) -> None:
    """Both at the same moment, and the buttons of both go on working."""
    await house.missing(notify_repeat=1, escalate_minutes=60)
    await house.wait(59)
    assert len(house.sent[ALEX]) == 1
    await house.wait(1)
    assert house.titles(ALEX) == ["Freezer is missing"] * 2 and house.titles(EVE) == ["Freezer is missing"]
    assert "reacted" not in house.sent[ALEX][1]["message"]
    await house.hours(30)
    assert len(house.sent[ALEX]) == 32 and len(house.sent[EVE]) == 1
    await house.click(EVE, SEEN)
    assert house.titles(ALEX)[-1] == "Freezer: somebody is on it"


async def test_a_place_in_both_lists_gets_it_once(house: Second) -> None:
    await house.missing(notify=[ALEX, EVE], escalate_to=[EVE, SIREN])
    await house.wait(15)
    assert len(house.sent[EVE]) == len(house.sent[ALEX]) == len(house.sent[SIREN]) == 1
    # Not a phone: no buttons, and the text all the same.
    assert "data" not in house.sent[SIREN][0] and NOBODY in house.sent[SIREN][0]["message"]
    await house.back("freezer")
    assert [len(house.sent[place]) for place in (ALEX, EVE, SIREN)] == [2, 2, 2]


async def test_only_places_that_get_every_alert_already(house: Second) -> None:
    await house.missing(escalate_to=[ALEX])
    # "I am on it" would do nothing.
    assert SEEN not in house.buttons(ALEX)
    await house.hours(2)
    assert len(house.sent[ALEX]) == 1 and house.sent_on == []


async def test_with_nobody_to_tell_first_nothing_is_sent_on(house: Second) -> None:
    await house.open(notify=[])
    await house.gone("freezer")
    await house.hours(2)
    assert house.sent[EVE] == [] and house.sent_on == []


async def test_a_place_that_is_gone(house: Second) -> None:
    await house.missing(escalate_to=["notify.mobile_app_old_phone", EVE])
    await house.wait(15)
    # As with the first places: said in the log, and nobody else misses it.
    assert house.titles(EVE) == ["Freezer is missing"]
    assert [reason.split(":")[0] for action, reason in house.log if action == "notify_failed"] == [
        "notify.mobile_app_old_phone"
    ]
    await house.hours(2)
    assert len(house.sent[EVE]) == 1


async def test_a_place_that_was_taken_off_the_list_hears_no_more(house: Second) -> None:
    await house.missing(escalate_to=[EVE, SIREN])
    await house.wait(15)
    await house.options(escalate_to=[SIREN])
    await house.back("freezer")
    assert len(house.sent[EVE]) == 1 and len(house.sent[SIREN]) == 2


# ---------------------------------------------------------------------- one alert for several devices


@pytest.mark.parametrize("hub", [True, False])
async def test_a_shared_alert_is_sent_on_once(house: Second, hub: bool) -> None:
    keys = ("freezer", "leak", "smoke")
    await house.open(dict.fromkeys(keys, MUST), hub=hub)
    if hub:
        house.hass.states.async_set("sensor.hub", "unavailable")
        await house.gone(*keys)
        title, back = "Hub is unavailable", "Hub is back online"
        assert house.titles(ALEX) == [title]
        await house.wait(15)
        assert house.titles(EVE) == [title]
        assert house.sent[EVE][0]["message"] == f"{house.sent[ALEX][0]['message']}\n{NOBODY}"
        assert list(house.buttons(EVE)) == [SEEN]
        await house.hours(5)
        await house.back("hub", *keys)
        assert house.titles(EVE) == [title, back]
        assert house.sent_on == ["Nobody reacted for 15 min"]
    else:
        # Without a cause each has an alert of its own.
        await house.options(group_alerts=False)
        await house.gone(*keys)
        await house.wait(15)
        assert sorted(house.titles(EVE)) == ["Freezer is missing", "Leak is missing", "Smoke is missing"]


async def test_somebody_is_on_the_shared_alert(house: Second) -> None:
    await house.open(dict.fromkeys(("freezer", "leak", "smoke"), MUST), hub=True)
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.gone("freezer", "leak")
    await house.click(ALEX, SEEN)
    await house.wait(30)
    assert house.sent[EVE] == []
    # Another one goes: whoever is on it does not know, and the minutes begin again.
    await house.gone("smoke")
    await house.wait(14)
    assert house.sent[EVE] == []
    await house.wait(1)
    assert house.titles(EVE) == ["Hub is unavailable"] and "Smoke" in house.sent[EVE][0]["message"]
    await house.click(EVE, SEEN)
    assert house.titles(ALEX)[-1] == "Hub: somebody is on it"


async def test_ignoring_the_shared_issue_stops_it(house: Second) -> None:
    await house.open({"freezer": MUST, "leak": MUST}, hub=True)
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.gone("freezer", "leak")
    ir.async_ignore_issue(house.hass, DOMAIN, f"cause_hub_{device_id(house.hass, 'hub', HUB)}", True)
    await house.hours(3)
    assert house.sent[EVE] == []


async def test_a_cause_that_is_back_gives_its_devices_time(house: Second) -> None:
    await house.open({"freezer": MUST, "leak": MUST}, hub=True, missing_minutes=10)
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.gone("freezer", "leak")
    await house.wait(5)
    await house.wait(12)
    house.hass.states.async_set("sensor.hub", "on")
    await house.wait()
    await house.wait(5)
    assert house.sent[EVE] == []
    await house.wait(5)
    # Over, and they are missing all the same: each has a new alert now, that nobody had time to react to.
    assert sorted(house.titles(ALEX)[1:]) == ["Freezer is missing", "Hub is back online", "Leak is missing"]
    await house.wait(14)
    assert house.sent[EVE] == []


async def test_the_internet_is_sent_on_once(house: Second) -> None:
    house.cloud = ("freezer", "leak")
    house.hass.states.async_set("binary_sensor.wan", "on")
    await house.open({"freezer": MUST, "leak": MUST}, internet_entity="binary_sensor.wan")
    assert device_id(house.hass, "leak", CLOUD)
    house.hass.states.async_set("binary_sensor.wan", "off")
    await house.gone("freezer", "leak")
    assert house.titles(ALEX) == ["The internet is down"]
    await house.wait(15)
    await house.hours(2)
    assert house.titles(EVE) == ["The internet is down"]
    house.hass.states.async_set("binary_sensor.wan", "on")
    await house.back("freezer", "leak")
    assert house.titles(EVE)[-1] == house.titles(ALEX)[-1] == "The internet is back"


# ---------------------------------------------------------------------- after a power cut


@pytest.mark.parametrize("hub", [False, True])
async def test_the_power_cut_is_sent_on_once(house: Second, hub: bool) -> None:
    keys = ("alarm", "freezer", "leak", "smoke")
    await house.open(dict.fromkeys(keys, MUST), hub=hub, group_alerts=hub)
    await house.passes(5)
    await house.down()
    if hub:
        house.hass.states.async_set("sensor.hub", "unavailable")
    await house.up(*keys)
    await house.passes(6)
    assert house.titles(ALEX) == [TITLE]
    await house.back("alarm")
    await house.passes(15)
    assert house.titles(EVE) == [TITLE]
    lines = house.sent[EVE][0]["message"].split("\n")
    assert lines[1:] == ["Not back yet: Freezer, Leak, Smoke.", NOBODY]
    assert house.sent[EVE][0]["data"]["tag"] == "off_duty_power"
    assert house.sent_on == ["Nobody reacted for 15 min"]
    await house.passes(60)
    assert len(house.sent[EVE]) == 1
    # It outlives a restart as well, and each device that comes back is told.
    await house.restart()
    await house.passes(6)
    assert len(house.sent[EVE]) == 1
    if hub:
        house.hass.states.async_set("sensor.hub", "on")
    await house.back("freezer", "leak", "smoke")
    assert len(house.sent[EVE]) == (2 if hub else 4)


async def test_a_reaction_to_one_device_leaves_the_others(house: Second) -> None:
    await house.open(dict.fromkeys(("freezer", "leak", "smoke"), MUST), group_alerts=False)
    await house.passes(5)
    await house.down()
    await house.up("freezer", "leak", "smoke")
    await house.passes(6)
    house.manager.async_seen([house.ids["leak"]])
    await house.passes(15)
    assert "Not back yet: Freezer, Smoke." in house.sent[EVE][0]["message"]
    house.manager.async_seen([house.ids["freezer"], house.ids["smoke"]])
    await house.passes(60)
    # "Somebody is on it" about the two it was told of, and nothing about the other one.
    assert sorted(house.titles(EVE)) == ["Freezer: somebody is on it", TITLE, "Smoke: somebody is on it"]
    await house.back("leak", "freezer")
    assert house.titles(EVE)[-1] == "Freezer is back online" and "Leak is back online" not in house.titles(EVE)


async def test_nobody_is_left_after_the_power_cut(house: Second) -> None:
    await house.open(FOUR)
    await house.passes(5)
    await house.down()
    await house.up("freezer", "leak", "tv", "printer")
    await house.passes(6)
    assert house.titles(ALEX) == [TITLE]
    await house.manager.async_start_maintenance([house.ids["freezer"], house.ids["leak"]])
    await house.passes(60)
    assert house.sent[EVE] == []


# ---------------------------------------------------------------------- reload, restart and do not disturb


@pytest.mark.parametrize("how", ["reload", "restart"])
async def test_the_time_goes_on_and_it_is_sent_once(house: Second, how: str) -> None:
    await house.missing()
    await house.wait(8)

    async def again() -> None:
        if how == "reload":
            await house.hass.config_entries.async_reload(house.od.entry_id)
        else:
            await house.restart()
        await house.hass.async_block_till_done()
        await house.wait()

    await again()
    assert house.sent[EVE] == []
    await house.wait(6)
    assert house.sent[EVE] == []
    await house.wait(1)
    assert house.titles(EVE) == ["Freezer is missing"]
    await again()
    await house.hours(2)
    assert len(house.sent[EVE]) == 1
    await house.back("freezer")
    assert house.titles(EVE)[-1] == "Freezer is back online"


async def test_not_in_the_first_minutes_after_a_start(house: Second) -> None:
    """The time ran out while Home Assistant was off. The device may be on its way."""
    await house.missing()
    await house.hass.config_entries.async_unload(house.od.entry_id)
    house.clock.tick(timedelta(minutes=60))
    house.hass.set_state(CoreState.starting)
    await house.hass.config_entries.async_setup(house.od.entry_id)
    await house.hass.async_block_till_done()
    house.hass.set_state(CoreState.running)
    house.hass.bus.async_fire("homeassistant_started")
    await house.hass.async_block_till_done()
    await house.wait(4)
    assert house.sent[EVE] == []
    await house.wait(2)
    assert house.titles(EVE) == ["Freezer is missing"]


async def test_a_clock_that_was_ahead(house: Second) -> None:
    await house.missing()
    house.state("freezer").steps["missing"].since = datetime.now(UTC) + timedelta(days=300)
    await house.wait()
    await house.wait(15)
    assert len(house.sent[EVE]) == 1


async def test_in_the_night_a_freezer_is_sent_on(house: Second) -> None:
    await house.open(**NIGHT)
    await house.at("23:00")
    await house.gone("freezer")
    await house.wait(15)
    assert house.titles(EVE) == ["Freezer is missing"]
    # Whoever was woken by it hears that it is over.
    await house.back("freezer")
    assert house.titles(EVE)[-1] == "Freezer is back online"


async def test_what_can_wait_is_not_sent_on_in_the_night(house: Second) -> None:
    await house.open({"freezer": CAN_WAIT}, **NIGHT)
    await house.at("23:00")
    await house.gone("freezer")
    await house.at("06:59")
    assert house.sent[ALEX] == house.sent[EVE] == []
    await house.at("07:00")
    await house.wait(1)
    assert len(house.sent[ALEX]) == 1 and house.sent[EVE] == []
    # The minutes count from when somebody was told.
    await house.wait(13)
    assert house.sent[EVE] == []
    await house.wait(2)
    assert house.titles(EVE) == ["Freezer is missing"]


async def test_told_before_the_night_and_due_in_it(house: Second) -> None:
    await house.open({"freezer": CAN_WAIT}, at="22:15", **NIGHT)
    await house.gone("freezer")
    assert len(house.sent[ALEX]) == 1
    await house.at("06:59")
    assert house.sent[EVE] == []
    await house.at("07:00")
    assert house.titles(EVE) == ["Freezer is missing"]


async def test_solved_in_the_night_is_told_in_the_morning(house: Second) -> None:
    """Also to the second places, when they got the alert in the evening, and only what they know of."""
    await house.open({"freezer": MUST, "leak": MUST}, at="21:00", group_alerts=False, **NIGHT)
    await house.gone("freezer")
    await house.wait(15)
    await house.gone("leak")
    house.manager.async_seen([house.ids["leak"]])
    assert house.titles(EVE) == ["Freezer is missing"]
    await house.at("23:00")
    house.clear()
    await house.back("freezer", "leak")
    assert house.sent[EVE] == []
    await house.restart()
    await house.at("07:00")
    await house.wait(6)
    assert (house.titles(ALEX), house.titles(EVE)) == ([WAITED], [WAITED])
    assert house.sent[EVE][0]["message"] == "Freezer is back online"
    assert "Leak is back online" in house.sent[ALEX][0]["message"]
    assert house.state("freezer").steps == {}


async def test_back_and_gone_again_in_the_night(house: Second) -> None:
    """The second places never heard that it was back: they hear so when it really is."""
    await house.open({"freezer": CAN_WAIT}, at="21:00", **NIGHT)
    await house.gone("freezer")
    await house.wait(15)
    await house.at("23:00")
    await house.back("freezer")
    await house.gone("freezer")
    assert house.state("freezer").steps["missing"] == Step(to=[EVE])
    await house.at("07:00")
    await house.wait(1)
    house.clear()
    await house.back("freezer")
    assert house.titles(ALEX) == house.titles(EVE) == ["Freezer is back online"]


async def test_a_shared_alert_that_is_over_in_the_night(house: Second) -> None:
    await house.open({"freezer": MUST, "leak": MUST}, at="21:00", hub=True, **NIGHT)
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.gone("freezer", "leak")
    await house.wait(15)
    assert house.titles(EVE) == ["Hub is unavailable"]
    await house.at("23:00")
    house.clear()
    await house.back("hub", "freezer", "leak")
    await house.restart()
    assert house.sent[EVE] == []
    await house.at("07:00")
    await house.wait(6)
    assert house.titles(EVE) == [WAITED] and house.sent[EVE][0]["message"] == "Hub is back online"


# ---------------------------------------------------------------------- settings, and what is private


async def test_the_settings(house: Second, hass_ws_client: Any) -> None:
    await house.open(at="", escalate_to=[])
    client = await hass_ws_client(house.hass)
    base = {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5}
    for wrong in ({"escalate_minutes": 4}, {"escalate_minutes": 241}, {"escalate_to": ["light.lamp"]}):
        await client.send_json_auto_id({**base, **wrong})
        assert not (await client.receive_json())["success"]
    await client.send_json_auto_id({**base, "escalate_to": [EVE, "notify.mail"], "escalate_minutes": 30})
    assert (await client.receive_json())["success"]
    await house.hass.async_block_till_done()
    snapshot = house.manager.snapshot()
    assert (snapshot["escalate_to"], snapshot["escalate_minutes"]) == ([EVE, "notify.mail"], 30)
    assert house.manager.escalation.places == [EVE, "notify.mail"]
    assert not {"escalate_to", "escalate_minutes"} & set(for_reader(snapshot))
    # A file never says who is woken.
    assert "escalate_to" in NOT_IN_A_FILE and "escalate_minutes" not in NOT_IN_A_FILE

    flow = house.hass.config_entries.options
    result = await flow.async_init(house.od.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    filled = result["data_schema"]({})
    assert (filled["escalate_to"], filled["escalate_minutes"]) == ([EVE, "notify.mail"], 30)
    done = await flow.async_configure(result["flow_id"], {**filled, "escalate_to": [MAIL], "escalate_minutes": 20})
    assert done["type"] is FlowResultType.CREATE_ENTRY
    assert (house.od.options["escalate_to"], house.od.options["escalate_minutes"]) == ([MAIL], 20)


def test_the_default_is_off() -> None:
    assert vol.Schema(SETTINGS)({"escalate_to": []}) == {"escalate_to": []}
    assert Step.restored({}) == Step() and Step.restored("x") is None
    broken = {"since": 5, "at": "x", "to": [EVE, 3], "report": "yes"}
    assert Step.restored(broken) == Step(to=[EVE])


async def test_the_places_stay_private(house: Second) -> None:
    await house.missing(escalate_to=[EVE, SAM])
    await house.wait(15)
    data = await async_get_config_entry_diagnostics(house.hass, house.od)
    text = json.dumps(data)
    assert "mobile_app_eve" not in text and "mobile_app_sam" not in text
    assert data["settings"]["escalate_to"]["count"] == 2 and data["settings"]["escalate_to"]["phones"] == 2
    step = data["devices"][0]["steps"]["missing"]
    assert step["to"] == 2 and step["at"]
    assert "eve" not in json.dumps(log_for_reader(house.manager.log)).lower()


def test_the_panel_knows_the_line_in_the_log() -> None:
    panel = (Path(__file__).parent.parent / "custom_components/off_duty/www/off-duty-panel.js").read_text()
    assert 'sent_on: N("Alert sent on")' in panel and 'N("Nobody reacted for {minutes} min")' in panel
