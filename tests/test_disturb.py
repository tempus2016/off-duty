"""Do not disturb: what can wait comes after the hours in one message, and what cannot is sent at once."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er

from custom_components.off_duty.alerts import AGAIN, ANEW, NEW, ON_IT, OVER, SEEN_KINDS
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.disturb import window
from custom_components.off_duty.websocket import RULE_SCHEMA, SETTINGS

from .conftest import FAKE
from .test_seen import ALEX, MUST, PLUG, SAM, House

NIGHT = {"do_not_disturb": True, "do_not_disturb_from": "22:30", "do_not_disturb_to": "07:00"}
CAN_WAIT = {**MUST, "can_wait": True}
WAITED = "Off Duty: what waited until now"
TEMP = "sensor.temperature"


class Night(House):
    """The house, with a clock at home that shows UTC, and Do not disturb from 22:30 to 07:00."""

    async def begin(
        self, rules: dict[str, dict[str, Any]], at: str = "20:00", hub: bool = False, **options: Any
    ) -> None:
        await self.hass.config.async_set_time_zone("UTC")
        if at:
            self.clock.move_to(f"2026-12-01T{at}:00.5+00:00")
        await self.start(rules, hub, **{**NIGHT, "notify_repeat": 0, **options})

    async def at(self, clock: str) -> None:
        """The next time it is so late."""
        now = datetime.now(UTC)
        hour, minute = (int(part) for part in clock.split(":"))
        then = now.replace(hour=hour, minute=minute, second=1)
        self.clock.move_to(then if then > now else then + timedelta(days=1))
        await self.wait()

    async def morning(self) -> dict[str, Any] | None:
        """What Alex gets when the hours are over: one message, or None."""
        self.clear()
        await self.at("06:59")
        assert self.sent[ALEX] == []
        await self.at("07:00")
        await self.wait(1)
        assert len(self.sent[ALEX]) < 2 and self.titles(ALEX) == self.titles(SAM)
        return self.sent[ALEX][0] if self.sent[ALEX] else None

    async def options(self, **new: Any) -> None:
        self.hass.config_entries.async_update_entry(self.od, options={**self.od.options, **new})
        await self.hass.async_block_till_done()
        await self.wait()

    async def restart(self) -> None:
        await self.hass.config_entries.async_unload(self.od.entry_id)
        self.hass.set_state(CoreState.starting)
        await self.hass.config_entries.async_setup(self.od.entry_id)
        await self.hass.async_block_till_done()
        self.hass.set_state(CoreState.running)
        self.hass.bus.async_fire("homeassistant_started")
        await self.hass.async_block_till_done()

    def battery(self, key: str) -> None:
        er.async_get(self.hass).async_get_or_create(
            "sensor",
            FAKE,
            f"{key}_battery",
            suggested_object_id=f"{key}_battery",
            config_entry=next(e for e in self.hass.config_entries.async_entries(FAKE) if e.title == key),
            device_id=self.ids[key],
            original_device_class="battery",
            unit_of_measurement="%",
        )

    @property
    def held(self) -> dict[str, dict[str, str]]:
        return {key: dict(self.state(key).held) for key in self.ids if self.state(key).held}

    @property
    def waits(self) -> list[str]:
        return [reason for action, reason in self.log if action == "held_back"]


@pytest.fixture
def night(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Night:
    return Night(hass, freezer)


# ---------------------------------------------------------------------- the hours


def _hours(start: str, end: str, now: str, on: bool = True) -> tuple[str, str] | None:
    options = {"do_not_disturb": on, "do_not_disturb_from": start, "do_not_disturb_to": end}
    found = window(options, datetime.fromisoformat(now).replace(tzinfo=UTC))
    return found and (found.began.strftime("%d %H:%M"), found.ends.strftime("%d %H:%M"))


async def test_the_hours_are_the_clock_at_home(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("UTC")
    over_midnight = ("01 22:30", "02 07:00")
    assert _hours("22:30", "07:00", "2026-12-01T22:29:59") is None
    assert _hours("22:30", "07:00", "2026-12-01T22:30:00") == over_midnight
    assert _hours("22:30", "07:00", "2026-12-02T00:00:00") == over_midnight
    assert _hours("22:30", "07:00", "2026-12-02T06:59:59") == over_midnight
    assert _hours("22:30", "07:00", "2026-12-02T07:00:00") is None
    assert _hours("22:30", "07:00", "2026-12-02T00:00:00", on=False) is None
    # In one day, up to midnight and from it.
    assert _hours("13:00", "15:00", "2026-12-01T14:00:00") == ("01 13:00", "01 15:00")
    assert _hours("13:00", "15:00", "2026-12-01T15:00:00") is None
    assert _hours("22:00", "00:00", "2026-12-01T23:59:59") == ("01 22:00", "02 00:00")
    assert _hours("22:00", "00:00", "2026-12-02T00:00:00") is None
    assert _hours("00:00", "06:00", "2026-12-02T00:00:00") == ("02 00:00", "02 06:00")
    # The same time twice holds nothing back, whenever it is.
    for hour in range(24):
        assert _hours("07:00", "07:00", f"2026-12-01T{hour:02}:00:00") is None
    # In another part of the world.
    await hass.config.async_set_time_zone("America/New_York")
    assert _hours("22:30", "07:00", "2026-12-02T03:29:00") is None
    assert _hours("22:30", "07:00", "2026-12-02T03:30:00") == ("02 03:30", "02 12:00")


@pytest.mark.parametrize(
    ("start", "end", "day", "began", "ends"),
    [
        # Berlin: forward at 02:00 on 29 March, back at 03:00 on 25 October. The night is an hour shorter or longer.
        ("22:30", "07:00", "2026-03-29", "28 21:30", "29 05:00"),
        ("22:30", "07:00", "2026-10-25", "24 20:30", "25 06:00"),
        # 02:30 does not exist: it is the hour after it.
        ("22:30", "02:30", "2026-03-29", "28 21:30", "29 01:30"),
        ("02:30", "07:00", "2026-03-29", "29 01:30", "29 05:00"),
        # 02:30 comes twice: they begin at the first and end at the last.
        ("22:30", "02:30", "2026-10-25", "24 20:30", "25 01:30"),
        ("02:30", "07:00", "2026-10-25", "25 00:30", "25 06:00"),
    ],
)
async def test_the_nights_the_clocks_change(
    hass: HomeAssistant, start: str, end: str, day: str, began: str, ends: str
) -> None:
    await hass.config.async_set_time_zone("Europe/Berlin")
    now = datetime.fromisoformat(f"{day}T12:00:00") - timedelta(hours=17)
    seen: list[tuple[str, str] | None] = []
    for _ in range(17 * 60 + 1):
        found = _hours(start, end, now.isoformat())
        if not seen or seen[-1] != found:
            seen.append(found)
        now += timedelta(minutes=1)
    # Once, without a gap.
    assert [found for found in seen if found] == [(began, ends)]


async def test_a_night_with_a_clock_change(hass: HomeAssistant, night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}})
    night.battery("leak")
    await hass.config.async_set_time_zone("Europe/Berlin")
    night.clock.move_to("2026-10-24T22:00:00+00:00")
    await night.set("sensor.leak_battery", "5")
    assert night.waits == ["Do not disturb until 07:00"]
    # 06:59 in winter time.
    night.clock.move_to("2026-10-25T05:59:00+00:00")
    await night.wait()
    assert night.sent[ALEX] == []
    await night.wait(1)
    assert night.titles(ALEX) == ["Leak has a low battery"]


# ---------------------------------------------------------------------- what never waits


async def test_a_device_that_must_stay_on_gets_through(night: Night) -> None:
    await night.begin({"freezer": MUST})
    await night.at("23:00")
    await night.set("sensor.freezer", "unavailable", 5)
    assert night.titles(ALEX) == night.titles(SAM) == ["Freezer is missing"]
    assert night.held == {} and night.waits == []
    # Whoever was woken by it hears at once that it is back.
    await night.set("sensor.freezer", "4")
    assert night.titles(ALEX)[1:] == ["Freezer is back online"]
    assert await night.morning() is None


async def test_a_switch_that_is_off_and_a_value_that_is_wrong_or_stuck_get_through(night: Night) -> None:
    rule = {"value_entity": TEMP, "value_above": 10, "value_minutes": 1, "stuck_entity": "sensor.hum", "stuck_hours": 1}
    night.hass.states.async_set(PLUG, "on")
    night.hass.states.async_set(TEMP, "4")
    night.hass.states.async_set("sensor.hum", "50")
    await night.begin({"freezer": {**MUST, "entity": PLUG, **rule}}, at="22:31")
    await night.set(PLUG, "off", 5)
    await night.set(TEMP, "20", 1)
    await night.wait(60)
    assert night.titles(ALEX) == [
        "Freezer is switched off",
        "Freezer: a value is wrong",
        "Freezer: a value is stuck",
    ]
    night.clear()
    night.hass.states.async_set(PLUG, "on")
    night.hass.states.async_set(TEMP, "4")
    await night.set("sensor.hum", "51")
    assert sorted(night.titles(ALEX)) == [
        "Freezer is on again",
        "Freezer: the value changes again",
        "Freezer: the value is fine again",
    ]
    assert night.waits == []


async def test_nothing_waits_when_it_is_off_or_outside_the_hours(night: Night) -> None:
    await night.begin({"leak": {**CAN_WAIT, "battery_below": 15}}, do_not_disturb=False)
    night.battery("leak")
    await night.at("23:00")
    await night.set("sensor.leak_battery", "5")
    assert night.titles(ALEX) == ["Leak has a low battery"]
    await night.options(do_not_disturb=True)
    await night.at("12:00")
    night.hass.states.async_set("sensor.leak_battery", "unavailable")
    await night.set("sensor.leak", "unavailable", 5)
    assert night.titles(ALEX)[1:] == ["Leak is missing"] and night.held == {}


# ---------------------------------------------------------------------- what waits


async def test_a_warning_waits_and_goes_as_ever_when_it_is_alone(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}})
    night.battery("leak")
    await night.at("23:00")
    events: list[Any] = []
    night.hass.bus.async_listen("off_duty_battery_low", events.append)
    await night.set("sensor.leak_battery", "5")
    assert night.sent[ALEX] == [] and night.held == {"leak": {"battery_low": NEW}}
    # Everything but the message is there at once.
    assert night.issues == [f"battery_low_{night.ids['leak']}"] and len(events) == 1
    assert night.state("leak").battery_low and night.manager.snapshot()["devices"][0]["battery_low"]
    assert [action for action, _ in night.log][-2:] == ["battery_low", "held_back"]
    await night.hours(3)
    assert night.waits == ["Do not disturb until 07:00"]
    got = await night.morning()
    assert (got["title"], got["message"]) == ("Leak has a low battery", "Its battery is at 5%.")
    assert [button["title"] for button in got["data"]["actions"]] == ["I am on it"]
    # Told: from here on it is an alert like any other.
    night.clear()
    await night.set("sensor.leak_battery", "90")
    assert night.titles(ALEX) == ["Leak: battery is fine again"]


async def test_what_solved_itself_is_left_out(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}})
    night.battery("leak")
    await night.at("23:00")
    await night.set("sensor.leak_battery", "5")
    await night.set("sensor.leak_battery", "90")
    assert night.held == {}
    assert await night.morning() is None


async def test_one_message_for_all_of_it(night: Night) -> None:
    await night.begin(
        {"leak": {**MUST, "battery_below": 15}, "smoke": {**MUST, "quiet_hours": 6}, "door": MUST, "lamp": CAN_WAIT}
    )
    night.battery("leak")
    night.battery("smoke")
    await night.set("sensor.door", "unavailable", 5)
    assert night.titles(ALEX) == ["Door is missing"]
    await night.at("22:35")
    # Told before the hours: that it is back can wait.
    await night.set("sensor.door", "1")
    assert night.held == {"door": {"missing": OVER}}
    await night.set("sensor.leak_battery", "5")
    await night.set("sensor.lamp", "unavailable", 5)
    await night.at("04:00")
    assert night.held == {
        "door": {"missing": OVER},
        "leak": {"battery_low": NEW},
        "smoke": {"quiet": NEW},
        "lamp": {"missing": NEW},
    }
    got = await night.morning()
    assert got["title"] == WAITED and got["data"]["tag"] == "off_duty_waited" and "actions" not in got["data"]
    # What is wrong comes first.
    assert got["message"].split("\n") == [
        "Leak has a low battery",
        "Smoke has gone quiet",
        "Lamp is missing",
        "Door is back online",
    ]
    # They count as told.
    night.clear()
    await night.set("sensor.lamp", "1")
    assert night.titles(ALEX) == ["Lamp is back online"]


async def test_a_device_that_did_not_come_back_waits(night: Night) -> None:
    night.hass.states.async_set("switch.tv_plug", "off")
    await night.begin({"tv": {"rule": "plug_off", "entity": "switch.tv_plug", "boot_delay": 0}}, at="23:00")
    night.hass.data[f"{FAKE}_fail"] = True
    await night.set("switch.tv_plug", "on", 11)
    assert night.state("tv").not_back and night.sent[ALEX] == []
    assert (await night.morning())["title"] == "Tv did not come back"


async def test_a_critical_alert_is_repeated_in_the_hours(night: Night) -> None:
    """Nobody may have heard the first one."""
    rule = {"value_entity": TEMP, "value_above": 10, "value_minutes": 5}
    night.hass.states.async_set(TEMP, "4")
    await night.begin({"freezer": MUST, "fridge": {**MUST, **rule}}, notify_repeat=1)
    await night.at("23:00")
    night.hass.states.async_set("sensor.freezer", "unavailable")
    await night.set(TEMP, "20", 5)
    assert sorted(night.titles(ALEX)) == ["Freezer is missing", "Fridge: a value is wrong"]
    night.clear()
    await night.hours(4)
    assert sorted(night.titles(ALEX)) == ["Freezer is missing"] * 4 + ["Fridge: a value is wrong"] * 4
    assert night.titles(ALEX) == night.titles(SAM) and night.held == {} and night.waits == []


@pytest.mark.parametrize("quiet", ["seen", "ignored"])
async def test_a_critical_alert_somebody_answered_is_not_repeated(night: Night, quiet: str) -> None:
    from homeassistant.helpers import issue_registry as ir

    await night.begin({"freezer": MUST}, at="23:00", notify_repeat=1)
    await night.set("sensor.freezer", "unavailable", 5)
    if quiet == "seen":
        await night.press(ALEX)
    else:
        ir.async_ignore_issue(night.hass, DOMAIN, f"missing_{night.ids['freezer']}", True)
    night.clear()
    await night.hours(4)
    assert night.sent[ALEX] == night.sent[SAM] == [] and night.held == {}


async def test_what_can_wait_is_not_repeated_in_the_hours(night: Night) -> None:
    await night.begin({"lamp": CAN_WAIT, "leak": {**MUST, "battery_below": 15}}, notify_repeat=1)
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    await night.set("sensor.lamp", "unavailable", 5)
    assert night.titles(ALEX) == ["Leak has a low battery", "Lamp is missing"]
    await night.at("23:00")
    night.clear()
    await night.hours(4)
    # A battery is told again after a day, whatever the hours are.
    assert night.sent[ALEX] == [] and night.held == {"lamp": {"missing": AGAIN}}
    assert (await night.morning())["title"] == "Lamp is missing"
    await night.hours(1)
    assert night.titles(ALEX) == ["Lamp is missing"] * 2


async def test_a_warning_is_not_repeated_in_the_hours(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}}, at="23:00", do_not_disturb=False, notify_repeat=1)
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    assert night.titles(ALEX) == ["Leak has a low battery"]
    await night.options(do_not_disturb=True)
    night.clear()
    # It is told again after a day, which is in the hours of the next night.
    await night.at("22:59")
    await night.at("23:05")
    assert night.sent[ALEX] == [] and night.held == {"leak": {"battery_low": AGAIN}}
    assert (await night.morning())["title"] == "Leak has a low battery"


@pytest.mark.parametrize("held", [AGAIN, ON_IT, NEW, "something newer"])
async def test_a_store_in_which_a_critical_alert_waits(night: Night, held: str) -> None:
    """One that can wait and was told of, whose rule was changed while Home Assistant was off, for example."""
    await night.begin({"freezer": MUST}, notify_repeat=6)
    await night.set("sensor.freezer", "unavailable", 5)
    await night.at("23:00")
    night.clear()
    night.state("freezer").held["missing"] = held
    await night.restart()
    assert night.held == ({} if held == "something newer" else {"freezer": {"missing": held}})
    await night.wait(6)
    if held in (AGAIN, NEW):
        assert night.titles(ALEX) == ["Freezer is missing"] and night.held == {}
    elif held == ON_IT:
        # An answer to an alert of the evening: that waits.
        assert night.sent[ALEX] == [] and night.held == {"freezer": {"missing": ON_IT}}
    else:
        assert night.sent[ALEX] == []


async def test_an_alert_nobody_was_told_of_is_no_repeat(night: Night) -> None:
    """It was missing before there was a place to send it to."""
    await night.begin({"freezer": MUST}, notify=[], notify_repeat=1)
    await night.set("sensor.freezer", "unavailable", 5)
    await night.at("23:00")
    await night.options(notify=[ALEX, SAM])
    assert night.titles(ALEX) == ["Freezer is missing"]


async def test_solved_and_wrong_again_in_one_night(night: Night) -> None:
    """Whoever was told in the evening always hears how it ended."""
    await night.begin({"leak": CAN_WAIT})
    await night.set("sensor.leak", "unavailable", 5)
    await night.at("23:00")
    await night.set("sensor.leak", "1")
    await night.set("sensor.leak", "unavailable", 5)
    assert night.held == {"leak": {"missing": ANEW}}
    await night.set("sensor.leak", "1")
    assert night.held == {"leak": {"missing": OVER}}
    got = await night.morning()
    assert (got["title"], got["message"]) == (WAITED, "Leak is back online")


async def test_a_critical_alert_takes_the_place_of_what_was_solved(night: Night) -> None:
    await night.begin({"freezer": MUST})
    await night.set("sensor.freezer", "unavailable", 5)
    await night.at("23:00")
    await night.set("sensor.freezer", "4")
    assert night.held == {"freezer": {"missing": OVER}}
    night.clear()
    await night.set("sensor.freezer", "unavailable", 5)
    assert night.titles(ALEX) == ["Freezer is missing"] and night.held == {}
    assert await night.morning() is None


async def test_what_looks_wrong_again_is_not_called_solved(night: Night) -> None:
    await night.begin({"freezer": MUST})
    await night.set("sensor.freezer", "unavailable", 5)
    await night.at("23:00")
    await night.set("sensor.freezer", "4")
    await night.at("06:58")
    await night.set("sensor.freezer", "unavailable")
    night.clear()
    await night.at("07:00")
    assert night.sent[ALEX] == [] and night.held == {"freezer": {"missing": OVER}}
    await night.set("sensor.freezer", "4")
    assert night.sent[ALEX][0]["message"] == "Freezer is back online"


# ---------------------------------------------------------------------- the switch


async def test_turned_on_again_by_off_duty(night: Night) -> None:
    night.hass.states.async_set(PLUG, "on")
    await night.begin({"freezer": {**MUST, "entity": PLUG, "turn_on": "always"}}, at="23:00")

    async def turn_on(call: Any) -> None:
        night.hass.states.async_set(PLUG, "on")

    night.hass.services.async_register("switch", "turn_on", turn_on)
    await night.set(PLUG, "off", 1)
    await night.wait(1)
    assert night.sent[ALEX] == [] and night.held == {"freezer": {"switched_off": OVER}}
    assert (await night.morning())["message"] == "Freezer is on again"


async def test_what_a_button_leads_to_never_waits(night: Night) -> None:
    night.hass.states.async_set(PLUG, "on")
    await night.begin({"freezer": {**MUST, "entity": PLUG}})
    await night.set(PLUG, "off", 5)
    await night.at("23:00")

    async def turn_on(call: Any) -> None:
        night.hass.states.async_set(PLUG, "on")

    night.hass.services.async_register("switch", "turn_on", turn_on)
    night.clear()
    text = night.manager.alerts.buttons.left(night.ids["freezer"], "switched_off", datetime.now(UTC))["turn_on"]
    for _ in range(2):
        night.hass.bus.async_fire("mobile_app_notification_action", {"action": text})
        await night.hass.async_block_till_done()
        await night.wait()
    # And a second press is answered as well.
    assert night.titles(ALEX) == ["Freezer is on again", "Freezer: already handled"]
    assert night.held == {}


async def test_working_on_it_is_answered(night: Night) -> None:
    await night.begin({"freezer": MUST}, at="23:00")
    await night.set("sensor.freezer", "unavailable", 5)
    await night.press(ALEX, "It is off on purpose")
    assert night.titles(SAM) == ["Freezer is missing", "Freezer is off on purpose"]
    assert await night.morning() is None


async def test_from_switched_off_to_missing(night: Night) -> None:
    """Another alert says more, and it can wait: whoever was told of the first hears when it is over."""
    night.hass.states.async_set(PLUG, "on")
    await night.begin({"lamp": {**CAN_WAIT, "entity": PLUG}})
    await night.set(PLUG, "off", 5)
    assert night.titles(ALEX) == ["Lamp is switched off"]
    await night.at("23:00")
    night.hass.states.async_set(PLUG, "unavailable")
    await night.set("sensor.lamp", "unavailable", 5)
    assert night.held == {"lamp": {"missing": ANEW}}
    night.hass.states.async_set(PLUG, "on")
    await night.set("sensor.lamp", "1")
    assert (await night.morning())["message"] == "Lamp is back online"


# ---------------------------------------------------------------------- somebody is on it


async def test_somebody_is_on_an_alert_of_this_night(night: Night) -> None:
    await night.begin({"freezer": MUST}, at="23:00", notify_repeat=1)
    await night.set("sensor.freezer", "unavailable", 5)
    await night.press(ALEX)
    assert night.titles(SAM) == ["Freezer is missing", "Freezer: somebody is on it"]
    assert night.held == {}
    # 24 hours later it is night again: it is still wrong, so it gets through.
    night.clear()
    await night.at("22:00")
    assert night.sent[ALEX] == []
    await night.at("23:06")
    await night.wait()
    assert night.titles(ALEX) == ["Freezer is missing"] and night.held == {}


async def test_somebody_was_on_one_that_can_wait(night: Night) -> None:
    await night.begin({"lamp": CAN_WAIT}, at="23:00", do_not_disturb=False, notify_repeat=0)
    await night.set("sensor.lamp", "unavailable", 5)
    await night.press(ALEX)
    await night.options(do_not_disturb=True)
    night.clear()
    await night.at("22:00")
    await night.at("23:06")
    await night.wait()
    assert night.sent[ALEX] == [] and night.held == {"lamp": {"missing": AGAIN}}
    assert (await night.morning())["title"] == "Lamp is missing"


async def test_somebody_is_on_an_alert_of_the_evening(night: Night) -> None:
    await night.begin({"freezer": MUST}, notify_repeat=1)
    await night.at("21:00")
    await night.set("sensor.freezer", "unavailable", 5)
    await night.at("22:29")
    night.clear()
    night.manager.async_seen([night.ids["freezer"]])
    await night.wait()
    assert night.titles(SAM) == ["Freezer: somebody is on it"]
    # The same in the hours, for an alert that was last told before them.
    night.state("freezer").seen.clear()
    night.clock.move_to("2026-12-01T22:31:00+00:00")
    night.clear()
    night.manager.async_seen([night.ids["freezer"]])
    await night.wait()
    assert night.sent[SAM] == [] and night.held == {"freezer": {"missing": ON_IT}}
    got = await night.morning()
    assert (got["title"], got["message"]) == (WAITED, "Freezer: somebody is on it")


async def test_somebody_is_on_it_before_anybody_was_told(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}}, at="23:00")
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    night.manager.async_seen([night.ids["leak"]])
    await night.wait()
    assert night.held == {"leak": {"battery_low": NEW}}
    assert (await night.morning())["message"].split("\n") == ["Leak has a low battery", "Leak: somebody is on it"]


# ---------------------------------------------------------------------- one cause for several devices


async def _hub(night: Night, state: str) -> None:
    for key in ("hub", *night.ids):
        night.hass.states.async_set(f"sensor.{key}", state)
    await night.wait()


async def test_a_shared_alert_gets_through_when_one_of_its_devices_cannot_wait(night: Night) -> None:
    await night.begin({"freezer": MUST, "lamp": CAN_WAIT}, at="23:00", hub=True, notify_repeat=1)
    await _hub(night, "unavailable")
    await night.wait(5)
    assert night.titles(ALEX) == ["Hub is unavailable"]
    await night.hours(2)
    assert night.titles(ALEX) == ["Hub is unavailable"] * 3 and night.group.held == ""
    # Somebody is on it: no repeats, and a day later, at night again, it is told once more.
    night.manager.async_seen_cause(night.group.cause.key)
    await night.wait()
    night.clear()
    await night.hours(2)
    await night.at("22:35")
    assert night.sent[ALEX] == []
    await night.at("01:10")
    assert night.titles(ALEX) == ["Hub is unavailable"] and night.group.held == ""


async def test_a_shared_alert_is_not_repeated_when_all_its_devices_can_wait(night: Night) -> None:
    await night.begin({"door": CAN_WAIT, "lamp": CAN_WAIT}, hub=True, notify_repeat=1)
    await _hub(night, "unavailable")
    await night.wait(5)
    await night.at("22:35")
    night.clear()
    await night.hours(3)
    assert night.sent[ALEX] == [] and night.group.held == AGAIN
    assert (await night.morning())["title"] == "Hub is unavailable"


@pytest.mark.parametrize("rule", [MUST, CAN_WAIT])
async def test_a_device_joins_while_somebody_is_on_it(night: Night, rule: dict[str, Any]) -> None:
    await night.begin({"freezer": rule, "door": CAN_WAIT, "lamp": CAN_WAIT}, hub=True)
    for key in ("hub", "door", "lamp"):
        night.hass.states.async_set(f"sensor.{key}", "unavailable")
    await night.wait()
    await night.wait(5)
    await night.at("23:00")
    night.manager.async_seen_cause(night.group.cause.key)
    await night.wait()
    night.clear()
    await night.set("sensor.freezer", "unavailable", 5)
    waits = rule == CAN_WAIT
    assert night.titles(ALEX) == ([] if waits else ["Hub is unavailable"])
    assert night.group.held == (AGAIN if waits else "")


async def test_a_shared_alert_waits_when_all_its_devices_can(night: Night) -> None:
    await night.begin({"door": CAN_WAIT, "lamp": CAN_WAIT}, at="23:00", hub=True)
    await _hub(night, "unavailable")
    await night.wait(5)
    assert night.sent[ALEX] == [] and night.group.held == NEW
    assert night.waits == ["Do not disturb until 07:00"]
    await night.hass.config_entries.async_reload(night.od.entry_id)
    await night.wait()
    assert night.group.held == NEW
    got = await night.morning()
    assert got["title"] == "Hub is unavailable" and got["data"]["actions"]


async def test_a_device_that_cannot_wait_joins(night: Night) -> None:
    await night.begin({"freezer": MUST, "door": CAN_WAIT, "lamp": CAN_WAIT}, at="23:00", hub=True)
    for key in ("hub", "door", "lamp"):
        night.hass.states.async_set(f"sensor.{key}", "unavailable")
    await night.wait()
    await night.wait(5)
    assert night.sent[ALEX] == []
    await night.set("sensor.freezer", "unavailable", 5)
    assert night.titles(ALEX) == ["Hub is unavailable"] and night.group.held == ""


async def test_a_cause_that_is_over(night: Night) -> None:
    await night.begin({"freezer": MUST, "lamp": MUST}, hub=True)
    await _hub(night, "unavailable")
    await night.wait(5)
    await night.at("23:00")
    night.clear()
    await _hub(night, "1")
    assert night.sent[ALEX] == [] and not night.manager.causes
    # Through a restart too, and it is one message.
    await night.restart()
    got = await night.morning()
    assert (got["title"], got["message"]) == (WAITED, "Hub is back online")


async def test_a_cause_that_is_over_and_comes_again(night: Night) -> None:
    await night.begin({"door": CAN_WAIT, "lamp": CAN_WAIT}, hub=True)
    await _hub(night, "unavailable")
    await night.wait(5)
    await night.at("23:00")
    await _hub(night, "1")
    await _hub(night, "unavailable")
    await night.wait(5)
    assert night.group.held == ANEW and night.manager.alerts.causes_over == {}
    await _hub(night, "1")
    assert (await night.morning())["message"] == "Hub is back online"


# ---------------------------------------------------------------------- nothing gets lost


async def test_a_restart_in_the_hours(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}, "door": MUST})
    night.battery("leak")
    await night.set("sensor.door", "unavailable", 5)
    await night.at("23:00")
    await night.set("sensor.door", "1")
    await night.set("sensor.leak_battery", "5")
    held = {"leak": {"battery_low": NEW}, "door": {"missing": OVER}}
    assert night.held == held
    await night.restart()
    assert night.held == held
    assert (await night.morning())["message"].split("\n") == ["Leak has a low battery", "Door is back online"]


async def test_home_assistant_was_off_when_they_ended(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}})
    night.battery("leak")
    await night.at("23:00")
    await night.set("sensor.leak_battery", "5")
    night.clock.tick(timedelta(hours=10))
    await night.restart()
    await night.wait()
    # The devices get a moment to say how they are.
    assert night.sent[ALEX] == []
    await night.wait(5)
    assert night.titles(ALEX) == ["Leak has a low battery"]


@pytest.mark.parametrize(
    "change",
    [
        {"do_not_disturb": False},
        {"do_not_disturb_to": "23:00"},
        {"do_not_disturb_from": "07:00"},
    ],
)
async def test_the_hours_change_while_something_waits(night: Night, change: dict[str, Any]) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}})
    night.battery("leak")
    await night.at("23:30")
    await night.set("sensor.leak_battery", "5")
    assert night.sent[ALEX] == []
    await night.options(**change)
    assert night.titles(ALEX) == ["Leak has a low battery"] and night.held == {}


async def test_a_rule_that_no_longer_lets_it_wait(night: Night) -> None:
    await night.begin({"lamp": CAN_WAIT, "door": CAN_WAIT}, at="23:00")
    await night.set("sensor.lamp", "unavailable", 5)
    assert night.sent[ALEX] == [] and night.held == {"lamp": {"missing": NEW}}
    await night.options(devices={night.ids["lamp"]: MUST, night.ids["door"]: CAN_WAIT})
    assert night.titles(ALEX) == ["Lamp is missing"] and night.held == {}


async def test_no_place_at_the_moment_they_end(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}}, at="23:00")
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    await night.options(notify=[])
    assert night.held == {"leak": {"battery_low": NEW}}
    await night.options(notify=[SAM])
    await night.at("07:00")
    assert night.titles(SAM) == ["Leak has a low battery"]


async def test_an_issue_that_was_ignored_is_not_sent(night: Night) -> None:
    from homeassistant.helpers import issue_registry as ir

    await night.begin({"leak": {**MUST, "battery_below": 15}}, at="23:00")
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    ir.async_ignore_issue(night.hass, DOMAIN, f"battery_low_{night.ids['leak']}", True)
    assert await night.morning() is None


async def test_undo_keeps_what_waits(night: Night, hass_ws_client: Any) -> None:
    # Now, whenever that is: the login of the test is not good for another day.
    hours = [(datetime.now(UTC) + timedelta(hours=add)).strftime("%H:%M") for add in (-2, 2)]
    options = {"do_not_disturb_from": hours[0], "do_not_disturb_to": hours[1]}
    await night.begin({"leak": {**MUST, "battery_below": 15}}, at="", **options)
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    client = await hass_ws_client(night.hass)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": night.ids["leak"]})
    key = (await client.receive_json())["result"]["undo"]
    await night.hass.async_block_till_done()
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": key})
    assert (await client.receive_json())["success"]
    await night.hass.async_block_till_done()
    assert night.held == {"leak": {"battery_low": NEW}}


async def test_a_place_that_fails_does_not_stop_the_others(night: Night) -> None:
    await night.begin({"door": MUST, "lamp": MUST})
    for key in night.ids:
        night.hass.states.async_set(f"sensor.{key}", "unavailable")
    await night.wait()
    await night.wait(5)
    await night.at("23:00")
    for key in night.ids:
        night.hass.states.async_set(f"sensor.{key}", "1")
    await night.wait()

    async def fail(call: Any) -> None:
        raise RuntimeError("no network")

    night.hass.services.async_register("notify", "mobile_app_sam", fail)
    night.clear()
    await night.at("07:00")
    assert len(night.sent[ALEX]) == 1
    assert ("notify_failed", "notify.mobile_app_sam: no network") in night.log


async def test_a_long_night_is_cut(night: Night) -> None:
    keys = [f"device_{chr(97 + n)}" for n in range(13)]
    await night.begin({key: {**CAN_WAIT} for key in keys}, at="23:00", group_alerts=False)
    for key in keys:
        night.hass.states.async_set(f"sensor.{key}", "unavailable")
    await night.wait()
    await night.wait(5)
    lines = (await night.morning())["message"].split("\n")
    assert len(lines) == 11 and lines[-1] == "And 3 more."


async def test_what_is_stored_is_read_with_care(night: Night) -> None:
    await night.begin({"leak": {**MUST, "battery_below": 15}})
    state, alerts = night.state("leak"), night.manager.alerts
    for wrong in (None, 3, [], {"missing": 5}, {"missing": NEW}, {"nothing": OVER}, {"worked_on": NEW}):
        state._restore_held(wrong)  # noqa: SLF001
        assert state.held == {}
    for wrong in (None, 3, {"causes": 5, "holiday": 7}, {"causes": {"a": 1, "b": {"title": "x"}}, "holiday": "x"}):
        alerts.restore(wrong)
        assert alerts.saved() == {"causes": {}, "holiday": ""}


# ---------------------------------------------------------------------- the other messages


async def test_the_reminder_that_it_is_worked_on(night: Night) -> None:
    await night.begin({"freezer": MUST}, at="23:00")
    await night.manager.async_start_maintenance([night.ids["freezer"]])
    await night.at("22:59")
    await night.at("23:01")
    assert night.sent[ALEX] == [] and night.held == {"freezer": {"worked_on": NEW}}
    assert night.issues == [f"worked_on_{night.ids['freezer']}"]
    await night.restart()
    assert (await night.morning())["title"] == "Freezer is still marked as being worked on"
    await night.at("23:01")
    await night.manager.async_end_maintenance([night.ids["freezer"]])
    assert night.held == {} and await night.morning() is None


async def test_the_weekly_summary(night: Night) -> None:
    from pytest_homeassistant_custom_component.common import async_fire_time_changed

    options = {"summary": True, "summary_day": "wed", "summary_time": "06:00"}
    # 1 December 2026 is a Tuesday.
    await night.begin({"freezer": MUST}, **options)
    assert night.manager.snapshot()["summary_next"] == "2026-12-02T07:00:00+00:00"
    night.manager.log_action(night.state("freezer"), "missing", "Unavailable for 5 min")
    await night.at("06:30")
    # Off Duty is reloaded after the chosen time: it still waits.
    await night.hass.config_entries.async_reload(night.od.entry_id)
    await night.hass.async_block_till_done()
    assert night.manager.snapshot()["summary_next"] == "2026-12-02T07:00:00+00:00"
    await night.at("07:00")
    async_fire_time_changed(night.hass, datetime.now(UTC))
    await night.hass.async_block_till_done()
    assert night.titles(ALEX) == ["Off Duty, this week"]
    assert night.manager.snapshot()["summary_next"] == "2026-12-09T07:00:00+00:00"
    await night.options(do_not_disturb=False)
    assert night.manager.snapshot()["summary_next"] == "2026-12-09T06:00:00+00:00"


async def test_holiday_mode_by_itself(night: Night) -> None:
    # The report about a holiday comes in the morning too: test_holiday_report.py.
    await night.begin({"tv": {"rule": "manual"}}, at="23:00", holiday_report=False)
    manager, alerts = night.manager, night.manager.alerts
    tell = manager.holiday._tell  # noqa: SLF001
    tell("holiday_started_title", "holiday_started_away", count="1", hours="24")
    await night.hass.async_block_till_done()
    assert night.sent[ALEX] == [] and alerts.holiday_held == "holiday_started_title"
    # Over again before anybody heard of it: nothing to tell.
    tell("holiday_ended_title", "holiday_ended_home", count="1")
    assert alerts.holiday_held == ""
    tell("holiday_started_title", "holiday_started_away", count="1", hours="24")
    await manager.async_start_holiday([night.ids["tv"]], None)
    await night.hass.config_entries.async_reload(night.od.entry_id)
    await night.hass.async_block_till_done()
    assert (await night.morning())["message"] == "Holiday mode started"
    # Ended by hand meanwhile: whoever did that knows.
    await night.at("23:00")
    night.manager.holiday._tell("holiday_started_title", "holiday_started_away", count="1", hours="24")  # noqa: SLF001
    await night.manager.async_end_holiday()
    assert await night.morning() is None


# ---------------------------------------------------------------------- settings, rule and texts


async def test_the_settings(night: Night, hass_ws_client: Any) -> None:
    await night.begin({"freezer": MUST}, at="", do_not_disturb=False)
    client = await hass_ws_client(night.hass)
    base = {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5}
    for wrong in ({"do_not_disturb_from": "25:00"}, {"do_not_disturb_to": ""}, {"do_not_disturb": "perhaps"}):
        await client.send_json_auto_id({**base, **wrong})
        assert not (await client.receive_json())["success"], wrong
    await client.send_json_auto_id(
        {**base, "do_not_disturb": True, "do_not_disturb_from": "23:15:00", "do_not_disturb_to": "06:05"}
    )
    assert (await client.receive_json())["success"]
    await night.hass.async_block_till_done()
    shown = {key: value for key, value in night.manager.snapshot().items() if key.startswith("do_not")}
    assert shown == {"do_not_disturb": True, "do_not_disturb_from": "23:15", "do_not_disturb_to": "06:05"}
    # Not the hours without a sign of life in a rule.
    assert "quiet_hours" not in SETTINGS

    flow = night.hass.config_entries.options
    result = await flow.async_init(night.od.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    filled = result["data_schema"]({})
    assert (filled["do_not_disturb"], filled["do_not_disturb_from"]) == (True, "23:15:00")
    await flow.async_configure(result["flow_id"], {**filled, "do_not_disturb": False, "do_not_disturb_to": "08:00:00"})
    await night.hass.async_block_till_done()
    assert (night.od.options["do_not_disturb"], night.od.options["do_not_disturb_to"]) == (False, "08:00")


async def test_without_the_options_it_is_off(night: Night) -> None:
    await night.begin({"freezer": MUST})
    options = {key: value for key, value in night.od.options.items() if not key.startswith("do_not")}
    night.hass.config_entries.async_update_entry(night.od, options=options)
    await night.hass.async_block_till_done()
    shown = {key: value for key, value in night.manager.snapshot().items() if key.startswith("do_not")}
    assert shown == {"do_not_disturb": False, "do_not_disturb_from": "22:30", "do_not_disturb_to": "07:00"}


def test_only_a_device_that_must_stay_on_has_the_choice() -> None:
    assert RULE_SCHEMA({**MUST, "can_wait": True}) == CAN_WAIT
    # Off is no key, so a rule that never had it stays the same.
    assert RULE_SCHEMA({**MUST, "can_wait": False}) == MUST
    import voluptuous as vol

    for wrong in ({"rule": "plug_off", "entity": "switch.a", "can_wait": True}, {**MUST, "can_wait": "sometimes"}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA(wrong)


async def test_the_options_flow_has_the_choice(night: Night) -> None:
    await night.begin({"freezer": MUST})
    flow = night.hass.config_entries.options

    async def save(value: bool) -> dict[str, Any]:
        result = await flow.async_init(night.od.entry_id)
        result = await flow.async_configure(result["flow_id"], {"next_step_id": "add_device"})
        result = await flow.async_configure(result["flow_id"], {"device": night.ids["freezer"], "rule": "must_stay_on"})
        await flow.async_configure(result["flow_id"], {"turn_on": "never", "on_fail": "alert", "can_wait": value})
        await night.hass.async_block_till_done()
        return night.od.options["devices"][night.ids["freezer"]]

    assert await save(True) == CAN_WAIT
    assert await save(False) == MUST


async def test_diagnostics_say_what_waits(night: Night) -> None:
    await night.begin({"leak": {**CAN_WAIT, "battery_below": 15}}, at="23:00")
    night.battery("leak")
    await night.set("sensor.leak_battery", "5")
    data = await async_get_config_entry_diagnostics(night.hass, night.od)
    text = json.dumps(data)
    assert '"held": {"battery_low": "new"}' in text and '"can_wait": true' in text
    assert data["settings"]["do_not_disturb_from"] == "22:30"


def test_the_panel_knows_the_line_in_the_log() -> None:
    panel = (Path(__file__).parent.parent / "custom_components/off_duty/www/off-duty-panel.js").read_text()
    assert 'held_back: N("Message held back")' in panel and 'N("Do not disturb until {time}")' in panel


def test_every_alert_has_a_text_for_when_it_is_over() -> None:
    from custom_components.off_duty.alerts import _OVER_TITLES

    texts = json.loads((Path(__file__).parent.parent / "custom_components/off_duty/strings.json").read_text())["common"]
    assert set(_OVER_TITLES) == set(SEEN_KINDS)
    for key in [*_OVER_TITLES.values(), *(f"{kind}_title" for kind in (*SEEN_KINDS, "worked_on"))]:
        # A line of the one message has only the name to fill in.
        assert texts[key].replace("{name}", "").count("{") == 0, key
