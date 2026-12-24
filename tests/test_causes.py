"""One alert for one cause: devices that went missing with their hub, their integration or everything."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_capture_events

from custom_components.off_duty.causes import hub_gone
from custom_components.off_duty.const import DOMAIN, EVENT_MISSING

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PHONE = "notify.mobile_app_pixel"
MUST = {"rule": "must_stay_on"}
HUB_DOMAIN = "fake_hub"


@pytest.fixture
def sent(hass: HomeAssistant) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def record(call: ServiceCall) -> None:
        calls.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_pixel", record)
    return calls


def _issues(hass: HomeAssistant) -> list[str]:
    return sorted(issue_id for domain, issue_id in ir.async_get(hass).issues if domain == DOMAIN)


def _gone(hass: HomeAssistant, *keys: str) -> None:
    for key in keys:
        hass.states.async_set(f"sensor.{key}", "unavailable")


def _back(hass: HomeAssistant, *keys: str) -> None:
    for key in keys:
        hass.states.async_set(f"sensor.{key}", "42")


async def _wait(hass: HomeAssistant, od: MockConfigEntry, freezer: FrozenDateTimeFactory, minutes: float) -> None:
    freezer.tick(timedelta(minutes=minutes))
    await evaluate(hass, od)


def _missing(hass: HomeAssistant) -> list[str]:
    return sorted(
        s.entity_id
        for s in hass.states.async_all("binary_sensor")
        if s.state == "on" and s.entity_id.endswith("_missing")
    )


async def _shelly(hass: HomeAssistant, keys: list[str], **options: Any) -> tuple[MockConfigEntry, MockConfigEntry]:
    """One integration with these devices, all of which must stay on."""
    install_fake(hass)
    entry = await add_fake_entry(hass, keys)
    od = await add_off_duty(hass, {device_id(hass, key): MUST for key in keys}, notify=[PHONE], **options)
    return entry, od


async def _zigbee(
    hass: HomeAssistant, watched: list[str], others: tuple[str, ...] = (), **options: Any
) -> tuple[str, MockConfigEntry]:
    """A hub that Off Duty does not watch, with devices behind it. Each device has its own integration."""
    install_fake(hass)
    install_fake(hass, HUB_DOMAIN)
    await add_fake_entry(hass, ["hallway_hub"], HUB_DOMAIN)
    hub = device_id(hass, "hallway_hub", HUB_DOMAIN)
    for key in (*watched, *others):
        await add_fake_entry(hass, [key])
        dr.async_get(hass).async_update_device(device_id(hass, key), via_device_id=hub)
    od = await add_off_duty(hass, {device_id(hass, key): MUST for key in watched}, notify=[PHONE], **options)
    return hub, od


# ---------------------------------------------------------------------- an integration


async def test_all_devices_of_an_integration_share_one_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    entry, od = await _shelly(hass, ["freezer", "leak", "smoke"])
    events = async_capture_events(hass, EVENT_MISSING)
    _gone(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["fake_tv (freezer): its devices are missing"]
    assert sent[0]["message"] == (
        "Its devices that must stay on went missing together: 3 (Freezer, Leak, Smoke). One alert for all of them."
    )
    assert sent[0]["data"]["tag"] == f"off_duty_cause_integration_{entry.entry_id}"
    assert _issues(hass) == [f"cause_integration_{entry.entry_id}"]
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"cause_integration_{entry.entry_id}")
    assert issue.translation_placeholders["names"] == "Freezer, Leak, Smoke"
    # Each device is missing for itself everywhere else.
    assert len(_missing(hass)) == 3
    cause = {"kind": "integration", "name": "fake_tv (freezer)"}
    assert [(e.data["missing"], e.data["cause"]) for e in events] == [(True, cause)] * 3
    sensor = hass.states.get(_missing(hass)[0])
    assert sensor.attributes["cause"] == cause
    snapshot = od.runtime_data.snapshot()
    assert [(c["kind"], c["name"], len(c["devices"])) for c in snapshot["causes"]] == [
        ("integration", "fake_tv (freezer)", 3)
    ]
    assert [line["action"] for line in od.runtime_data.log] == ["missing", "cause", "missing", "missing"]

    # The first one that is back says the integration works again. The others get the usual time.
    _back(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    assert [c["title"] for c in sent][1:] == ["fake_tv (freezer) is back online"]
    assert sent[1]["message"] == "The devices that went missing with it are back: 3."
    assert _issues(hass) == [] and _missing(hass) == []
    assert [e.data["missing"] for e in events][3:] == [False] * 3
    assert "cause" not in events[-1].data


async def test_some_devices_of_an_integration_each_get_their_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _shelly(hass, ["freezer", "leak", "smoke"])
    events = async_capture_events(hass, EVENT_MISSING)
    _gone(hass, "freezer", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert sorted(c["title"] for c in sent) == ["Freezer is missing", "Leak is missing"]
    assert _issues(hass) == sorted(f"missing_{device_id(hass, key)}" for key in ("freezer", "leak"))
    assert [e.data["cause"] for e in events] == [None, None]
    assert od.runtime_data.snapshot()["causes"] == []


async def test_devices_that_went_one_after_the_other_do_not_share(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _shelly(hass, ["freezer", "leak"])
    _gone(hass, "freezer")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 3)
    _gone(hass, "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 2)
    assert [c["title"] for c in sent] == ["Freezer is missing"]
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["Freezer is missing", "Leak is missing"]


async def test_staggered_timers_send_exactly_one_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    entry, od = await _shelly(hass, ["freezer", "leak", "smoke"])
    _gone(hass, "freezer")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 0.5)
    _gone(hass, "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 1)
    _gone(hass, "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 3.5)
    # The first one is due: the alert names all three, also the two whose time is not up.
    assert len(sent) == 1 and "3 (Freezer, Leak, Smoke)" in sent[0]["message"]
    assert len(_missing(hass)) == 1
    for _ in range(4):
        await _wait(hass, od, freezer, 0.5)
    assert len(sent) == 1 and len(_missing(hass)) == 3
    assert _issues(hass) == [f"cause_integration_{entry.entry_id}"]


async def test_a_device_that_is_alone_in_the_end_gets_its_normal_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _shelly(hass, ["freezer", "leak"])
    _gone(hass, "freezer")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 1)
    _gone(hass, "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 3)
    _back(hass, "leak")
    await _wait(hass, od, freezer, 1)
    assert [c["title"] for c in sent] == ["Freezer is missing"]
    assert _issues(hass) == [f"missing_{device_id(hass, 'freezer')}"]


async def test_one_device_still_missing_after_the_others_are_back_gets_its_own_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    entry, od = await _shelly(hass, ["freezer", "leak", "smoke"])
    _gone(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert len(sent) == 1
    _back(hass, "freezer", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 4)
    # Not hidden, and not told at once either: it gets the usual time to follow.
    assert len(sent) == 1 and _issues(hass) == [f"cause_integration_{entry.entry_id}"]
    assert od.runtime_data.snapshot()["causes"][0]["back"]
    await _wait(hass, od, freezer, 1)
    assert [c["title"] for c in sent][1:] == ["fake_tv (freezer) is back online", "Smoke is missing"]
    assert sent[1]["message"] == "Back: 2. Still missing: 1 (Smoke). Each of these gets its own alert now."
    assert _issues(hass) == [f"missing_{device_id(hass, 'smoke')}"]
    _back(hass, "smoke")
    await evaluate(hass, od)
    assert sent[-1]["title"] == "Smoke is back online" and len(sent) == 4


async def test_the_alert_about_a_cause_is_repeated_as_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    entry, od = await _shelly(hass, ["freezer", "leak", "smoke"], notify_repeat=2)
    _gone(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    for minutes, count in ((5, 1), (119, 1), (1, 2), (60, 2), (60, 3)):
        await _wait(hass, od, freezer, minutes)
        assert len(sent) == count
    assert {c["title"] for c in sent} == {"fake_tv (freezer): its devices are missing"}
    ir.async_ignore_issue(hass, DOMAIN, f"cause_integration_{entry.entry_id}", True)
    await _wait(hass, od, freezer, 300)
    assert len(sent) == 3


async def test_a_device_somebody_works_on_is_left_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _shelly(hass, ["freezer", "leak", "smoke"])
    await od.runtime_data.async_start_maintenance([device_id(hass, "smoke")])
    _gone(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert len(sent) == 1 and "2 (Freezer, Leak)" in sent[0]["message"]
    assert len(_missing(hass)) == 2
    # Work that starts on a device with a shared alert takes it out of that alert.
    await od.runtime_data.async_start_maintenance([device_id(hass, "leak")])
    await evaluate(hass, od)
    issue = ir.async_get(hass).async_get_issue(DOMAIN, _issues(hass)[0])
    assert len(sent) == 1 and len(od.runtime_data.causes) == 1
    await od.runtime_data.async_start_maintenance([device_id(hass, "freezer")])
    await evaluate(hass, od)
    assert issue is not None and _issues(hass) == [] and len(sent) == 1
    assert od.runtime_data.log[-1]["reason"] == "No device is missing with it any more"


async def test_one_alert_for_each_device_when_sharing_is_off(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _shelly(hass, ["freezer", "leak", "smoke"], group_alerts=False)
    events = async_capture_events(hass, EVENT_MISSING)
    _gone(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert sorted(c["title"] for c in sent) == ["Freezer is missing", "Leak is missing", "Smoke is missing"]
    assert len(_issues(hass)) == 3 and [e.data["cause"] for e in events] == [None] * 3
    assert od.runtime_data.snapshot()["group_alerts"] is False


async def test_sharing_turned_off_while_an_alert_is_open(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    entry, od = await _shelly(hass, ["freezer", "leak"])
    _gone(hass, "freezer", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert len(sent) == 1
    # A reload of Off Duty, as after every change of the settings, changes nothing.
    hass.config_entries.async_update_entry(od, options={**od.options, "boot_delay": 30})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert len(sent) == 1 and _issues(hass) == [f"cause_integration_{entry.entry_id}"]
    assert list(od.runtime_data.causes) == [f"integration_{entry.entry_id}"]
    hass.config_entries.async_update_entry(od, options={**od.options, "group_alerts": False})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert sorted(c["title"] for c in sent)[:2] == ["Freezer is missing", "Leak is missing"] and len(sent) == 3
    assert len(_issues(hass)) == 2 and not any(i.startswith("cause") for i in _issues(hass))


async def test_an_old_store_without_causes_loads(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list, hass_storage: dict[str, Any]
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    old = {"rule": MUST, "missing": True, "unavailable_since": "2026-12-01T10:00:00.000001+00:00"}
    hass_storage[DOMAIN] = {"version": 1, "minor_version": 1, "key": DOMAIN, "data": {"states": {dev: old}}}
    _gone(hass, "freezer")
    od = await add_off_duty(hass, {dev: MUST}, notify=[PHONE])
    await evaluate(hass, od)
    assert od.runtime_data.devices[dev].missing and od.runtime_data.devices[dev].cause is None
    assert od.runtime_data.causes == {} and _issues(hass) == [f"missing_{dev}"]


# ---------------------------------------------------------------------- a hub


async def test_a_hub_that_is_not_watched_is_named_as_the_cause(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    hub, od = await _zigbee(hass, ["freezer", "leak", "smoke"], others=("lamp", "plug", "blind"))
    events = async_capture_events(hass, EVENT_MISSING)
    _gone(hass, "hallway_hub", "freezer", "leak", "smoke", "lamp", "plug")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["Hallway Hub is unavailable"]
    assert sent[0]["message"] == (
        "Devices behind it that are gone too: 5. Must stay on: 3 (Freezer, Leak, Smoke). One alert for all of them."
    )
    assert _issues(hass) == [f"cause_hub_{hub}"] and len(_missing(hass)) == 3
    assert {e.data["cause"]["kind"] for e in events} == {"hub"}
    cause = od.runtime_data.snapshot()["causes"][0]
    assert (cause["name"], cause["behind"], len(cause["devices"]), cause["back"]) == ("Hallway Hub", 5, 3, False)

    # One device is back, the hub is not: nothing is said yet.
    _back(hass, "leak")
    await evaluate(hass, od)
    assert len(sent) == 1 and len(_missing(hass)) == 2
    _back(hass, "hallway_hub", "freezer", "smoke", "lamp", "plug")
    await evaluate(hass, od)
    assert [c["title"] for c in sent][1:] == ["Hallway Hub is back online"]
    assert sent[1]["message"] == "The devices that went missing with it are back: 3."
    assert _issues(hass) == []


async def test_a_device_whose_hub_is_fine_gets_its_own_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _zigbee(hass, ["freezer", "leak", "smoke"])
    _gone(hass, "freezer")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["Freezer is missing"]


async def test_one_device_behind_a_dead_hub_names_the_hub(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _zigbee(hass, ["freezer"], others=("lamp",))
    _gone(hass, "hallway_hub", "freezer", "lamp")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["Hallway Hub is unavailable"]
    assert "gone too: 2. Must stay on: 1 (Freezer)" in sent[0]["message"]


async def test_the_hub_is_back_but_one_device_is_not(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    hub, od = await _zigbee(hass, ["freezer", "leak", "smoke"])
    _gone(hass, "hallway_hub", "freezer", "leak", "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    _back(hass, "hallway_hub", "freezer", "leak")
    await _wait(hass, od, freezer, 1)
    assert len(sent) == 1 and _issues(hass) == [f"cause_hub_{hub}"]
    # The hub goes again before the alert ended: the same alert goes on, without a word.
    _gone(hass, "hallway_hub")
    await _wait(hass, od, freezer, 10)
    assert len(sent) == 1 and not od.runtime_data.snapshot()["causes"][0]["back"]
    _back(hass, "hallway_hub")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent][1:] == ["Hallway Hub is back online", "Smoke is missing"]
    assert _issues(hass) == [f"missing_{device_id(hass, 'smoke')}"]
    assert od.runtime_data.devices[device_id(hass, "smoke")].missing


async def test_many_devices_are_not_all_named_in_the_notification(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    keys = [f"sensor_{n}" for n in range(1, 7)]
    hub, od = await _zigbee(hass, keys)
    _gone(hass, "hallway_hub", *keys)
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert "Must stay on: 6 (Sensor 1, Sensor 2, Sensor 3 and 3 more)" in sent[0]["message"]
    issue = ir.async_get(hass).async_get_issue(DOMAIN, f"cause_hub_{hub}")
    assert issue.translation_placeholders["names"].count(",") == 5


async def test_a_hub_that_says_it_is_disconnected_is_gone(hass: HomeAssistant) -> None:
    hub, _ = await _zigbee(hass, ["freezer"])
    assert not hub_gone(hass, hub)
    hass.states.async_set("sensor.hallway_hub", "off")
    assert not hub_gone(hass, hub)
    hass.states.async_set("sensor.hallway_hub", "unavailable")
    assert hub_gone(hass, hub)
    assert not hub_gone(hass, "no such device")
    # Its sensor that says whether it is connected stays available, to say no.
    connected = er.async_get(hass).async_get_or_create(
        "binary_sensor", HUB_DOMAIN, "connected", device_id=hub, original_device_class="connectivity"
    )
    hass.states.async_set(connected.entity_id, "on")
    assert not hub_gone(hass, hub)
    hass.states.async_set(connected.entity_id, "off")
    assert hub_gone(hass, hub)
    hass.states.async_set("sensor.hallway_hub", "42")
    assert not hub_gone(hass, hub)


async def test_a_hub_whose_integration_is_not_running_is_gone(hass: HomeAssistant) -> None:
    hub, _ = await _zigbee(hass, ["freezer"])
    entry = hass.config_entries.async_get_entry(dr.async_get(hass).async_get(hub).config_entry_id)
    await hass.config_entries.async_unload(entry.entry_id)
    assert hub_gone(hass, hub)


async def test_a_hub_that_must_stay_on_itself_is_part_of_its_own_alert(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    install_fake(hass)
    install_fake(hass, HUB_DOMAIN)
    await add_fake_entry(hass, ["hallway_hub"], HUB_DOMAIN)
    hub = device_id(hass, "hallway_hub", HUB_DOMAIN)
    await add_fake_entry(hass, ["freezer"])
    dr.async_get(hass).async_update_device(device_id(hass, "freezer"), via_device_id=hub)
    od = await add_off_duty(hass, {hub: MUST, device_id(hass, "freezer"): MUST}, notify=[PHONE])
    _gone(hass, "hallway_hub", "freezer")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["Hallway Hub is unavailable"]
    assert "gone too: 1. Must stay on: 2 (Freezer, Hallway Hub)" in sent[0]["message"]
    assert _issues(hass) == [f"cause_hub_{hub}"] and len(_missing(hass)) == 2
    _back(hass, "hallway_hub", "freezer")
    await evaluate(hass, od)
    assert [c["title"] for c in sent][1:] == ["Hallway Hub is back online"]


async def test_a_device_that_already_had_its_alert_keeps_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    hub, od = await _zigbee(hass, ["freezer", "leak"])
    _gone(hass, "freezer")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 60)
    assert [c["title"] for c in sent] == ["Freezer is missing"]
    _gone(hass, "hallway_hub", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent][1:] == ["Hallway Hub is unavailable"]
    assert "Must stay on: 1 (Leak)" in sent[1]["message"]
    assert _issues(hass) == sorted([f"cause_hub_{hub}", f"missing_{device_id(hass, 'freezer')}"])


async def test_the_devices_are_back_but_the_hub_is_not(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    _, od = await _zigbee(hass, ["freezer", "leak"])
    _gone(hass, "hallway_hub", "freezer", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    _back(hass, "freezer", "leak")
    await evaluate(hass, od)
    assert [c["title"] for c in sent][1:] == ["Back online: Freezer, Leak"]
    assert sent[1]["message"] == "Hallway Hub itself is still unavailable."
    assert _issues(hass) == []


async def test_a_device_with_its_switch_off_is_left_out(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer", "leak"])
    hass.states.async_set("switch.plug", "on")
    rules = {device_id(hass, "freezer"): {**MUST, "entity": "switch.plug"}, device_id(hass, "leak"): MUST}
    od = await add_off_duty(hass, rules, notify=[PHONE])
    await evaluate(hass, od)
    hass.states.async_set("switch.plug", "off")
    _gone(hass, "freezer", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    await evaluate(hass, od)
    assert sorted(c["title"] for c in sent) == ["Freezer is switched off", "Leak is missing"]


async def test_the_setting_is_saved_from_the_panel_and_the_options(hass: HomeAssistant, hass_ws_client: Any) -> None:
    _, od = await _shelly(hass, ["freezer"])
    assert od.runtime_data.group_alerts
    client = await hass_ws_client(hass)
    await client.send_json_auto_id(
        {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "group_alerts": False}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    assert od.options["group_alerts"] is False and not od.runtime_data.group_alerts
    result = await hass.config_entries.options.async_init(od.entry_id)
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    defaults = {"boot_delay": 60, "missing_minutes": 5, "not_back_minutes": 10, "notify": [], "notify_repeat": 0}
    await hass.config_entries.options.async_configure(
        result["flow_id"], {**defaults, "suggestions": True, "show_reason": False, "group_alerts": True}
    )
    await hass.async_block_till_done()
    assert od.options["group_alerts"] is True


# ---------------------------------------------------------------------- everything


async def _house(hass: HomeAssistant, **options: Any) -> MockConfigEntry:
    """Three devices that must stay on, from three integrations."""
    install_fake(hass)
    keys = ["freezer", "leak", "smoke"]
    for key in keys:
        await add_fake_entry(hass, [key])
    return await add_off_duty(hass, {device_id(hass, key): MUST for key in keys}, notify=[PHONE], **options)


async def test_everything_at_once_is_one_alert(hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list) -> None:
    od = await _house(hass)
    events = async_capture_events(hass, EVENT_MISSING)
    _gone(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert [c["title"] for c in sent] == ["Everything went missing at once"]
    assert (
        sent[0]["message"].startswith("Check the network or the power.")
        and "3 (Freezer, Leak, Smoke)" in (sent[0]["message"])
    )
    assert _issues(hass) == ["cause_everything_all"]
    assert [e.data["cause"] for e in events] == [{"kind": "everything", "name": ""}] * 3
    assert od.runtime_data.log[1]["name"] == "Off Duty"
    _back(hass, "freezer", "leak", "smoke")
    await evaluate(hass, od)
    assert [c["title"] for c in sent][1:] == ["The devices are back online"]


async def test_two_of_three_are_never_everything(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    od = await _house(hass)
    _gone(hass, "freezer", "leak")
    await evaluate(hass, od)
    await _wait(hass, od, freezer, 5)
    assert sorted(c["title"] for c in sent) == ["Freezer is missing", "Leak is missing"]
