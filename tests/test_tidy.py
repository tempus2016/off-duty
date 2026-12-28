"""Tidy-up advice (tidy.py): one rule for a room or a label in place of the same rule on each of its devices."""

from __future__ import annotations

from typing import Any

import pytest
from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util

from custom_components.off_duty.groups import members
from custom_components.off_duty.versions import history

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_start_order import House, house  # noqa: F401

PLUG = {"rule": "plug_off", "entity": "switch.plug"}
WINTER = {"rule": "dates", "start": "11-01", "end": "03-31"}
MUST = {"rule": "must_stay_on"}
KEYS = ("lamp", "speakers", "monitor", "printer", "heater", "clock")


@pytest.fixture
async def studio(hass: HomeAssistant) -> dict[str, str]:
    """Six devices, and the first five of them in the studio."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    for key in KEYS:
        await add_fake_entry(hass, [key])
    found = {key: device_id(hass, key) for key in KEYS}
    ar.async_get(hass).async_create("Studio")
    for key in KEYS[:5]:
        _move(hass, found[key])
    return found


def _move(hass: HomeAssistant, device: str, area: str | None = "studio") -> None:
    dr.async_get(hass).async_update_device(device, area_id=area)


def _tag(hass: HomeAssistant, device: str, *labels: str) -> None:
    dr.async_get(hass).async_update_device(device, labels=set(labels))


def _advice(od: Any) -> list[dict[str, Any]]:
    return od.runtime_data.snapshot()["suggestions"]["tidy"]


async def _call(hass: HomeAssistant, client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    answer = await client.receive_json()
    await hass.async_block_till_done()
    return answer


def _taken(item: dict[str, Any]) -> dict[str, Any]:
    return {item["kind"]: item["id"], "devices": item["devices"], "rule": item["rule"]}


def _five(studio: dict[str, str], rule: dict = PLUG, **others: dict) -> dict[str, dict]:
    return {studio[key]: others.get(key, rule) for key in KEYS[:5]}


# ---------------------------------------------------------------------- when it is suggested


async def test_five_devices_of_one_room(hass: HomeAssistant, studio: dict[str, str]) -> None:
    od = await add_off_duty(hass, _five(studio))
    (item,) = _advice(od)
    assert {**item, "devices": set(item["devices"])} == {
        "kind": "area",
        "id": "studio",
        "name": "Studio",
        "rule": PLUG,
        "devices": {studio[key] for key in KEYS[:5]},
        "others": [],
        "stay_on": 0,
    }


async def test_who_differs_is_named_and_what_must_stay_on_is_only_counted(
    hass: HomeAssistant, studio: dict[str, str]
) -> None:
    od = await add_off_duty(hass, _five(studio, heater={**PLUG, "boot_delay": 90}))
    (item,) = _advice(od)
    assert (len(item["devices"]), item["others"], item["stay_on"]) == (4, [studio["heater"]], 0)
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": _five(studio, heater=MUST)})
    await hass.async_block_till_done()
    (item,) = _advice(od)
    assert (len(item["devices"]), item["others"], item["stay_on"]) == (4, [], 1)


@pytest.mark.parametrize(
    "rule",
    [
        MUST,
        {"rule": "manual"},
        {"rule": "switch"},
        {**PLUG, "whole_integration": True},
        {**PLUG, "wake_switch": "switch.plug"},
        {**PLUG, "stored_at": "Loft"},
        {**PLUG, "boot_auto": True},
        {**PLUG, "start_after": ["another device"]},
        {**PLUG, "trial_until": "2099-01-01T00:00:00+00:00"},
        # In edited storage.
        {"rule": "something new"},
        {**PLUG, "entity": None},
    ],
)
async def test_a_rule_a_room_cannot_have(hass: HomeAssistant, studio: dict[str, str], rule: dict) -> None:
    od = await add_off_duty(hass, {})
    scanner = od.runtime_data.scanner
    from custom_components.off_duty.tidy import advice, alike

    assert advice(hass, _five(studio, rule), [], set(), alike(_five(studio, rule))) == []
    assert scanner.tidy() == []


async def test_not_when_a_device_there_would_get_a_rule(hass: HomeAssistant, studio: dict[str, str]) -> None:
    rules = _five(studio)
    del rules[studio["heater"]]
    od = await add_off_duty(hass, rules)
    assert _advice(od) == []
    # In another room it is out of the way.
    _move(hass, studio["heater"], None)
    await hass.async_block_till_done()
    assert len(_advice(od)[0]["devices"]) == 4
    # And disabled it never gets a rule.
    _move(hass, studio["heater"])
    assert _advice(od) == []
    dr.async_get(hass).async_update_device(studio["heater"], disabled_by=dr.DeviceEntryDisabler.USER)
    assert len(_advice(od)[0]["devices"]) == 4


async def test_not_with_three_and_not_with_another_rule_there(hass: HomeAssistant, studio: dict[str, str]) -> None:
    od = await add_off_duty(hass, _five(studio, heater=WINTER, printer=WINTER))
    assert _advice(od) == []
    # The room has a rule already: another one is never replaced, and the same one takes the devices in.
    for rule, count in ((WINTER, 0), (PLUG, 1)):
        options = {**od.options, "devices": _five(studio), "groups": [{"area": "studio", **rule}]}
        hass.config_entries.async_update_entry(od, options=options)
        await hass.async_block_till_done()
        assert len(_advice(od)) == count


async def test_a_label_that_comes_first_is_in_the_way(hass: HomeAssistant, studio: dict[str, str]) -> None:
    """Without its own rule the lamp would get the one of its label, not the one of the room."""
    summer = lr.async_get(hass).async_create("Summer").label_id
    _tag(hass, studio["lamp"], summer)
    od = await add_off_duty(hass, _five(studio), groups=[{"label": summer, **WINTER}])
    assert _advice(od) == []
    # The same rule: it would work, but the lamp would not have it from the room.
    hass.config_entries.async_update_entry(od, options={**od.options, "groups": [{"label": summer, **PLUG}]})
    await hass.async_block_till_done()
    assert _advice(od) == []


async def test_a_device_is_in_one_advice_and_the_one_with_most_goes_first(
    hass: HomeAssistant, studio: dict[str, str]
) -> None:
    label = lr.async_get(hass).async_create("Desk").label_id
    for key in KEYS:
        _tag(hass, studio[key], label)
    od = await add_off_duty(hass, {device: PLUG for device in studio.values()})
    (item,) = _advice(od)
    assert (item["kind"], len(item["devices"])) == ("label", 6)
    # The label that asks for suggestions says nothing about what belongs together.
    lr.async_get(hass).async_create("Off duty")
    for key in KEYS:
        _tag(hass, studio[key], "off_duty")
    assert _advice(od)[0]["kind"] == "area"


async def test_off_with_the_suggestions(hass: HomeAssistant, studio: dict[str, str]) -> None:
    od = await add_off_duty(hass, _five(studio), suggestions=False)
    assert _advice(od) == []


# ---------------------------------------------------------------------- accepting it


async def test_accepting_moves_the_rule_and_changes_nothing_else(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    hass.states.async_set("switch.plug", "off")
    od = await add_off_duty(hass, _five(studio, {**PLUG, "note": "Studio plug"}, heater=WINTER))
    await evaluate(hass, od)
    manager = od.runtime_data
    await manager.async_wake([studio["lamp"]])
    await evaluate(hass, od)
    before = {device: state.saved() for device, state in manager.devices.items()}
    assert before[studio["speakers"]]["off_duty"] and not before[studio["lamp"]]["off_duty"]
    states = {e.entry_id: e.state for e in hass.config_entries.async_entries("fakedev")}
    log, client = len(manager.log), await hass_ws_client(hass)
    options = dict(od.options)

    (item,) = _advice(od)
    answer = await _call(hass, client, "tidy/accept", **_taken(item))
    assert answer["success"], answer
    assert od.options["devices"] == {studio["heater"]: WINTER}
    assert od.options["groups"] == [{"area": "studio", **PLUG, "note": "Studio plug"}]
    manager = od.runtime_data
    assert {k: s.source.key for k, s in manager.devices.items() if s.source} == dict.fromkeys(
        item["devices"], "area:studio"
    )

    def kept(saved: dict[str, Any]) -> dict[str, Any]:
        return {key: value for key, value in saved.items() if key not in ("checks", "used_at")}

    assert {device: kept(state.saved()) for device, state in manager.devices.items()} == {
        device: kept(saved) for device, saved in before.items()
    }
    assert states == {e.entry_id: e.state for e in hass.config_entries.async_entries("fakedev")}
    assert len(manager.log) == log
    assert _advice(od) == []
    assert history(hass).of(studio["lamp"]) == [] and len(history(hass).of("area:studio")) == 1

    answer = await _call(hass, client, "undo", undo=answer["result"]["undo"])
    assert answer["success"], answer
    assert dict(od.options) == options
    assert history(hass).of(studio["lamp"]) and history(hass).of("area:studio") == []
    manager = od.runtime_data
    assert manager.devices[studio["speakers"]].off_duty and not manager.devices[studio["lamp"]].off_duty
    assert len(manager.log) == log


async def test_a_device_can_wait_for_one_that_gets_the_rule_of_the_room(
    house: House,  # noqa: F811
    hass: HomeAssistant,
    hass_ws_client: Any,
) -> None:
    """The camera waits for the NAS (`start_after`), also when the NAS loses its own rule in the middle of it."""
    keys = ("nas", "router", "tv", "lamp", "camera")
    rule = {"rule": "plug_off", "entity": "switch.hall", "boot_delay": 20}
    hass.states.async_set("switch.hall", "off")
    await house.start(keys=keys, rules=dict.fromkeys(keys, rule))
    first = {**rule, "start_after": [house.ids["nas"]], "boot_delay": 0}
    devices = {**house.od.options["devices"], house.ids["camera"]: first}
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": devices})
    await house.look()
    ar.async_get(hass).async_create("Studio")
    for key in keys:
        _move(hass, house.ids[key])
    (item,) = _advice(house.od)
    assert (len(item["devices"]), item["others"]) == (4, [house.ids["camera"]])

    house.mark()
    hass.states.async_set("switch.hall", "on")
    await house.look()
    assert house.shown("camera")["waits_for"] == [house.ids["nas"]]
    client = await hass_ws_client(hass)
    answer = await _call(hass, client, "tidy/accept", **_taken(item))
    assert answer["success"], answer
    await house.look()
    assert house.od.options["devices"] == {house.ids["camera"]: first}
    assert house.shown("nas")["from"]["id"] == "studio"
    assert house.shown("camera")["waits_for"] == [house.ids["nas"]] and house.starts == []
    await house.go(40)
    started = [key for key, _ in house.starts]
    assert started.index("nas") < started.index("camera") and house.log("not_waited") == []

    # And its rule can still be saved: what it waits for is watched, with the rule of the room.
    saved = await _call(hass, client, "rule/set", device_id=house.ids["camera"], rule={**first, "boot_delay": 5})
    assert saved["success"], saved


async def test_what_was_set_by_hand_after_it_stays_through_the_undo(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, _five(studio))
    client = await hass_ws_client(hass)
    key = (await _call(hass, client, "tidy/accept", **_taken(_advice(od)[0])))["result"]["undo"]
    manager = od.runtime_data
    await manager.async_set([studio["lamp"]], None, False)
    await hass.async_block_till_done()
    assert manager.devices[studio["lamp"]].off_duty
    assert (await _call(hass, client, "undo", undo=key))["success"]
    await evaluate(hass, od)
    assert od.runtime_data.devices[studio["lamp"]].off_duty


async def test_only_what_was_shown_is_accepted(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, _five(studio))
    client = await hass_ws_client(hass)
    good = _taken(_advice(od)[0])
    options = dict(od.options)
    for bad in (
        {**good, "devices": good["devices"][:4]},
        {**good, "rule": WINTER},
        {**good, "area": "attic"},
        {"label": "studio", "devices": good["devices"], "rule": PLUG},
        {"devices": good["devices"], "rule": PLUG},
    ):
        assert (await _call(hass, client, "tidy/accept", **bad))["error"]["code"] == "tidy_changed"
    # Somebody put a device without a rule in that room meanwhile.
    _move(hass, studio["clock"])
    assert (await _call(hass, client, "tidy/accept", **good))["error"]["code"] == "tidy_changed"
    assert dict(od.options) == options


async def test_a_rule_that_cannot_be_saved_any_more_is_refused(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    """As a rule for a room that is saved in the editor: here it follows a device that is not watched."""
    rule = {"rule": "follows", "device": studio["clock"]}
    od = await add_off_duty(hass, _five(studio, rule))
    options = dict(od.options)
    answer = await _call(hass, await hass_ws_client(hass), "tidy/accept", **_taken(_advice(od)[0]))
    assert answer["error"]["code"] == "follow_gone"
    assert dict(od.options) == options


async def test_an_automation_that_is_gone_is_no_new_one(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, _five(studio, {**PLUG, "automations": ["automation.gone"]}))
    assert (await _call(hass, await hass_ws_client(hass), "tidy/accept", **_taken(_advice(od)[0])))["success"]


# ---------------------------------------------------------------------- ignoring it


async def test_ignored_for_good_until_asked_for(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, _five(studio))
    client = await hass_ws_client(hass)
    assert (await _call(hass, client, "tidy/ignore", area="attic"))["error"]["code"] == "not_found"
    assert (await _call(hass, client, "tidy/ignore", area="studio"))["success"]
    assert _advice(od) == []
    # Another rule, another name and a restart do not bring it back.
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": _five(studio, WINTER)})
    ar.async_get(hass).async_update("studio", name="Music room")
    await hass.async_block_till_done()
    shown = od.runtime_data.snapshot()["suggestions"]
    assert (shown["tidy"], shown["tidy_ignored"], shown["ignored"]) == ([], 1, 0)
    od.runtime_data.scanner.async_forget_ignored()
    (item,) = _advice(od)
    assert (item["id"], item["name"]) == ("studio", "Music room")
    # A room that is gone is not counted.
    od.runtime_data.scanner.async_ignore_tidy("area:attic")
    assert od.runtime_data.snapshot()["suggestions"]["tidy_ignored"] == 0
    ar.async_get(hass).async_delete("studio")
    await hass.async_block_till_done()
    assert _advice(od) == []


async def test_the_panel_hears_of_a_device_that_moved(
    hass: HomeAssistant, studio: dict[str, str], hass_ws_client: Any
) -> None:
    od = await add_off_duty(hass, _five(studio))
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/subscribe"})
    assert (await client.receive_json())["success"]
    assert len((await client.receive_json())["event"]["suggestions"]["tidy"][0]["devices"]) == 5
    _move(hass, studio["heater"], None)
    await hass.async_block_till_done()
    assert len((await client.receive_json())["event"]["suggestions"]["tidy"][0]["devices"]) == 4
    assert od.options.get("groups") is None


async def test_what_it_says_is_so(hass: HomeAssistant, studio: dict[str, str]) -> None:
    """For many homes: whatever is suggested gives every device the rule it has now, and none to another."""
    import random

    from custom_components.off_duty.tidy import MIN_ALIKE, advice, after, alike

    pick = random.Random(68)
    labels = [lr.async_get(hass).async_create(name).label_id for name in ("One", "Two")]
    pool = [PLUG, PLUG, PLUG, PLUG, {**PLUG, "boot_delay": 5}, WINTER, MUST, None]
    seen = 0
    for _ in range(400):
        for device in studio.values():
            _tag(hass, device, *(label for label in labels if pick.random() < 0.7))
            _move(hass, device, "studio" if pick.random() < 0.7 else None)
        own = {device: rule for device in studio.values() if (rule := pick.choice(pool))}
        places = [{"label": labels[0]}, {"label": labels[1]}, {"area": "studio"}]
        groups = [{**place, **pick.choice([PLUG, WINTER])} for place in places if pick.random() < 0.2]
        rules = {k: rule for k, (rule, _) in members(hass, own, groups).items()} | own
        for item in advice(hass, own, groups, set(), alike(own)):
            seen += 1
            rest, new = after(own, groups, item)
            resolved = members(hass, rest, new)
            assert {k: rule for k, (rule, _) in resolved.items()} | rest == rules
            assert {resolved[k][1].key for k in item["devices"]} == {f"{item['kind']}:{item['id']}"}
            assert len(item["devices"]) >= MIN_ALIKE
    assert seen > 10


async def test_two_hundred_devices_in_time(hass: HomeAssistant, studio: dict[str, str]) -> None:
    from custom_components.off_duty.tidy import advice, alike

    own = {f"device{index}": {**PLUG, "note": str(index % 40)} for index in range(200)} | _five(studio)
    began = dt_util.utcnow()
    rules = alike(own)
    assert len(advice(hass, own, [], set(), rules)) == 1
    assert (dt_util.utcnow() - began).total_seconds() < 2
