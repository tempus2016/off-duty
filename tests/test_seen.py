""" "I am on it": the repeats of one open alert stop for a day, and the others are told."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.core import Context, CoreState, HomeAssistant, ServiceCall
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.loader import DATA_INTEGRATIONS

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.alerts import SEEN_KINDS
from custom_components.off_duty.buttons import EVENT, PREFIX
from custom_components.off_duty.causes import Group
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import DeviceState

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

SEEN, ON_PURPOSE, WORKING, TURN_ON = "I am on it", "It is off on purpose", "Working on it", "Turn on again"
ALEX, SAM, MAIL = "notify.mobile_app_alex", "notify.mobile_app_sam", "notify.mail"
PLUG = "switch.freezer_plug"
HUB = "fake_hub"
CLOUD = "fake_cloud"
QUIETLY = "The alert is not repeated for 24 hours. You get a message when it is solved."


class House:
    """Must-stay-on devices, two phones and a mail address that get the alerts."""

    def __init__(self, hass: HomeAssistant, clock: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, clock
        self.sent: dict[str, list[dict[str, Any]]] = {ALEX: [], SAM: [], MAIL: []}

    # The devices whose integration works through the cloud.
    cloud: tuple[str, ...] = ()

    async def start(self, rules: dict[str, dict[str, Any]], hub: bool = False, **options: Any) -> None:
        """`rules`: the rule of each device by its key. With `hub`, all of them are behind one hub."""
        install_fake(self.hass)
        if self.cloud:
            install_fake(self.hass, CLOUD)
            self.hass.data[DATA_INTEGRATIONS][CLOUD].manifest["iot_class"] = "cloud_polling"
        domain = {key: CLOUD if key in self.cloud else FAKE for key in rules}
        for place, calls in self.sent.items():

            async def record(call: ServiceCall, calls: list[dict[str, Any]] = calls) -> None:
                calls.append(dict(call.data))

            self.hass.services.async_register("notify", place.split(".")[1], record)
        for key in rules:
            await add_fake_entry(self.hass, [key], domain[key])
        if hub:
            install_fake(self.hass, HUB)
            await add_fake_entry(self.hass, ["hub"], HUB)
            for key in rules:
                dr.async_get(self.hass).async_update_device(
                    device_id(self.hass, key, domain[key]), via_device_id=device_id(self.hass, "hub", HUB)
                )
        self.ids = {key: device_id(self.hass, key, domain[key]) for key in rules}
        self.od = await add_off_duty(
            self.hass,
            {self.ids[key]: rule for key, rule in rules.items()},
            **{"notify": [ALEX, SAM, MAIL], "notify_repeat": 1, **options},
        )
        await self.wait()

    async def wait(self, minutes: float = 0) -> None:
        self.clock.tick(timedelta(minutes=minutes))
        await evaluate(self.hass, self.od)
        await evaluate(self.hass, self.od)

    async def hours(self, count: int) -> None:
        for _ in range(count):
            await self.wait(60)

    async def set(self, entity_id: str, state: str, minutes: float = 0) -> None:
        self.hass.states.async_set(entity_id, state)
        await self.wait()
        if minutes:
            await self.wait(minutes)

    async def press(self, place: str, button: str = SEEN) -> None:
        self.hass.bus.async_fire(EVENT, {"action": self.buttons(place)[button]})
        await self.hass.async_block_till_done()
        await self.wait()

    def buttons(self, place: str) -> dict[str, str]:
        """The buttons under the last alert that had any."""
        found = [call for call in self.sent[place] if call.get("data", {}).get("actions")]
        return {a["title"]: a["action"] for a in found[-1]["data"]["actions"]} if found else {}

    def titles(self, place: str) -> list[str]:
        return [call["title"] for call in self.sent[place]]

    def clear(self) -> None:
        for calls in self.sent.values():
            calls.clear()

    def state(self, key: str) -> DeviceState:
        return self.manager.devices[self.ids[key]]

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def group(self) -> Group:
        return next(iter(self.manager.causes.values()))

    @property
    def issues(self) -> list[str]:
        return sorted(issue_id for domain, issue_id in ir.async_get(self.hass).issues if domain == DOMAIN)

    @property
    def log(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.manager.log]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


MUST = {"rule": "must_stay_on"}


async def _missing(house: House, **options: Any) -> None:
    await house.start({"freezer": MUST}, **options)
    await house.set("sensor.freezer", "unavailable", 5)
    assert house.titles(ALEX) == ["Freezer is missing"]


# ---------------------------------------------------------------------- one alert, one outage


async def test_a_press_stops_the_repeats_and_tells_the_others(house: House) -> None:
    await _missing(house)
    await house.hours(1)
    assert len(house.sent[ALEX]) == 2
    pressed = house.buttons(ALEX)[SEEN]
    house.clear()
    house.hass.bus.async_fire(EVENT, {"action": pressed})
    await house.hass.async_block_till_done()
    # Not on the phone it was pressed on. Everywhere else in the place of the alert, without a name or a button.
    assert house.sent[ALEX] == []
    assert house.titles(SAM) == house.titles(MAIL) == ["Freezer: somebody is on it"]
    assert house.sent[SAM][0]["message"] == QUIETLY
    assert house.sent[SAM][0]["data"]["tag"] == f"off_duty_{house.ids['freezer']}"
    assert "actions" not in house.sent[SAM][0]["data"]
    assert house.log[-1] == ("seen", "Not repeated for 24 h")

    await house.hours(20)
    assert [len(calls) for calls in house.sent.values()] == [0, 1, 1]
    # The device is as missing as it was, and still watched.
    assert house.state("freezer").missing and not house.state("freezer").maintenance
    assert house.issues == [f"missing_{house.ids['freezer']}"]
    assert house.hass.states.get("binary_sensor.off_duty_freezer_missing").state == "on"
    assert house.od.options["devices"][house.ids["freezer"]] == MUST

    # That it is solved is told to everybody, and the next outage is a new alert.
    await house.set("sensor.freezer", "4")
    assert [house.titles(place)[-1] for place in house.sent] == ["Freezer is back online"] * 3
    assert house.state("freezer").seen == {}
    house.clear()
    await house.set("sensor.freezer", "unavailable", 5)
    assert house.titles(ALEX) == ["Freezer is missing"]
    await house.hours(2)
    assert len(house.sent[ALEX]) == 3


async def test_it_ends_after_a_day_and_the_alert_comes_again(house: House) -> None:
    """Also when alerts are not repeated: everybody was told that somebody is on it."""
    await _missing(house, notify_repeat=0)
    await house.press(ALEX)
    house.clear()
    await house.hours(23)
    assert house.sent[ALEX] == []
    await house.hours(1)
    assert [house.titles(place) for place in house.sent] == [["Freezer is missing"]] * 3
    assert house.log[-1] == ("seen_over", "Not solved after 24 h")
    # With new buttons, and once.
    assert SEEN in house.buttons(ALEX)
    await house.hours(20)
    assert len(house.sent[ALEX]) == 1
    await house.press(SAM)
    assert house.titles(ALEX)[-1] == "Freezer: somebody is on it"


async def test_an_ignored_issue_stays_quiet_after_the_day(house: House) -> None:
    await _missing(house)
    await house.press(ALEX)
    ir.async_ignore_issue(house.hass, DOMAIN, f"missing_{house.ids['freezer']}", True)
    house.clear()
    await house.hours(30)
    assert house.sent[ALEX] == [] and house.state("freezer").seen == {}


async def test_the_second_press_is_answered_and_does_nothing(house: House) -> None:
    await _missing(house)
    await house.press(ALEX)
    since = dict(house.state("freezer").seen)
    await house.wait(10)
    await house.press(SAM)
    assert house.titles(SAM)[-2:] == ["Freezer: somebody is on it", "Freezer: already handled"]
    # Only who pressed is told that nothing was done.
    assert len(house.titles(ALEX)) == 1
    assert house.state("freezer").seen == since


async def test_another_kind_of_alert_is_told(house: House) -> None:
    rule = {**MUST, "entity": PLUG}
    house.hass.states.async_set(PLUG, "on")
    await house.start({"freezer": rule})
    await house.set(PLUG, "off", 5)
    assert house.titles(ALEX) == ["Freezer is switched off"]
    await house.press(ALEX)
    house.clear()
    # The plug is on again, and the device says nothing: that is not what somebody is on.
    house.hass.states.async_set("sensor.freezer", "unavailable")
    await house.set(PLUG, "on")
    assert house.titles(ALEX) == ["Freezer is on again"]
    await house.wait(5)
    await house.wait(1)
    assert house.titles(ALEX)[-1] == "Freezer is missing"
    assert house.state("freezer").seen == {}
    before = len(house.sent[ALEX])
    await house.hours(1)
    assert len(house.sent[ALEX]) == before + 1


async def test_maintenance_ends_it(house: House) -> None:
    await _missing(house)
    await house.press(ALEX)
    await house.manager.async_start_maintenance([house.ids["freezer"]])
    assert house.state("freezer").seen == {}
    await house.manager.async_end_maintenance([house.ids["freezer"]])
    house.clear()
    await house.wait(5)
    assert house.titles(ALEX) == ["Freezer is missing"]


# ---------------------------------------------------------------------- which buttons


async def test_the_most_useful_three_buttons(house: House) -> None:
    house.hass.states.async_set(PLUG, "on")
    await house.start({"freezer": {**MUST, "entity": PLUG}, "leak": MUST})
    await house.set(PLUG, "off", 5)
    # Android shows three.
    assert list(house.buttons(ALEX)) == [TURN_ON, SEEN, ON_PURPOSE]
    await house.set("sensor.leak", "unavailable", 5)
    assert list(house.buttons(ALEX)) == [SEEN, ON_PURPOSE, WORKING]
    action = next(a for a in house.sent[ALEX][-1]["data"]["actions"] if a["title"] == SEEN)
    # It stops the repeats: not from a locked phone.
    assert action["authenticationRequired"] is True and "destructive" not in action
    # The same ticket on both phones, and only the end tells them apart.
    alex, sam = house.buttons(ALEX)[SEEN], house.buttons(SAM)[SEEN]
    assert alex != sam and alex.rsplit("_", 1)[0] == sam.rsplit("_", 1)[0]
    assert house.buttons(ALEX)[WORKING] == house.buttons(SAM)[WORKING]


@pytest.mark.parametrize(
    ("options", "shown"),
    [
        ({"notify": [ALEX], "notify_repeat": 0}, False),
        ({"notify": [ALEX], "notify_repeat": 6}, True),
        ({"notify": [ALEX, MAIL], "notify_repeat": 0}, True),
        ({"alert_buttons": False}, False),
    ],
)
async def test_only_where_it_does_something(house: House, options: dict[str, Any], shown: bool) -> None:
    await _missing(house, **options)
    assert (SEEN in house.buttons(ALEX)) is shown


async def test_with_the_buttons_turned_off_an_old_one_does_nothing(house: House) -> None:
    await _missing(house)
    old = house.buttons(ALEX)[SEEN]
    house.hass.config_entries.async_update_entry(house.od, options={**house.od.options, "alert_buttons": False})
    await house.hass.async_block_till_done()
    house.clear()
    house.hass.bus.async_fire(EVENT, {"action": old})
    await house.hass.async_block_till_done()
    assert house.state("freezer").seen == {} and house.sent[SAM] == []


async def test_a_button_whose_end_was_changed_tells_everybody(house: House) -> None:
    await _missing(house)
    text = house.buttons(ALEX)[SEEN].rsplit("_", 1)[0]
    house.clear()
    house.hass.bus.async_fire(EVENT, {"action": f"{text}_{'9' * 5000}"})
    await house.hass.async_block_till_done()
    assert [len(calls) for calls in house.sent.values()] == [1, 1, 1]
    # Used, whatever its end: the next one is told so.
    house.hass.bus.async_fire(EVENT, {"action": f"{text}_1"})
    await house.hass.async_block_till_done()
    assert house.titles(SAM)[-1] == "Freezer: already handled"
    house.hass.bus.async_fire(EVENT, {"action": f"{PREFIX}{'0' * 32}_0"})
    await house.hass.async_block_till_done()
    assert len(house.sent[SAM]) == 2


# ---------------------------------------------------------------------- every kind of alert


async def _alert(house: House, kind: str) -> str:
    """Raise this alert for a device that is there. Returns its title."""
    temperature, percent = "sensor.temperature", "sensor.leak_battery"
    house.hass.states.async_set(temperature, "4")
    rule = {
        "value_wrong": {"value_entity": temperature, "value_above": 10, "value_minutes": 1},
        "stuck": {"stuck_entity": temperature, "stuck_hours": 1},
        "battery_low": {"battery_below": 15},
        "quiet": {"quiet_hours": 1},
    }[kind]
    await house.start({"leak": {**MUST, **rule}})
    if kind == "value_wrong":
        await house.set(temperature, "20", 1)
        return "Leak: a value is wrong"
    if kind == "stuck":
        await house.wait(61)
        return "Leak: a value is stuck"
    if kind == "quiet":
        await house.wait(61)
        return "Leak has gone quiet"
    from homeassistant.helpers import entity_registry as er

    er.async_get(house.hass).async_get_or_create(
        "sensor",
        FAKE,
        "battery",
        suggested_object_id="leak_battery",
        config_entry=house.hass.config_entries.async_entries(FAKE)[0],
        device_id=house.ids["leak"],
        original_device_class="battery",
        unit_of_measurement="%",
    )
    await house.set(percent, "5")
    return "Leak has a low battery"


@pytest.mark.parametrize("kind", ["value_wrong", "stuck", "battery_low", "quiet"])
async def test_the_alerts_about_a_device_that_is_there(house: House, kind: str) -> None:
    title = await _alert(house, kind)
    assert house.titles(ALEX) == [title]
    assert list(house.buttons(ALEX)) == [SEEN]
    pressed = house.sent[ALEX][0]["data"]["tag"]
    await house.press(ALEX)
    assert list(house.state("leak").seen) == [kind]
    # It takes the place of that alert, not of another one about the device.
    assert house.sent[SAM][-1]["title"] == "Leak: somebody is on it"
    assert house.sent[SAM][-1]["data"]["tag"] == pressed == f"off_duty_{house.ids['leak']}_{kind}"
    house.clear()
    await house.hours(23)
    assert house.sent[ALEX] == []
    await house.hours(1)
    assert house.titles(ALEX) == [title]
    assert house.state("leak").seen == {}


async def test_a_value_that_is_wrong_does_not_hide_a_device_that_goes(house: House) -> None:
    await _alert(house, "value_wrong")
    await house.press(ALEX)
    house.clear()
    await house.set("sensor.leak", "unavailable", 5)
    assert house.titles(ALEX) == ["Leak is missing"]
    await house.hours(2)
    # Only the one nobody has seen is repeated.
    assert house.titles(ALEX) == ["Leak is missing"] * 3
    assert list(house.state("leak").seen) == ["value_wrong"]


async def test_did_not_come_back(house: House) -> None:
    house.hass.states.async_set("switch.tv_plug", "off")
    await house.start({"tv": {"rule": "plug_off", "entity": "switch.tv_plug", "boot_delay": 0}})
    house.hass.data[f"{FAKE}_fail"] = True
    await house.set("switch.tv_plug", "on", 11)
    assert house.titles(ALEX) == ["Tv did not come back"]
    assert list(house.buttons(ALEX)) == [SEEN, ON_PURPOSE]
    await house.press(ALEX)
    house.clear()
    await house.hours(3)
    assert house.sent[ALEX] == [] and house.state("tv").not_back
    # Off duty again: the next time is a new alert.
    await house.set("switch.tv_plug", "off")
    assert house.state("tv").seen == {}
    await house.set("switch.tv_plug", "on", 11)
    assert house.titles(ALEX) == ["Tv did not come back"]


# ---------------------------------------------------------------------- one cause for several devices


def _set(house: House, state: str, *keys: str) -> None:
    for key in keys:
        house.hass.states.async_set(f"sensor.{key}", state)


async def _hub(house: House, *gone: str, **options: Any) -> None:
    await house.start({"freezer": MUST, "leak": MUST, "smoke": MUST}, hub=True, **options)
    _set(house, "unavailable", "hub", *gone)
    await house.wait()
    await house.wait(5)
    assert house.titles(ALEX) == ["Hub is unavailable"]


async def test_the_alert_that_devices_share(house: House) -> None:
    await _hub(house, "freezer", "leak", "smoke")
    assert list(house.buttons(ALEX)) == [SEEN]
    tag = house.sent[ALEX][0]["data"]["tag"]
    await house.press(ALEX)
    assert len(house.sent[ALEX]) == 1
    assert (house.titles(SAM)[-1], house.sent[SAM][-1]["data"]["tag"]) == ("Hub: somebody is on it", tag)
    assert house.manager.snapshot()["causes"][0]["seen"] and len(house.issues) == 1
    house.clear()
    await house.hours(23)
    assert house.sent[ALEX] == []
    await house.hours(1)
    assert house.titles(ALEX) == ["Hub is unavailable"] and house.group.seen_at is None
    _set(house, "4", "hub", "freezer", "leak", "smoke")
    await house.wait()
    assert house.titles(ALEX)[-1] == "Hub is back online"


async def test_a_device_that_goes_later_is_told_at_once(house: House) -> None:
    """Whoever is on it does not know about that one, and nobody was told of it: not even without repeats."""
    await _hub(house, "freezer", "leak", notify_repeat=0)
    await house.press(ALEX)
    house.clear()
    await house.wait(30)
    assert house.sent[ALEX] == []
    _set(house, "unavailable", "smoke")
    await house.wait()
    await house.wait(5)
    assert house.titles(ALEX) == ["Hub is unavailable"] and "Smoke" in house.sent[ALEX][0]["message"]
    assert house.group.seen_at is None
    assert ("seen_over", "Another device went missing with it") in house.log
    await house.wait(30)
    assert len(house.sent[ALEX]) == 1


async def test_one_that_was_named_and_joins_later_is_no_news(house: House) -> None:
    await house.start({"freezer": MUST, "leak": MUST}, hub=True)
    _set(house, "unavailable", "hub", "freezer")
    await house.wait()
    await house.wait(2)
    _set(house, "unavailable", "leak")
    await house.wait()
    await house.wait(3)
    # Its five minutes are not over, but the alert names it.
    assert "Leak" in house.sent[ALEX][0]["message"] and not house.state("leak").missing
    await house.press(ALEX)
    house.clear()
    await house.wait(3)
    assert house.state("leak").cause and house.group.seen_at and house.sent[ALEX] == []


async def test_a_device_that_was_back_and_goes_again_is_a_new_outage(house: House) -> None:
    await _hub(house, "freezer", "leak")
    await house.press(ALEX)
    house.clear()
    _set(house, "4", "leak")
    await house.wait()
    assert house.group.seen_at and house.group.seen_for == [house.ids["freezer"]]
    _set(house, "unavailable", "leak")
    await house.wait()
    await house.wait(5)
    assert house.titles(ALEX) == ["Hub is unavailable"] and house.group.seen_at is None


async def test_when_the_hub_is_back_what_is_still_missing_is_told(house: House) -> None:
    """The shared alert falls apart: each alert that comes out of it is new, and nobody has seen it."""
    await _hub(house, "freezer", "leak")
    await house.press(ALEX)
    house.clear()
    _set(house, "4", "hub", "leak")
    await house.wait()
    await house.wait(5)
    assert house.titles(ALEX) == ["Hub is back online", "Freezer is missing"]
    assert house.state("freezer").seen == {}
    await house.hours(1)
    assert house.titles(ALEX)[-1] == "Freezer is missing" and len(house.sent[ALEX]) == 3


async def test_sharing_turned_off_tells_each_device(house: House) -> None:
    await _hub(house, "freezer", "leak")
    await house.press(ALEX)
    house.clear()
    house.hass.config_entries.async_update_entry(house.od, options={**house.od.options, "group_alerts": False})
    await house.hass.async_block_till_done()
    await house.wait()
    assert sorted(house.titles(ALEX)) == ["Freezer is missing", "Leak is missing"]
    assert house.state("freezer").seen == house.state("leak").seen == {}


async def test_an_alert_of_its_own_stays_seen_when_the_hub_goes(house: House) -> None:
    """The other way round: a device with an alert of its own keeps it, and the hub is a new alert."""
    await house.start({"freezer": MUST, "leak": MUST}, hub=True)
    _set(house, "unavailable", "freezer")
    await house.wait()
    await house.wait(5)
    await house.press(ALEX)
    house.clear()
    _set(house, "unavailable", "hub", "leak")
    await house.wait()
    await house.wait(5)
    assert house.titles(ALEX) == ["Hub is unavailable"]
    await house.hours(1)
    assert house.titles(ALEX) == ["Hub is unavailable"] * 2
    assert list(house.state("freezer").seen) == ["missing"] and house.group.seen_at is None


async def test_everything_at_once_has_a_name(house: House) -> None:
    install_fake(house.hass, "other_tv")
    await add_fake_entry(house.hass, ["lamp"], "other_tv")
    lamp = device_id(house.hass, "lamp", "other_tv")
    await house.start({"freezer": MUST, "leak": MUST})
    options = {**house.od.options, "devices": {**house.od.options["devices"], lamp: MUST}}
    house.hass.config_entries.async_update_entry(house.od, options=options)
    await house.hass.async_block_till_done()
    _set(house, "unavailable", "freezer", "leak", "lamp")
    await house.wait()
    await house.wait(5)
    assert house.titles(ALEX) == ["Everything went missing at once"]
    await house.press(ALEX)
    assert house.titles(SAM)[-1] == "Everything went missing at once: somebody is on it"
    # A late press is answered beside the alert, not in its place.
    house.hass.bus.async_fire(EVENT, {"action": house.buttons(SAM)[SEEN]})
    await house.hass.async_block_till_done()
    assert house.titles(SAM)[-1] == "Everything went missing at once: already handled"
    assert house.sent[SAM][-1]["data"]["tag"] == "off_duty_cause_everything_all_button"
    assert house.titles(ALEX) == ["Everything went missing at once"]


# ---------------------------------------------------------------------- the panel and the action


async def _call(client: Any, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": "off_duty/seen", **data})
    return await client.receive_json()


async def test_from_the_panel(house: House, hass_ws_client: Any) -> None:
    await _alert(house, "value_wrong")
    await house.set("sensor.leak", "unavailable", 5)
    client, dev = await hass_ws_client(house.hass), house.ids["leak"]
    house.clear()
    # Only what the row showed.
    assert (await _call(client, device_id=dev, alerts=["value_wrong"]))["success"]
    await house.hass.async_block_till_done()
    assert list(house.state("leak").seen) == ["value_wrong"]
    # Where it was pressed is not known: every place is told, and once.
    assert [house.titles(place) for place in house.sent] == [["Leak: somebody is on it"]] * 3
    assert (await _call(client, device_id=dev, alerts=["value_wrong"]))["success"]
    await house.hass.async_block_till_done()
    assert len(house.sent[ALEX]) == 1
    assert (await _call(client, device_id=dev))["success"]
    assert sorted(house.state("leak").seen) == ["missing", "value_wrong"]

    assert (await _call(client, device_id="x"))["error"]["code"] == "not_found"
    assert (await _call(client))["error"]["code"] == "not_found"
    for wrong in ([], ["maintenance"], ["missing"] * 11, "missing"):
        assert (await _call(client, device_id=dev, alerts=wrong))["error"]["code"] == "invalid_format"
    assert (await _call(client, device_id=dev, cause="x"))["error"]["code"] == "invalid_format"


async def test_a_cause_from_the_panel_and_a_reader(house: House, hass_ws_client: Any) -> None:
    await _hub(house, "freezer", "leak")
    client = await hass_ws_client(house.hass)
    assert (await _call(client, cause="hub_nowhere"))["success"] and house.group.seen_at is None
    assert (await _call(client, cause=house.group.cause.key))["success"]
    seen = for_reader(house.manager.snapshot())
    # That somebody is on it, and since when. Who is nowhere: Off Duty does not keep it.
    assert seen["causes"][0]["seen"] == house.group.seen_at.isoformat()
    assert [device["seen"] for device in seen["devices"]] == [{}, {}, {}]
    download = await async_get_config_entry_diagnostics(house.hass, house.od)
    assert download["causes"][0]["seen_at"]


async def test_the_action(house: House, hass_admin_user: Any) -> None:
    await _missing(house, admins_control=True)
    data = {"device_id": [house.ids["freezer"]]}
    user = await house.hass.auth.async_create_user("Sim Person", group_ids=[GROUP_ID_USER])
    with pytest.raises(ServiceValidationError):
        await house.hass.services.async_call(DOMAIN, "seen", data, blocking=True, context=Context(user_id=user.id))
    assert house.state("freezer").seen == {}
    await house.hass.services.async_call(
        DOMAIN, "seen", data, blocking=True, context=Context(user_id=hass_admin_user.id)
    )
    await house.hass.async_block_till_done()
    assert list(house.state("freezer").seen) == ["missing"]
    # Nobody is named: not in the log, the store or the messages.
    kept = str(house.manager._data()) + str(house.sent)
    assert hass_admin_user.id not in kept and hass_admin_user.name not in kept
    with pytest.raises(ServiceValidationError):
        await house.hass.services.async_call(DOMAIN, "seen", {"device_id": ["x"]}, blocking=True)


async def test_the_action_for_a_device_that_shares_an_alert(house: House) -> None:
    await _hub(house, "freezer", "leak")
    await house.hass.services.async_call(DOMAIN, "seen", {"device_id": [house.ids["leak"]]}, blocking=True)
    assert house.group.seen_at and house.state("leak").seen == {}


async def test_nothing_is_open(house: House) -> None:
    await house.start({"freezer": MUST})
    await house.hass.services.async_call(DOMAIN, "seen", {"device_id": [house.ids["freezer"]]}, blocking=True)
    assert house.state("freezer").seen == {} and house.log == [] and house.sent[ALEX] == []


# ---------------------------------------------------------------------- a reload, a restart, undo


async def test_it_outlives_a_reload_and_a_restart(house: House) -> None:
    await _missing(house)
    await house.press(ALEX)
    since = dict(house.state("freezer").seen)
    house.clear()
    await house.hass.config_entries.async_reload(house.od.entry_id)
    await house.wait()
    assert house.state("freezer").seen == since

    await house.hass.config_entries.async_unload(house.od.entry_id)
    house.hass.set_state(CoreState.starting)
    await house.hass.config_entries.async_setup(house.od.entry_id)
    await house.hass.async_block_till_done()
    house.hass.set_state(CoreState.running)
    house.hass.bus.async_fire("homeassistant_started")
    await house.hass.async_block_till_done()
    assert house.state("freezer").seen == since
    await house.hours(10)
    assert house.sent[ALEX] == []
    await house.hours(14)
    assert house.titles(ALEX) == ["Freezer is missing"]


async def test_a_shared_alert_outlives_a_reload(house: House) -> None:
    await _hub(house, "freezer", "leak")
    await house.press(ALEX)
    at, devices = house.group.seen_at, list(house.group.seen_for)
    await house.hass.config_entries.async_reload(house.od.entry_id)
    await house.wait()
    assert (house.group.seen_at, house.group.seen_for) == (at, devices)
    assert sorted(devices) == sorted([house.ids["freezer"], house.ids["leak"]])


async def test_undo_keeps_it(house: House, hass_ws_client: Any) -> None:
    await _missing(house)
    await house.press(ALEX)
    since = dict(house.state("freezer").seen)
    client = await hass_ws_client(house.hass)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": house.ids["freezer"]})
    key = (await client.receive_json())["result"]["undo"]
    await house.hass.async_block_till_done()
    house.clear()
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": key})
    assert (await client.receive_json())["success"]
    await house.hass.async_block_till_done()
    await house.hours(2)
    assert house.state("freezer").seen == since and house.sent[ALEX] == []


@pytest.mark.parametrize(
    "saved",
    [None, 5, [], {"missing": None}, {"missing": 7}, {"missing": "soon"}, {"nonsense": "2026-01-01T00:00:00+00:00"}],
)
def test_a_store_with_nonsense(saved: Any) -> None:
    state = DeviceState("x", "X", MUST)
    state.restore({"rule": MUST, "missing": True, "seen": saved}, True)
    assert state.seen == {}
    group = {"kind": "hub", "id": "h", "name": "Hub", "members": [], "seen": saved}
    assert Group.restored(group).seen_at is None


def test_only_open_alerts_are_restored_and_never_from_the_future() -> None:
    late = "2999-01-01T00:00:00+00:00"
    state = DeviceState("x", "X", MUST)
    state.restore({"rule": MUST, "missing": True, "seen": dict.fromkeys(SEEN_KINDS, late)}, True)
    assert list(state.seen) == ["missing"] and state.seen["missing"].year < 2999
    # One whose alert is the one of a cause has none of its own.
    state = DeviceState("x", "X", MUST)
    state.restore({"rule": MUST, "missing": True, "cause": "hub_h", "seen": {"missing": late}}, True)
    assert state.seen == {}
    # A store without it is one from before.
    assert "seen" not in state.saved()
