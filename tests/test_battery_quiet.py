"""A must-stay-on device that is still there: the warning when its battery is low, and when it went quiet."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant, ServiceCall
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import async_capture_events

from custom_components.off_duty.const import DOMAIN, EVENT_BATTERY_LOW, EVENT_MISSING, EVENT_QUIET
from custom_components.off_duty.health import Battery, battery, battery_low, last_heard, quiet_problem

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake

LEAK = "sensor.leak"
BATTERY = "sensor.leak_battery"
MISSING = "binary_sensor.off_duty_leak_missing"
HOUR = 3600


class Leak:
    """A leak sensor on a battery, and everything Off Duty says about it."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.clock = hass, freezer
        self.sent: list[str] = []
        self.messages: list[str] = []
        self.tags: list[str] = []
        self.domain = FAKE

    async def install(self, domain: str = FAKE) -> None:
        self.domain = domain
        install_fake(self.hass, domain)

        async def notify(call: ServiceCall) -> None:
            self.sent.append(call.data["title"])
            self.messages.append(call.data["message"])
            self.tags.append(call.data["data"]["tag"])

        self.hass.services.async_register("notify", "mobile_app_pixel", notify)
        self.entry = await add_fake_entry(self.hass, ["leak"], domain)
        self.dev = device_id(self.hass, "leak", domain)

    def add(self, entity_id: str, state: str | None, device_class: str = "battery", **more: Any) -> None:
        """One more entity of the device, as its integration would make it."""
        domain, name = entity_id.split(".")
        unit = more.pop("unit_of_measurement", "%" if domain == "sensor" and device_class == "battery" else None)
        er.async_get(self.hass).async_get_or_create(
            domain,
            more.pop("platform", self.domain),
            name,
            suggested_object_id=name,
            config_entry=more.pop("config_entry", self.entry),
            device_id=self.dev,
            original_device_class=device_class,
            unit_of_measurement=unit,
            **more,
        )
        if state is not None:
            self.hass.states.async_set(entity_id, state)

    async def start(self, battery: str | None = "80", options: dict[str, Any] | None = None, **rule: Any) -> None:
        await self.install()
        if battery is not None:
            self.add(BATTERY, battery)
        self.rule = {"rule": "must_stay_on", **rule}
        self.od = await add_off_duty(
            self.hass, {self.dev: self.rule}, notify=["notify.mobile_app_pixel"], **(options or {})
        )
        await self.wait()

    async def set(self, entity_id: str, state: str, seconds: float = 0) -> None:
        self.hass.states.async_set(entity_id, state)
        await self.wait(seconds)

    async def wait(self, seconds: float = 0) -> None:
        self.clock.tick(timedelta(seconds=seconds))
        await self.od.runtime_data.async_evaluate()
        await self.hass.async_block_till_done()

    async def speak(self) -> None:
        """The device sends what it sent before."""
        self.hass.states.async_set(LEAK, self.hass.states.get(LEAK).state)
        await self.wait()

    @property
    def state(self) -> Any:
        return self.od.runtime_data.devices[self.dev]

    @property
    def shown(self) -> dict[str, Any]:
        return self.od.runtime_data.snapshot()["devices"][0]

    @property
    def issues(self) -> list[str]:
        return sorted(issue_id for (domain, issue_id) in ir.async_get(self.hass).issues if domain == DOMAIN)

    @property
    def attributes(self) -> dict[str, Any]:
        return dict(self.hass.states.get(MISSING).attributes)

    @property
    def log(self) -> list[tuple[str, str]]:
        return [(line["action"], line["reason"]) for line in self.od.runtime_data.log]


@pytest.fixture
def leak(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Leak:
    return Leak(hass, freezer)


# ---------------------------------------------------------------------- battery


async def test_a_low_battery_is_told_once(leak: Leak) -> None:
    await leak.start(battery_below=15)
    events = async_capture_events(leak.hass, EVENT_BATTERY_LOW)
    await leak.set(BATTERY, "15")
    assert leak.sent == [] and leak.issues == []
    await leak.set(BATTERY, "9")
    assert leak.sent == ["Leak has a low battery"]
    assert leak.messages == ["Its battery is at 9%."]
    assert leak.issues == [f"battery_low_{leak.dev}"]
    issue = ir.async_get(leak.hass).async_get_issue(DOMAIN, f"battery_low_{leak.dev}")
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {"name": "Leak", "below": "15", "clear": "20"}
    assert [(e.data["battery_low"], e.data["battery"], e.data["device_id"]) for e in events] == [(True, 9.0, leak.dev)]
    assert ("battery_low", "Battery 9% (under 15%)") in leak.log
    # Not again with every look, and not with every percent it loses.
    for level in ("8", "7", "7"):
        await leak.set(BATTERY, level, 600)
    assert leak.sent == ["Leak has a low battery"] and len(events) == 1
    assert leak.shown["battery_low"] is True and leak.shown["battery"] == 7.0


async def test_it_is_not_a_missing_device(leak: Leak) -> None:
    """The sensor that says a device is gone stays off: automations use it for real outages."""
    await leak.start(battery_below=15)
    missing = async_capture_events(leak.hass, EVENT_MISSING)
    await leak.set(BATTERY, "9")
    assert leak.hass.states.get(MISSING).state == "off"
    assert leak.attributes["battery_low"] is True and leak.attributes["battery"] == 9.0
    assert leak.attributes["rule"] == "must_stay_on" and leak.attributes["device_id"] == leak.dev
    assert leak.od.runtime_data.missing_count == 0
    assert missing == []
    assert leak.shown["missing"] is False


async def test_it_ends_only_some_percent_above_the_limit(leak: Leak) -> None:
    await leak.start(battery_below=15)
    events = async_capture_events(leak.hass, EVENT_BATTERY_LOW)
    await leak.set(BATTERY, "14")
    # A battery that hovers around the limit does not come and go.
    for level in ("15", "17", "14", "19.9"):
        await leak.set(BATTERY, level, 60)
        assert leak.state.battery_low, level
    assert leak.sent == ["Leak has a low battery"]
    await leak.set(BATTERY, "20", 60)
    assert not leak.state.battery_low
    assert leak.sent[1:] == ["Leak: battery is fine again"]
    assert leak.issues == []
    assert [e.data["battery_low"] for e in events] == [True, False]
    assert ("battery_ok", "Battery 20%") in leak.log
    # Under the limit again: a new warning.
    await leak.set(BATTERY, "14", 60)
    assert leak.sent[2:] == ["Leak has a low battery"]


async def test_a_limit_near_the_top_can_still_end(leak: Leak) -> None:
    await leak.start(battery_below=99)
    await leak.set(BATTERY, "98")
    assert leak.state.battery_low
    await leak.set(BATTERY, "100")
    assert not leak.state.battery_low


@pytest.mark.parametrize("gone", ["unavailable", "unknown"])
async def test_a_battery_that_says_nothing_keeps_the_last_answer(leak: Leak, gone: str) -> None:
    await leak.start(battery_below=15)
    await leak.set(BATTERY, gone, 60)
    assert not leak.state.battery_low and leak.sent == []
    await leak.set(BATTERY, "9", 60)
    await leak.set(BATTERY, gone, 60)
    await leak.wait(HOUR)
    assert leak.state.battery_low and leak.issues == [f"battery_low_{leak.dev}"]
    assert leak.sent == ["Leak has a low battery"]
    # The level that is shown is the last one it gave.
    assert leak.shown["battery"] == 9.0


async def test_the_lowest_of_two_batteries_counts(leak: Leak) -> None:
    await leak.install()
    leak.add(BATTERY, "80")
    leak.add("sensor.leak_battery_2", "60")
    leak.od = await add_off_duty(leak.hass, {leak.dev: {"rule": "must_stay_on", "battery_below": 15}})
    await leak.wait()
    assert battery(leak.hass, leak.dev) == Battery(found=True, level=60.0, low=False, complete=True)
    await leak.set("sensor.leak_battery_2", "12")
    assert leak.state.battery_low and leak.state.battery == 12.0
    # The low one says nothing now: the other one cannot say that all is well.
    await leak.set("sensor.leak_battery_2", "unavailable", 60)
    assert leak.state.battery_low
    await leak.set("sensor.leak_battery_2", "100", 60)
    assert not leak.state.battery_low


async def test_a_sensor_that_only_says_low(leak: Leak) -> None:
    await leak.install()
    leak.add("binary_sensor.leak_battery_low", "off")
    leak.od = await add_off_duty(
        leak.hass,
        {leak.dev: {"rule": "must_stay_on", "battery_below": 15}},
        notify=["notify.mobile_app_pixel"],
    )
    await leak.wait()
    assert battery(leak.hass, leak.dev) == Battery(found=True, level=None, low=False, complete=True)
    await leak.set("binary_sensor.leak_battery_low", "on")
    assert leak.state.battery_low and leak.state.battery is None
    assert leak.messages == ["Its battery sensor says the battery is low."]
    assert ("battery_low", "Its battery sensor says low") in leak.log
    await leak.set("binary_sensor.leak_battery_low", "unavailable", 60)
    assert leak.state.battery_low
    await leak.set("binary_sensor.leak_battery_low", "off", 60)
    assert not leak.state.battery_low
    assert leak.sent == ["Leak has a low battery", "Leak: battery is fine again"]


async def test_what_counts_as_a_battery(leak: Leak) -> None:
    await leak.install()
    assert battery(leak.hass, leak.dev) == Battery()
    # A voltage, a battery in volts, a battery somebody disabled, and one that Off Duty made itself.
    leak.add("sensor.leak_voltage", "2.9", "voltage")
    leak.add("sensor.leak_cell", "2.9", "battery", unit_of_measurement="V")
    leak.add("sensor.leak_spare", "3", disabled_by=er.RegistryEntryDisabler.USER)
    leak.add("sensor.leak_own", "3", platform=DOMAIN)
    assert not battery(leak.hass, leak.dev).found
    # The device class somebody chose counts as well.
    leak.add("sensor.leak_level", "55", "humidity", unit_of_measurement="%")
    er.async_get(leak.hass).async_update_entity("sensor.leak_level", device_class="battery")
    assert battery(leak.hass, leak.dev) == Battery(found=True, level=55.0, low=False, complete=True)


def test_low_or_not() -> None:
    assert battery_low(Battery(), 15, True) is False
    assert battery_low(Battery(found=True), 15, False) is None
    assert battery_low(Battery(found=True, level=14.9, complete=True), 15, False) is True
    assert battery_low(Battery(found=True, level=15, complete=True), 15, False) is False
    assert battery_low(Battery(found=True, level=15, complete=True), 15, True) is True
    assert battery_low(Battery(found=True, level=20, complete=True), 15, True) is False
    assert battery_low(Battery(found=True, level=90, low=True, complete=True), 15, False) is True
    # One battery is fine and the other one says nothing.
    assert battery_low(Battery(found=True, level=90), 15, True) is None
    assert battery_low(Battery(found=True, level=9), 15, False) is True


async def test_a_battery_sensor_that_is_removed_ends_it_without_a_word(leak: Leak) -> None:
    await leak.start(battery_below=15)
    await leak.set(BATTERY, "9")
    er.async_get(leak.hass).async_remove(BATTERY)
    await leak.wait(60)
    assert not leak.state.battery_low and leak.issues == []
    assert leak.sent == ["Leak has a low battery"]


async def test_it_is_told_again_once_a_day_at_most(leak: Leak) -> None:
    await leak.start(battery_below=15, options={"notify_repeat": 6})
    await leak.set(BATTERY, "9")
    for _ in range(23):
        await leak.wait(HOUR)
    assert leak.sent == ["Leak has a low battery"]
    await leak.wait(HOUR)
    assert leak.sent == ["Leak has a low battery"] * 2
    # Not after its Repairs issue was ignored.
    ir.async_get(leak.hass).async_ignore(DOMAIN, f"battery_low_{leak.dev}", True)
    await leak.wait(25 * HOUR)
    assert len(leak.sent) == 2


async def test_it_is_not_told_again_without_repeats(leak: Leak) -> None:
    await leak.start(battery_below=15)
    await leak.set(BATTERY, "9")
    for _ in range(4):
        await leak.wait(24 * HOUR)
    assert leak.sent == ["Leak has a low battery"]


async def test_its_notification_does_not_replace_the_one_about_a_missing_device(leak: Leak) -> None:
    await leak.start(battery_below=15)
    await leak.set(BATTERY, "9")
    leak.hass.states.async_set(BATTERY, "unavailable")
    await leak.set(LEAK, "unavailable", 1)
    await leak.wait(301)
    assert leak.sent == ["Leak has a low battery", "Leak is missing"]
    assert leak.tags == [f"off_duty_{leak.dev}_battery_low", f"off_duty_{leak.dev}"]
    assert leak.issues == [f"battery_low_{leak.dev}", f"missing_{leak.dev}"]


# ---------------------------------------------------------------------- quiet


async def test_a_device_that_sends_nothing_is_told_once(leak: Leak) -> None:
    await leak.start(quiet_hours=6)
    events = async_capture_events(leak.hass, EVENT_QUIET)
    heard = leak.hass.states.get(BATTERY).last_reported
    await leak.wait(6 * HOUR - 60)
    assert not leak.state.quiet and leak.sent == []
    await leak.wait(60)
    assert leak.state.quiet
    assert leak.sent == ["Leak has gone quiet"]
    assert leak.messages == ["Nothing was received from it for 6 hours, although it shows as available."]
    assert leak.issues == [f"quiet_{leak.dev}"]
    issue = ir.async_get(leak.hass).async_get_issue(DOMAIN, f"quiet_{leak.dev}")
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {"name": "Leak", "hours": "6"}
    assert [(e.data["quiet"], e.data["last_heard"]) for e in events] == [(True, heard.isoformat())]
    assert ("quiet", "Nothing received for 6 h") in leak.log
    # It is there, so it is not missing.
    assert leak.hass.states.get(MISSING).state == "off"
    assert leak.attributes["quiet"] is True and leak.attributes["last_heard"] == heard.isoformat()
    assert leak.od.runtime_data.missing_count == 0
    for _ in range(8):
        await leak.wait(HOUR)
    assert leak.sent == ["Leak has gone quiet"] and len(events) == 1
    assert leak.shown["quiet"] is True and leak.shown["last_heard"] == heard.isoformat()


async def test_the_same_value_again_is_a_sign_of_life(leak: Leak) -> None:
    await leak.start(quiet_hours=6)
    for _ in range(12):
        await leak.wait(HOUR)
        await leak.speak()
    assert not leak.state.quiet and leak.sent == []
    assert leak.attributes["last_heard"] is None


async def test_heard_again_ends_it(leak: Leak) -> None:
    await leak.start(quiet_hours=6)
    events = async_capture_events(leak.hass, EVENT_QUIET)
    await leak.wait(7 * HOUR)
    await leak.speak()
    assert not leak.state.quiet and leak.issues == []
    assert leak.sent == ["Leak has gone quiet", "Leak is heard again"]
    assert [e.data["quiet"] for e in events] == [True, False]
    assert ("heard_again", "It sent something again") in leak.log
    assert leak.tags == [f"off_duty_{leak.dev}_quiet"] * 2


async def test_a_last_seen_sensor_goes_first(leak: Leak) -> None:
    """What the hub says counts, whatever the other entities write."""
    await leak.install()
    seen = datetime.now(UTC).replace(microsecond=0) - timedelta(hours=2)
    leak.add("sensor.leak_last_seen", seen.isoformat(), "timestamp")
    leak.od = await add_off_duty(
        leak.hass, {leak.dev: {"rule": "must_stay_on", "quiet_hours": 6}}, notify=["notify.mobile_app_pixel"]
    )
    await leak.wait()
    assert last_heard(leak.hass, leak.dev, datetime.now(UTC)) == seen
    for _ in range(4):
        await leak.wait(HOUR)
        await leak.speak()
    assert leak.state.quiet and leak.state.last_heard == seen
    assert leak.messages == ["Nothing was received from it for 6 hours, although it shows as available."]
    await leak.set("sensor.leak_last_seen", (datetime.now(UTC) - timedelta(minutes=1)).isoformat())
    assert not leak.state.quiet
    # Without a moment in it, the other entities are what there is to go by.
    await leak.set("sensor.leak_last_seen", "unknown")
    assert last_heard(leak.hass, leak.dev, datetime.now(UTC)) == leak.hass.states.get(LEAK).last_reported


async def test_what_counts_as_heard(leak: Leak) -> None:
    await leak.install()
    now = datetime.now(UTC)
    first = leak.hass.states.get(LEAK).last_reported
    leak.clock.tick(60)
    # A helper somebody attached to the device writes by itself, and so does a moment that is not "last seen".
    other = await add_fake_entry(leak.hass, ["helper"], "other")
    leak.add("sensor.leak_cost", "1", "monetary", config_entry=other, platform="other")
    leak.add("sensor.leak_started", (now + timedelta(hours=1)).isoformat(), "timestamp")
    leak.add("sensor.leak_gone", "unavailable")
    assert (
        last_heard(leak.hass, leak.dev, datetime.now(UTC)) == leak.hass.states.get("sensor.leak_started").last_reported
    )
    assert last_heard(leak.hass, leak.dev, datetime.now(UTC)) > first
    er.async_get(leak.hass).async_remove("sensor.leak_started")
    leak.hass.states.async_remove("sensor.leak_started")
    assert last_heard(leak.hass, leak.dev, datetime.now(UTC)) == first
    # A clock that runs ahead does not hide a quiet device.
    leak.add("sensor.leak_last_seen", (datetime.now(UTC) + timedelta(days=1)).isoformat(), "timestamp")
    assert last_heard(leak.hass, leak.dev, datetime.now(UTC)) == datetime.now(UTC)
    assert last_heard(leak.hass, "no such device", datetime.now(UTC)) is None


# ---------------------------------------------------------------------- MQTT, which only passes on changes


async def _zigbee(leak: Leak, seen: datetime | None, **rule: Any) -> None:
    """A device of MQTT, as every Zigbee2MQTT device is. With a moment: it has a "Last seen" sensor."""
    await leak.install("mqtt")
    leak.add(BATTERY, "80")
    if seen is not None:
        leak.add("sensor.leak_last_seen", seen.isoformat(), "timestamp")
    leak.od = await add_off_duty(
        leak.hass, {leak.dev: {"rule": "must_stay_on", **rule}}, notify=["notify.mobile_app_pixel"]
    )
    await leak.wait()


async def test_a_device_of_mqtt_is_not_heard_without_a_last_seen_sensor(leak: Leak) -> None:
    """Home Assistant writes the state of an MQTT sensor only when it changed: the same value again is silence."""
    await _zigbee(leak, None, quiet_hours=1)
    assert quiet_problem(leak.hass, leak.dev) == "no_last_seen"
    assert last_heard(leak.hass, leak.dev, datetime.now(UTC)) is None
    # A rule like this cannot be saved. One that is there warns of nothing, and says why.
    await leak.wait(5 * HOUR)
    assert not leak.state.quiet and leak.sent == []
    # Only the issue that says its rule cannot work.
    assert leak.issues == [f"rule_{leak.dev}"]
    assert leak.shown["problem"] == "no_last_seen"


async def test_a_device_of_mqtt_with_a_last_seen_sensor(leak: Leak) -> None:
    await _zigbee(leak, datetime.now(UTC).replace(microsecond=0), quiet_hours=2)
    assert quiet_problem(leak.hass, leak.dev) is None
    assert leak.shown["problem"] == ""
    await leak.wait(2 * HOUR)
    assert leak.state.quiet and leak.sent == ["Leak has gone quiet"]
    # The sensor is disabled: nothing can be told any more, so nothing is said either way.
    er.async_get(leak.hass).async_update_entity("sensor.leak_last_seen", disabled_by=er.RegistryEntryDisabler.USER)
    await leak.wait(60)
    assert not leak.state.quiet and leak.issues == [f"rule_{leak.dev}"] and leak.sent == ["Leak has gone quiet"]
    assert leak.shown["problem"] == "no_last_seen"
    assert ("alert_ended", "Its Last seen sensor is gone") in leak.log
    # And back: it works again.
    er.async_get(leak.hass).async_update_entity("sensor.leak_last_seen", disabled_by=None)
    await leak.wait(60)
    assert leak.shown["problem"] == "" and leak.state.quiet


async def test_a_last_seen_sensor_that_says_nothing_keeps_the_last_answer(leak: Leak) -> None:
    await _zigbee(leak, datetime.now(UTC).replace(microsecond=0), quiet_hours=2)
    await leak.set("sensor.leak_last_seen", "unknown", 3 * HOUR)
    assert not leak.state.quiet and leak.sent == []


async def test_quiet_is_refused_for_a_device_of_mqtt_without_a_last_seen_sensor(
    leak: Leak, hass_ws_client: Any
) -> None:
    await leak.install("mqtt")
    od = await add_off_duty(leak.hass, {})
    client = await hass_ws_client(leak.hass)
    rule = {"rule": "must_stay_on", "quiet_hours": 6}
    said = await _call(client, "rule/set", device_id=leak.dev, rule=rule)
    assert not said["success"] and said["error"]["code"] == "no_last_seen"
    assert od.options["devices"] == {}
    assert (await _call(client, "device", device_id=leak.dev))["result"]["quiet_problem"] == "no_last_seen"
    # The options do not ask for it either.
    options = leak.hass.config_entries.options
    result = await options.async_init(od.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": leak.dev, "rule": "must_stay_on"})
    assert "quiet_hours" not in {str(key) for key in result["data_schema"].schema}
    # With the sensor it can be saved.
    seen = datetime.now(UTC).replace(microsecond=0) - timedelta(minutes=3)
    leak.add("sensor.leak_last_seen", seen.isoformat(), "timestamp")
    info = (await _call(client, "device", device_id=leak.dev))["result"]
    assert info["quiet_problem"] is None and info["last_heard"] == seen.isoformat()
    assert (await _call(client, "rule/set", device_id=leak.dev, rule=rule))["success"]


async def test_an_unavailable_device_is_the_other_alerts_business(leak: Leak) -> None:
    await leak.start(battery=None, quiet_hours=1)
    quiet = async_capture_events(leak.hass, EVENT_QUIET)
    await leak.set(LEAK, "unavailable", 1)
    for _ in range(5):
        await leak.wait(HOUR)
    assert leak.sent == ["Leak is missing"]
    assert leak.issues == [f"missing_{leak.dev}"]
    assert not leak.state.quiet and quiet == []
    # Back: the count starts with what it sends now.
    await leak.set(LEAK, "42", 1)
    assert leak.sent[1:] == ["Leak is back online"]
    await leak.wait(HOUR - 60)
    assert not leak.state.quiet


async def test_quiet_and_then_gone_is_one_alert(leak: Leak) -> None:
    await leak.start(battery=None, quiet_hours=1)
    await leak.wait(HOUR)
    assert leak.sent == ["Leak has gone quiet"]
    await leak.set(LEAK, "unavailable", 1)
    # Until the other alert comes, this one stands.
    assert leak.state.quiet
    await leak.wait(301)
    assert leak.sent == ["Leak has gone quiet", "Leak is missing"]
    assert not leak.state.quiet and leak.issues == [f"missing_{leak.dev}"]
    assert ("alert_ended", "Another alert says more") in leak.log


async def test_a_device_behind_a_switch_that_is_off_is_not_called_quiet(leak: Leak) -> None:
    leak.hass.states.async_set("switch.leak_plug", "on")
    await leak.start(battery=None, quiet_hours=1, entity="switch.leak_plug")
    leak.od.runtime_data._started = True
    await leak.set("switch.leak_plug", "off", 1)
    await leak.wait(2 * HOUR)
    assert leak.sent == ["Leak is switched off"]
    assert not leak.state.quiet


async def test_both_at_once(leak: Leak) -> None:
    await leak.start(battery="9", battery_below=15, quiet_hours=6)
    assert leak.sent == ["Leak has a low battery"]
    await leak.wait(6 * HOUR)
    assert leak.sent == ["Leak has a low battery", "Leak has gone quiet"]
    assert leak.issues == [f"battery_low_{leak.dev}", f"quiet_{leak.dev}"]
    assert leak.shown["battery_low"] and leak.shown["quiet"]


# ---------------------------------------------------------------------- work on the device, and uptime


async def test_work_on_the_device_silences_both(leak: Leak) -> None:
    await leak.start(battery="9", battery_below=15, quiet_hours=6)
    await leak.wait(6 * HOUR)
    low, quiet = async_capture_events(leak.hass, EVENT_BATTERY_LOW), async_capture_events(leak.hass, EVENT_QUIET)
    sent = len(leak.sent)
    await leak.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": leak.dev}, blocking=True)
    await leak.wait()
    # Ended without "it is fine again": nothing is fine, somebody is at it.
    assert leak.issues == [] and len(leak.sent) == sent
    assert not leak.state.battery_low and not leak.state.quiet
    assert [e.data["battery_low"] for e in low] == [False] and [e.data["quiet"] for e in quiet] == [False]
    for _ in range(10):
        await leak.wait(HOUR)
    assert leak.issues == [] and len(leak.sent) == sent
    # Done, with a new battery in it: nothing to say, and the quiet count starts at the end of the work.
    leak.hass.states.async_set(BATTERY, "100")
    leak.clock.tick(60)
    await leak.hass.services.async_call(DOMAIN, "end_maintenance", {"device_id": leak.dev}, blocking=True)
    await leak.wait()
    assert not leak.state.battery_low and not leak.state.quiet
    await leak.wait(6 * HOUR - 120)
    assert not leak.state.quiet and len(leak.sent) == sent


async def test_after_the_work_a_device_that_stays_quiet_is_told_again(leak: Leak) -> None:
    await leak.start(battery=None, quiet_hours=2)
    await leak.wait(2 * HOUR)
    await leak.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": leak.dev}, blocking=True)
    await leak.wait(HOUR)
    await leak.hass.services.async_call(DOMAIN, "end_maintenance", {"device_id": leak.dev}, blocking=True)
    await leak.wait(2 * HOUR - 60)
    assert leak.sent == ["Leak has gone quiet"]
    assert leak.state.saved()["attention"]["quiet_from"] is not None
    await leak.wait(60)
    assert leak.sent == ["Leak has gone quiet"] * 2
    # Once it speaks, the work is forgotten.
    await leak.speak()
    assert "attention" not in leak.state.saved()


async def test_a_battery_that_is_still_low_after_the_work_is_told_again(leak: Leak) -> None:
    await leak.start(battery="9", battery_below=15)
    await leak.hass.services.async_call(DOMAIN, "start_maintenance", {"device_id": leak.dev}, blocking=True)
    await leak.hass.services.async_call(DOMAIN, "end_maintenance", {"device_id": leak.dev}, blocking=True)
    await leak.wait()
    assert leak.sent == ["Leak has a low battery"] * 2


async def test_neither_counts_as_downtime(leak: Leak) -> None:
    await leak.start(battery="9", battery_below=15, quiet_hours=1)
    leak.od.runtime_data._started = True
    for _ in range(3 * 60):
        await leak.wait(60)
    assert leak.state.battery_low and leak.state.quiet
    figures = leak.shown["uptime"]
    assert figures["percent"] == 100 and figures["outages_30"] == 0 and figures["downtime_30"] == 0


# ---------------------------------------------------------------------- rules and stored data from before


async def test_a_rule_without_them_does_neither(leak: Leak) -> None:
    await leak.start(battery="3")
    await leak.wait(200 * HOUR)
    assert leak.sent == [] and leak.issues == []
    assert not leak.state.battery_low and not leak.state.quiet
    shown = leak.shown
    assert (shown["battery_low"], shown["battery"], shown["quiet"], shown["last_heard"]) == (False, None, False, None)
    attributes = leak.attributes
    assert (attributes["battery_low"], attributes["battery"]) == (False, None)
    assert (attributes["quiet"], attributes["last_heard"]) == (False, None)
    assert "attention" not in leak.state.saved()


async def test_a_reload_does_not_tell_again(leak: Leak) -> None:
    await leak.start(battery="9", battery_below=15, quiet_hours=6)
    await leak.wait(6 * HOUR)
    heard = leak.state.last_heard
    assert len(leak.sent) == 2
    told = leak.state.battery_low_told_at
    await leak.hass.config_entries.async_reload(leak.od.entry_id)
    await leak.hass.async_block_till_done()
    assert leak.issues == [f"battery_low_{leak.dev}", f"quiet_{leak.dev}"]
    await leak.wait(60)
    assert len(leak.sent) == 2
    assert leak.state.battery_low and leak.state.quiet
    assert leak.state.battery_low_told_at == told and leak.state.last_heard == heard
    # And the end is still told to whoever got the warning.
    await leak.set(BATTERY, "100")
    assert leak.sent[2:] == ["Leak: battery is fine again", "Leak is heard again"]


async def test_a_rule_that_no_longer_asks_drops_the_warning(leak: Leak, hass_ws_client: Any) -> None:
    await leak.start(battery="9", battery_below=15, quiet_hours=6)
    client = await hass_ws_client(leak.hass)
    await leak.wait(6 * HOUR)
    await client.send_json_auto_id(
        {"type": "off_duty/rule/set", "device_id": leak.dev, "rule": {"rule": "must_stay_on"}}
    )
    assert (await client.receive_json())["success"]
    await leak.hass.async_block_till_done()
    await leak.wait(60)
    assert leak.issues == [] and len(leak.sent) == 2
    assert not leak.state.battery_low and not leak.state.quiet


def _stored(dev: str, rule: dict[str, Any], **state: Any) -> dict[str, Any]:
    saved = {"rule": rule, "missing": False, "switched_off": False, "was_on": True, **state}
    return {"version": 1, "minor_version": 1, "key": "off_duty", "data": {"states": {dev: saved}}}


async def _restart(leak: Leak, hass_storage: dict[str, Any], battery: str | None = "9", **state: Any) -> None:
    """Home Assistant starts with this in the store. Every entity is written again, as after a real start."""
    hass = leak.hass
    await leak.install()
    if battery is not None:
        leak.add(BATTERY, battery)
    leak.rule = {"rule": "must_stay_on", "battery_below": 15, "quiet_hours": 6}
    hass_storage["off_duty"] = _stored(leak.dev, leak.rule, **state)
    hass.set_state(CoreState.starting)
    leak.od = await add_off_duty(hass, {leak.dev: leak.rule}, notify=["notify.mobile_app_pixel"])
    hass.set_state(CoreState.running)
    leak.od.runtime_data._started_cb(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    await leak.wait(1)


async def test_a_restart_does_not_tell_again(leak: Leak, hass_storage: dict[str, Any]) -> None:
    now = datetime.now(UTC)
    heard = now - timedelta(hours=14)
    care = {
        "battery_low": True,
        "battery": 9.0,
        "battery_low_told_at": (now - timedelta(hours=2)).isoformat(),
        "quiet": True,
        "last_heard": heard.isoformat(),
        "quiet_told_at": (now - timedelta(hours=8)).isoformat(),
        "quiet_from": None,
    }
    await _restart(leak, hass_storage, attention=care)
    assert leak.issues == [f"battery_low_{leak.dev}", f"quiet_{leak.dev}"]
    assert leak.state.battery_low and leak.state.quiet
    assert leak.sent == []
    # Home Assistant wrote every state when it started, and the hub sends what it last had a moment later.
    # That is not the device: it stays quiet, and what is shown is when it really last spoke.
    await leak.speak()
    await leak.wait(240)
    assert leak.state.quiet and leak.sent == []
    assert leak.shown["last_heard"] == heard.isoformat()
    # What comes after that is the device.
    await leak.wait(120)
    await leak.speak()
    assert not leak.state.quiet
    assert leak.sent == ["Leak is heard again"]


async def test_after_a_restart_the_count_starts_again(leak: Leak, hass_storage: dict[str, Any]) -> None:
    """Late, never early: what was heard before the restart is not known any more."""
    await _restart(leak, hass_storage, battery="80")
    assert not leak.state.quiet
    await leak.wait(6 * HOUR - 120)
    assert not leak.state.quiet and leak.sent == []
    await leak.wait(120)
    assert leak.state.quiet and leak.sent == ["Leak has gone quiet"]


@pytest.mark.parametrize(
    "state", [{}, {"attention": None}, {"attention": 1}, {"attention": {}}, {"attention": {"battery_low": False}}]
)
async def test_a_store_from_before_loads(leak: Leak, hass_storage: dict[str, Any], state: dict[str, Any]) -> None:
    await _restart(leak, hass_storage, battery="80", **state)
    assert not leak.state.battery_low and not leak.state.quiet
    assert leak.issues == [] and leak.sent == []
    await leak.set(BATTERY, "9")
    assert leak.sent == ["Leak has a low battery"]


async def test_it_is_only_stored_while_it_lasts(leak: Leak) -> None:
    await leak.start(battery_below=15, quiet_hours=6)
    assert "attention" not in leak.state.saved()
    await leak.set(BATTERY, "9")
    saved = leak.state.saved()["attention"]
    assert saved["battery_low"] is True and saved["battery"] == 9.0 and saved["quiet"] is False
    assert saved["battery_low_told_at"] == leak.state.battery_low_told_at.isoformat()
    await leak.set(BATTERY, "90")
    assert "attention" not in leak.state.saved()


# ---------------------------------------------------------------------- the panel and the options


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_rules_the_panel_can_save(leak: Leak, hass_ws_client: Any) -> None:
    await leak.install()
    leak.add(BATTERY, "80")
    od = await add_off_duty(leak.hass, {})
    client = await hass_ws_client(leak.hass)

    async def save(**rule: Any) -> bool:
        said = await _call(client, "rule/set", device_id=leak.dev, rule={"rule": "must_stay_on", **rule})
        await leak.hass.async_block_till_done()
        return said["success"]

    assert await save(battery_below=15, quiet_hours=6)
    assert od.options["devices"][leak.dev] == {"rule": "must_stay_on", "battery_below": 15, "quiet_hours": 6}
    assert await save(battery_below=1, quiet_hours=168)
    assert await save(battery_below=99, quiet_hours=1)
    assert await save()
    assert od.options["devices"][leak.dev] == {"rule": "must_stay_on"}
    for wrong in ({"battery_below": 0}, {"battery_below": 100}, {"quiet_hours": 0}, {"quiet_hours": 169}):
        assert not await save(**wrong), wrong
    # Not for a rule that is about being off.
    said = await _call(client, "rule/set", device_id=leak.dev, rule={"rule": "manual", "quiet_hours": 6})
    assert not said["success"]


async def test_a_device_without_a_battery_cannot_have_its_battery_watched(leak: Leak, hass_ws_client: Any) -> None:
    await leak.install()
    od = await add_off_duty(leak.hass, {})
    client = await hass_ws_client(leak.hass)
    rule = {"rule": "must_stay_on", "battery_below": 15}
    said = await _call(client, "rule/set", device_id=leak.dev, rule=rule)
    assert not said["success"] and said["error"]["code"] == "no_battery"
    assert od.options["devices"] == {}
    said = await _call(client, "rule/set", device_id=leak.dev, rule={"rule": "must_stay_on", "quiet_hours": 6})
    assert said["success"]


async def test_the_editor_is_told_what_the_device_says_now(leak: Leak, hass_ws_client: Any) -> None:
    await leak.install()
    await add_off_duty(leak.hass, {})
    client = await hass_ws_client(leak.hass)
    info = (await _call(client, "device", device_id=leak.dev))["result"]
    assert info["battery"] is None and info["quiet_problem"] is None
    assert info["last_heard"] == leak.hass.states.get(LEAK).last_reported.isoformat()
    leak.add(BATTERY, "82")
    info = (await _call(client, "device", device_id=leak.dev))["result"]
    assert info["battery"] == {"level": 82.0, "low": False}
    leak.hass.states.async_set(BATTERY, "unavailable")
    info = (await _call(client, "device", device_id=leak.dev))["result"]
    assert info["battery"] == {"level": None, "low": False}
    leak.hass.states.async_set(LEAK, "unavailable")
    info = (await _call(client, "device", device_id=leak.dev))["result"]
    assert info["last_heard"] is None


async def test_the_options_ask_for_both(leak: Leak) -> None:
    await leak.install()
    leak.add(BATTERY, "80")
    entry = await add_off_duty(leak.hass, {})
    options = leak.hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": leak.dev, "rule": "must_stay_on"})
    assert {"battery_below", "quiet_hours"} <= {str(key) for key in result["data_schema"].schema}
    result = await options.async_configure(
        result["flow_id"], {"turn_on": "never", "on_fail": "alert", "battery_below": 20, "quiet_hours": 12}
    )
    assert result["type"] is FlowResultType.CREATE_ENTRY
    await leak.hass.async_block_till_done()
    assert entry.options["devices"][leak.dev] == {"rule": "must_stay_on", "battery_below": 20, "quiet_hours": 12}


async def test_the_options_do_not_ask_for_a_battery_that_is_not_there(leak: Leak) -> None:
    await leak.install()
    entry = await add_off_duty(leak.hass, {})
    options = leak.hass.config_entries.options
    result = await options.async_init(entry.entry_id)
    result = await options.async_configure(result["flow_id"], {"next_step_id": "add_device"})
    result = await options.async_configure(result["flow_id"], {"device": leak.dev, "rule": "must_stay_on"})
    asked = {str(key) for key in result["data_schema"].schema}
    assert "battery_below" not in asked and "quiet_hours" in asked
    result = await options.async_configure(result["flow_id"], {"turn_on": "never", "on_fail": "alert"})
    await leak.hass.async_block_till_done()
    assert entry.options["devices"][leak.dev] == {"rule": "must_stay_on"}
