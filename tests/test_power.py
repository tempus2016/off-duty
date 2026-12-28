"""One message after a power cut: only when it probably was one, never late for a freezer, and nothing told twice."""

from __future__ import annotations

from collections.abc import Iterator
from datetime import datetime, timedelta
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from custom_components.off_duty import backup
from custom_components.off_duty.access import log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics

from .conftest import evaluate
from .test_disturb import CAN_WAIT, Night
from .test_seen import ALEX, HUB, MUST, SAM

PLAIN = {"rule": "plug_off", "entity": "switch.some_plug"}
TITLE = "Probably a power cut"
WHY = "Home Assistant went down without warning, and several devices were gone when it was back."


class Cut(Night):
    """The house, that can lose its power."""

    storage: dict[str, Any]
    boot = "one"

    @property
    def store(self) -> dict[str, Any]:
        return self.storage[DOMAIN]["data"]

    async def down(self, minutes: float = 20, crash: bool = True, reboot: bool = True) -> None:
        """Home Assistant ends. With `crash` without a word, as the store then says."""
        await self.hass.config_entries.async_unload(self.od.entry_id)
        if crash:
            self.store["power"]["clean"] = False
        if reboot:
            self.boot = "another"
        self.clear()
        self.clock.tick(timedelta(minutes=minutes))

    async def up(self, *gone: str) -> None:
        """It starts again, and these devices are not there."""
        for key in self.ids:
            self.hass.states.async_set(f"sensor.{key}", "unavailable" if key in gone else "42")
        self.hass.set_state(CoreState.starting)
        with patch("custom_components.off_duty.power.boot_id", lambda: self.boot):
            await self.hass.config_entries.async_setup(self.od.entry_id)
            await self.hass.async_block_till_done()
        self.hass.set_state(CoreState.running)
        self.hass.bus.async_fire("homeassistant_started")
        await self.hass.async_block_till_done()
        await self.wait()

    async def passes(self, minutes: float) -> None:
        """A pass every 15 seconds, as there are."""
        for _ in range(round(minutes * 4)):
            self.clock.tick(15)
            await evaluate(self.hass, self.od)

    async def planned(self, key: str, start: float, end: float) -> None:
        """Off duty once, from and until so many minutes from now."""
        now = dt_util.utcnow()
        await self.od.runtime_data.async_plan([self.ids[key]], *(now + timedelta(minutes=m) for m in (start, end)))
        await self.hass.async_block_till_done()

    async def back(self, *keys: str) -> None:
        for key in keys:
            self.hass.states.async_set(f"sensor.{key}", "42")
        await self.wait()

    def text(self, place: str = ALEX) -> str:
        """The one message about the power cut."""
        found = [call["message"] for call in self.sent[place] if call["title"] == TITLE]
        assert len(found) == 1
        return found[0]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]) -> Cut:
    house = Cut(hass, freezer)
    house.storage = hass_storage
    return house


@pytest.fixture(autouse=True)
def first_boot() -> Iterator[None]:
    with patch("custom_components.off_duty.power.boot_id", lambda: "one"):
        yield


FOUR = {"freezer": MUST, "leak": MUST, "tv": PLAIN, "printer": PLAIN}


# ---------------------------------------------------------------------- the message


async def test_one_message_says_what_is_back_and_what_is_not(house: Cut) -> None:
    await house.begin({**FOUR, "alarm": CAN_WAIT})
    await house.passes(5)
    await house.down(20)
    await house.up("freezer", "leak", "tv", "printer", "alarm")
    await house.passes(2)
    assert house.sent[ALEX] == []
    await house.back("leak")
    await house.passes(2)
    assert house.sent[ALEX] == []
    await house.passes(0.5)
    assert house.titles(ALEX) == house.titles(SAM) == [TITLE]
    # What cannot wait first, then what must stay on, then the rest.
    assert house.text().split("\n") == [
        WHY,
        "When: between 20:05 and 20:26.",
        "Devices that are there: 1 of 5.",
        "Not back yet: Freezer, Alarm, Printer, Tv.",
    ]
    assert house.sent[ALEX][0]["data"]["tag"] == "off_duty_power"
    assert ("power_cut", "Between 20:05 and 20:26, devices not back: 4") in house.log
    # Their own alerts come at their time, everywhere but on the phone.
    assert not house.state("freezer").missing
    await house.passes(1)
    assert house.state("freezer").missing and house.state("alarm").missing
    assert sum(issue.startswith("missing_") for issue in house.issues) == 2
    assert ("missing", "Unavailable for 5 min") in house.log
    assert len(house.sent[ALEX]) == 1
    await house.passes(30)
    assert len(house.sent[ALEX]) == 1
    # And that one is back is told as ever.
    await house.back("freezer", "tv")
    assert house.titles(ALEX)[1:] == ["Freezer is back online"]


@pytest.mark.parametrize("report", [True, False])
async def test_a_freezer_is_told_sooner_not_later(house: Cut, report: bool) -> None:
    await house.begin(FOUR, power_report=report)
    await house.down()
    await house.up(*FOUR)
    started = dt_util.utcnow()
    while not house.sent[ALEX]:
        await house.passes(0.25)
    seconds = (dt_util.utcnow() - started).total_seconds()
    assert seconds == (255 if report else 300)
    assert (house.titles(ALEX) == [TITLE]) is report


async def test_an_alert_that_comes_sooner_is_not_held_back(house: Cut) -> None:
    await house.begin(FOUR, missing_minutes=1)
    await house.down()
    await house.up("freezer", "tv", "printer")
    await house.passes(1.25)
    assert house.titles(ALEX) == ["Freezer is missing"]
    await house.passes(4)
    assert house.titles(ALEX) == ["Freezer is missing", TITLE]
    assert house.text().split("\n")[3:] == ["Not back yet: Printer, Tv.", "You were told of these already: Freezer."]


async def test_a_later_alert_is_told_when_the_message_is_old(house: Cut) -> None:
    """Named an hour ago is not the same as an alert now."""
    await house.begin(FOUR, missing_minutes=30)
    await house.down()
    await house.up(*FOUR)
    await house.passes(40)
    assert house.titles(ALEX) == [TITLE]
    house.clear()
    house.hass.config_entries.async_update_entry(house.od, options={**house.od.options, "missing_minutes": 90})
    await house.hass.async_block_till_done()

    await house.back(*FOUR)
    # The store is written some seconds after a device is back, here before the power goes again.
    await house.od.runtime_data._save_now()
    await house.down()
    house.boot = "third"
    await house.up(*FOUR)
    await house.passes(91)
    assert house.titles(ALEX) == [TITLE, "Freezer is missing", "Leak is missing"]


async def test_repeats_go_on(house: Cut) -> None:
    await house.begin({"freezer": MUST, "tv": PLAIN, "printer": PLAIN}, notify_repeat=1)
    await house.down()
    await house.up("freezer", "tv", "printer")
    await house.passes(6)
    house.clear()
    await house.wait(50)
    assert house.sent[ALEX] == []
    await house.wait(10)
    assert house.titles(ALEX) == ["Freezer is missing"]


async def test_many_devices(house: Cut) -> None:
    await house.begin({f"lamp_{n:02}": PLAIN for n in range(13)} | {"freezer": MUST})
    await house.down()
    await house.up(*house.ids)
    await house.passes(5)
    lines = house.text().split("\n")
    assert lines[3].startswith("Not back yet: Freezer, Lamp 00,") and lines[3].endswith("Lamp 08.")
    assert lines[4:] == ["And 4 more."]


# ---------------------------------------------------------------------- back before an alert


async def test_who_came_back_before_the_alert_is_told_once(house: Cut) -> None:
    await house.begin(FOUR, missing_minutes=30)
    await house.down()
    await house.up(*FOUR)
    await house.passes(5)
    house.clear()
    await house.back("freezer", "tv")
    assert house.sent[ALEX] == []
    await house.passes(0.5)
    await house.back("leak")
    assert [(call["title"], call["message"]) for call in house.sent[ALEX]] == [
        ("The devices are back online", "Back online: Freezer, Leak")
    ]
    house.clear()
    # What happens now is new.
    await house.set("sensor.freezer", "unavailable", 30)
    assert house.titles(ALEX) == ["Freezer is missing"]
    assert house.manager.power.told is None


# ---------------------------------------------------------------------- shared causes


async def test_a_shared_alert_is_in_it_and_ends_as_ever(house: Cut) -> None:
    keys = {"freezer": MUST, "leak": MUST, "smoke": MUST}
    await house.begin(keys)
    await house.down()
    await house.up(*keys)
    await house.passes(6)
    assert house.titles(ALEX) == [TITLE]
    assert house.group.cause.kind == "everything" and house.group.notified_at
    assert house.issues == ["cause_everything_all"]
    house.clear()
    await house.back("freezer")
    await house.passes(6)
    # That message says each gets its own alert, so each does.
    assert sorted(house.titles(ALEX)) == ["Leak is missing", "Smoke is missing", "The devices are back online"]


async def test_a_hub_that_stays_away(house: Cut) -> None:
    keys = {"leak": MUST, "smoke": MUST}
    await house.begin(keys, hub=True)
    house.hass.states.async_set("sensor.hub", "unavailable")
    await house.down()
    await house.up(*keys)
    await house.passes(6)
    assert house.titles(ALEX) == [TITLE] and house.group.cause.kind == "hub"
    # Another one that goes with it later joins without a word, as ever.
    assert dr.async_get(house.hass).async_get_devices(identifiers={(HUB, "hub")})


# ---------------------------------------------------------------------- what is no power cut


async def _quiet(house: Cut, *gone: str) -> None:
    """Nothing about a power cut: the usual alerts at the usual time."""
    await house.up(*gone)
    assert house.manager.power.cut is None or gone
    await house.passes(6)
    assert TITLE not in house.titles(ALEX) and house.manager.power.cut is None
    assert "power_cut" not in [action for action, _ in house.log]


async def test_an_orderly_stop(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down(crash=False)
    await _quiet(house, *FOUR)
    assert house.titles(ALEX) == ["Freezer is missing", "Leak is missing"]


async def test_a_crash_on_a_machine_that_ran_on(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down(reboot=False)
    await _quiet(house, *FOUR)


async def test_a_machine_without_a_boot_id_counts_the_other_signs(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down()
    house.store["power"]["boot"] = house.boot = ""
    await house.up(*FOUR)
    await house.passes(5)
    assert house.titles(ALEX) == [TITLE]


async def test_a_store_from_before_it_or_a_broken_one(house: Cut) -> None:
    await house.begin(FOUR)
    for wrong in (None, "x", {}, {"clean": False}, {"clean": False, "at": 5}, {"clean": 0, "at": "2026-12-01"}):
        await house.down()
        if wrong is None:
            del house.store["power"]
        else:
            house.store["power"] = wrong
        await _quiet(house, *FOUR)
        await house.back(*FOUR)


@pytest.mark.parametrize(
    ("watched", "gone", "told"), [(1, 1, False), (2, 1, False), (2, 2, True), (6, 2, True), (7, 2, False), (9, 3, True)]
)
async def test_how_many_have_to_be_gone(house: Cut, watched: int, gone: int, told: bool) -> None:
    keys = [f"lamp_{n}" for n in range(watched)]
    await house.begin(dict.fromkeys(keys, PLAIN))
    await house.down()
    await house.up(*keys[:gone])
    await house.passes(5)
    assert (house.titles(ALEX) == [TITLE]) is told


async def test_a_device_that_was_gone_before_does_not_count(house: Cut) -> None:
    await house.begin(FOUR, notify=[ALEX], missing_minutes=60)
    for key in ("tv", "printer"):
        house.hass.states.async_set(f"sensor.{key}", "unavailable")
    await house.passes(5)
    await house.manager._save_now()
    assert house.manager.power.gone == {house.ids["tv"], house.ids["printer"]}
    await house.down()
    await _quiet(house, "tv", "printer", "leak")


async def test_a_device_that_is_off_duty_does_not_count(house: Cut) -> None:
    house.hass.states.async_set("switch.some_plug", "off")
    await house.begin(FOUR)
    await house.down()
    await _quiet(house, "tv", "printer")


async def test_a_reload_or_an_off_duty_that_was_turned_off(house: Cut) -> None:
    await house.begin(FOUR)
    await house.manager._save_now()
    assert house.store["power"]["clean"] is False
    await house.options(boot_delay=30)
    assert house.manager.power.cut is None
    await house.hass.config_entries.async_unload(house.od.entry_id)
    # Nobody looks from here on: whatever ends Home Assistant now says nothing.
    assert house.store["power"]["clean"] is True


async def test_an_old_copy_that_is_put_back(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down(minutes=8 * 24 * 60)
    await _quiet(house, *FOUR)


async def test_a_backup_does_not_look_like_a_power_cut(house: Cut) -> None:
    await house.begin(FOUR)
    await backup.async_pre_backup(house.hass)
    assert house.store["power"]["clean"] is True
    await house.options(boot_delay=30)
    await house.manager._save_now()
    assert house.store["power"]["clean"] is True
    await backup.async_post_backup(house.hass)
    assert house.store["power"]["clean"] is False


async def test_the_mark_is_written_first_thing_when_home_assistant_stops(house: Cut) -> None:
    """Whoever stops it may kill it before the last writes."""
    await house.begin(FOUR)
    await house.manager._save_now()
    assert house.store["power"]["clean"] is False
    before = {}
    house.hass.bus.async_listen_once("homeassistant_stop", lambda event: before.update(house.store["power"]))
    await house.hass.async_stop(force=True)
    assert before["clean"] is True and house.store["power"]["clean"] is True


async def test_turned_off_everything_is_as_before(house: Cut) -> None:
    await house.begin(FOUR, power_report=False)
    await house.down()
    await _quiet(house, *FOUR)
    assert house.titles(ALEX) == ["Freezer is missing", "Leak is missing"]


# ---------------------------------------------------------------------- when it was


async def test_a_clock_that_is_wrong_at_the_start(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down()
    right = dt_util.utcnow()
    house.clock.move_to(right - timedelta(days=30))
    # Freezegun moves the clock nobody sets as well: that one goes on.
    await house.up(*FOUR)
    power = house.manager.power
    await house.passes(5)
    assert house.text().split("\n")[1] == "Devices that are there: 0 of 4."
    assert ("power_cut", "Devices not back: 4") in house.log
    assert power.cut is None


async def test_a_clock_that_is_set_right_meanwhile(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down()
    await house.up(*FOUR)
    power = house.manager.power
    # It was an hour behind at the start: the time since then is what counts.
    power.cut.began -= timedelta(minutes=5)
    await house.passes(5)
    assert "between 19:55 and 20:21" in house.text()


async def test_the_recorder_knows_better_when_it_was(house: Cut) -> None:
    await house.begin(FOUR, suggestions=False)
    await house.down(60)
    last = dt_util.utcnow() - timedelta(minutes=10, seconds=30)
    house.hass.config.components.add("recorder")

    class Recorder:
        async def async_add_executor_job(self, job: Any, *args: Any) -> datetime:
            return last

    with patch("homeassistant.helpers.recorder.get_instance", lambda hass: Recorder()):
        await house.up(*FOUR)
        await house.passes(5)
    assert "between 20:49 and 21:01" in house.text()


async def test_yesterday_has_its_day(house: Cut) -> None:
    await house.begin(FOUR, at="23:50", do_not_disturb=False)
    await house.down(30)
    await house.up(*FOUR)
    await house.passes(5)
    assert "When: between 2026-12-01 23:50 and 00:21." in house.text()


@pytest.mark.parametrize("before", [30, 5], ids=["began while the power was off", "went on already"])
async def test_a_planned_time_is_no_missing_device(house: Cut, before: int) -> None:
    """Off duty by hand or by a planned time: it is not counted, not as gone and not as there."""
    await house.begin(FOUR)
    await house.planned("tv", before, 600)
    await house.passes(6)
    await house.down(40)
    await house.up("leak", "tv", "printer")
    await house.passes(5)
    assert house.state("tv").planned_now and house.state("tv").off_duty
    assert house.text().split("\n")[2:] == ["Devices that are there: 1 of 3.", "Not back yet: Leak, Printer."]


async def test_planned_times_do_not_make_a_power_cut(house: Cut) -> None:
    await house.begin(FOUR)
    for key in ("tv", "printer"):
        await house.planned(key, 30, 600)
    await house.down(40)
    await house.up("leak", "tv", "printer")
    await house.passes(6)
    assert house.titles(ALEX) == ["Leak is missing"]


# ---------------------------------------------------------------------- do not disturb


async def test_it_waits_for_the_morning(house: Cut) -> None:
    keys = {"alarm": CAN_WAIT, "tv": PLAIN, "printer": PLAIN}
    await house.begin(keys, at="02:10")
    await house.down(45)
    await house.up(*keys)
    await house.passes(10)
    assert house.sent[ALEX] == [] and house.waits.count("Do not disturb until 07:00") == 2
    await house.back("tv")
    # Through a restart in the night as well.
    await house.down(5, crash=False)
    await house.up("alarm", "printer")
    call = await house.morning()
    assert call["title"] == TITLE
    assert call["message"].split("\n")[1:] == [
        "When: between 02:10 and 02:56.",
        "Devices that are there: 1 of 3.",
        "Not back yet: Alarm, Printer.",
    ]
    # The alert of the alarm waited too, and is in it.
    assert house.held == {}
    await house.passes(3)
    assert len(house.sent[ALEX]) == 1


async def test_what_goes_off_duty_in_the_night_is_not_missed_in_the_morning(house: Cut) -> None:
    keys = {"alarm": CAN_WAIT, "tv": PLAIN, "printer": PLAIN}
    await house.begin(keys, at="02:10")
    await house.planned("tv", 230, 600)
    await house.down(45)
    await house.up(*keys)
    await house.passes(10)
    assert ("power_cut", "Between 02:10 and 02:56, devices not back: 3") in house.log
    await house.wait(180)
    assert house.state("tv").planned_now
    call = await house.morning()
    assert call["title"] == TITLE
    assert call["message"].split("\n")[2:] == ["Devices that are there: 0 of 2.", "Not back yet: Alarm, Printer."]


async def test_a_freezer_does_not_wait(house: Cut) -> None:
    await house.begin({**FOUR, "alarm": CAN_WAIT}, at="02:10")
    await house.down(45)
    await house.up("freezer", "alarm", "tv", "printer")
    await house.passes(6)
    assert house.titles(ALEX) == [TITLE]
    assert "Not back yet: Freezer, Alarm, Printer, Tv." in house.text()
    assert await house.morning() is None


# ---------------------------------------------------------------------- more than one start


async def test_a_reload_in_the_minutes_after_the_start(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down()
    await house.up(*FOUR)
    await house.passes(1)
    await house.options(boot_delay=30)
    await house.passes(4)
    assert house.titles(ALEX) == [TITLE]
    await house.options(boot_delay=60)
    await house.passes(3)
    assert house.titles(ALEX) == [TITLE] and house.state("freezer").missing


async def test_the_power_goes_twice(house: Cut) -> None:
    """The second time before anything was told: it is one story, from the first time on."""
    await house.begin(FOUR)
    await house.down(30)
    await house.up(*FOUR)
    await house.passes(1)
    await house.down(10)
    house.boot = "third"
    await house.up("freezer")
    await house.passes(5)
    assert "between 20:00 and 20:42" in house.text() and "Not back yet: Freezer." in house.text()


# ---------------------------------------------------------------------- everywhere else


async def test_settings_log_and_diagnostics(house: Cut, hass_ws_client: Any) -> None:
    await house.start(FOUR)
    client = await hass_ws_client(house.hass)
    assert house.manager.snapshot()["power_report"] is True
    await client.send_json_auto_id(
        {"type": "off_duty/settings", "boot_delay": 60, "missing_minutes": 5, "power_report": False}
    )
    assert (await client.receive_json())["success"]
    await house.hass.async_block_till_done()
    assert house.manager.snapshot()["power_report"] is False
    flow = house.hass.config_entries.options
    result = await flow.async_init(house.od.entry_id)
    result = await flow.async_configure(result["flow_id"], {"next_step_id": "defaults"})
    filled = result["data_schema"]({})
    assert filled["power_report"] is False
    await flow.async_configure(result["flow_id"], {**filled, "power_report": True})
    await house.hass.async_block_till_done()
    assert house.od.options["power_report"] is True


async def test_the_log_and_the_diagnostics(house: Cut) -> None:
    await house.begin(FOUR)
    await house.down()
    await house.up(*FOUR)
    await house.passes(1)
    data = await async_get_config_entry_diagnostics(house.hass, house.od)
    assert data["power"]["proven"] is True and data["power"]["boot_known"] is True
    assert "'boot': " not in str(data) and "another" not in str(data)
    await house.passes(4)
    line = next(line for line in log_for_reader(house.manager.log) if line["action"] == "power_cut")
    assert line["reason"] == "Between 20:00 and 20:21, devices not back: 4"
