"""The signal of a must-stay-on device: the fall in its days, the warning, its end, and what is read for it."""

from __future__ import annotations

import json
import random
from collections.abc import Callable, Iterator
from datetime import UTC, datetime, timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import issue_registry as ir
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_capture_events, async_fire_time_changed

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.const import DOMAIN, EVENT_SIGNAL
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.renames import WAIT
from custom_components.off_duty.rule_health import inputs, renamed
from custom_components.off_duty.signal_watch import (
    WINDOW,
    Fall,
    Question,
    Reading,
    Signal,
    SignalWatch,
    _possible,
    fall_of,
    is_back,
    recent_of,
    signal_problem,
    signal_sensors,
    since_work,
)

from .conftest import add_off_duty
from .test_battery_quiet import HOUR, LEAK, MISSING, Leak, _call, _stored
from .test_is_not import _version

RSSI = "sensor.leak_signal"
RULE = {"rule": "must_stay_on", "signal_entity": RSSI}
WEAK, BACK = "Leak has a weaker signal", "Leak has a better signal again"
DAY = 24 * HOUR
LAST = 740000


def series(level: Callable[[int], float], scale: str = "dBm", drops: tuple[float, ...] = ()) -> Reading:
    """Two weeks. `level` gets the number of the day, from 0 to 13."""
    return Reading(scale, LAST, {LAST - WINDOW + 1 + n: level(n) for n in range(WINDOW)}, drops)


def only(reading: Reading, *days: int) -> Reading:
    """The same with only these days on record."""
    first = LAST - WINDOW + 1
    return Reading(reading.scale, LAST, {first + n: reading.days[first + n] for n in days}, reading.drops)


# --------------------------------------------------------------------- the fall


def test_a_steady_signal() -> None:
    assert fall_of(series(lambda n: -70)) is None
    assert fall_of(series(lambda n: -70 + (n % 3) * 2)) is None
    assert fall_of(series(lambda n: -88)) is None


def test_a_slow_fall() -> None:
    # Two weeks from -66: 2 dB a day.
    fall = fall_of(series(lambda n: -66 - 2 * n))
    assert fall == Fall(-90, -76, None)
    # 1 dB a day is 7 dB for the best of the recent days: not large, but clear, and near where it dropped out.
    assert fall_of(series(lambda n: -66 - n)) is None
    assert fall_of(series(lambda n: -66 - n, drops=(-80,))) == Fall(-78, -71, -80)


def test_one_step() -> None:
    def step(size: float, day: int, **more: Any) -> Fall | None:
        return fall_of(series(lambda n: -70 if n < day else -70 - size, **more))

    assert step(12, 11) == Fall(-82, -70, None)
    assert step(11.9, 11) is None
    # Not on the first or the second day: that may be a car in front of the house.
    assert step(20, 12) is None and step(20, 13) is None
    assert step(20, 10) is not None
    # And not one that comes back.
    assert fall_of(series(lambda n: -90 if n in (11, 12) else -70)) is None
    assert fall_of(series(lambda n: -90 if n in (10, 11, 12) else -70)) is None


def test_near_the_level_where_it_dropped_out() -> None:
    def fall(now: float, *drops: float) -> Fall | None:
        return fall_of(series(lambda n: -70 if n < 11 else now, drops=drops))

    # 8 dB is clear, and 3 dB from the level is near.
    assert fall(-78, -81) == Fall(-78, -70, -81)
    assert fall(-78, -81.1) is None
    assert fall(-75.9, -76) is None
    # Far from the level it is known to work at, a large fall is no news either.
    assert fall(-84, -92) is None
    # An outage with the usual signal had another cause: only a large fall counts then.
    assert fall(-78, -70, -72) is None and fall(-82, -70, -72) == Fall(-82, -70, None)
    # The middle one of those that count, so one odd outage does not decide.
    assert fall(-86, -70, -78, -88, -90) == Fall(-86, -70, -88)


def test_a_strong_signal_is_no_news() -> None:
    assert fall_of(series(lambda n: -40 if n < 11 else -59)) is None
    assert fall_of(series(lambda n: -40 if n < 11 else -61)) == Fall(-61, -40, None)
    # In dB, over the noise, no number means that all is well.
    assert fall_of(series(lambda n: 40 if n < 11 else 20, "dB")) == Fall(20, 40, None)


def test_link_quality() -> None:
    def fall(usual: float, now: float, *drops: float) -> Fall | None:
        return fall_of(series(lambda n: usual if n < 11 else now, "lqi", drops))

    # Half of what is usual, and 40 points at least.
    assert fall(200, 100) == Fall(100, 200, None) and fall(200, 101) is None
    assert fall(60, 20) == Fall(20, 60, None) and fall(60, 25) is None
    # With a level a quarter, and 20 points at least.
    assert fall(120, 90, 85) == Fall(90, 120, 85) and fall(120, 91, 85) is None
    assert fall(120, 90, 79) is None
    assert fall(60, 40, 35) == Fall(40, 60, 35) and fall(60, 41, 35) is None


def test_weekends_and_the_weather() -> None:
    # Everybody is at home for two days, whatever the day of the look is.
    for shift in range(7):
        assert fall_of(series(lambda n, shift=shift: -88 if (n + shift) % 7 > 4 else -70, drops=(-88,))) is None
    # One that goes up and down by 6 dB each day has to fall further.
    assert fall_of(series(lambda n: (-70 if n < 11 else -83) - 6 * (n % 2))) is None
    assert fall_of(series(lambda n: (-70 if n < 11 else -94) - 6 * (n % 2))) is not None


def test_days_on_record() -> None:
    fell = series(lambda n: -70 if n < 11 else -90)
    assert fall_of(only(fell, *range(5, 14))) == Fall(-90, -70, None)
    assert fall_of(only(fell, *range(6, 14))) is None
    # Six days before it do, wherever the gaps are.
    assert fall_of(only(fell, 0, 2, 4, 6, 8, 10, 11, 12, 13)) is not None
    # One recent day may be missing, two may not. And a gap is no fall.
    late = series(lambda n: -70 if n < 10 else -90)
    assert fall_of(only(late, *range(11), 12, 13)) is not None
    assert fall_of(only(late, *range(11), 13)) is None
    assert fall_of(only(late, *range(10))) is None and recent_of(only(late, *range(10))) is None
    assert fall_of(Reading("", LAST, {})) is None and recent_of(Reading("", LAST, {})) is None


def test_random_noise_seldom_warns() -> None:
    """A year of daily looks for 200 devices: a median that goes up and down by 3 dB from day to day."""
    rnd = random.Random(41)
    false = {None: 0, -82: 0}
    for _ in range(200):
        days = [-70 + rnd.gauss(0, 3) for _ in range(365 + WINDOW)]
        for limit in false:
            drops = (limit,) if limit else ()
            looks = (days[at : at + WINDOW] for at in range(365))
            false[limit] += any(fall_of(series(look.__getitem__, drops=drops)) for look in looks)
    assert false == {None: 0, -82: 0}


def test_it_ends_halfway_back() -> None:
    fall = Fall(-90, -70, None)
    assert not is_back("dBm", fall, -76.1) and is_back("dBm", fall, -76)
    near = Fall(-78, -70, -80)
    assert not is_back("dBm", near, -73.1) and is_back("dBm", near, -73)
    assert not is_back("lqi", Fall(90, 200, None), 149) and is_back("lqi", Fall(90, 200, None), 150)


def test_what_cannot_be_a_signal() -> None:
    assert [_possible("dBm", level) for level in (-70, 0, 70)] == [True, False, False]
    assert [_possible("lqi", level) for level in (120, 0, -70)] == [True, False, False]
    assert _possible("dB", -5) and _possible("dB", 0) and _possible("dB", 20)


def test_only_the_days_after_work_on_it_count(hass: HomeAssistant) -> None:
    first = datetime(2026, 12, 1, 12, tzinfo=UTC)
    day = dt_util.as_local(first).date().toordinal()
    reading = Reading("dBm", day + 3, {day + n: -70 for n in range(4)}, (-80,))
    assert list(since_work(reading, first).days) == [day + 1, day + 2, day + 3]
    assert since_work(reading, None) is reading


@pytest.mark.parametrize("saved", [None, 3, [], {}, {"now": "x", "usual": -70}, {"looked": 5, "since": "soon"}])
def test_a_store_with_nonsense(saved: Any) -> None:
    assert Signal.restored(saved) == Signal()


# --------------------------------------------------------------------- the rig


class Radio(Leak):
    """The leak sensor, with a signal and the history somebody gives it."""

    history: Reading | None
    asked: list[dict[str, Question]]

    def add_signal(self, entity_id: str = RSSI, unit: str | None = "dBm", **more: Any) -> None:
        more.setdefault("capabilities", {"state_class": "measurement"})
        kind = more.pop("kind", None if unit in ("lqi", None) else "signal_strength")
        self.add(entity_id, None, kind, unit_of_measurement=unit, **more)
        if "disabled_by" not in more:
            self.hass.states.async_set(entity_id, "-70", {"unit_of_measurement": unit})

    async def begin(self, options: dict[str, Any] | None = None, **rule: Any) -> None:
        await self.install()
        self.add_signal()
        await self.start_with({**RULE, **rule}, options)
        await self.look()

    async def start_with(self, rule: dict[str, Any], options: dict[str, Any] | None = None) -> None:
        self.od = await add_off_duty(self.hass, {self.dev: rule}, notify=["notify.mobile_app_pixel"], **(options or {}))
        await self.wait()

    async def look(self) -> None:
        """Until what was asked for is read and judged."""
        await self.wait()
        await self.hass.async_block_till_done(wait_background_tasks=True)
        await self.wait()

    async def next_day(self) -> None:
        await self.wait(DAY)
        await self.look()

    def say(self, *levels: float, drops: tuple[float, ...] = (), scale: str = "dBm") -> None:
        """The days until yesterday, the last one last."""
        self.levels, self.drops, self.scale = levels, drops, scale

    def read(self, questions: dict[str, Question], now: datetime) -> dict[str, Reading] | None:
        self.asked.append(questions)
        if self.levels is None:
            return None
        last = dt_util.as_local(now).date().toordinal() - 1
        days = {last - n: level for n, level in enumerate(reversed(self.levels))}
        return {device_id: Reading(self.scale, last, days, self.drops) for device_id in questions}


FINE, FELL = (-70,) * 14, (-70,) * 11 + (-88,) * 3


@pytest.fixture
def radio(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Iterator[Radio]:
    freezer.move_to("2026-12-01 20:00:00+00:00")
    found = Radio(hass, freezer)
    found.asked = []
    found.say(*FINE)

    async def read(_self: SignalWatch, questions: dict[str, Question], now: datetime) -> Any:
        return found.read(questions, now)

    with patch.object(SignalWatch, "_read", read):
        yield found


# --------------------------------------------------------------------- the warning


async def test_a_weaker_signal_is_told_once(radio: Radio) -> None:
    await radio.begin()
    events = async_capture_events(radio.hass, EVENT_SIGNAL)
    assert radio.sent == [] and radio.issues == [] and len(radio.asked) == 1
    radio.say(*FELL)
    await radio.next_day()
    assert radio.sent == [WEAK]
    assert radio.messages == [
        "Its signal is -88 dBm now, 18 dB weaker than before. Bring it closer, or put a repeater in between."
    ]
    assert radio.tags == [f"off_duty_{radio.dev}_signal_weak"]
    assert radio.issues == [f"signal_weak_{radio.dev}"]
    issue = ir.async_get(radio.hass).async_get_issue(DOMAIN, f"signal_weak_{radio.dev}")
    assert issue.severity is ir.IssueSeverity.WARNING
    assert issue.translation_placeholders == {"name": "Leak", "now": "-88 dBm", "usual": "-70 dBm"}
    shown = {"now": -88, "usual": -70, "limit": None, "unit": "dBm"}
    assert [(e.data["device_id"], e.data["signal_weak"], e.data["signal"]) for e in events] == [
        (radio.dev, True, shown)
    ]
    assert ("signal_weak", "Signal -88 dBm (it was -70 dBm)") in radio.log
    assert radio.shown["signal_weak"] is True and radio.shown["signal"] == shown
    # It is there, so the sensor for a device that is gone stays off.
    assert radio.hass.states.get(MISSING).state == "off"
    assert radio.attributes["signal_weak"] is True and radio.attributes["signal"] == shown
    # Weaker still: the issue follows, and nobody is told again.
    radio.say(*(-70,) * 10, *(-90,) * 4)
    await radio.next_day()
    assert radio.sent == [WEAK] and len(events) == 1
    issue = ir.async_get(radio.hass).async_get_issue(DOMAIN, f"signal_weak_{radio.dev}")
    assert issue.translation_placeholders["now"] == "-90 dBm"


async def test_where_it_dropped_out_before_is_said(radio: Radio) -> None:
    radio.say(*(-70,) * 11, *(-78,) * 3, drops=(-80,))
    await radio.begin()
    assert radio.sent == [WEAK]
    assert radio.messages == [
        "Its signal is -78 dBm now, 8 dB weaker than before. It dropped out at -80 dBm before. "
        "Bring it closer, or put a repeater in between."
    ]
    assert radio.shown["signal"]["limit"] == -80


async def test_it_ends_when_the_signal_is_back(radio: Radio) -> None:
    radio.say(*FELL)
    await radio.begin()
    events = async_capture_events(radio.hass, EVENT_SIGNAL)
    # Better, but not halfway. And days without a reading say nothing.
    for levels in ((*FELL, -80, -80, -80), (-88,), ()):
        radio.say(*levels[-14:])
        await radio.next_day()
        assert radio.sent == [WEAK] and radio.state.signal_weak
    # Weak for so long that the days before are gone: it is still weaker than it was.
    radio.say(*(-88,) * 14)
    await radio.next_day()
    assert radio.state.signal_weak
    radio.say(*(-88,) * 11, *(-73,) * 3)
    await radio.next_day()
    assert radio.sent == [WEAK, BACK] and radio.messages[1] == "Its signal is -73 dBm now."
    assert radio.issues == [] and [e.data["signal_weak"] for e in events] == [False]
    assert ("signal_ok", "Signal -73 dBm (it was -70 dBm)") in radio.log
    assert radio.shown["signal"] is None and radio.attributes["signal"] is None


async def test_it_reads_once_a_day_and_not_at_night(radio: Radio) -> None:
    # Noon at home, in the time zone of the tests.
    await radio.begin()
    for _ in range(21):
        await radio.wait(HOUR)
        await radio.look()
    assert len(radio.asked) == 1
    await radio.wait(HOUR)
    await radio.look()
    assert len(radio.asked) == 2
    # A reload does not read again.
    await radio.hass.config_entries.async_reload(radio.od.entry_id)
    await radio.look()
    assert len(radio.asked) == 2


async def test_no_rule_no_reading(radio: Radio) -> None:
    await radio.install()
    radio.add_signal()
    radio.od = await add_off_duty(radio.hass, {radio.dev: {"rule": "must_stay_on"}})
    await radio.next_day()
    assert radio.asked == [] and "signal" not in radio.state.saved()


async def test_a_read_that_fails_is_tried_after_an_hour(radio: Radio) -> None:
    radio.levels = None
    await radio.begin()
    await radio.wait(HOUR - 60)
    await radio.look()
    assert len(radio.asked) == 1 and radio.state.signal.looked is None
    radio.say(*FELL)
    await radio.wait(120)
    await radio.look()
    assert len(radio.asked) == 2 and radio.sent == [WEAK]


async def test_without_a_recorder_and_with_a_broken_one(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    house = Radio(hass, freezer)
    house.asked = []
    await house.begin()
    # Nothing on record: looked at, and nothing to say.
    assert house.state.signal.looked and house.sent == [] and "history of the signal" not in caplog.text
    ask = {house.dev: Question(RSSI, "dBm", "dBm")}
    watch = house.od.runtime_data.signals
    hass.config.components.add("recorder")
    assert await watch._read(ask, dt_util.utcnow()) is None
    hass.config.components.remove("recorder")
    assert caplog.text.count("Could not read the history of the signal") == 1


async def test_it_is_repeated_once_a_day_at_most(radio: Radio) -> None:
    radio.say(*FELL)
    await radio.begin(options={"notify_repeat": 6})
    for _ in range(23):
        await radio.wait(HOUR)
    assert radio.sent == [WEAK]
    await radio.wait(HOUR)
    assert radio.sent == [WEAK] * 2
    # Somebody is on it, and then somebody ignores its issue.
    radio.od.runtime_data.async_seen([radio.dev], ["signal_weak"])
    await radio.wait(23 * HOUR)
    assert radio.sent.count(WEAK) == 2 and radio.shown["seen"].keys() == {"signal_weak"}
    ir.async_get(radio.hass).async_ignore(DOMAIN, f"signal_weak_{radio.dev}", True)
    await radio.wait(49 * HOUR)
    assert radio.sent.count(WEAK) == 2


async def test_it_waits_for_the_end_of_do_not_disturb(radio: Radio) -> None:
    radio.say(*FELL)
    hours = {"do_not_disturb": True, "do_not_disturb_from": "11:00", "do_not_disturb_to": "14:00"}
    await radio.begin(options=hours)
    assert radio.state.signal_weak and radio.sent == [] and radio.issues == [f"signal_weak_{radio.dev}"]
    await radio.wait(3 * HOUR)
    assert radio.sent == [WEAK]


async def test_a_device_that_goes_missing_keeps_it(radio: Radio) -> None:
    radio.say(*FELL)
    await radio.begin()
    radio.hass.states.async_set(RSSI, "unavailable", {"unit_of_measurement": "dBm"})
    await radio.set(LEAK, "unavailable")
    await radio.wait(5 * 60)
    assert radio.sent == [WEAK, "Leak is missing"] and radio.state.signal_weak
    assert radio.issues == [f"missing_{radio.dev}", f"signal_weak_{radio.dev}"]
    # Its outage is asked for on the next look.
    await radio.next_day()
    assert len(radio.asked[-1][radio.dev].outages) == 1


async def test_not_while_somebody_works_on_it_and_then_from_the_beginning(radio: Radio) -> None:
    radio.say(*FELL)
    await radio.begin()
    manager = radio.od.runtime_data
    await manager.async_start_maintenance([radio.dev])
    await radio.hass.async_block_till_done()
    assert radio.issues == [] and radio.sent == [WEAK] and not radio.state.signal_weak
    await radio.next_day()
    assert len(radio.asked) == 1
    await manager.async_end_maintenance([radio.dev])
    await radio.look()
    # The days before it do not count, also not after a reload.
    await radio.hass.config_entries.async_reload(radio.od.entry_id)
    for _ in range(9):
        await radio.next_day()
    assert radio.sent.count(WEAK) == 1 and radio.issues == []
    await radio.next_day()
    assert radio.sent.count(WEAK) == 2


async def test_work_that_begins_while_it_reads(radio: Radio) -> None:
    await radio.begin()
    manager = radio.od.runtime_data
    radio.say(*FELL)
    radio.clock.tick(timedelta(days=1))
    manager.signals.look(dt_util.utcnow())
    await manager.async_start_maintenance([radio.dev])
    await radio.look()
    await manager.async_end_maintenance([radio.dev])
    await radio.look()
    assert radio.sent == [] and not radio.state.signal_weak


# --------------------------------------------------------------------- the store and the rule


async def test_a_reload_and_a_restart_keep_it(
    radio: Radio, hass_storage: dict[str, Any], freezer: FrozenDateTimeFactory
) -> None:
    radio.say(*(-70,) * 11, *(-78,) * 3, drops=(-80,))
    await radio.begin()
    before = radio.state.signal, radio.state.signal_weak_told_at
    await radio.hass.config_entries.async_reload(radio.od.entry_id)
    await radio.look()
    assert (radio.state.signal, radio.state.signal_weak_told_at) == before and before[1]
    assert radio.sent == [WEAK] and radio.issues == [f"signal_weak_{radio.dev}"] and len(radio.asked) == 1


async def test_a_start_with_it_in_the_store(radio: Radio, hass_storage: dict[str, Any]) -> None:
    now = datetime.now(UTC).isoformat()
    kept = {"looked": now, "since": None, "now": -88.4, "usual": -70.2, "limit": None, "told_at": now}
    await radio.install()
    radio.add_signal()
    hass_storage["off_duty"] = _stored(radio.dev, RULE, signal=kept)
    # Its integration has not written it yet.
    radio.hass.states.async_remove(RSSI)
    radio.hass.set_state(CoreState.starting)
    radio.od = await add_off_duty(radio.hass, {radio.dev: RULE}, notify=["notify.mobile_app_pixel"])
    radio.hass.set_state(CoreState.running)
    radio.od.runtime_data._started_cb(radio.hass)
    await radio.look()
    assert radio.sent == [] and radio.issues == [f"signal_weak_{radio.dev}"] and radio.asked == []
    issue = ir.async_get(radio.hass).async_get_issue(DOMAIN, radio.issues[0])
    assert issue is not None and issue.translation_placeholders is not None
    assert issue.translation_placeholders["now"] == "-88 dBm"
    assert radio.shown["signal"] == {"now": -88, "usual": -70, "limit": None, "unit": "dBm"}
    assert radio.state.saved()["signal"] == kept


async def test_undo_and_another_sensor(radio: Radio, hass_ws_client: Any) -> None:
    radio.say(*FELL)
    await radio.begin()
    radio.add_signal("sensor.leak_link", "lqi")
    client = await hass_ws_client(radio.hass)
    said = await _call(client, "rule/remove", device_id=radio.dev)
    await radio.hass.async_block_till_done()
    assert radio.issues == []
    assert (await _call(client, "undo", undo=said["result"]["undo"]))["success"]
    await radio.look()
    assert radio.state.signal_weak and radio.issues == [f"signal_weak_{radio.dev}"] and radio.sent == [WEAK]
    # Another sensor is another signal, and it is looked at right away.
    asked = len(radio.asked)
    radio.say(*(120,) * 14, scale="lqi")
    rule = {**RULE, "signal_entity": "sensor.leak_link"}
    assert (await _call(client, "rule/set", device_id=radio.dev, rule=rule))["success"]
    await radio.look()
    assert not radio.state.signal_weak and radio.issues == [] and len(radio.asked) == asked + 1
    assert radio.asked[-1][radio.dev].scale == "lqi"
    assert (await _call(client, "rule/set", device_id=radio.dev, rule={"rule": "must_stay_on"}))["success"]
    await radio.look()
    assert "signal" not in radio.state.saved()


async def test_a_renamed_sensor_is_followed(radio: Radio) -> None:
    radio.say(*FELL)
    await radio.begin()
    er.async_get(radio.hass).async_update_entity(RSSI, new_entity_id="sensor.attic")
    radio.hass.states.async_remove(RSSI)
    radio.hass.states.async_set("sensor.attic", "-88", {"unit_of_measurement": "dBm"})
    radio.clock.tick(WAIT + 1)
    async_fire_time_changed(radio.hass)
    await radio.hass.async_block_till_done()
    assert radio.od.options["devices"][radio.dev]["signal_entity"] == "sensor.attic"
    await radio.look()
    assert radio.state.signal_weak and radio.sent == [WEAK]
    # The log names it, for administrators only.
    line = next(line for line in radio.od.runtime_data.log if line["action"] == "rule_updated")
    assert line["reason"] == f"{RSSI} is now sensor.attic" and line["private"]
    assert renamed(RULE, RSSI, "sensor.x")["signal_entity"] == "sensor.x"
    assert inputs(RULE) == [(-1, RSSI)]


async def test_which_sensors(radio: Radio) -> None:
    await radio.install()
    hass, dev = radio.hass, radio.dev
    assert signal_problem(hass, dev) == "no_signal"
    # A share, a sensor of something else, and one that Off Duty made.
    radio.add_signal("sensor.leak_percent", "%")
    radio.add("sensor.leak_volt", "3", "voltage", unit_of_measurement="V")
    radio.add_signal("sensor.leak_own", platform=DOMAIN)
    assert signal_problem(hass, dev) == "no_signal"
    radio.add_signal("sensor.leak_plain", capabilities=None)
    assert signal_problem(hass, dev) == "signal_no_statistics"
    radio.add_signal("sensor.leak_off", disabled_by=er.RegistryEntryDisabler.INTEGRATION)
    assert signal_problem(hass, dev) == "signal_disabled" and signal_sensors(hass, dev) == []
    # Zigbee2MQTT gives the link quality a unit, ZHA only a name.
    radio.add_signal()
    radio.add_signal("sensor.leak_quality", "lqi")
    radio.add_signal("sensor.leak_lqi", None)
    found = {entity.entity_id for entity in signal_sensors(hass, dev)}
    assert found == {RSSI, "sensor.leak_quality", "sensor.leak_lqi"} and signal_problem(hass, dev) is None


async def test_rules_the_panel_can_save(radio: Radio, hass_ws_client: Any) -> None:
    await radio.install()
    radio.add_signal("sensor.leak_off", disabled_by=er.RegistryEntryDisabler.INTEGRATION)
    radio.od = await add_off_duty(radio.hass, {})
    client = await hass_ws_client(radio.hass)

    async def save(**rule: Any) -> str:
        said = await _call(client, "rule/set", device_id=radio.dev, rule={"rule": "must_stay_on", **rule})
        await radio.hass.async_block_till_done()
        return "" if said["success"] else said["error"].get("translation_key") or said["error"]["code"]

    assert await save(signal_entity="sensor.leak_off") == "signal_disabled"
    radio.add_signal()
    radio.hass.states.async_set("sensor.other", "-70", {"unit_of_measurement": "dBm"})
    assert await save(signal_entity="sensor.other") == "no_signal"
    assert await save(signal_entity="switch.leak") == "invalid_format"
    assert await save(rule="manual", signal_entity=RSSI) == "invalid_format"
    assert await save(signal_entity=RSSI) == ""
    assert radio.od.options["devices"][radio.dev] == RULE
    about = (await _call(client, "device", device_id=radio.dev))["result"]["signal"]
    assert about == {"sensors": [RSSI], "problem": None}


async def test_the_editor_gets_the_days(radio: Radio, hass_ws_client: Any) -> None:
    radio.say(*FELL, drops=(-90, -70))
    await radio.begin()
    client = await hass_ws_client(radio.hass)
    asked = len(radio.asked)
    for _ in range(2):
        found = (await _call(client, "signal", device_id=radio.dev, entity_id=RSSI))["result"]
    assert len(radio.asked) == asked + 1
    assert found["points"][0] == [0, -70] and found["points"][-1] == [13, -88] and len(found["points"]) == 14
    assert found["limit"] == -90 and found["needs"] == 9 and found["since"] == "2026-11-17"
    assert (await _call(client, "signal", device_id=radio.dev, entity_id=LEAK))["result"] is None


async def test_the_options_flow(radio: Radio) -> None:
    await radio.install()
    radio.add_signal()
    radio.od = await add_off_duty(radio.hass, {})
    flows = radio.hass.config_entries.options
    form = await flows.async_init(radio.od.entry_id)
    form = await flows.async_configure(form["flow_id"], {"next_step_id": "add_device"})
    form = await flows.async_configure(form["flow_id"], {"device": radio.dev, "rule": "must_stay_on"})
    assert "signal_entity" in {str(key) for key in form["data_schema"].schema}
    said = {"turn_on": "never", "on_fail": "alert", "signal_entity": RSSI}
    form = await flows.async_configure(form["flow_id"], said)
    assert form["type"] is FlowResultType.CREATE_ENTRY
    await radio.hass.async_block_till_done()
    assert radio.od.options["devices"][radio.dev] == RULE


async def test_what_others_see(radio: Radio) -> None:
    radio.say(*FELL)
    await radio.begin()
    seen = for_reader(radio.od.runtime_data.snapshot())["devices"][0]
    # The numbers, as of the other warnings. Not which entity it is.
    assert seen["signal_weak"] is True and seen["signal"]["now"] == -88 and RSSI not in json.dumps(seen)
    out = json.dumps(await async_get_config_entry_diagnostics(radio.hass, radio.od), default=str)
    assert RSSI not in out and '"usual": -70' in out


def test_an_older_version_leaves_the_key_alone(tmp_path: Path) -> None:
    """1.0.1 knows a must-stay-on rule by its kind, and does nothing with a key it does not know."""
    old = _version("v1.0.1", tmp_path)
    assert old.conditions(RULE) == [RULE]
    assert old.stored(RULE) == RULE
