"""The minute at night an unloaded integration runs: for its login (`keep_login`) and its updates (`update_check`)."""

from __future__ import annotations

import asyncio
import json
from datetime import UTC, date, datetime, timedelta
from pathlib import Path
from typing import Any

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import DATA_INTEGRATIONS
from homeassistant.util import dt as dt_util

from custom_components.off_duty import visits
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import DeviceState, unloaded_entries
from custom_components.off_duty.rules import without_power
from custom_components.off_duty.visits import Visited
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, install_fake
from .test_charge import START, House
from .test_hold_up import look, turns
from .test_is_not import _version

SECOND, MINUTE, HOUR, DAY = (timedelta(**{unit: 1}) for unit in ("seconds", "minutes", "hours", "days"))
SEASON = {"rule": "dates", "start": "09-01", "end": "11-30"}
LOGIN = {**SEASON, "keep_login": 14}
UPDATES = {**SEASON, "update_check": True}
KEPT = ("login_kept", "Its integration ran for 60 s")
KINDS = ("login", "visit", "updates", "unload_failed", "set_up", "unloaded", "not_started")


class Night(House):
    """A robot mower that is off duty for the season, and what its integration does at night."""

    async def start(self, rule: dict = LOGIN, **options: Any) -> None:
        await super().start(rule, **options)
        self.states: list[ConfigEntryState] = []
        self.entry.async_on_state_change(lambda: self.states.append(self.entry.state))
        self.manager.log.clear()

    @property
    def entry(self) -> Any:
        return self.hass.config_entries.async_entries(FAKE)[0]

    @property
    def loads(self) -> int:
        """How often its integration was started since the last time."""
        found = self.states.count(ConfigEntryState.SETUP_IN_PROGRESS)
        self.states.clear()
        return found

    @property
    def said(self) -> list[tuple[str, str]]:
        return [(x["action"], x["reason"]) for x in self.manager.log if x["action"].startswith(KINDS)]

    async def night(self, day: int, minutes: int = 0) -> None:
        """Three in the morning, `day` nights after the start, without a look on the way."""
        self.freezer.move_to(START + timedelta(days=day - 1, hours=19, minutes=minutes))
        await self.look()

    async def tick(self, time: timedelta) -> None:
        self.freezer.tick(time)
        await self.look()

    async def begun(self, day: int = 14) -> None:
        """In the middle of a visit."""
        await self.night(day)
        assert self.entry.state is ConfigEntryState.LOADED and self.manager.visits.now
        self.manager.log.clear()

    def cloud(self, yes: bool = True) -> None:
        integration = self.hass.data[DATA_INTEGRATIONS][FAKE]
        # A copy: the next test must not find it.
        integration.manifest = {**integration.manifest, "iot_class": "cloud_polling" if yes else "local_polling"}
        # It keeps what it said before.
        integration.__dict__.pop("iot_class", None)

    def add_update(self, state: str = "on", version: str | None = "2.1.0", index: int = 0, key: str = "fw") -> str:
        entity = er.async_get(self.hass).async_get_or_create(
            "update", FAKE, f"{key}{index}", config_entry=self.entry, device_id=self.ids[index]
        )
        self.hass.states.async_set(entity.entity_id, state, {"latest_version": version} if version else {})
        return entity.entity_id

    def fail(self, how: Any) -> None:
        self.hass.data[f"{FAKE}_fail"] = how

    @property
    def shown(self) -> dict[str, Any]:
        return self.manager.snapshot()["devices"][0]

    async def set_rule(self, rule: dict[str, Any]) -> None:
        devices = {**self.od.options["devices"], self.ids[0]: rule}
        self.hass.config_entries.async_update_entry(self.od, options={**self.od.options, "devices": devices})
        await self.hass.async_block_till_done()
        await self.look()


@pytest.fixture
def night(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Night:
    return Night(hass, freezer)


# ------------------------------------------------------------------------------ the rule


def test_the_rule() -> None:
    assert RULE_SCHEMA({**LOGIN, "keep_login": "30", "update_check": False}) == {**SEASON, "keep_login": 30}
    for wrong in (6, 61, 0, "x"):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA({**SEASON, "keep_login": wrong})
    for base in ({"rule": "must_stay_on"}, {"rule": "must_stay_on", "entity": "switch.a"}):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA({**base, "keep_login": 14})
    with pytest.raises(vol.Invalid):
        GROUP_RULE_SCHEMA({**SEASON, "keep_login": 14})
    # Without power nothing says whether there is an update. The login can be one of the cloud.
    plug = {"rule": "plug_off", "entity": "switch.a"}
    assert RULE_SCHEMA({**plug, "keep_login": 14, "update_check": True}) == {**plug, "keep_login": 14}
    assert RULE_SCHEMA({"rule": "manual", "keep_login": 7, "update_check": True})["update_check"]


def test_a_copy_for_another_device_does_not_have_it() -> None:
    asked = {**LOGIN, "update_check": True}
    assert _copied_rule(asked, {}) == SEASON
    assert _copied_rule(SEASON, asked) == asked


def test_which_rules_say_that_there_is_no_power() -> None:
    plug = {"rule": "plug_off", "entity": "switch.a"}
    assert without_power(plug) and without_power({"rule": "no_answer", "host": "a.local"})
    assert without_power({**SEASON, "wake_switch": "switch.a"}) and without_power({**SEASON, "wake_lan": True})
    assert without_power({**SEASON, "join": "and", "second": plug})
    assert not without_power(SEASON) and not without_power({**plug, "negate": True})


def test_what_is_stored() -> None:
    assert Visited().saved() == {} and "visited" not in DeviceState("id", "TV", LOGIN).saved()
    full = Visited(START, START, START, 2, ["1"], True, True)
    state = DeviceState("id", "TV", LOGIN)
    state.visited = full
    saved = json.loads(json.dumps(state.saved()))
    again = DeviceState("id", "TV", LOGIN)
    again.restore(saved, True)
    assert again.visited == full
    # Without the setting nothing of it is kept.
    other = DeviceState("id", "TV", SEASON)
    other.restore(saved, True)
    assert other.visited == Visited()
    for wrong in (None, [], {"loaded": 5, "failed": True}, {"looked": "x", "failed": -1, "updates": [1]}):
        assert Visited.restored(wrong) == Visited()
    assert Visited.restored({"updates": ["x" * 90] * 9}).updates == ["x" * 40] * 5


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """v1.0.1 does not know the keys, and has the device off duty at the same moments."""
    old = _version("v1.0.1", tmp_path)
    for now, off in ((START, True), (START + 120 * DAY, False)):
        for rule in (LOGIN, {**UPDATES, "keep_login": 7}):
            said = [
                old.rule_says_off(
                    condition,
                    entity_state=None,
                    sun_state=None,
                    switch_on=False,
                    local=dt_util.as_local(now),
                    now=now,
                    track=old.PowerTrack(),
                )
                for condition in old.conditions(rule)
            ]
            assert old.combine(rule, said)[0] is off


# ------------------------------------------------------------------------------ the visit


async def test_the_login_is_kept(night: Night) -> None:
    await night.start()
    since = unloaded_entries(night.hass)[night.entry.entry_id]["since"]
    before = night.manager.figures.saved()
    # Fourteen days by the calendar, and only at night.
    await night.night(13)
    await night.pass_time(timedelta(hours=12), HOUR)
    assert night.loads == 0
    events: list[Any] = []
    for name in ("device_off_duty", "device_on_duty"):
        night.hass.bus.async_listen(f"{DOMAIN}_{name}", events.append)
    await night.night(14)
    assert night.entry.state is ConfigEntryState.LOADED and night.state.off_duty and night.state.unloaded
    assert night.said == []
    await night.tick(59 * SECOND)
    assert night.entry.state is ConfigEntryState.LOADED
    await night.tick(SECOND)
    assert night.entry.state is ConfigEntryState.NOT_LOADED and night.said == [KEPT]
    assert night.loads == 1 and night.manager.visits.now is None
    # For everybody else nothing happened.
    assert unloaded_entries(night.hass)[night.entry.entry_id]["since"] == since
    assert night.manager.figures.saved() == before and events == [] and night.told() == []
    assert night.state.since == START
    # The next one is fourteen days later.
    await night.pass_time(3 * HOUR, HOUR)
    await night.night(27)
    assert night.loads == 0
    await night.night(28)
    assert night.loads == 1


async def test_off_unless_somebody_asks(night: Night) -> None:
    await night.start(SEASON)
    for day in (14, 40, 70):
        await night.night(day)
    assert night.loads == 0


@pytest.mark.parametrize(("hour", "loads"), [(17.9, 0), (18.1, 1), (20.9, 1), (21.1, 0)])
async def test_only_at_night(night: Night, hour: float, loads: int) -> None:
    await night.start()
    night.freezer.move_to(START + 20 * DAY + timedelta(hours=hour))
    await night.look()
    assert night.loads == loads


async def test_the_days_count_from_when_it_last_ran(night: Night) -> None:
    """With a wake or a restart now and then there is no visit at all."""
    await night.start()
    await night.pass_time(10 * DAY)
    await night.do("wake", device_id=night.ids[0])
    assert night.entry.state is ConfigEntryState.LOADED
    await night.do("clear", device_id=night.ids[0])
    await night.set_rule({**LOGIN, "note": "x"})
    await night.do("set", device_id=night.ids[0])
    assert night.entry.state is ConfigEntryState.NOT_LOADED
    night.loads  # noqa: B018 - forget what happened so far
    await night.night(20)
    assert night.loads == 0
    await night.night(25)
    assert night.loads == 1


async def test_one_at_a_time(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    night = Night(hass, freezer)
    names = ("robot_mower", "pump", "boiler")
    await night.start(LOGIN, names=names)
    entries = hass.config_entries.async_entries(FAKE)
    await night.night(14)
    seen = set()
    for _ in range(12):
        loaded = {e.entry_id for e in entries if e.state is ConfigEntryState.LOADED}
        assert len(loaded) <= 1
        seen |= loaded
        await night.tick(30 * SECOND)
    assert seen == {e.entry_id for e in entries}
    assert all(e.state is ConfigEntryState.NOT_LOADED for e in entries)


# ------------------------------------------------------------------------------ who gets one


async def test_every_device_of_the_integration_has_to_ask(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    night = Night(hass, freezer)
    freezer.move_to(START)
    install_fake(hass)
    entry = await add_fake_entry(hass, ["tv", "lamp"])
    night.ids = [device_id(hass, "tv"), device_id(hass, "lamp")]
    night.states = []
    night.od = await add_off_duty(hass, {night.ids[0]: LOGIN, night.ids[1]: SEASON})
    await night.look()
    assert entry.state is ConfigEntryState.NOT_LOADED
    await night.night(20)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert night.manager.device_info(night.ids[0])["visits"]["not_yet"] == ["Lamp"]
    devices = {night.ids[0]: LOGIN, night.ids[1]: UPDATES}
    hass.config_entries.async_update_entry(night.od, options={**night.od.options, "devices": devices})
    await hass.async_block_till_done()
    await night.look()
    assert entry.state is ConfigEntryState.LOADED
    assert night.manager.device_info(night.ids[0])["visits"]["not_yet"] == []


async def test_a_rule_for_the_whole_integration_asks_for_all(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    night = Night(hass, freezer)
    freezer.move_to(START)
    install_fake(hass)
    entry = await add_fake_entry(hass, ["printer", "tray"])
    night.ids = [device_id(hass, "printer"), device_id(hass, "tray")]
    night.add_update(version="7.0", index=1)
    night.od = await add_off_duty(hass, {night.ids[0]: {**UPDATES, "whole_integration": True}})
    await night.look()
    assert entry.state is ConfigEntryState.NOT_LOADED and night.shown["updates"] == ["7.0"]
    night.add_update(version="8.0", index=1)
    await night.night(30)
    assert entry.state is ConfigEntryState.LOADED
    await night.tick(MINUTE)
    assert night.shown["updates"] == ["8.0"]


@pytest.mark.parametrize(("cloud", "loads"), [(False, 0), (True, 1)])
async def test_a_device_without_power(night: Night, cloud: bool, loads: int) -> None:
    await night.start({"rule": "plug_off", "entity": "switch.mower_plug", "keep_login": 14})
    night.cloud(cloud)
    await night.switch(False)
    assert night.entry.state is ConfigEntryState.NOT_LOADED
    night.loads  # noqa: B018 - forget what happened so far
    await night.night(20)
    assert night.loads == loads
    assert night.manager.device_info(night.ids[0])["visits"]["cloud"] is cloud


async def test_not_when_a_rule_reads_it(night: Night) -> None:
    """For a minute the other rule would get another answer."""
    await night.start()
    await add_fake_entry(night.hass, ["fan"])
    fan = device_id(night.hass, "fan")
    rule = {"rule": "entity", "entity": "sensor.robot_mower", "state": "off"}
    devices = {**night.od.options["devices"], fan: rule}
    night.hass.config_entries.async_update_entry(night.od, options={**night.od.options, "devices": devices})
    await night.hass.async_block_till_done()
    await night.night(20)
    assert night.loads == 0 and night.manager.device_info(night.ids[0])["visits"]["read"]


async def test_not_while_paused(night: Night) -> None:
    await night.start()
    await night.do("pause")
    night.loads  # noqa: B018 - forget what happened so far
    await night.night(20)
    assert night.loads == 0 and night.manager.visits.now is None


async def test_not_right_before_the_rule_ends(night: Night) -> None:
    rule = {"rule": "times", "start": "07:00", "end": "03:05", "keep_login": 14}
    await night.start(rule)
    night.state.visited.loaded = START - 20 * DAY
    await night.night(1)
    assert night.loads == 0
    night.freezer.move_to(START + timedelta(hours=18, minutes=30))
    await night.look()
    assert night.loads == 1


async def test_not_one_that_is_disabled(night: Night) -> None:
    await night.start()
    await night.hass.config_entries.async_set_disabled_by(night.entry.entry_id, ConfigEntryDisabler.USER)
    await night.night(20)
    assert night.loads == 0


# ------------------------------------------------------------------------------ what comes in between


async def test_a_wake_in_the_middle(night: Night) -> None:
    await night.start()
    await night.begun()
    await night.do("wake", device_id=night.ids[0])
    assert night.entry.state is ConfigEntryState.LOADED and night.manager.visits.now is None
    assert night.entry.entry_id not in unloaded_entries(night.hass)
    assert night.loads == 1 and night.said == [("set_up", "Back on duty")]
    await night.tick(5 * MINUTE)
    assert night.entry.state is ConfigEntryState.LOADED


async def test_a_wake_while_it_cannot_start(night: Night) -> None:
    """Then it goes as any other start, with all its tries."""
    await night.start()
    night.fail(True)
    await night.night(14)
    assert night.entry.state is ConfigEntryState.SETUP_RETRY and night.manager.visits.now
    night.fail(None)
    await night.do("wake", device_id=night.ids[0])
    await night.tick(SECOND)
    assert night.entry.state is ConfigEntryState.LOADED and night.manager.visits.now is None
    assert night.said == [("set_up", "Back on duty")]


async def test_an_early_start_in_the_middle(night: Night) -> None:
    await night.start({"rule": "times", "start": "07:00", "end": "05:00", "keep_login": 14, "start_early": 60})
    night.state.visited.loaded = START - 20 * DAY
    night.freezer.move_to(START + timedelta(hours=19, minutes=45))
    await night.look()
    assert night.manager.visits.now
    # Two in one: the clock jumps to the moment of the early start.
    night.freezer.move_to(START + timedelta(hours=20, seconds=1))
    await night.look()
    assert night.manager.visits.now is None and night.entry.state is ConfigEntryState.LOADED
    assert night.said == [("set_up", "Its rule ends at 05:00")] and night.loads == 1
    await night.tick(10 * MINUTE)
    assert night.entry.state is ConfigEntryState.LOADED and night.state.off_duty


async def test_a_change_of_the_rule_in_the_middle(night: Night) -> None:
    await night.start()
    await night.begun()
    await night.set_rule({**LOGIN, "keep_login": 20})
    assert night.entry.state is ConfigEntryState.NOT_LOADED and night.manager.visits.now is None
    assert night.said == [] and night.state.off_duty
    # Its visit was not a whole one: another try in the next night, and not in this one.
    night.loads  # noqa: B018 - forget what happened so far
    await night.tick(HOUR)
    assert night.loads == 0


async def test_the_rule_is_deleted_in_the_middle(night: Night) -> None:
    await night.start()
    await night.begun()
    night.hass.config_entries.async_update_entry(night.od, options={**night.od.options, "devices": {}})
    await night.hass.async_block_till_done()
    await night.manager.async_evaluate()
    assert night.entry.state is ConfigEntryState.LOADED and night.manager.visits.now is None
    assert unloaded_entries(night.hass) == {}


async def test_off_duty_is_turned_off_in_the_middle(night: Night) -> None:
    await night.start()
    await night.begun()
    await night.hass.config_entries.async_set_disabled_by(night.od.entry_id, ConfigEntryDisabler.USER)
    await night.hass.async_block_till_done()
    assert night.entry.state is ConfigEntryState.LOADED
    assert "visit" not in night.hass.data[DOMAIN] and unloaded_entries(night.hass) == {}


async def test_home_assistant_stops_in_the_middle(night: Night) -> None:
    await night.start()
    await night.begun()
    night.hass.set_state(CoreState.stopping)
    night.hass.bus.async_fire("homeassistant_stop")
    await night.hass.async_block_till_done()
    await night.manager.async_evaluate()
    # It stops with the others, and what was written down says that it was tried.
    saved = night.state.visited.saved()
    assert saved["failed"] == 1 and "tried" in saved


async def test_a_crash_does_not_begin_it_again(night: Night, monkeypatch: pytest.MonkeyPatch) -> None:
    """It is written down before its integration is started."""
    await night.start()
    order: list[str] = []
    save, start = night.manager._save_now, night.manager._start

    async def noted() -> None:
        order.append(f"saved {night.state.visited.failed}")
        await save()

    async def started(entry_id: str) -> bool:
        order.append("started")
        return await start(entry_id)

    monkeypatch.setattr(night.manager, "_save_now", noted)
    monkeypatch.setattr(night.manager, "_start", started)
    await night.night(14)
    assert order[:2] == ["saved 1", "started"]


async def test_somebody_disables_it_in_the_middle(night: Night) -> None:
    await night.start()
    await night.begun()
    await night.hass.config_entries.async_set_disabled_by(night.entry.entry_id, ConfigEntryDisabler.USER)
    await night.look()
    assert night.manager.visits.now is None and night.said == []


# ------------------------------------------------------------------------------ one that goes wrong


@pytest.mark.parametrize("how", [True, "error"])
async def test_one_that_does_not_start(night: Night, how: Any) -> None:
    await night.start()
    night.fail(how)
    await night.night(14)
    await night.tick(MINUTE)
    assert night.entry.state is ConfigEntryState.NOT_LOADED and night.manager.visits.now is None
    assert night.said == [("visit_failed", "Its integration did not start")] and night.loads == 1
    assert night.told() == [] and night.state.tries == 0
    # Again after 1, 2 and 4 days, and then every 7.
    days = []
    for day in range(15, 45):
        await night.night(day)
        await night.tick(MINUTE)
        if night.loads:
            days.append(day)
    assert days == [15, 17, 21, 28, 35, 42]
    night.fail(None)
    await night.night(49)
    await night.tick(MINUTE)
    assert night.said[-1] == KEPT and night.state.visited.failed == 0


async def test_one_that_hangs(night: Night, monkeypatch: pytest.MonkeyPatch) -> None:
    """It is left alone, and unloaded once it is done."""
    await night.start()
    hold = asyncio.Event()
    setup = night.hass.config_entries.async_setup

    async def slow(entry_id: str, **kwargs: Any) -> bool:
        await hold.wait()
        return await setup(entry_id, **kwargs)

    monkeypatch.setattr(night.hass.config_entries, "async_setup", slow)
    night.freezer.move_to(START + timedelta(days=13, hours=19))
    await look(night.freezer, night.manager)
    visit = night.manager.visits.now
    assert visit and visit.began is None
    night.freezer.tick(10 * MINUTE)
    await night.manager.async_evaluate()
    assert night.manager.visits.now is visit and night.said == []
    hold.set()
    await turns()
    await night.look()
    assert night.entry.state is ConfigEntryState.LOADED and visit.began
    await night.tick(MINUTE)
    assert night.entry.state is ConfigEntryState.NOT_LOADED and night.said == [KEPT]


async def test_one_that_cannot_be_unloaded(night: Night, monkeypatch: pytest.MonkeyPatch) -> None:
    await night.start()
    await night.begun()

    async def refuse(*_: Any) -> bool:
        return False

    monkeypatch.setattr(night.hass.config_entries, "async_unload_platforms", refuse)
    await night.tick(MINUTE)
    monkeypatch.undo()
    assert night.entry.state is ConfigEntryState.FAILED_UNLOAD and night.manager.visits.now is None
    assert night.said == [KEPT, ("unload_failed", "All its devices are off duty")]
    assert night.entry.entry_id not in unloaded_entries(night.hass)


# ------------------------------------------------------------------------------ a login that has expired


async def test_an_expired_login(night: Night) -> None:
    await night.start()
    night.fail("auth")
    await night.night(14)
    await night.tick(5 * SECOND)
    assert night.entry.state is ConfigEntryState.NOT_LOADED
    assert night.said == [("login_expired", "It asks to sign in again")]
    assert night.shown["sign_in"] and night.told() == []
    # Told once, by day.
    await night.tick(6 * HOUR)
    assert night.told() == []
    await night.tick(HOUR)
    assert night.told() == [("Robot Mower asks to sign in again", "Its login has expired. Wake the device to sign in.")]
    await night.reload()
    await night.pass_time(3 * DAY, 6 * HOUR)
    assert night.told() == [] and night.shown["sign_in"]
    # And no visit any more: each would be a login with a password that is wrong.
    night.loads  # noqa: B018 - forget what happened so far
    await night.night(40)
    assert night.loads == 0
    # Somebody wakes it and signs in.
    night.fail(None)
    for flow in night.hass.config_entries.flow.async_progress():
        night.hass.config_entries.flow.async_abort(flow["flow_id"])
    night.sent.clear()
    await night.do("wake", device_id=night.ids[0])
    await night.tick(SECOND)
    assert not night.shown["sign_in"] and not night.state.visited.told
    assert [data["message"] for _, data in night.sent] == ["clear_notification"]


async def test_the_season_does_not_tell_of_it_twice(night: Night) -> None:
    await night.start()
    night.fail("auth")
    await night.night(14)
    await night.tick(5 * SECOND)
    await night.tick(8 * HOUR)
    assert len(night.told()) == 1
    await night.pass_time(datetime(2026, 11, 27, 20, tzinfo=UTC) - dt_util.utcnow())
    # The row of the season has it with the day, in the place of the other one.
    assert night.told() == [] and not night.shown["sign_in"]
    assert night.shown["season_start"]["look"] == [{"key": "login"}]


async def test_several_logins_are_one_message(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    night = Night(hass, freezer)
    await night.start(LOGIN, names=("robot_mower", "pump"))
    night.fail("auth")
    await night.night(14)
    for _ in range(6):
        await night.tick(20 * SECOND)
    await night.tick(8 * HOUR)
    [(title, message)] = night.told()
    assert title == "2 devices ask to sign in again"
    assert message.splitlines()[:2] in (["Robot Mower", "Pump"], ["Pump", "Robot Mower"])


# ------------------------------------------------------------------------------ the updates


async def test_the_updates_are_read(night: Night) -> None:
    await night.start(UPDATES)
    update = night.add_update("off", "2.0.0")
    # Nothing was there to read at the unload: the first night.
    await night.night(1)
    await night.tick(MINUTE)
    assert night.said == [("updates_read", "No update is waiting")] and night.shown["updates"] == []
    night.add_update("on", "2.1.0")
    night.loads  # noqa: B018 - forget what happened so far
    await night.night(30)
    assert night.loads == 0
    await night.night(31)
    await night.tick(MINUTE)
    assert night.said[-1] == ("updates_read", "Update waiting: 2.1.0") and night.shown["updates"] == ["2.1.0"]
    await night.reload()
    assert night.shown["updates"] == ["2.1.0"]
    # Never installed, and on duty the entity itself tells.
    assert night.hass.states.get(update).state == "on"
    await night.do("wake", device_id=night.ids[0])
    assert night.shown["updates"] == []


async def test_updates_need_an_entity_in_use(night: Night) -> None:
    await night.start(UPDATES)
    await night.night(40)
    assert night.loads == 0 and not night.manager.device_info(night.ids[0])["visits"]["updates"]
    entity = night.add_update()
    er.async_get(night.hass).async_update_entity(entity, disabled_by=er.RegistryEntryDisabler.USER)
    await night.night(41)
    assert night.loads == 0


async def test_an_update_entity_that_says_nothing(night: Night) -> None:
    await night.start(UPDATES)
    night.add_update("unknown", None)
    await night.night(1)
    await night.tick(MINUTE)
    assert night.said == [("visit_failed", "The device did not say whether there is an update")]
    assert night.state.visited.failed == 1


async def test_both_in_one_visit(night: Night) -> None:
    await night.start({**LOGIN, "update_check": True})
    night.add_update(version="x" * 200)
    await night.night(1)
    await night.tick(MINUTE)
    assert night.said == [KEPT, ("updates_read", f"Update waiting: {'x' * 40}")]
    # Both begin again.
    night.loads  # noqa: B018 - forget what happened so far
    await night.night(14)
    assert night.loads == 0
    await night.night(15)
    assert night.loads == 1


# ------------------------------------------------------------------------------ who sees what


async def test_readers_and_diagnostics(night: Night) -> None:
    await night.start({**LOGIN, "update_check": True})
    night.add_update(version="MARKER-9")
    await night.night(1)
    await night.tick(MINUTE)
    device = for_reader(night.manager.snapshot())["devices"][0]
    assert device["updates"] == [] and device["sign_in"] is False
    assert "keep_login" not in device["rule"] and "update_check" not in device["rule"]
    assert "MARKER-9" not in json.dumps(log_for_reader(night.manager.log))
    said = json.dumps(await async_get_config_entry_diagnostics(night.hass, night.od), default=str)
    assert '"keep_login": 14' in said and "MARKER-9" not in said.split('"log"')[0]


def test_the_days_go_by_the_calendar_at_home() -> None:
    late = START + timedelta(hours=15)  # eleven in the evening
    assert visits._over(late, 1, late + 4 * HOUR) and not visits._over(late, 1, late + 30 * MINUTE)
    assert visits._over(None, 9, late) and visits._over(late + DAY, 9, late)
    assert dt_util.as_local(late).date() == date(2026, 9, 1)


async def test_the_options_flow(night: Night) -> None:
    await night.start({**LOGIN, "update_check": True})
    options = night.hass.config_entries.options
    device = night.ids[0]

    async def form(kind: str) -> tuple[Any, dict[str, Any]]:
        flow = await options.async_init(night.od.entry_id)
        for step in ({"next_step_id": "add_device"}, {"device": device, "rule": kind}):
            flow = await options.async_configure(flow["flow_id"], step)
        return flow["flow_id"], {str(key): key for key in flow["data_schema"].schema}

    # As it is now, also when it cannot work: a rule that is changed here keeps it.
    flow, fields = await form("dates")
    assert fields["keep_login"].description == {"suggested_value": 14} and fields["update_check"].default()
    days = {"start": "09-01", "end": "11-30"}
    await options.async_configure(flow, {**days, "keep_login": 21, "update_check": False})
    await night.hass.async_block_till_done()
    assert night.od.options["devices"][device] == {**SEASON, "keep_login": 21}
    # Without an entity for it there is no question about updates, and none of the two without power or a cloud.
    _, fields = await form("dates")
    assert "update_check" not in fields
    flow, fields = await form("dates")
    await options.async_configure(flow, days)
    await night.hass.async_block_till_done()
    assert night.od.options["devices"][device] == SEASON
    night.cloud(False)
    _, fields = await form("plug_off")
    assert "keep_login" not in fields and "update_check" not in fields
    night.cloud()
    _, fields = await form("plug_off")
    assert "keep_login" in fields and "update_check" not in fields


async def test_no_reason_in_the_name_while_it_asks_to_sign_in(night: Night) -> None:
    """Home Assistant starts it by itself once somebody signed in, and it may name its device after the entry."""
    await night.start(show_reason=True)
    name, resting = "robot_mower", night.entry.title
    assert resting.startswith(f"{name} (")
    await night.begun()
    assert night.entry.title == name
    await night.tick(MINUTE)
    assert night.entry.title == resting
    night.fail("auth")
    await night.night(28)
    await night.tick(5 * SECOND)
    await night.tick(MINUTE)
    assert night.entry.state is ConfigEntryState.NOT_LOADED and night.entry.title == name
