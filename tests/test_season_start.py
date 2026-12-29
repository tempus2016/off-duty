"""The look ahead before a device comes back from a season: what will be in the way of its next start."""

from __future__ import annotations

import json
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.checklist import LASTS, Season
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import DeviceState
from custom_components.off_duty.season_start import AWAY_FOR, SeasonStart, is_time
from custom_components.off_duty.transfer import SETTINGS

from .conftest import FAKE
from .test_charge import PHONE, SECOND, House
from .test_readers import _connect

MINUTE, HOUR, DAY = timedelta(minutes=1), timedelta(hours=1), timedelta(days=1)
# The first of September, eight in the morning at home. Back on the first of November: 60 days off duty.
SEASON = {"rule": "dates", "start": "09-02", "end": "10-31"}
BACK, LOOK = datetime(2026, 11, 1, 7, tzinfo=UTC), datetime(2026, 10, 25, 17, tzinfo=UTC)
WAKE = "switch.garden_plug"
SIGN_IN = "Its integration asks to sign in again"
TITLE = "Robot Mower is back on 2026-11-01"


class Garden(House):
    """A robot mower that rests for two months."""

    @property
    def entry(self) -> Any:
        return self.hass.config_entries.async_entries(FAKE)[0]

    async def until(self, moment: datetime, step: timedelta = DAY) -> None:
        await self.pass_time(moment - dt_util.utcnow(), step)

    async def expired(self) -> None:
        """Its integration asks to sign in again."""
        self.entry.async_start_reauth(self.hass)
        await self.hass.async_block_till_done()

    def signed_in(self) -> None:
        """Home Assistant forgets the question: so it does when it restarts."""
        for flow in self.hass.config_entries.flow.async_progress():
            self.hass.config_entries.flow.async_abort(flow["flow_id"])

    def add_battery(self, level: str, domain: str = "sensor") -> str:
        entity = er.async_get(self.hass).async_get_or_create(
            domain,
            FAKE,
            "battery",
            suggested_object_id="mower_battery",
            config_entry=self.entry,
            device_id=self.ids[0],
            original_device_class="battery",
            unit_of_measurement="%" if domain == "sensor" else None,
        )
        self.hass.states.async_set(entity.entity_id, level)
        return entity.entity_id

    @property
    def shown(self) -> dict[str, Any] | None:
        return self.manager.snapshot()["devices"][0]["season_start"]

    @property
    def said(self) -> list[tuple[str, str]]:
        return [(x["action"], x["reason"]) for x in self.manager.log if x["action"].startswith("season")]


@pytest.fixture
def garden(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Garden:
    return Garden(hass, freezer)


# ------------------------------------------------------------------------------ when


def test_when_it_is_time() -> None:
    since = BACK - 60 * DAY
    assert not is_time(Season(since), BACK, LOOK - MINUTE, 7) and is_time(Season(since), BACK, LOOK, 7)
    assert not is_time(Season(since), BACK, LOOK, 6) and is_time(Season(since), BACK, LOOK, 30)
    # A season is what it is for the checklist, and nobody knows an end that is not there.
    assert is_time(Season(BACK - LASTS), BACK, BACK - HOUR, 7)
    assert not is_time(Season(BACK - LASTS + MINUTE), BACK, BACK - HOUR, 7)
    assert not is_time(Season(since), None, LOOK, 7) and not is_time(Season(), BACK, LOOK, 7)
    # Not right after it went, also when the days before its return began long ago.
    assert not is_time(Season(LOOK - AWAY_FOR + MINUTE), LOOK + 12 * DAY, LOOK, 30)
    assert is_time(Season(LOOK - AWAY_FOR), LOOK + 12 * DAY, LOOK, 30)


def test_what_is_stored() -> None:
    assert SeasonStart().saved() == {} and "season_start" not in DeviceState("id", "TV", SEASON).saved()
    full = SeasonStart(login=True, battery=0.0, low=True, found=True, told=True, done=True, back=BACK)
    saved = json.loads(json.dumps(full.saved()))
    assert saved == {"login": True, "battery": 0.0, "low": True, "found": True, "told": True, "done": True}
    again = SeasonStart.restored(saved)
    assert again.saved() == saved and again.back is None
    for wrong in (None, [], "x", {"battery": True, "login": 1}, {"battery": 101}, {"battery": "5", "told": "yes"}):
        assert SeasonStart.restored(wrong).saved() == {}


async def test_one_message_a_week_before(garden: Garden) -> None:
    await garden.start(SEASON)
    await garden.expired()
    await garden.until(LOOK - HOUR)
    assert garden.entry.state is ConfigEntryState.NOT_LOADED
    garden.signed_in()
    assert garden.told() == [] and garden.shown is None and garden.said == []
    await garden.pass_time(HOUR)
    assert garden.told() == [(TITLE, SIGN_IN)]
    assert garden.said == [("season_check", "Back on 2026-11-01")]
    assert garden.shown == {"back": BACK.isoformat(), "look": [{"key": "login"}]}
    # Once, and its integration is never loaded for it.
    await garden.until(BACK - HOUR)
    assert garden.told() == [] and garden.entry.state is ConfigEntryState.NOT_LOADED
    garden.sent.clear()
    await garden.pass_time(2 * HOUR, HOUR)
    assert garden.entry.state is ConfigEntryState.LOADED and garden.shown is None
    assert [sent["message"] for _, sent in garden.sent] == ["clear_notification"]
    # It started without that question: known for the next time.
    await garden.pass_time(DAY)
    assert garden.state.season_start.saved() == {}


async def test_nothing_wrong_is_no_message(garden: Garden) -> None:
    await garden.start({**SEASON, "wake_switch": WAKE})
    garden.hass.states.async_set(WAKE, "off")
    garden.add_battery("21")
    await garden.until(BACK + DAY)
    assert garden.told() == [] and garden.said == []


async def test_the_days_are_a_setting(garden: Garden) -> None:
    await garden.start(SEASON, season_check=0)
    await garden.expired()
    await garden.until(LOOK + DAY)
    assert garden.told() == [] and garden.shown is None and garden.state.season_start.back is None
    garden.hass.config_entries.async_update_entry(garden.od, options={**garden.od.options, "season_check": 3})
    await garden.hass.async_block_till_done()
    await garden.until(LOOK + 4 * DAY - HOUR)
    assert garden.told() == []
    await garden.pass_time(HOUR)
    assert garden.told() == [(TITLE, SIGN_IN)]


@pytest.mark.parametrize(
    "rule",
    [
        # Nobody knows when a plug goes on again.
        {"rule": "plug_off", "entity": "switch.tv_plug"},
        # Nine days.
        {"rule": "dates", "start": "09-02", "end": "09-10"},
        # Every night.
        {"rule": "time", "start": "22:00", "end": "07:00"},
    ],
)
async def test_only_a_season_that_ends_for_sure(garden: Garden, rule: dict[str, Any]) -> None:
    await garden.start(rule)
    await garden.expired()
    garden.plug(False)
    await garden.pass_time(40 * DAY, 6 * HOUR)
    assert garden.told() == [] and garden.said == []


async def test_a_day_that_was_set_by_hand_is_one_too(garden: Garden) -> None:
    await garden.start({"rule": "manual"})
    await garden.expired()
    await garden.do("set", device_id=garden.ids, until=date(2026, 9, 30))
    await garden.pass_time(22 * DAY)
    assert garden.told() == []
    await garden.pass_time(2 * DAY)
    assert garden.told() == [("Robot Mower is back on 2026-10-01", SIGN_IN)]
    # Another day: that is far away again.
    await garden.do("set", device_id=garden.ids, until=date(2026, 10, 31))
    assert garden.shown is None
    # And one without an end.
    await garden.do("set", device_id=garden.ids)
    await garden.pass_time(60 * DAY)
    assert garden.told() == [] and garden.shown is None


async def test_holiday_mode_until_a_day_is_one_too(garden: Garden) -> None:
    await garden.start({"rule": "manual"})
    await garden.expired()
    await garden.do("start_holiday", device_id=garden.ids, until=date(2026, 9, 20))
    await garden.pass_time(DAY)
    assert garden.state.off_duty
    await garden.pass_time(15 * DAY)
    assert garden.told() == [("Robot Mower is back on 2026-09-21", SIGN_IN)]


async def test_a_look_at_it_in_between_does_not_begin_a_new_season(garden: Garden) -> None:
    await garden.start(SEASON)
    await garden.until(BACK - 9 * DAY)
    await garden.do("wake", device_id=garden.ids)
    await garden.expired()
    assert garden.entry.state is ConfigEntryState.LOADED
    await garden.pass_time(3 * HOUR, HOUR)
    # While somebody has it awake nothing is told: the integration itself asks.
    assert garden.shown is None and garden.told() == []
    await garden.do("set", device_id=garden.ids, until=date(2026, 10, 31))
    await garden.until(LOOK)
    assert garden.told() == [(TITLE, SIGN_IN)]


# ------------------------------------------------------------------------------ what


async def test_a_rule_that_also_reads_something_else(garden: Garden) -> None:
    rule = {
        "rule": "combined",
        "match": "all",
        "conditions": [SEASON, {"rule": "not", "condition": {"rule": "entity", "entity": "sensor.gate", "state": "x"}}],
    }
    garden.hass.states.async_set("sensor.gate", "shut")
    await garden.start(rule)
    await garden.expired()
    await garden.until(LOOK + DAY)
    assert garden.state.off_duty
    # Nobody knows when a rule that reads another entity ends.
    assert garden.told() == []


async def test_a_wake_switch_that_is_gone(garden: Garden) -> None:
    garden.hass.states.async_set(WAKE, "off")
    await garden.start({**SEASON, "wake_switch": WAKE})
    await garden.until(LOOK - DAY)
    garden.hass.states.async_remove(WAKE)
    await garden.until(LOOK, 12 * HOUR)
    assert garden.told() == [(TITLE, f"{WAKE} is not in Home Assistant any more")]
    assert garden.shown and garden.shown["look"] == [{"key": "entity_gone", "entity": WAKE}]
    # It is back: nothing to look at any more, and the message goes.
    garden.sent.clear()
    garden.hass.states.async_set(WAKE, "off")
    await garden.look()
    assert garden.shown is None and [sent["message"] for _, sent in garden.sent] == ["clear_notification"]


async def test_a_script_of_its_rule_that_is_gone(garden: Garden) -> None:
    garden.hass.states.async_set("script.sim_after", "off", {"friendly_name": "Fill the tank"})
    await garden.start({**SEASON, "run_after": "script.sim_after"})
    await garden.until(LOOK - DAY)
    garden.hass.states.async_remove("script.sim_after")
    await garden.until(LOOK, 12 * HOUR)
    assert garden.told() == [(TITLE, "script.sim_after is not in Home Assistant any more")]


@pytest.mark.parametrize(
    ("domain", "level", "message", "look"),
    [
        ("sensor", "20", "Its battery is at 20%", {"key": "battery", "level": 20}),
        ("sensor", "21", None, None),
        ("binary_sensor", "on", "Its battery is low", {"key": "battery_low"}),
        ("binary_sensor", "off", None, None),
        ("sensor", "unavailable", None, None),
    ],
)
async def test_its_battery_when_it_went(
    garden: Garden, domain: str, level: str, message: str | None, look: dict[str, Any] | None
) -> None:
    await garden.start(SEASON)
    entity = garden.add_battery(level, domain)
    await garden.pass_time(DAY)
    assert garden.entry.state is ConfigEntryState.NOT_LOADED
    # Its integration is unloaded, so nothing says it now.
    garden.hass.states.async_set(entity, "unavailable")
    await garden.until(LOOK)
    assert garden.told() == ([(TITLE, message)] if message else [])
    assert (garden.shown or {}).get("look") == ([look] if look else None)


async def test_an_integration_that_somebody_disabled(garden: Garden) -> None:
    await garden.start(SEASON)
    await garden.pass_time(5 * DAY)
    await garden.hass.config_entries.async_set_disabled_by(garden.entry.entry_id, ConfigEntryDisabler.USER)
    await garden.until(LOOK)
    assert garden.told() == [(TITLE, "Its integration is disabled")]


async def test_a_battery_that_needs_charging(garden: Garden) -> None:
    await garden.start({**SEASON, "charge_reminder": 30})
    await garden.until(LOOK - HOUR)
    garden.sent.clear()
    await garden.pass_time(HOUR)
    assert garden.told() == [(TITLE, "Its battery needs charging")]


# ------------------------------------------------------------------------- the message


async def test_several_devices_are_one_message(garden: Garden) -> None:
    await garden.start(SEASON, names=("robot_mower", "pump"), notify=[PHONE, SECOND])
    for entry in garden.hass.config_entries.async_entries(FAKE):
        entry.async_start_reauth(garden.hass)
    await garden.hass.async_block_till_done()
    await garden.until(LOOK)
    lines = f"Robot Mower · 2026-11-01 · {SIGN_IN}\nPump · 2026-11-01 · {SIGN_IN}"
    assert garden.told() == [("2 devices are back soon, and need a look", lines)] * 2


async def test_it_waits_for_the_end_of_do_not_disturb(garden: Garden) -> None:
    quiet = {"do_not_disturb": True, "do_not_disturb_from": "08:00", "do_not_disturb_to": "16:00"}
    await garden.start(SEASON, **quiet)
    await garden.expired()
    await garden.until(LOOK - DAY)
    hours = []
    for _ in range(48):
        await garden.pass_time(HOUR)
        hours += [dt_util.as_local(dt_util.utcnow()).hour for _ in garden.told()]
    assert hours == [16]


async def test_a_reload_says_nothing_twice_and_a_deleted_rule_takes_it_away(garden: Garden) -> None:
    await garden.start(SEASON)
    await garden.expired()
    await garden.pass_time(5 * DAY)
    garden.signed_in()
    await garden.reload()
    await garden.until(LOOK)
    assert garden.told() == [(TITLE, SIGN_IN)]
    await garden.reload()
    await garden.pass_time(DAY)
    assert garden.sent == [] and len(garden.said) == 1 and garden.shown
    garden.hass.config_entries.async_update_entry(garden.od, options={**garden.od.options, "devices": {}})
    await garden.hass.async_block_till_done()
    await garden.pass_time(HOUR)
    assert [sent["message"] for _, sent in garden.sent] == ["clear_notification"]


async def test_after_a_start_it_waits_until_what_is_gone_counts_as_gone(garden: Garden) -> None:
    await garden.start({**SEASON, "wake_switch": WAKE})
    garden.hass.states.async_set(WAKE, "off")
    await garden.until(LOOK - 2 * MINUTE)
    await garden.expired()
    garden.hass.states.async_remove(WAKE)
    garden.sent.clear()
    await garden.reload()
    await garden.pass_time(5 * MINUTE, MINUTE)
    assert garden.shown and garden.told() == []
    await garden.pass_time(2 * MINUTE, MINUTE)
    # Everything in the one message.
    assert garden.told() == [(TITLE, f"{SIGN_IN}\n{WAKE} is not in Home Assistant any more")]


async def test_done(garden: Garden, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User) -> None:
    await garden.start(SEASON)
    await garden.expired()
    await garden.until(LOOK)
    garden.sent.clear()
    client = await _connect(hass, hass_ws_client, hass_admin_user)

    async def done(device_id: str) -> dict[str, Any]:
        await client.send_json_auto_id({"type": "off_duty/season_done", "device_id": device_id})
        return await client.receive_json()

    assert (await done("nothing"))["error"]["code"] == "not_found"
    for _ in range(2):
        assert (await done(garden.ids[0]))["success"]
    await garden.look()
    assert garden.shown is None and [sent["message"] for _, sent in garden.sent] == ["clear_notification"]
    assert [action for action, _ in garden.said] == ["season_check", "season_check_over"]
    await garden.reload()
    await garden.pass_time(3 * DAY)
    assert garden.told() == [] and garden.shown is None
    # Until the season is over: the next one is looked at again. Nobody signed in, so it is wrong again.
    await garden.until(BACK + 2 * DAY)
    assert not garden.state.season_start.done and garden.entry.state is ConfigEntryState.LOADED
    await garden.until(LOOK + 365 * DAY)
    assert garden.told() == [("Robot Mower is back on 2027-11-01", SIGN_IN)]


# ------------------------------------------------------------------------- who sees it


async def test_only_an_administrator_sees_it(garden: Garden) -> None:
    await garden.start({**SEASON, "wake_switch": WAKE})
    await garden.expired()
    await garden.until(LOOK)
    assert garden.shown and [one["key"] for one in garden.shown["look"]] == ["login", "entity_gone"]
    reader = for_reader(garden.manager.snapshot())
    assert reader["devices"][0]["season_start"] is None and "season_check" not in reader
    log = log_for_reader(garden.manager.log)
    assert WAKE not in json.dumps(log) and any(line["action"] == "season_check" for line in log)
    found = await async_get_config_entry_diagnostics(garden.hass, garden.od)
    text = json.dumps(found, default=str)
    assert '"login": true' in text and WAKE not in text and "Garden plug" not in text


async def test_the_setting(garden: Garden, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User) -> None:
    await garden.start(SEASON)
    assert garden.manager.snapshot()["season_check"] == 7 and "season_check" in SETTINGS
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    for days, good in ((31, False), (-1, False), (0, True), (30, True)):
        await client.send_json_auto_id(
            {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "season_check": days}
        )
        assert (await client.receive_json())["success"] is good
        await hass.async_block_till_done()
    assert garden.od.options["season_check"] == 30
    flow = hass.config_entries.options
    step = await flow.async_init(garden.od.entry_id)
    step = await flow.async_configure(step["flow_id"], {"next_step_id": "defaults"})
    filled = step["data_schema"]({})
    assert filled["season_check"] == 30
    step = await flow.async_configure(step["flow_id"], {**filled, "season_check": 14})
    assert step["type"] is FlowResultType.CREATE_ENTRY and garden.od.options["season_check"] == 14
    assert hass.config_entries.async_entries(DOMAIN)
