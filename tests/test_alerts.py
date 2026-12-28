"""Alerts: who is told what when a device goes missing or does not come back."""

from __future__ import annotations

from datetime import timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir

from custom_components.off_duty.alerts import targets
from custom_components.off_duty.const import DOMAIN

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PHONE = "notify.mobile_app_pixel"
MUST = {"rule": "must_stay_on"}
PLUG = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 0}


@pytest.fixture
def sent(hass: HomeAssistant) -> list[dict[str, Any]]:
    calls: list[dict[str, Any]] = []

    async def record(call: ServiceCall) -> None:
        calls.append(dict(call.data))

    hass.services.async_register("notify", "mobile_app_pixel", record)
    return calls


def _issue(hass: HomeAssistant, kind: str, dev: str) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{kind}_{dev}")


async def test_missing_device_is_told_once_and_again_when_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(hass, {dev: MUST}, notify=[PHONE])
    hass.states.async_set("sensor.freezer", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    assert [c["title"] for c in sent] == ["Freezer is missing"]
    assert sent[0]["message"] == "It must stay on, but has been unavailable for 5 min."
    # The buttons under it have tests of their own: see test_buttons.py.
    actions = sent[0]["data"].pop("actions")
    assert [a["title"] for a in actions] == ["It is off on purpose", "Working on it"]
    assert sent[0]["data"] == {"tag": f"off_duty_{dev}", "url": "/off-duty", "clickAction": "/off-duty"}
    freezer.tick(timedelta(hours=9))
    await evaluate(hass, od)
    await hass.config_entries.async_reload(od.entry_id)
    await evaluate(hass, od)
    assert len(sent) == 1
    hass.states.async_set("sensor.freezer", "-18")
    await evaluate(hass, od)
    assert [c["title"] for c in sent] == ["Freezer is missing", "Freezer is back online"]


async def test_repeats_until_the_issue_is_ignored(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(hass, {dev: MUST}, notify=[PHONE], notify_repeat=2)
    hass.states.async_set("sensor.freezer", "unavailable")
    await evaluate(hass, od)
    for minutes, count in ((5, 1), (119, 1), (1, 2), (60, 2), (60, 3)):
        freezer.tick(timedelta(minutes=minutes))
        await evaluate(hass, od)
        assert len(sent) == count
    assert sent[-1]["message"] == "It must stay on, but has been unavailable for 4 hours."
    ir.async_ignore_issue(hass, DOMAIN, f"missing_{dev}", True)
    freezer.tick(timedelta(hours=5))
    await evaluate(hass, od)
    assert len(sent) == 3


async def test_device_that_does_not_come_back(hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: PLUG}, notify=[PHONE])
    events: list[bool] = []
    hass.bus.async_listen("off_duty_not_back", lambda e: events.append(e.data["not_back"]))
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED

    hass.data[f"{FAKE}_fail"] = True
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    freezer.tick(timedelta(minutes=9))
    await evaluate(hass, od)
    assert not sent
    freezer.tick(timedelta(minutes=1, seconds=1))
    await evaluate(hass, od)
    assert [c["title"] for c in sent] == ["Lounge Tv did not come back"]
    assert _issue(hass, "not_back", dev)
    assert od.runtime_data.snapshot()["devices"][0]["not_back"]

    hass.data.pop(f"{FAKE}_fail")
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert not _issue(hass, "not_back", dev)
    assert sent[-1]["title"] == "Lounge Tv is back online"
    assert events == [True, False]
    # Going offline later is not Off Duty's business.
    hass.states.async_set("sensor.lounge_tv", "unavailable")
    freezer.tick(timedelta(hours=1))
    await evaluate(hass, od)
    assert len(sent) == 2


@pytest.mark.parametrize("why", ["off again", "woken", "turned off"])
async def test_no_alert_when_nobody_expects_it_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list, why: str
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: PLUG}, notify=[PHONE], not_back_minutes=0 if why == "turned off" else 10)
    await evaluate(hass, od)
    hass.data[f"{FAKE}_fail"] = True
    if why == "woken":
        await od.runtime_data.async_wake([dev])
    else:
        hass.states.async_set("switch.plug", "on")
        await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    if why == "off again":
        hass.states.async_set("switch.plug", "off")
    freezer.tick(timedelta(minutes=20))
    await evaluate(hass, od)
    assert not sent
    assert not _issue(hass, "not_back", dev)


async def test_going_off_duty_ends_the_alert_without_saying_it_is_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: PLUG}, notify=[PHONE])
    await evaluate(hass, od)
    hass.data[f"{FAKE}_fail"] = True
    hass.states.async_set("switch.plug", "on")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=11))
    await evaluate(hass, od)
    # The alert and its issue outlive a reload.
    await hass.config_entries.async_reload(od.entry_id)
    await evaluate(hass, od)
    assert len(sent) == 1
    assert _issue(hass, "not_back", dev)
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    assert len(sent) == 1
    assert not _issue(hass, "not_back", dev)


async def test_a_device_somebody_disabled_is_not_missing(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, sent: list
) -> None:
    install_fake(hass)
    entry = await add_fake_entry(hass, ["freezer"])
    od = await add_off_duty(hass, {device_id(hass, "freezer"): MUST}, notify=[PHONE])
    await hass.config_entries.async_set_disabled_by(entry.entry_id, ConfigEntryDisabler.USER)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    freezer.tick(timedelta(hours=1))
    await evaluate(hass, od)
    assert not sent


async def test_a_notifier_that_fails_is_logged(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    async def fail(call: ServiceCall) -> None:
        raise HomeAssistantError("no network")

    hass.services.async_register("notify", "mobile_app_pixel", fail)
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    od = await add_off_duty(hass, {device_id(hass, "freezer"): MUST}, notify=[PHONE])
    hass.states.async_set("sensor.freezer", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert [(line["action"], line["reason"]) for line in od.runtime_data.log] == [
        ("missing", "Unavailable for 5 min"),
        ("notify_failed", f"{PHONE}: no network"),
    ]


async def test_targets_and_test_message(hass: HomeAssistant, sent: list, hass_ws_client: Any) -> None:
    async def nothing(call: ServiceCall) -> None:
        """Any notifier."""

    entity_calls: list[dict] = []

    async def record(call: ServiceCall) -> None:
        entity_calls.append(dict(call.data))

    for name in ("notify", "persistent_notification"):
        hass.services.async_register("notify", name, nothing)
    hass.services.async_register("notify", "send_message", record)
    er.async_get(hass).async_get_or_create("notify", "mobile_app", "x", suggested_object_id="pixel")
    hass.states.async_set("notify.pixel", "unknown")
    hass.states.async_set("notify.siren", "unknown", {"friendly_name": "Siren"})
    assert [t["id"] for t in targets(hass)] == [PHONE, "notify.persistent_notification", "notify.siren"]
    assert targets(hass)[0]["name"] == "Pixel"

    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)

    async def call(command: str, **data: Any) -> dict:
        await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
        return await client.receive_json()

    assert (await call("notify/test", notify=[PHONE, "notify.siren"]))["success"]
    assert sent[0]["title"] == "TEST: Freezer is switched off"
    assert entity_calls[0]["entity_id"] in ("notify.siren", ["notify.siren"])
    assert "data" not in entity_calls[0]
    assert not (await call("notify/test", notify=["switch.plug"]))["success"]
    saved = await call(
        "settings", boot_delay=60, missing_minutes=5, not_back_minutes=0, notify=[PHONE], notify_repeat=4
    )
    assert saved["success"]
    await hass.async_block_till_done()
    assert (od.options["notify"], od.options["notify_repeat"], od.options["not_back_minutes"]) == ([PHONE], 4, 0)
