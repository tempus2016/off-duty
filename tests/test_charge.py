"""The reminder to charge the battery of a device that has been off duty for a long time (`charge_reminder`)."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.util import dt as dt_util

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.buttons import EVENT
from custom_components.off_duty.charge import DUE, IN_USE, Charge, last_look
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import DeviceState
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake
from .test_is_not import _version
from .test_readers import _connect
from .test_transfer import _file

PLUG = "switch.mower_plug"
RULE = {"rule": "plug_off", "entity": PLUG, "charge_reminder": 90}
PHONE, SECOND = "notify.mobile_app_pixel", "notify.mobile_app_iphone"
DAY, HOUR = timedelta(days=1), timedelta(hours=1)
# Eight in the morning in the time zone of the tests.
START = datetime(2026, 9, 1, 15, 0, tzinfo=UTC)


class House:
    """Some devices on one plug, two phones and Home Assistant's own notifications."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.sent: list[tuple[str, dict[str, Any]]] = []

    async def start(self, rule: dict = RULE, names: tuple[str, ...] = ("robot_mower",), **options: Any) -> None:
        self.freezer.move_to(START)
        install_fake(self.hass)
        for service in ("mobile_app_pixel", "mobile_app_iphone", "persistent_notification"):
            self.hass.services.async_register("notify", service, self._note(service))
        self.hass.services.async_register("persistent_notification", "dismiss", self._note("dismiss"))
        self.plug(True)
        for name in names:
            await add_fake_entry(self.hass, [name])
        self.ids = [device_id(self.hass, name) for name in names]
        options = {"notify": [PHONE], "boot_delay": 0, **options}
        self.od = await add_off_duty(self.hass, {i: rule for i in self.ids}, **options)
        await self.look()

    def _note(self, service: str) -> Any:
        async def note(call: ServiceCall) -> None:
            self.sent.append((service, dict(call.data)))

        return note

    def plug(self, on: bool) -> None:
        self.hass.states.async_set(PLUG, "on" if on else "off")

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    @property
    def state(self) -> DeviceState:
        return self.manager.devices[self.ids[0]]

    async def look(self) -> None:
        for _ in range(2):
            await self.manager.async_evaluate()
            await self.hass.async_block_till_done()

    async def switch(self, on: bool) -> None:
        self.plug(on)
        await self.look()

    async def pass_time(self, time: timedelta, step: timedelta = DAY) -> None:
        """Off Duty looks all the time, so a long time is not one step."""
        while time > timedelta(0):
            self.freezer.tick(min(step, time))
            time -= step
            await self.look()

    async def reload(self) -> None:
        await self.hass.config_entries.async_reload(self.od.entry_id)
        await self.look()

    async def do(self, action: str, **data: Any) -> None:
        await self.hass.services.async_call(DOMAIN, action, data, blocking=True)
        await self.look()

    def told(self) -> list[tuple[str, str]]:
        """What the phones got since the last time, but not that a message was taken away."""
        out = [(d["title"], d["message"]) for _, d in self.sent if d.get("title")]
        self.sent.clear()
        return out

    def lines(self) -> list[tuple[str, str]]:
        return [(x["action"], x["reason"]) for x in self.manager.log if x["action"].startswith("charge")]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


# --------------------------------------------------------------------- the count


def test_the_last_look_is_ten_in_the_morning_at_home() -> None:
    home = dt_util.get_default_time_zone()
    for hour, day in ((9, 1), (10, 2), (23, 2)):
        at = datetime(2026, 9, 2, hour, 0, tzinfo=home)
        assert dt_util.as_local(last_look(dt_util.as_utc(at))) == datetime(2026, 9, day, 10, 0, tzinfo=home)


def test_what_counts() -> None:
    now = START
    charge = Charge()
    assert charge.add(now, True, now - 5 * DAY) == "" and charge.days == 5
    charge.add(now + 3 * DAY, True, None)
    assert charge.days == 8
    # A short time on duty stops it, one that is not back yet says nothing, and a clock put back takes nothing.
    charge.add(now + 3 * DAY + 20 * HOUR, False, None)
    charge.add(now + 9 * DAY, None, None)
    charge.add(now + 8 * DAY, True, None)
    assert charge.days == 8 and charge.on == 20 * HOUR
    # A day on duty in all, and it begins again.
    assert charge.add(now + 8 * DAY + 4 * HOUR, False, None) == ""
    assert charge.days == 0 and not charge.on


def test_a_day_on_duty_ends_a_reminder() -> None:
    charge = Charge(off=90 * DAY, at=START, looked=START, due=True, told=90 * DAY)
    assert charge.add(START + DAY, False, None) == IN_USE
    assert not charge.due and not charge.off


def test_it_looks_once_a_day_and_tells_once_for_so_many_days() -> None:
    charge = Charge()
    charge.add(START, True, START - 200 * DAY)
    # The days were over already when it began: not before the next look.
    assert charge.look(START, 90) == ""
    found = []
    for hours in range(1, 100 * 24):
        now = START + hours * HOUR
        charge.add(now, True, None)
        if charge.look(now, 90) == DUE:
            found.append((charge.days, dt_util.as_local(now).hour))
    assert found == [(200, 10), (290, 10)]


@pytest.mark.parametrize(
    "stored",
    [None, "text", {}, {"at": None}, {"at": "2026-09-01T00:00:00+00:00", "looked": 5},
     {"off": "x", "on": 0, "told": 0, "due": True, "to_tell": True, "at": "2026-09-01T00:00:00+00:00", "looked": "2026-09-01T00:00:00+00:00"},
     {"off": 1, "on": 0, "told": 0, "due": True, "to_tell": True, "at": "2026-09-01T00:00:00", "looked": "2026-09-01T00:00:00"}],
)  # fmt: skip
def test_a_store_that_is_not_right_begins_again(stored: Any) -> None:
    assert Charge.restored(stored) == Charge()


def test_what_is_stored_comes_back() -> None:
    charge = Charge(95 * DAY, 3 * HOUR, START, START - HOUR, True, 90 * DAY, True)
    assert Charge.restored(json.loads(json.dumps(charge.saved()))) == charge


# --------------------------------------------------------------------- the reminder


async def test_one_reminder_and_done(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start(notify=[PHONE, "notify.persistent_notification"])
    await house.switch(False)
    await house.pass_time(89 * DAY)
    assert house.told() == [] and not house.state.charge.due
    await house.pass_time(2 * DAY)
    title, message = "Charge the battery of Robot Mower", "Robot Mower: off duty for 90 days."
    assert house.told() == [(title, message)] * 2
    # Not again, and the overview has it until somebody says so.
    await house.pass_time(30 * DAY)
    assert house.told() == [] and house.state.charge.due

    client = await _connect(hass, hass_ws_client, hass_admin_user)
    for _ in range(2):
        await client.send_json_auto_id({"type": "off_duty/charged", "device_id": house.ids[0]})
        assert (await client.receive_json())["success"]
    await client.send_json_auto_id({"type": "off_duty/charged", "device_id": "nothing"})
    assert (await client.receive_json())["error"]["code"] == "not_found"
    await hass.async_block_till_done()
    assert not house.state.charge.due and house.state.charge.days == 0
    assert [reason for _, reason in house.lines()][1:] == ["Somebody charged it"]
    # The message is taken away where that can be done.
    assert house.sent == [
        ("mobile_app_pixel", {"message": "clear_notification", "data": {"tag": "off_duty_charge"}}),
        ("dismiss", {"notification_id": "off_duty_charge"}),
    ]
    await house.pass_time(91 * DAY)
    assert len(house.told()) == 2


async def test_nobody_said_done(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7})
    await house.switch(False)
    await house.pass_time(29 * DAY)
    assert len(house.told()) == 4
    assert house.lines()[-1][1] == "Off duty for 28 days"


async def test_several_are_one_message_without_a_button(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7}, names=("robot_mower", "bike", "drill"))
    await house.switch(False)
    await house.pass_time(8 * DAY)
    ((_, sent),) = house.sent
    assert sent["title"] == "Charge 3 batteries" and "actions" not in sent["data"]
    assert [line.split(":")[0] for line in sent["message"].splitlines()] == ["Robot Mower", "Bike", "Drill"]
    house.sent.clear()
    # The message stays until the last one is charged.
    for index, left in enumerate((0, 0, 1)):
        assert house.manager.async_charged(house.ids[index])
        await house.hass.async_block_till_done()
        assert len(house.sent) == left


async def test_one_that_is_due_later_brings_the_others_along(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7}, names=("robot_mower", "bike"))
    await house.do("set", device_id=[house.ids[0]])
    await house.pass_time(3 * DAY)
    await house.do("set", device_id=[house.ids[1]])
    await house.pass_time(5 * DAY)
    assert [title for title, _ in house.told()] == ["Charge the battery of Robot Mower"]
    await house.pass_time(3 * DAY)
    assert [title for title, _ in house.told()] == ["Charge 2 batteries"]


async def test_without_a_place_to_send_it_to(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7}, notify=[])
    await house.switch(False)
    await house.pass_time(8 * DAY)
    assert house.sent == [] and house.state.charge.due and house.lines()


async def test_it_waits_for_the_end_of_do_not_disturb(house: House) -> None:
    # Somebody who sleeps by day.
    options = {"do_not_disturb": True, "do_not_disturb_from": "08:00", "do_not_disturb_to": "16:00"}
    await house.start({**RULE, "charge_reminder": 7}, **options)
    await house.switch(False)
    hours = []
    for _ in range(9 * 24):
        await house.pass_time(HOUR)
        hours += [dt_util.as_local(dt_util.utcnow()).hour for _ in house.told()]
    assert hours == [16]


# --------------------------------------------------------------------- the button on the phone


async def test_done_on_the_phone(house: House, hass: HomeAssistant) -> None:
    await house.start({**RULE, "charge_reminder": 30}, notify=[PHONE, SECOND], admins_control=True)
    await house.switch(False)
    await house.pass_time(31 * DAY)
    (button,) = house.sent[0][1]["data"]["actions"]
    assert button["title"] == "Done" and button["authenticationRequired"]
    house.sent.clear()
    # Charging is for the weekend after: later than the buttons of an alert work.
    await house.pass_time(6 * DAY)
    options = dict(house.od.options)
    hass.bus.async_fire(EVENT, {"action": button["action"]})
    await hass.async_block_till_done()
    assert not house.state.charge.due and house.od.options == options
    assert [service for service, sent in house.sent if sent["message"] == "clear_notification"] == [
        "mobile_app_pixel",
        "mobile_app_iphone",
    ]
    house.sent.clear()
    hass.bus.async_fire(EVENT, {"action": button["action"]})
    await hass.async_block_till_done()
    assert {title for title, _ in house.told()} == {"Robot Mower: already handled"}


async def test_no_button_when_they_are_turned_off(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7}, alert_buttons=False)
    await house.switch(False)
    await house.pass_time(8 * DAY)
    assert "actions" not in house.sent[0][1]["data"]


# --------------------------------------------------------------------- on duty in between


async def test_a_short_wake_loses_nothing(house: House) -> None:
    await house.start()
    await house.do("set", device_id=[house.ids[0]])
    await house.pass_time(50 * DAY)
    before = house.state.charge.off
    await house.do("wake", device_id=[house.ids[0]])
    assert not house.state.off_duty
    await house.pass_time(2 * HOUR, HOUR)
    await house.do("set", device_id=[house.ids[0]])
    assert house.state.charge.off == before
    await house.pass_time(41 * DAY)
    assert len(house.told()) == 1


async def test_a_device_in_use_is_never_asked_for(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7})
    for _ in range(40):
        await house.switch(False)
        await house.pass_time(10 * HOUR, HOUR)
        await house.switch(True)
        await house.pass_time(14 * HOUR, HOUR)
    assert house.told() == [] and house.lines() == []


async def test_a_day_on_duty_ends_the_reminder(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7})
    await house.switch(False)
    await house.pass_time(8 * DAY)
    await house.switch(True)
    await house.pass_time(2 * HOUR, HOUR)
    assert house.state.charge.due
    await house.pass_time(23 * HOUR, HOUR)
    assert not house.state.charge.due and house.lines()[-1] == ("charge_over", "It was on duty for a day")


async def test_a_pause_goes_on_counting_and_a_trial_never_starts(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7})
    await house.switch(False)
    await house.pass_time(2 * DAY)
    await house.do("pause")
    assert not house.state.off_duty
    await house.pass_time(6 * DAY)
    assert len(house.told()) == 1


async def test_a_rule_on_trial_counts_nothing(house: House) -> None:
    until = (START + 25 * DAY).isoformat()
    await house.start({**RULE, "charge_reminder": 7, "trial_until": until})
    await house.switch(False)
    await house.pass_time(20 * DAY)
    assert house.told() == [] and house.state.charge.days == 0


# --------------------------------------------------------------------- what it survives


async def test_a_reload_and_other_days_go_on(house: House, hass: HomeAssistant) -> None:
    await house.start()
    await house.switch(False)
    await house.pass_time(40 * DAY)
    await house.reload()
    assert house.state.charge.days == 40
    # Other days, for the same count. Not before the next look.
    rule = {**RULE, "charge_reminder": 30}
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": {house.ids[0]: rule}})
    await hass.async_block_till_done()
    await house.look()
    assert house.state.charge.days == 40 and house.told() == []
    await house.pass_time(DAY)
    assert len(house.told()) == 1
    await house.reload()
    await house.pass_time(DAY)
    assert house.told() == [] and house.state.charge.due


async def test_the_time_home_assistant_was_off_counts(house: House) -> None:
    await house.start()
    await house.switch(False)
    await house.pass_time(10 * DAY)
    saved = json.loads(json.dumps(house.state.saved()))
    state = DeviceState(house.ids[0], "Robot Mower", RULE)
    state.restore(saved, reloading=False)
    house.freezer.tick(5 * DAY)
    house.manager._count_charge(state, dt_util.utcnow())
    assert state.charge.days == 15


async def test_a_reminder_that_is_added_later_counts_from_the_start(house: House, hass: HomeAssistant) -> None:
    plain = {"rule": "plug_off", "entity": PLUG}
    await house.start(plain)
    await house.switch(False)
    await house.pass_time(100 * DAY)
    assert "charge" not in house.state.saved()
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": {house.ids[0]: RULE}})
    await hass.async_block_till_done()
    await house.look()
    assert house.state.charge.days == 100 and house.told() == []
    await house.pass_time(DAY)
    assert len(house.told()) == 1


async def test_undo_brings_the_count_back(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start()
    await house.switch(False)
    await house.pass_time(40 * DAY)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    await client.send_json_auto_id({"type": "off_duty/rule/remove", "device_id": house.ids[0]})
    token = (await client.receive_json())["result"]["undo"]
    await hass.async_block_till_done()
    await client.send_json_auto_id({"type": "off_duty/undo", "undo": token})
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    await house.look()
    assert house.state.charge.days == 40


# --------------------------------------------------------------------- the rule


@pytest.mark.parametrize("days", [6, 366, 0, "x", None])
def test_from_a_week_to_a_year(days: Any) -> None:
    with pytest.raises(Exception, match="charge_reminder"):
        RULE_SCHEMA({**RULE, "charge_reminder": days})


def test_which_rules_can_have_it() -> None:
    for days in (7, 365):
        assert RULE_SCHEMA({**RULE, "charge_reminder": days})["charge_reminder"] == days
    for rule in ({"rule": "manual"}, {"rule": "switch"}, {"rule": "times", "start": "01:00", "end": "02:00"}):
        assert RULE_SCHEMA({**rule, "charge_reminder": 30})["charge_reminder"] == 30
    # A label for garden tools with a battery: each device has its own count.
    assert GROUP_RULE_SCHEMA(RULE) == RULE
    with pytest.raises(Exception, match="charge_reminder"):
        RULE_SCHEMA({"rule": "must_stay_on", "charge_reminder": 30})


def test_a_copy_leaves_it_out_and_keeps_its_own() -> None:
    assert "charge_reminder" not in _copied_rule(RULE, {})
    assert _copied_rule(RULE, {"rule": "manual", "charge_reminder": 30})["charge_reminder"] == 30


async def test_an_import_of_it_is_plain(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    """It only sends a message to the places that are chosen here, so there is nothing to warn of."""
    await house.start({"rule": "manual"})
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    device = {"id": house.ids[0], "name": "Robot Mower", "integration": FAKE}
    text = json.dumps(_file([(device, {"rule": "manual", "charge_reminder": 90})]))
    await client.send_json_auto_id({"type": "off_duty/import/check", "text": text})
    (found,) = (await client.receive_json())["result"]["items"]
    assert not found.get("acts") and found["rule"]["charge_reminder"] == 90


async def test_a_reader_sees_one_that_is_due(house: House) -> None:
    await house.start({**RULE, "charge_reminder": 7})
    await house.switch(False)
    assert for_reader(house.manager.snapshot())["devices"][0]["charge"] is None
    await house.pass_time(8 * DAY)
    (seen,) = for_reader(house.manager.snapshot())["devices"]
    assert seen["charge"]["due"] is True and "charge_reminder" not in seen["rule"]


async def test_the_options_flow_keeps_and_empties_it(house: House, hass: HomeAssistant) -> None:
    await house.start()

    async def fill(**fields: Any) -> Any:
        flow = await hass.config_entries.options.async_init(house.od.entry_id)
        for step in ({"next_step_id": "add_device"}, {"device": house.ids[0], "rule": "plug_off"}):
            flow = await hass.config_entries.options.async_configure(flow["flow_id"], step)
        shown = {str(k): (k.description or {}).get("suggested_value") for k in flow["data_schema"].schema}
        await hass.config_entries.options.async_configure(flow["flow_id"], {"entity": PLUG, **fields})
        await hass.async_block_till_done()
        return shown["charge_reminder"]

    assert await fill(charge_reminder=30) == 90
    assert house.od.options["devices"][house.ids[0]]["charge_reminder"] == 30
    assert await fill() == 30
    assert "charge_reminder" not in house.od.options["devices"][house.ids[0]]


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 takes the key for a part of the condition, and goes by the plug as before."""
    old = _version("v1.0.1", tmp_path)
    for plug, off in (("on", False), ("off", True)):
        (condition,) = old.conditions(RULE)
        said = old.rule_says_off(
            condition,
            entity_state=plug,
            sun_state=None,
            switch_on=False,
            local=START,
            now=START,
            track=old.PowerTrack(),
        )
        assert old.combine(RULE, [said])[0] is off
