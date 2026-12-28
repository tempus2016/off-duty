"""The internet is down, or the device is: cloud devices share one alert while the sensor for the internet is off."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.causes import Group
from custom_components.off_duty.const import DOMAIN, EVENT_MISSING
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.internet import needs_internet

from .conftest import FAKE, evaluate
from .test_disturb import CAN_WAIT, WAITED
from .test_power import TITLE as POWER_CUT
from .test_power import Cut
from .test_seen import ALEX, CLOUD, HUB, MUST

NET = "binary_sensor.internet"
CLASS = {"device_class": "connectivity"}
DOWN, BACK = "The internet is down", "The internet is back"
HOME = {"freezer": MUST, "leak": MUST}
AWAY = {"doorbell": MUST, "pump": MUST}


class Net(Cut):
    """The house, with a sensor that says whether the internet is there."""

    cloud = ("doorbell", "pump", "camera", "alarm")
    # What the sensor says at each pass, as one that is polled does. None: it only says when something changes.
    says: str | None = None

    def net(self, state: str) -> None:
        self.hass.states.async_set(NET, state, CLASS)

    async def begin(self, rules: dict[str, dict[str, Any]], at: str = "12:00", **options: Any) -> None:
        await super().begin(rules, at, **{"internet_entity": NET, "do_not_disturb": False, **options})
        self.net("on")
        self.clear()

    async def passes(self, minutes: float) -> None:
        for _ in range(round(minutes * 4)):
            self.clock.tick(15)
            if self.says:
                self.net(self.says)
            await evaluate(self.hass, self.od)

    async def gone(self, *keys: str) -> None:
        for key in keys:
            self.hass.states.async_set(f"sensor.{key}", "unavailable")
        await self.wait()

    @property
    def causes(self) -> list[str]:
        return [reason for action, reason in self.log if action == "cause"]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]) -> Net:
    house = Net(hass, freezer)
    house.storage = hass_storage
    return house


@pytest.fixture(autouse=True)
def first_boot() -> Iterator[None]:
    with patch("custom_components.off_duty.power.boot_id", lambda: "one"):
        yield


# ---------------------------------------------------------------------- one alert


async def test_cloud_devices_share_one_alert_and_the_freezer_does_not(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    fired = async_capture_events(house.hass, EVENT_MISSING)
    await house.gone("doorbell")
    house.net("off")
    await house.passes(3)
    await house.gone("pump", "freezer")
    await house.passes(2.5)
    # More than two minutes apart, and still one: the sensor says why.
    assert house.titles(ALEX) == [DOWN]
    assert house.sent[ALEX][0]["message"] == (
        "Devices that must stay on and are missing: 2 (Doorbell, Pump). One alert for all of them."
    )
    await house.passes(3)
    assert house.titles(ALEX) == [DOWN, "Freezer is missing"]
    assert house.issues == ["cause_internet_down", f"missing_{house.ids['freezer']}"]
    assert house.causes == ["The internet is down. Devices that must stay on and are missing with it: 2"]
    causes = {event.data["name"]: event.data["cause"] for event in fired}
    shared = {"kind": "internet", "name": ""}
    assert causes == {"Doorbell": shared, "Pump": shared, "Freezer": None}


async def test_one_device_is_enough(house: Net) -> None:
    await house.begin({**HOME, "doorbell": MUST})
    house.net("off")
    await house.gone("doorbell")
    await house.passes(5)
    assert house.titles(ALEX) == [DOWN]


async def test_the_internet_explains_more_than_the_hub_of_a_cloud_device(house: Net) -> None:
    await house.begin({**HOME, **AWAY}, hub=True)
    house.net("off")
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.gone(*HOME, *AWAY)
    await house.passes(6)
    # The devices at home are looked at alone: their hub is their cause.
    assert sorted(house.titles(ALEX)) == ["Hub is unavailable", DOWN]
    assert {key: house.state(key).cause for key in (*HOME, *AWAY)} == {
        **dict.fromkeys(HOME, house.state("freezer").cause),
        **dict.fromkeys(AWAY, "internet_down"),
    }
    assert house.state("freezer").cause.startswith("hub_")


async def test_everything_at_once_is_about_the_devices_at_home(house: Net) -> None:
    rules = {**HOME, "lamp": MUST, **AWAY}
    await house.begin(rules)
    house.net("off")
    await house.gone(*rules)
    await house.passes(6)
    assert sorted(house.titles(ALEX)) == ["Everything went missing at once", DOWN]
    everything = next(call for call in house.sent[ALEX] if call["title"] != DOWN)
    assert "3 (Freezer, Lamp, Leak)" in everything["message"]


# ---------------------------------------------------------------------- the wait


async def _seconds(house: Net) -> float:
    """How long after a device went the first message comes."""
    began = dt_util.utcnow()
    while not house.sent[ALEX]:
        await house.passes(0.25)
        assert dt_util.utcnow() - began < timedelta(minutes=10)
    return (dt_util.utcnow() - began).total_seconds()


async def test_the_alert_waits_for_the_sensor_but_never_more_than_a_minute(house: Net) -> None:
    await house.begin({**HOME, "doorbell": MUST})
    await house.gone("doorbell")
    assert await _seconds(house) == 360
    assert house.titles(ALEX) == ["Doorbell is missing"]


async def test_a_sensor_that_follows_in_that_minute_is_the_cause(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    await house.gone("doorbell", "pump")
    await house.passes(5.5)
    assert house.sent[ALEX] == [] and not house.state("doorbell").missing
    house.net("off")
    await house.passes(0.25)
    assert house.titles(ALEX) == [DOWN]


async def test_no_wait_when_the_sensor_has_looked_since(house: Net) -> None:
    await house.begin({**HOME, "doorbell": MUST})
    await house.passes(1)
    house.says = "on"
    await house.gone("doorbell")
    assert await _seconds(house) == 300


@pytest.mark.parametrize("state", ["unavailable", "unknown", None])
async def test_a_sensor_that_says_nothing_changes_nothing(house: Net, state: str | None) -> None:
    await house.begin({**HOME, "doorbell": MUST})
    if state:
        house.net(state)
    else:
        house.hass.states.async_remove(NET)
    await house.gone("doorbell")
    assert await _seconds(house) == 300
    assert house.titles(ALEX) == ["Doorbell is missing"] and house.manager.causes == {}


@pytest.mark.parametrize("says", ["on", "off"])
async def test_a_device_at_home_never_waits(house: Net, says: str) -> None:
    await house.begin({**HOME, **AWAY})
    house.net(says)
    await house.gone("freezer")
    assert await _seconds(house) == 300
    assert house.titles(ALEX) == ["Freezer is missing"]


@pytest.mark.parametrize("options", [{"internet_entity": ""}, {"group_alerts": False}])
async def test_without_the_setting_all_is_as_before(house: Net, options: dict[str, Any]) -> None:
    await house.begin({**HOME, "doorbell": MUST}, **options)
    house.net("off" if "group_alerts" in options else "on")
    await house.gone("doorbell")
    assert await _seconds(house) == 300
    assert house.titles(ALEX) == ["Doorbell is missing"]


async def test_a_device_whose_alert_was_out_before_keeps_it(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    await house.gone("doorbell")
    await house.passes(7)
    house.net("off")
    await house.gone("pump")
    await house.passes(6)
    assert house.titles(ALEX) == ["Doorbell is missing", DOWN]
    assert "1 (Pump)" in house.sent[ALEX][1]["message"]


# ---------------------------------------------------------------------- when it is over


async def test_a_device_that_does_not_follow_gets_its_own_alert(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    house.clear()
    house.net("on")
    await house.back("pump")
    await house.passes(4)
    assert house.sent[ALEX] == []
    await house.passes(2)
    assert house.titles(ALEX) == [BACK, "Doorbell is missing"]
    assert house.sent[ALEX][0]["message"] == (
        "Back: 1. Still missing: 1 (Doorbell). Each of these gets its own alert now."
    )
    assert house.issues == [f"missing_{house.ids['doorbell']}"] and house.manager.causes == {}


async def test_all_of_them_follow(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    house.clear()
    house.net("on")
    await house.passes(1)
    await house.back(*AWAY)
    assert house.titles(ALEX) == [BACK] and house.issues == []


async def test_one_device_that_is_back_does_not_end_it_while_the_sensor_is_off(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    house.clear()
    await house.back("pump")
    await house.passes(20)
    assert house.sent[ALEX] == [] and house.group.over_at is None
    await house.back("doorbell")
    assert house.titles(ALEX) == ["Back online: Doorbell, Pump"]
    assert house.sent[ALEX][0]["message"] == "The sensor for the internet still says that it is down."


async def test_named_devices_follow_the_internet_that_is_just_back(house: Net) -> None:
    """The second was named in the alert, and its own five minutes are over a moment after the internet is back."""
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone("doorbell")
    await house.passes(2)
    await house.gone("pump")
    await house.passes(4)
    assert house.titles(ALEX) == [DOWN]
    house.net("on")
    await house.passes(3)
    assert house.titles(ALEX) == [DOWN] and house.state("pump").missing
    await house.passes(3)
    assert house.titles(ALEX) == [DOWN, BACK, "Doorbell is missing", "Pump is missing"]


@pytest.mark.parametrize("silent", ["unavailable", None])
async def test_a_sensor_that_falls_silent_leaves_the_alert_open(house: Net, silent: str | None) -> None:
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    house.clear()
    if silent:
        house.net(silent)
    else:
        house.hass.states.async_remove(NET)
    await house.passes(20)
    assert house.sent[ALEX] == [] and house.issues == ["cause_internet_down"]
    # Then a device that is back is what says so.
    await house.back("pump")
    await house.passes(6)
    assert house.titles(ALEX) == [BACK, "Doorbell is missing"]


async def test_clearing_the_setting_gives_each_device_its_own_alert(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    house.clear()
    await house.options(internet_entity="")
    assert sorted(house.titles(ALEX)) == ["Doorbell is missing", "Pump is missing"]
    assert house.issues == sorted(f"missing_{house.ids[key]}" for key in AWAY)


async def test_a_restart_keeps_the_alert(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    house.clear()
    await house.restart()
    await house.passes(10)
    assert house.sent[ALEX] == [] and house.group.cause.key == "internet_down"
    assert Group.restored(house.group.saved()) == house.group
    assert Group.restored({**house.group.saved(), "kind": "aliens"}) is None


async def test_repeats_and_i_am_on_it(house: Net) -> None:
    await house.begin({**HOME, **AWAY}, notify_repeat=1)
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    await house.wait(61)
    assert house.titles(ALEX) == [DOWN, DOWN]
    await house.press(ALEX)
    assert "The internet is down" in house.titles("notify.mail")[-1]
    house.clear()
    await house.wait(120)
    assert house.sent[ALEX] == []


# ---------------------------------------------------------------------- Do not disturb and a power cut


async def test_do_not_disturb_does_not_hold_it_back(house: Net) -> None:
    await house.begin({**HOME, **AWAY}, at="23:00", do_not_disturb=True)
    house.net("off")
    await house.gone(*AWAY)
    await house.passes(6)
    assert house.titles(ALEX) == [DOWN]


async def test_devices_that_can_wait_are_told_in_the_morning(house: Net) -> None:
    await house.begin({"freezer": CAN_WAIT, "alarm": CAN_WAIT, "camera": CAN_WAIT}, at="23:00", do_not_disturb=True)
    house.net("off")
    await house.gone("freezer", "alarm", "camera")
    await house.passes(6)
    assert house.sent[ALEX] == []
    call = await house.morning()
    assert call["title"] == WAITED
    assert sorted(call["message"].split("\n")) == ["Freezer is missing", DOWN]


async def test_what_was_solved_in_the_night_has_the_right_name(house: Net) -> None:
    await house.begin({"alarm": CAN_WAIT}, at="20:00", do_not_disturb=True)
    house.net("off")
    await house.gone("alarm")
    await house.passes(6)
    assert house.titles(ALEX) == [DOWN]
    await house.at("23:00")
    house.net("on")
    await house.back("alarm")
    assert (await house.morning())["message"] == BACK


async def test_the_report_after_a_power_cut_says_it_and_is_not_repeated(house: Net) -> None:
    await house.begin({**HOME, **AWAY})
    await house.passes(5)
    await house.down()
    house.net("off")
    await house.up(*AWAY, "leak")
    await house.passes(10)
    assert house.titles(ALEX) == [POWER_CUT]
    assert house.text().split("\n")[2:] == [
        "Devices that are there: 1 of 4.",
        "The internet is down",
        "Not back yet: Doorbell, Leak, Pump.",
    ]
    assert house.issues == ["cause_internet_down", f"missing_{house.ids['leak']}"]
    house.clear()
    house.net("on")
    await house.back(*AWAY)
    assert house.titles(ALEX) == [BACK]


# ---------------------------------------------------------------------- the setting


def _sensor(hass: HomeAssistant, name: str, platform: str = "ping", kind: str | None = "connectivity", **more: Any):
    entity = er.async_get(hass).async_get_or_create(
        "binary_sensor", platform, name, suggested_object_id=name, original_device_class=kind, **more
    )
    hass.states.async_set(entity.entity_id, "on", {"device_class": kind} if kind else {})
    return entity.entity_id


async def test_what_can_be_chosen(hass: HomeAssistant, house: Net, hass_ws_client: Any) -> None:
    plug = {"rule": "plug_off", "entity": "switch.some_plug"}
    await house.begin({**HOME, "tv": plug, "doorbell": MUST}, at="", internet_entity="")
    client = await hass_ws_client(hass)

    async def save(entity_id: str) -> str:
        message = {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "internet_entity": entity_id}
        await client.send_json_auto_id(message)
        answer = await client.receive_json()
        await hass.async_block_till_done()
        return "" if answer["success"] else answer["error"]["code"]

    def of(key: str, domain: str = FAKE) -> Any:
        return next(e for e in hass.config_entries.async_entries(domain) if e.title == key)

    good = _sensor(hass, "ping")
    assert await save(good) == "" and house.od.options["internet_entity"] == good
    # A helper has no class, and one at a device that must stay on is never unloaded.
    assert await save(_sensor(hass, "helper", "template", None)) == ""
    assert await save(_sensor(hass, "wan", FAKE, config_entry=of("freezer"))) == ""
    assert await save("binary_sensor.nowhere") == "internet_gone"
    assert await save(_sensor(hass, "door", "zha", "door")) == "internet_kind"
    assert await save(_sensor(hass, "own", DOMAIN)) == "internet_kind"
    assert await save(_sensor(hass, "tv_online", FAKE, config_entry=of("tv"))) == "internet_unloads"
    assert await save(_sensor(hass, "uptime", CLOUD, config_entry=of("doorbell", CLOUD))) == "internet_cloud"
    assert await save("sensor.freezer") == "invalid_format"
    assert house.od.options["internet_entity"] == "binary_sensor.wan"
    # The other settings can be saved while the sensor is gone.
    er.async_get(hass).async_remove("binary_sensor.wan")
    hass.states.async_remove("binary_sensor.wan")
    assert await save("binary_sensor.wan") == "" and house.manager.snapshot()["internet"]["up"] is None
    assert await save("") == "" and house.od.options["internet_entity"] == ""


async def test_the_integration_of_the_sensor_stays_loaded(hass: HomeAssistant, house: Net) -> None:
    """The rule of its device can be made after the setting."""
    tv = {"rule": "plug_off", "entity": "switch.some_plug"}
    hass.states.async_set("switch.some_plug", "on")
    await house.begin({**HOME, "tv": tv, "radio": tv}, internet_entity="")
    entry = next(e for e in hass.config_entries.async_entries(FAKE) if e.title == "tv")
    await house.options(internet_entity=_sensor(hass, "tv_online", FAKE, config_entry=entry))
    await house.set("switch.some_plug", "off", 5)
    assert house.state("tv").off_duty and house.state("radio").off_duty
    assert entry.state.value == "loaded" and "marked only" in house.state("tv").note
    assert next(e for e in hass.config_entries.async_entries(FAKE) if e.title == "radio").state.value == "not_loaded"


async def test_a_rename_is_followed(hass: HomeAssistant, house: Net) -> None:
    await house.begin({**HOME, **AWAY}, internet_entity="")
    old = _sensor(hass, "ping")
    await house.options(internet_entity=old)
    hass.states.async_set(old, "off", CLASS)
    await house.gone(*AWAY)
    await house.passes(6)
    er.async_get(hass).async_update_entity(old, new_entity_id="binary_sensor.wan")
    hass.states.async_remove(old)
    hass.states.async_set("binary_sensor.wan", "off", CLASS)
    await hass.async_block_till_done()
    # At once in memory, a moment later in the options.
    assert house.manager.internet == "binary_sensor.wan" and house.manager.internet_up is False
    house.clock.tick(3)
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    assert house.od.options["internet_entity"] == "binary_sensor.wan"
    await house.passes(6)
    assert house.titles(ALEX) == [DOWN] and house.group.cause.key == "internet_down"


async def test_what_leaves_the_house(hass: HomeAssistant, house: Net, hass_ws_client: Any) -> None:
    await house.begin({**HOME, **AWAY}, at="")
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/export"})
    file = (await client.receive_json())["result"]
    assert "internet_entity" not in file["settings"] and NET not in str(file)
    shown = house.manager.snapshot()
    assert shown["internet"] == {"entity": NET, "up": True}
    assert "internet" not in for_reader(shown)
    found = await async_get_config_entry_diagnostics(hass, house.od)
    assert "internet_entity" in str(found) and NET not in str(found)


async def test_which_devices_need_it(hass: HomeAssistant, house: Net) -> None:
    await house.begin({**HOME, **AWAY}, hub=True)
    assert [needs_internet(hass, house.ids[key]) for key in (*HOME, *AWAY)] == [False, False, True, True]
    hub = dr.async_get(hass).async_get_devices(identifiers={(HUB, "hub")})[0]
    assert not needs_internet(hass, hub.id) and not needs_internet(hass, "nobody")
