"""What is worth a look before a holiday: the list for the dialog, and the message of a holiday that started by itself."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.off_duty import leaving
from custom_components.off_duty.leaving import ORDER, fitting

from .conftest import FAKE, add_fake_entry, device_id
from .test_calendar import _rota, settle
from .test_calendar import remove_the_calendars as remove_the_calendars  # the fixture, for this file too
from .test_holiday_auto import AWAY, House, _everybody
from .test_readers import _connect

PHONE = "notify.mobile_app_pixel"
TITLE = "Worth a look while you are away"
PLUG = "switch.tv_plug"
MUST = {"rule": "must_stay_on"}
CELL = "sensor.freezer_cell"


class Leaving(House):
    """The house of holiday mode, with every message that is about what is worth a look."""

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass)
        self.looks: list[list[str]] = []
        self.taken = 0

    async def rules(self, tv: dict[str, Any], freezer: dict[str, Any] | None = None, **options: Any) -> Leaving:
        """`tv`: the rule of the TV. The radio is only by hand, and the freezer must stay on."""
        await self.build(**options)
        rules = {self.tv: tv, self.radio: {"rule": "manual"}, self.freezer: {**MUST, **(freezer or {})}}
        entry = self.od

        async def record(call: ServiceCall) -> None:
            if call.data["message"] == "clear_notification":
                self.taken += call.data["data"]["tag"] == "off_duty_leaving"
            elif call.data["title"] == TITLE:
                assert call.data["data"]["tag"] == "off_duty_leaving"
                self.looks.append(call.data["message"].split("\n"))

        self.hass.services.async_register("notify", "mobile_app_pixel", record)
        self.hass.config_entries.async_update_entry(entry, options={**entry.options, "devices": rules})
        await self.hass.async_block_till_done()
        await self.look()
        return self

    def battery(self, state: str) -> None:
        er.async_get(self.hass).async_get_or_create(
            "sensor",
            FAKE,
            "freezer_cell",
            suggested_object_id="freezer_cell",
            config_entry=self.entries["freezer"],
            device_id=self.freezer,
            original_device_class="battery",
            unit_of_measurement="%",
        )
        self.hass.states.async_set(CELL, state)

    def gone(self) -> None:
        self.hass.states.async_set("sensor.freezer", "unavailable")

    def found(self) -> list[dict[str, Any]]:
        return leaving.look(self.hass, self.manager)

    def keys(self) -> list[str]:
        return [item["key"] for item in self.found()]


@pytest.fixture
async def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Leaving:
    freezer.move_to("2026-12-22 12:00:00+00:00")
    _everybody(hass, "not_home")
    return Leaving(hass)


# ---------------------------------------------------------------------- the list


async def test_nothing_to_say(house: Leaving) -> None:
    await house.rules({"rule": "manual"})
    assert house.found() == []


async def test_what_must_stay_on(house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    await house.rules({"rule": "manual"})
    house.gone()
    await house.look()
    assert house.found() == [], "it may be back in a moment: the alert has its minutes"
    freezer.tick(timedelta(minutes=6))
    await house.look()
    assert house.found() == [{"key": "missing", "id": house.freezer}]
    # Every other alert goes by its name as well.
    state = house.manager.devices[house.freezer]
    for key in ("switched_off", "value_wrong", "stuck", "quiet"):
        setattr(state, key, True)
    assert sorted(house.keys()) == sorted(["missing", "switched_off", "value_wrong", "stuck", "quiet"])


async def test_somebody_works_on_it(house: Leaving) -> None:
    await house.rules({"rule": "manual"})
    house.battery("5")
    await house.manager.async_start_maintenance([house.freezer])
    assert house.keys() == ["work"], "not watched, and nothing is judged"
    await house.manager.async_start_maintenance([house.freezer], until=dt_util.utcnow() + timedelta(hours=1))
    assert house.keys() == [], "it is watched again within the hour"
    house.gone()
    house.battery("unavailable")
    await house.manager.async_start_maintenance([house.freezer], until_back=True)
    assert house.keys() == ["work"]


async def test_a_low_battery(house: Leaving) -> None:
    await house.rules({"rule": "manual"})
    house.battery("21")
    assert house.found() == []
    house.battery("20")
    assert house.found() == [{"key": "battery_low", "id": house.freezer, "level": 20.0}]
    house.battery("unavailable")
    assert house.found() == []


async def test_a_limit_of_its_own_decides(house: Leaving) -> None:
    await house.rules({"rule": "manual"}, {"battery_below": 10})
    house.battery("12")
    await house.look()
    assert house.found() == [], "somebody said when it is low"
    house.battery("9")
    await house.look()
    assert house.found() == [{"key": "battery_low", "id": house.freezer, "level": 9.0}]


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "plug_off", "entity": PLUG},
        {"rule": "entity", "entity": PLUG, "state": "off"},
        {"rule": "manual", "wake_switch": PLUG},
        {
            "rule": "times",
            "start": "01:00",
            "end": "02:00",
            "join": "and",
            "second": {"rule": "plug_off", "entity": PLUG},
        },
    ],
)
async def test_a_plug_that_is_on(hass: HomeAssistant, house: Leaving, rule: dict[str, Any]) -> None:
    hass.states.async_set(PLUG, "on")
    await house.rules(rule)
    assert house.found() == [{"key": "plug_on", "id": house.tv, "entity": PLUG, "needed": [house.tv]}]
    for state in ("off", "unavailable"):
        hass.states.async_set(PLUG, state)
        assert house.found() == []


@pytest.mark.parametrize(
    "rule",
    [
        {"rule": "entity", "entity": PLUG, "state": "on"},
        {"rule": "entity", "entity": "binary_sensor.door", "state": "off"},
        {"rule": "entity", "entity": "light.hall", "state": "off"},
        {"rule": "not", "condition": {"rule": "entity", "entity": PLUG, "state": "off"}},
    ],
)
async def test_what_is_no_plug_of_it(hass: HomeAssistant, house: Leaving, rule: dict[str, Any]) -> None:
    hass.states.async_set(PLUG, "on")
    hass.states.async_set("binary_sensor.door", "on")
    hass.states.async_set("light.hall", "on")
    await house.rules(rule)
    assert house.found() == []


@pytest.mark.parametrize("key", ["entity", "spare"])
async def test_never_a_plug_of_what_must_stay_on(hass: HomeAssistant, house: Leaving, key: str) -> None:
    hass.states.async_set(PLUG, "on")
    await house.rules({"rule": "plug_off", "entity": PLUG}, {key: PLUG})
    assert "plug_on" not in house.keys()


async def test_paused(house: Leaving) -> None:
    await house.rules({"rule": "manual"})
    await house.manager.async_pause(dt_util.utcnow() + timedelta(hours=1))
    assert house.keys() == [], "over by itself"
    await house.manager.async_pause(None)
    assert house.keys() == ["paused"]


async def test_alerts_that_reach_nobody(hass: HomeAssistant, house: Leaving) -> None:
    await house.rules({"rule": "manual"}, notify=[])
    assert house.keys() == ["nowhere"]
    # A phone that was removed, and beside it a place that is there.
    options = house.od.options
    hass.config_entries.async_update_entry(house.od, options={**options, "notify": ["notify.mobile_app_old"]})
    await hass.async_block_till_done()
    assert house.keys() == ["nowhere"]
    hass.config_entries.async_update_entry(house.od, options={**options, "notify": ["notify.mobile_app_old", PHONE]})
    await hass.async_block_till_done()
    assert house.keys() == []
    # Nothing has to stay on, so there is nothing to tell.
    rules = {k: v for k, v in options["devices"].items() if k != house.freezer}
    hass.config_entries.async_update_entry(house.od, options={**options, "notify": [], "devices": rules})
    await hass.async_block_till_done()
    assert house.keys() == []


def test_what_matters_for_one_holiday() -> None:
    shared = {"key": "plug_on", "id": "tv", "entity": PLUG, "needed": ["tv", "radio"]}
    empty = {"key": "battery_empty", "id": "leak", "date": "2027-01-05"}
    gone = {"key": "missing", "id": "freezer"}
    found = [shared, empty, {"key": "battery_low", "id": "leak", "level": 9}, gone, {"key": "nowhere"}]
    day = date(2027, 1, 5)
    assert [i["key"] for i in fitting(found, {"tv", "radio"}, day)] == [
        "nowhere",
        "missing",
        "battery_low",
        "battery_empty",
        "plug_on",
    ]
    assert shared not in fitting(found, {"tv"}, day), "the radio is still used, on the same plug"
    assert empty not in fitting(found, {"tv"}, day - timedelta(days=1))
    assert empty not in fitting(found, {"tv"}, None), "nobody knows how long"


def test_the_panel_has_the_same_order() -> None:
    panel = Path(leaving.__file__).parent / "www" / "off-duty-panel.js"
    line = next(line for line in panel.read_text().splitlines() if line.startswith("const LEAVING = "))
    assert line == f"const LEAVING = [{', '.join(f'"{key}"' for key in ORDER)}];"


async def test_the_command(hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User, house: Leaving) -> None:
    hass.states.async_set(PLUG, "on")
    await house.rules({"rule": "plug_off", "entity": PLUG})
    house.battery("40")
    client = await _connect(hass, hass_ws_client, hass_admin_user)

    async def ask() -> Any:
        await client.send_json_auto_id({"type": "off_duty/leaving"})
        return (await client.receive_json())["result"]

    plug = {"key": "plug_on", "id": house.tv, "entity": PLUG, "needed": [house.tv]}
    assert await ask() == [plug], "without a recorder there is no forecast, and the rest is there"
    today = int(dt_util.utcnow().timestamp() // 86400)
    read = {CELL: {today - 30 + n: 70.0 - n for n in range(31)}}
    house.manager.forecast._kept.clear()
    with patch.object(house.manager.forecast, "_read", return_value=read) as asked:
        assert await ask() == [plug, {"key": "battery_empty", "id": house.freezer, "date": "2027-01-31"}]
        assert (await ask())[1]["key"] == "battery_empty"
    assert asked.call_count == 1, "read once an hour"
    # One that is low already is not said to be empty some day as well.
    house.battery("12")
    assert [item["key"] for item in await ask()] == ["battery_low", "plug_on"]
    assert house.off() == set(), "nothing was done by asking"


# ---------------------------------------------------------------------- the message


async def _leave(house: Leaving, freezer: FrozenDateTimeFactory, hours: float = 24) -> None:
    freezer.tick(timedelta(hours=hours))
    await house.look()


async def test_one_message_when_there_is_something(
    hass: HomeAssistant, house: Leaving, freezer: FrozenDateTimeFactory
) -> None:
    hass.states.async_set(PLUG, "on")
    await house.rules({"rule": "plug_off", "entity": PLUG}, **AWAY)
    house.battery("12")
    await _leave(house, freezer, 23)
    assert house.looks == []
    await _leave(house, freezer, 1)
    assert house.off() == {house.tv, house.radio}
    assert house.looks == [["Freezer has a low battery", "Lounge Tv: tv plug is still on"]]
    house.gone()
    await _leave(house, freezer, 1)
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    await _leave(house, freezer, 1)
    assert len(house.looks) == 1 and house.taken == 0, "once for each holiday"
    _everybody(hass, "home")
    await house.look()
    assert house.off() == set() and house.taken == 1 and house.auto.leaving == ""


async def test_no_message_without_anything(house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    await house.rules({"rule": "manual"}, **AWAY)
    await _leave(house, freezer)
    assert house.off() and house.looks == [] and house.auto.leaving == ""
    house.battery("5")
    await _leave(house, freezer, 1)
    assert house.looks == [], "only as it begins"
    _everybody(house.hass, "home")
    await house.look()
    assert house.taken == 0


async def test_it_is_kept_before_it_is_sent(house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    await house.rules({"rule": "manual"}, **AWAY)
    house.battery("5")
    kept: list[Any] = []
    save = house.manager._save_now

    async def note() -> None:
        kept.append((house.manager._data()["holiday_auto"].get("leaving"), len(house.looks)))
        await save()

    with patch.object(house.manager, "_save_now", note):
        await _leave(house, freezer)
    assert kept[0] == (None, 0) and len(house.looks) == 1
    assert house.manager._data()["holiday_auto"]["leaving"] == "told"


async def test_a_holiday_by_hand_has_none(house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    await house.rules({"rule": "manual"}, **AWAY)
    house.battery("5")
    await house.call("start_holiday", device_id=[house.tv])
    await _leave(house, freezer, 48)
    assert house.off() == {house.tv} and house.looks == []


async def test_do_not_disturb(hass: HomeAssistant, house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    # Everybody left at 12:00 in UTC. The hours are around the moment the holiday begins, at home.
    begins = dt_util.as_local(dt_util.utcnow())
    clock = lambda hours: (begins + timedelta(hours=hours)).strftime("%H:%M")  # noqa: E731
    quiet = {"do_not_disturb": True, "do_not_disturb_from": clock(-1), "do_not_disturb_to": clock(2)}
    await house.rules({"rule": "manual"}, **AWAY, **quiet)
    house.battery("5")
    await _leave(house, freezer)
    assert house.off() and house.looks == [] and house.auto.leaving == "due"
    await hass.config_entries.async_reload(house.od.entry_id)
    await hass.async_block_till_done()
    assert house.auto.leaving == "due"
    # As it is when it goes, not as it was.
    house.battery("unavailable")
    house.gone()
    await house.look()
    await _leave(house, freezer, 1)
    assert house.looks == []
    await _leave(house, freezer, 1.1)
    assert house.looks == [["Freezer is missing"]]


async def test_home_before_it_was_told(hass: HomeAssistant, house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    begins = dt_util.as_local(dt_util.utcnow())
    clock = lambda hours: (begins + timedelta(hours=hours)).strftime("%H:%M")  # noqa: E731
    quiet = {"do_not_disturb": True, "do_not_disturb_from": clock(-1), "do_not_disturb_to": clock(2)}
    await house.rules({"rule": "manual"}, **AWAY, **quiet)
    house.battery("5")
    await _leave(house, freezer)
    _everybody(hass, "home")
    await _leave(house, freezer, 1)
    await _leave(house, freezer, 2)
    assert house.looks == [] and house.taken == 0 and house.auto.leaving == ""


async def test_after_a_start_it_waits(house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    await house.rules({"rule": "manual"}, **AWAY)
    house.battery("5")
    house.manager._settled_at = dt_util.utcnow() + timedelta(hours=24, minutes=5)
    await _leave(house, freezer)
    assert house.off() and house.looks == []
    await _leave(house, freezer, 0.1)
    assert len(house.looks) == 1


async def test_the_forecast_goes_by_the_end_of_the_event(
    hass: HomeAssistant, house: Leaving, freezer: FrozenDateTimeFactory
) -> None:
    rota = await _rota(hass)
    now = dt_util.now()
    rota.add("Skiing", now + timedelta(hours=1), now + timedelta(days=12))
    await house.rules({"rule": "manual"}, holiday_calendar="calendar.shift_rota", battery_forecast=True)
    house.battery("40")
    days = {house.freezer: 11.5}
    with patch.object(house.manager.forecast, "async_days", return_value=days):
        await _leave(house, freezer, 1)
    assert house.looks == [["Freezer: the battery will probably be empty before the holiday ends"]]


async def test_a_battery_that_lasts_is_not_told(
    hass: HomeAssistant, house: Leaving, freezer: FrozenDateTimeFactory
) -> None:
    rota = await _rota(hass)
    now = dt_util.now()
    rota.add("Skiing", now + timedelta(hours=1), now + timedelta(days=5))
    await house.rules({"rule": "manual"}, holiday_calendar="calendar.shift_rota", battery_forecast=True)
    house.battery("40")
    with patch.object(house.manager.forecast, "async_days", return_value={house.freezer: 11.5}):
        await _leave(house, freezer, 1)
    assert house.off() and house.looks == []


async def test_ten_lines_at_most(hass: HomeAssistant, house: Leaving, freezer: FrozenDateTimeFactory) -> None:
    await house.rules({"rule": "manual"}, **AWAY)
    keys = [f"leak_{n}" for n in range(12)]
    await add_fake_entry(hass, keys)
    options = house.od.options
    more = {device_id(hass, key): MUST for key in keys}
    hass.config_entries.async_update_entry(house.od, options={**options, "devices": {**options["devices"], **more}})
    await hass.async_block_till_done()
    await settle(hass, house.od)
    for state in house.manager.devices.values():
        state.maintenance_since = dt_util.utcnow() if state.must_stay_on else None
        state.maintenance_until_back = False
    await _leave(house, freezer)
    assert len(house.looks[0]) == 11 and house.looks[0][-1] == "And 3 more."
    assert house.looks[0][0].endswith("is being worked on")


async def test_a_store_that_is_not_right(house: Leaving) -> None:
    await house.rules({"rule": "manual"})
    house.auto.restore({"leaving": ["due"]})
    assert house.auto.leaving == ""
    house.auto.restore({"leaving": "due"})
    assert house.auto.leaving == "due" and house.auto.saved()["leaving"] == "due"
