"""Lent out: a device that is off duty by hand because somebody else has it (loans.py). The name is private."""

from __future__ import annotations

import json
import logging
from datetime import date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import intent
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util

from custom_components.off_duty import loans
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.intent import INTENT_LIST, INTENT_STATUS

from .test_charge import DAY, HOUR, PHONE, START, House
from .test_readers import _call, _connect

# Nothing else in a test house is called this.
MARK = "Quillonzz"
RULE = {"rule": "plug_off", "entity": "switch.mower_plug"}
OVERRIDE = {"until": None, "until_seen": False}
TITLE = "Due back"


def day(days: int) -> date:
    return dt_util.as_local(dt_util.utcnow()).date() + timedelta(days=days)


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


def shown(house: House, index: int = 0) -> dict[str, Any]:
    return house.manager._device_snapshot(house.manager.devices[house.ids[index]])


async def lend(house: House, days: int = 10, to: str = MARK) -> None:
    await house.manager.async_lend(house.ids, to, day(days))
    await house.look()


# --------------------------------------------------------------------- what is kept


def test_the_shape_an_older_version_can_read() -> None:
    """v1.0.1 reads `until`, `until_seen` and `holiday`, and copies the rest: set by hand until somebody wakes it."""
    override = loans.lend(None, MARK, date(2026, 10, 1), START)
    assert {key: value for key, value in override.items() if key != "lent"} == OVERRIDE
    # Lent for longer: since when stays.
    later = loans.lend(override, "", date(2026, 11, 1), START + 9 * DAY)
    assert later["lent"]["since"] == START.isoformat() and later["lent"]["back"] == "2026-11-01"


def test_due_from_ten_in_the_morning_at_home() -> None:
    home = dt_util.get_default_time_zone()
    override = loans.lend(None, "", date(2026, 10, 1), START)
    assert loans.look(override, datetime(2026, 10, 1, 9, 59, tzinfo=home)) is None
    due = loans.look(override, datetime(2026, 10, 1, 10, 0, tzinfo=home))
    assert due and loans.to_tell(due) and not loans.to_tell(loans.told(due))
    # A new one each time: the undo compares them. And only once.
    assert not loans.is_due(override) and loans.look(due, datetime(2026, 12, 1, tzinfo=home)) is None


@pytest.mark.parametrize("lent", [None, "x", [], {}, {"back": 5}, {"back": "soon"}, {"to": MARK}])
def test_a_store_that_is_not_right_is_set_by_hand(lent: Any) -> None:
    override = {**OVERRIDE, "lent": lent}
    assert loans.loan(override) is None and loans.shown(override) is None
    assert loans.look(override, START) is None and not loans.is_due(override)


# --------------------------------------------------------------------- a loan


async def test_one_reminder_and_nothing_is_woken(house: House) -> None:
    await house.start(notify=[PHONE, "notify.persistent_notification"])
    await lend(house)
    assert house.state.off_duty and house.state.unloaded and house.state.reason == "Set by hand"
    assert shown(house)["lent"] == {
        "to": MARK,
        "back": day(10).isoformat(),
        "since": START.isoformat(),
        "due": False,
    }
    await house.pass_time(9 * DAY)
    assert house.told() == []
    await house.pass_time(DAY + 3 * HOUR, HOUR)
    assert house.told() == [(TITLE, "Lent out, and due back now:\nRobot Mower")] * 2
    assert shown(house)["lent"]["due"] and house.state.off_duty
    await house.pass_time(30 * DAY)
    assert house.told() == [] and house.state.off_duty
    # It is back: its rule decides again, and the message goes.
    await house.do("clear", device_id=house.ids)
    assert not house.state.off_duty and shown(house)["lent"] is None
    assert house.sent == [
        ("mobile_app_pixel", {"message": "clear_notification", "data": {"tag": "off_duty_lent"}}),
        ("dismiss", {"notification_id": "off_duty_lent"}),
    ]


async def test_lent_for_longer(house: House) -> None:
    await house.start()
    await lend(house, 2)
    await house.pass_time(3 * DAY)
    assert len(house.told()) == 1
    await lend(house, 5, "")
    assert [sent["message"] for _, sent in house.sent] == ["clear_notification"]
    assert shown(house)["lent"] == {"to": "", "back": day(5).isoformat(), "since": START.isoformat(), "due": False}
    house.sent.clear()
    await house.pass_time(6 * DAY)
    assert len(house.told()) == 1


async def test_several_on_one_day_are_one_message(house: House) -> None:
    await house.start(names=("robot_mower", "bike"))
    await lend(house, 2)
    await house.pass_time(3 * DAY)
    assert house.told() == [(TITLE, "Lent out, and due back now:\nRobot Mower\nBike")]
    await house.do("wake", device_id=house.ids[:1])
    assert house.sent == []
    await house.do("wake", device_id=house.ids[1:])
    assert len(house.sent) == 1


async def test_it_waits_for_the_end_of_do_not_disturb(house: House) -> None:
    options = {"do_not_disturb": True, "do_not_disturb_from": "08:00", "do_not_disturb_to": "16:00"}
    await house.start(**options)
    await lend(house, 1)
    hours = []
    for _ in range(3 * 24):
        await house.pass_time(HOUR)
        hours += [dt_util.as_local(dt_util.utcnow()).hour for _ in house.told()]
    assert hours == [16]


async def test_a_wake_ends_it_and_a_wake_for_a_while_does_not(house: House) -> None:
    await house.start()
    await lend(house)
    await house.do("wake", device_id=house.ids, minutes=30)
    assert not house.state.off_duty and shown(house)["lent"]
    await house.pass_time(HOUR, HOUR)
    assert house.state.off_duty and shown(house)["lent"]["to"] == MARK
    await house.do("wake", device_id=house.ids)
    assert not house.state.off_duty and house.manager.overrides == {}


async def test_what_does_not_end_it(house: House, hass: HomeAssistant) -> None:
    """An automation that sets it off again, a holiday, a pause, and its own rule that ends."""
    await house.start()
    await lend(house)
    await house.do("set", device_id=house.ids, until=day(1).isoformat())
    await house.do("start_holiday", device_id=house.ids)
    await house.do("end_holiday")
    await house.do("pause")
    await house.do("resume")
    await house.switch(False)
    await house.switch(True)
    await house.pass_time(3 * DAY)
    assert house.state.off_duty and shown(house)["lent"]["to"] == MARK
    # Turning off the switch for what is set by hand gives it back to its rule, as for anything set by hand.
    manual = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{house.ids[0]}_manual")
    assert hass.states.get(manual).state == "on"
    await hass.services.async_call("switch", "turn_off", {"entity_id": manual}, blocking=True)
    assert house.manager.overrides == {}


# --------------------------------------------------------------------- what it survives


async def test_a_reload_undo_and_another_rule(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start()
    await lend(house)
    before = shown(house)["lent"]
    await house.reload()
    assert shown(house)["lent"] == before
    client = await _connect(hass, hass_ws_client, hass_admin_user)

    async def call(command: str, **data: Any) -> Any:
        answer = await _call(client, command, device_id=house.ids[0], **data)
        assert answer["success"], answer
        await hass.async_block_till_done()
        await house.look()
        return answer["result"]

    # Another kind of rule does not bring it back.
    await call("rule/set", rule={"rule": "manual"})
    assert shown(house)["lent"] == before and house.state.off_duty
    undo = (await call("rule/remove"))["undo"]
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": undo})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    await house.look()
    assert shown(house)["lent"] == before and house.state.off_duty
    # An end that is chosen in its editor takes its place.
    await call("rule/set", rule={"rule": "manual"}, set={"until": day(3).isoformat()})
    assert shown(house)["lent"] is None and house.state.reason.startswith("Set by hand until")
    # One that must stay on is not away.
    await house.manager.async_lend(house.ids, MARK, day(3))
    await call("rule/set", rule={"rule": "must_stay_on"})
    assert house.manager.overrides == {}


async def test_a_deleted_rule_takes_the_message_away(house: House, hass: HomeAssistant) -> None:
    await house.start()
    await lend(house, 1)
    await house.pass_time(2 * DAY)
    house.sent.clear()
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": {}})
    await hass.async_block_till_done()
    await house.look()
    assert [sent["message"] for _, sent in house.sent] == ["clear_notification"]


# --------------------------------------------------------------------- the command


async def test_the_command(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User, caplog: pytest.LogCaptureFixture
) -> None:
    # On debug Home Assistant writes everything that is sent.
    caplog.set_level(logging.INFO)
    await house.start(names=("robot_mower", "bike"))
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    good = {"device_id": house.ids, "to": f"  {MARK} ", "back": day(3).isoformat()}
    for wrong in (
        {"to": MARK * 10},
        {"to": [MARK]},
        {"back": day(-1).isoformat()},
        {"back": day(731).isoformat()},
        {"device_id": [*house.ids, "nothing"]},
        {"device_id": []},
    ):
        assert not (await _call(client, "lend", **{**good, **wrong}))["success"], wrong
    assert house.manager.overrides == {}
    # Home Assistant writes what a command refuses in its log.
    assert MARK not in caplog.text
    assert (await _call(client, "lend", **good))["success"]
    await hass.async_block_till_done()
    assert [shown(house, index)["lent"]["to"] for index in (0, 1)] == [MARK, MARK]


async def test_not_for_one_that_must_stay_on(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start({"rule": "must_stay_on"})
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    answer = await _call(client, "lend", device_id=house.ids, back=day(3).isoformat())
    assert answer["error"]["code"] == "not_found" and house.manager.overrides == {}


# --------------------------------------------------------------------- the name


async def test_the_name_is_nowhere_but_in_the_panel_of_an_administrator(
    house: House,
    hass: HomeAssistant,
    hass_ws_client: Any,
    hass_admin_user: User,
    caplog: pytest.LogCaptureFixture,
) -> None:
    caplog.set_level(logging.INFO)
    events: list[str] = []
    hass.bus.async_listen(MATCH_ALL, lambda event: events.append(repr(event.data)))
    await async_setup_component(hass, "homeassistant", {})
    await async_setup_component(hass, "intent", {})
    await house.start(show_reason=True, notify=[PHONE, "notify.persistent_notification"], summary=True)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    assert (await _call(client, "lend", device_id=house.ids, to=MARK, back=day(1).isoformat()))["success"]
    await hass.async_block_till_done()

    async def everywhere() -> dict[str, str]:
        full = house.manager.snapshot()
        found = {
            "states": repr(
                [(state.entity_id, state.state, dict(state.attributes)) for state in hass.states.async_all()]
            ),
            "log": repr(house.manager.log),
            "titles": repr([entry.title for entry in hass.config_entries.async_entries()]),
            "options": repr([dict(entry.options) for entry in hass.config_entries.async_entries()]),
            "diagnostics": json.dumps(await async_get_config_entry_diagnostics(hass, house.od), default=str),
            "reader": json.dumps([for_reader(full), log_for_reader(house.manager.log)]),
            "summary": repr(await house.manager.summary._text(house.manager.summary.gather(dt_util.utcnow()))),
            "sent": repr(house.sent),
            "events": repr(events),
            "home assistant's log": caplog.text,
        }
        calendars = [state.entity_id for state in hass.states.async_all("calendar")]
        assert calendars
        found["calendar"] = repr(
            await hass.services.async_call(
                "calendar",
                "get_events",
                {"entity_id": calendars, "duration": {"days": 30}},
                blocking=True,
                return_response=True,
            )
        )
        for kind, slots in ((INTENT_LIST, {}), (INTENT_STATUS, {"name": {"value": "Robot Mower"}})):
            found[kind] = repr((await intent.async_handle(hass, "test", kind, slots)).as_dict())
        assert MARK in json.dumps(full)
        return found

    async def asked(command: str, **data: Any) -> str:
        return json.dumps(await _call(client, command, **data))

    for command, data in (("log", {}), ("timeline", {}), ("export", {}), ("why", {"device_id": house.ids[0]})):
        answer = await asked(command, **data)
        assert MARK not in answer, command
    for name, text in (await everywhere()).items():
        assert MARK not in text, name
    # And again once it is due, back, and set by hand in another way.
    await house.pass_time(2 * DAY)
    assert house.sent
    for name, text in (await everywhere()).items():
        assert MARK not in text, name
    await house.do("clear", device_id=house.ids)
    assert MARK not in json.dumps(house.manager._data())


def test_only_an_administrator_reads_that_it_is_lent() -> None:
    """The panel of somebody who only looks has "Set by hand"."""
    device = {"id": "a", "name": "A", "reason": "Set by hand", "lent": {"to": MARK, "back": "2026-10-01"}, "rule": {}}
    (seen,) = for_reader({"devices": [{**device, "forgotten": {"days": 200}}]})["devices"]
    assert seen["lent"] is None and seen["forgotten"] is None and seen["reason"] == "Set by hand"


def test_no_action_takes_a_name() -> None:
    """What an action is called with is an event every user can listen to."""
    services = (Path(loans.__file__).parent / "services.yaml").read_text()
    assert "lend" not in services and "lent" not in services
