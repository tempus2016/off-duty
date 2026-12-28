"""Which integration starts first when several devices come back (`start_after`), and how far apart (`stagger`)."""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import patch

import pytest
import voluptuous as vol
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryDisabler, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty import scripts
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import unloaded_entries
from custom_components.off_duty.rules import conditions, parts
from custom_components.off_duty.start_order import can_be_first, refused_order
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_boot_answer import IP, Net, net  # noqa: F401 - no test here sends a real ping
from .test_hold_up import look
from .test_is_not import _version

LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
KEYS = ("router", "nas", "camera")


class House:
    """Some integrations with a device each, a plug for every one of them, and a clock."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.entry: dict[str, MockConfigEntry] = {}
        self.ids: dict[str, str] = {}
        # The integrations in the order they were set up, each with the seconds since `mark`.
        self.starts: list[tuple[str, int]] = []
        self.at = dt_util.utcnow()

    def rule(self, key: str, after: tuple[str, ...] = (), **more: Any) -> dict[str, Any]:
        first = {"start_after": [self.ids[k] for k in after]} if after else {}
        return {"rule": "plug_off", "entity": f"switch.{key}", **first, **more}

    async def start(
        self,
        after: dict[str, tuple[str, ...]] | None = None,
        rules: dict[str, dict[str, Any]] | None = None,
        keys: tuple[str, ...] = KEYS,
        **options: Any,
    ) -> House:
        """Every device is off duty: its plug is off. `rules` has what a rule has more, or a whole one."""
        for key in keys:
            install_fake(self.hass, f"fake_{key}")
            self.hass.states.async_set(f"switch.{key}", "off")
            self.entry[key] = await add_fake_entry(self.hass, [key], f"fake_{key}")
            self.ids[key] = device_id(self.hass, key, f"fake_{key}")
        after, rules = after or {}, rules or {}
        every = {}
        for key in keys:
            more = rules.get(key, {})
            every[self.ids[key]] = more if "rule" in more else self.rule(key, after.get(key, ()), **more)
        real = self.hass.config_entries.async_setup

        async def setup(entry_id: str, _lock: bool = True) -> bool:
            for key, entry in self.entry.items():
                if entry.entry_id == entry_id:
                    self.starts.append((key, round((dt_util.utcnow() - self.at).total_seconds())))
            return await real(entry_id, _lock)

        self.hass.config_entries.async_setup = setup  # type: ignore[method-assign]
        self.od = await add_off_duty(self.hass, every, **{"boot_delay": 10, **options})
        await self.look()
        self.mark()
        return self

    def mark(self) -> None:
        self.at, self.seen = dt_util.utcnow(), len(self.manager.log)
        self.starts.clear()

    @property
    def manager(self) -> Any:
        return self.od.runtime_data

    def state(self, key: str) -> Any:
        return self.manager.devices[self.ids[key]]

    def shown(self, key: str) -> dict[str, Any]:
        return next(d for d in self.manager.snapshot()["devices"] if d["id"] == self.ids[key])

    def due(self, key: str) -> int | None:
        """In how many seconds since `mark` the overview says it starts."""
        at = self.shown(key)["setup_at"]
        return round((dt_util.parse_datetime(at) - self.at).total_seconds()) if at else None

    def loaded(self, *keys: str) -> list[bool]:
        return [self.entry[key].state is LOADED for key in keys or KEYS]

    async def look(self) -> None:
        await self.hass.async_block_till_done(wait_background_tasks=True)
        await evaluate(self.hass, self.od)

    async def plugs(self, to: str, *keys: str) -> None:
        for key in keys or tuple(self.entry):
            self.hass.states.async_set(f"switch.{key}", to)
        await self.look()

    async def go(self, seconds: int, step: int = 1) -> None:
        for _ in range(0, seconds, step):
            self.freezer.tick(timedelta(seconds=step))
            async_fire_time_changed(self.hass)
            await self.hass.async_block_till_done(wait_background_tasks=True)

    def fail(self, key: str, how: Any = "error") -> None:
        self.hass.data[f"fake_{key}_fail"] = how

    def silent(self, key: str, silent: bool = True) -> None:
        self.hass.states.async_set(f"sensor.{key}", "unavailable" if silent else "42")

    def log(self, *actions: str) -> list[tuple[str, str, str]]:
        lines = self.manager.log[self.seen :]
        return [(x["name"], x["action"], x["reason"]) for x in lines if not actions or x["action"] in actions]


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


# ---------------------------------------------------------------------- the time between two starts


async def test_without_the_setting_they_start_together(house: House) -> None:
    await house.start()
    await house.plugs("on")
    assert [house.due(key) for key in KEYS] == [10, 10, 10]
    await house.go(12)
    assert [at for _, at in house.starts] == [house.starts[0][1]] * 3 and all(house.loaded())


async def test_one_after_the_other(house: House) -> None:
    await house.start(stagger=8)
    await house.plugs("on")
    # The rows say the real moment from the beginning.
    assert sorted(house.due(key) for key in KEYS) == [10, 18, 26]
    assert "Setting up again at" in house.state("camera").note
    order = sorted(KEYS, key=house.due)
    await house.go(12)
    assert sum(house.loaded()) == 1
    assert [house.due(key) - house.starts[0][1] for key in order[1:]] == [8, 16]
    await house.go(20)
    assert [key for key, _ in house.starts] == order
    first = house.starts[0][1]
    assert [at - first for _, at in house.starts] == [0, 8, 16]
    assert house.log("not_waited") == []
    assert house.manager._order_timers == {} or house.manager.order.look_at is None


async def test_several_devices_on_one_integration_are_one_start(house: House, hass: HomeAssistant) -> None:
    install_fake(hass, "fake_pair")
    pair = await add_fake_entry(hass, ["one", "two"], "fake_pair")
    house.entry["pair"] = pair
    hass.states.async_set("switch.pair", "off")
    both = {device_id(hass, k, "fake_pair"): {"rule": "plug_off", "entity": "switch.pair"} for k in ("one", "two")}
    await house.start(keys=("nas",), stagger=8)
    hass.config_entries.async_update_entry(
        house.od, options={**house.od.options, "devices": {**house.od.options["devices"], **both}}
    )
    await house.look()
    house.mark()
    await house.plugs("on", "nas", "pair")
    await house.go(30)
    assert len(house.starts) == 2 and house.starts[1][1] - house.starts[0][1] == 8


async def test_what_is_due_later_anyway_does_not_wait(house: House) -> None:
    await house.start(rules={"nas": {"boot_delay": 30}}, keys=("router", "nas"), stagger=8)
    await house.plugs("on")
    assert (house.due("router"), house.due("nas")) == (10, 30)
    await house.go(32)
    assert house.starts[1][1] - 30 <= 1


async def test_a_wake_is_never_held_up_and_goes_first(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, stagger=30)
    await house.plugs("on", "router", "nas")
    await house.go(11)
    assert len(house.starts) == 1
    await house.manager.async_wake([house.ids["camera"]])
    assert house.starts[1][0] == "camera" and house.starts[1][1] == 11
    # And the one that waited goes on waiting, now from the wake.
    assert 11 + 30 in (house.due("nas"), house.due("router"))


async def test_a_wake_that_turns_the_plug_on_waits_for_nobody(house: House, hass: HomeAssistant) -> None:
    """That wake is over as soon as the plug is on: the boot delay runs without it, and it is still by hand."""

    async def turn_on(call: Any) -> None:
        hass.states.async_set("switch.camera", "on")

    await house.start(after={"camera": ("nas",)}, stagger=30)
    hass.services.async_register("switch", "turn_on", turn_on)
    options = {**house.od.options["devices"]}
    options[house.ids["camera"]] = {**options[house.ids["camera"]], "wake_switch": "switch.camera"}
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": options})
    await house.look()
    house.mark()
    await house.plugs("on", "router")
    await house.go(5)
    await house.manager.async_wake([house.ids["camera"]])
    await house.look()
    assert not house.state("camera").off_duty and not house.loaded("camera")[0]
    assert house.shown("camera")["waits_for"] == []
    await house.go(12)
    assert house.loaded("router", "nas", "camera") == [True, False, True]


async def test_a_pause_starts_everything_at_once(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, stagger=30)
    await house.manager.async_pause()
    assert all(house.loaded()) and {at for _, at in house.starts} == {0}


async def test_a_reload_in_the_middle(house: House, hass: HomeAssistant) -> None:
    await house.start(stagger=8)
    await house.plugs("on")
    await house.go(11)
    before = {key: house.due(key) for key in KEYS}
    assert sum(house.loaded()) == 1
    await hass.config_entries.async_reload(house.od.entry_id)
    await house.look()
    assert {key: house.due(key) for key in KEYS} == before
    await house.go(20)
    assert all(house.loaded()) and house.starts[2][1] - house.starts[0][1] == 16


async def test_nothing_of_a_turn_is_stored(house: House) -> None:
    """After a restart Home Assistant starts everything itself, so there is nothing to hold up any more."""
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"), stagger=8)
    house.fail("nas", True)
    await house.plugs("on")
    await house.go(20)
    assert unloaded_entries(house.hass)[house.entry["camera"].entry_id]["turn"].waited
    data = json.dumps(house.manager._data(), default=str)
    assert not any(word in data for word in ("by_hand", "last_start", "gave_up", "waits_for"))


async def test_a_clock_that_was_set_back(house: House) -> None:
    await house.start(stagger=30)
    house.manager.order.started(dt_util.utcnow() + timedelta(hours=1))
    await house.plugs("on", "nas")
    assert house.due("nas") == 10
    await house.go(12)
    assert house.loaded("nas") == [True]


async def test_one_that_hangs_does_not_stop_the_others(house: House, hass: HomeAssistant) -> None:
    await house.start(stagger=5)
    hang = asyncio.Event()
    counted = hass.config_entries.async_setup

    async def setup(entry_id: str, _lock: bool = True) -> bool:
        if entry_id == house.entry[first].entry_id:
            await hang.wait()
        return await counted(entry_id, _lock)

    hass.config_entries.async_setup = setup  # type: ignore[method-assign]
    await house.plugs("on")
    first = min(KEYS, key=house.due)
    others = [key for key in KEYS if key != first]
    house.freezer.tick(timedelta(seconds=11))
    # 30 seconds for the one that hangs, and then the next one at once: its gap was over long ago.
    await look(house.freezer, house.manager)
    assert sorted(house.loaded(*others)) == [False, True]
    house.freezer.tick(timedelta(seconds=6))
    await look(house.freezer, house.manager)
    assert house.loaded(*others) == [True, True] and house.loaded(first) == [False]
    hang.set()
    await house.look()
    assert house.loaded(first) == [True]


async def test_the_tries_after_a_failed_start_keep_the_gap(house: House) -> None:
    await house.start(stagger=20)
    for key in KEYS:
        house.fail(key)
    await house.plugs("on")
    await house.go(150)
    times = sorted(at for _, at in house.starts)
    assert len(times) >= 6
    assert all(later - sooner >= 20 for sooner, later in zip(times, times[1:], strict=False)), times
    # Somebody asks for one now: that is not held up.
    key = next(k for k in KEYS if house.state(k).try_at)
    house.mark()
    await house.manager.async_try_now([house.ids[key]])
    assert (key, 0) in house.starts


# ---------------------------------------------------------------------- the order


async def test_the_order(house: House) -> None:
    await house.start(after={"camera": ("nas",), "nas": ("router",)}, rules={"router": {"boot_delay": 30}})
    await house.plugs("on")
    assert house.shown("camera")["waits_for"] == [house.ids["nas"]]
    assert house.state("camera").note == "Waiting for Nas"
    # With a device to wait for it is the latest moment.
    assert house.due("camera") == 10 + 600
    assert house.manager.attributes(house.state("camera"))["waits_for"] == [house.ids["nas"]]
    await house.go(28)
    assert house.starts == []
    await house.go(20)
    assert [key for key, _ in house.starts] == ["router", "nas", "camera"]
    assert house.starts[2][1] <= 45 and house.log("not_waited") == []


async def test_first_the_order_then_the_gap(house: House) -> None:
    await house.start(after={"router": ("nas",)}, stagger=10)
    await house.plugs("on")
    await house.go(60)
    names = [key for key, _ in house.starts]
    times = [at for _, at in house.starts]
    assert names.index("nas") < names.index("router")
    assert all(b - a >= 10 for a, b in zip(times, times[1:], strict=False))


async def test_back_is_when_it_answers_or_had_a_minute(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"))
    await house.plugs("on", "nas")
    with patch.object(type(house.manager), "_answered", return_value=None):
        await house.go(12)
        assert house.loaded("nas") == [True]
        await house.plugs("on", "camera")
        await house.go(40)
        assert house.loaded("camera") == [False] and house.shown("camera")["waits_for"]
        await house.go(30)
        assert house.loaded("camera") == [True]


async def test_ten_minutes_at_most(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"), not_back_minutes=5)
    house.fail("nas", True)
    await house.plugs("on")
    await house.go(600, 5)
    assert house.loaded("camera") == [False]
    # While it is held up nobody expects it back.
    assert not house.state("camera").not_back
    await house.go(20, 5)
    assert house.loaded("camera") == [True]
    assert house.log("not_waited") == [("Camera", "not_waited", "Nas was not back after 10 min")]


async def test_the_alert_counts_from_the_real_start(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"), not_back_minutes=5)
    await house.plugs("on", "camera")
    # The rule of the NAS ends long after: until then it is off duty, so nobody waits for it.
    await house.go(12)
    assert house.loaded("camera") == [True]
    await house.plugs("off", "camera")
    house.fail("nas", True)
    house.fail("camera", True)
    await house.plugs("on")
    house.mark()
    await house.go(620, 5)
    started = next(at for key, at in house.starts if key == "camera")
    assert not house.state("camera").not_back
    await house.go(started + 280 - 620, 5)
    assert not house.state("camera").not_back
    await house.go(60, 5)
    assert house.state("camera").not_back


async def test_nobody_waits_for_a_device_that_is_off_duty_for_longer(house: House) -> None:
    await house.start(after={"camera": ("nas",)})
    await house.plugs("on", "camera")
    assert house.shown("camera")["waits_for"] == [] and house.due("camera") == 10
    await house.go(12)
    assert house.loaded("camera") == [True] and house.log("not_waited") == []


@pytest.mark.parametrize(("ends", "waits"), [(5, True), (40, False)])
async def test_one_that_is_back_soon_by_the_clock_is_waited_for(
    house: House, freezer: FrozenDateTimeFactory, ends: int, waits: bool
) -> None:
    now = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    freezer.move_to(now)
    times = {"rule": "times", "start": "10:00", "end": (now + timedelta(minutes=ends)).strftime("%H:%M")}
    await house.start(after={"camera": ("nas",)}, rules={"nas": times})
    assert house.state("nas").off_duty
    await house.plugs("on", "camera")
    await house.go(60, 5)
    assert house.loaded("camera") == [not waits]
    if waits:
        await house.go(270, 5)
        assert house.loaded("nas", "camera") == [True, True]
        assert [key for key, _ in house.starts] == ["nas", "camera"]


@pytest.mark.parametrize("why", ["deleted", "disabled", "not_watched", "gave_up", "signs_in", "not_back"])
async def test_nobody_waits_for_a_device_that_will_not_come(house: House, hass: HomeAssistant, why: str) -> None:
    await house.start(after={"camera": ("nas",)}, rules={"nas": {"tries": 1}}, not_back_minutes=1)
    if why in ("gave_up", "signs_in"):
        house.fail("nas", "error" if why == "gave_up" else "auth")
    if why == "not_back":
        house.fail("nas", True)
    await house.plugs("on", "nas")
    await house.go(100 if why == "not_back" else 12)
    if why == "deleted":
        dr.async_get(hass).async_remove_device(house.ids["nas"])
    elif why == "disabled":
        await hass.config_entries.async_set_disabled_by(house.entry["nas"].entry_id, ConfigEntryDisabler.USER)
    elif why == "not_watched":
        rules = {k: v for k, v in house.od.options["devices"].items() if k != house.ids["nas"]}
        hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": rules})
    await house.look()
    await house.plugs("on", "camera")
    assert house.shown("camera")["waits_for"] == []
    await house.go(12)
    assert house.loaded("camera") == [True] and house.log("not_waited") == []


async def test_a_device_that_must_stay_on(house: House) -> None:
    must = {"rule": "must_stay_on"}
    await house.start(after={"camera": ("router",)}, rules={"router": must}, missing_minutes=1)
    # It is there: nothing to wait for.
    await house.plugs("on", "camera")
    assert house.shown("camera")["waits_for"] == []
    await house.plugs("off", "camera")
    # Its integration runs, but it says nothing: it may be starting as well. A minute, as for any other.
    house.silent("router")
    await house.look()
    await house.plugs("on", "camera")
    assert house.shown("camera")["waits_for"] == [house.ids["router"]]
    await house.go(75)
    assert house.state("router").missing and house.loaded("camera") == [True]


async def test_the_way_back_of_a_holiday(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, stagger=5)
    await house.plugs("on")
    await house.go(60)
    every = list(house.ids.values())
    await house.manager.async_set(every, None, False)
    assert not any(house.loaded())
    house.mark()
    await house.manager.async_clear(every)
    await house.go(60)
    names = [key for key, _ in house.starts]
    assert len(names) == 3 and names.index("nas") < names.index("camera")
    assert house.starts[1][1] - house.starts[0][1] >= 5


async def test_an_early_start_waits_its_turn_too(house: House, freezer: FrozenDateTimeFactory) -> None:
    now = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    freezer.move_to(now)
    early = {"rule": "times", "start": "10:00", "end": "12:05", "start_early": 3}
    late = {"rule": "times", "start": "10:00", "end": "12:03"}
    await house.start(rules={"nas": late, "camera": early}, keys=("nas", "camera"))
    devices = {**house.od.options["devices"]}
    devices[house.ids["camera"]] = {**early, "start_after": [house.ids["nas"]]}
    house.hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": devices})
    await house.look()
    house.mark()
    await house.go(150, 5)
    # Its early start was at 12:02, and the NAS is only back at 12:03.
    assert house.state("camera").early_until and house.starts == []
    assert not house.state("camera").early_started
    await house.go(60, 5)
    assert [key for key, _ in house.starts] == ["nas", "camera"]
    assert house.state("camera").off_duty and house.loaded("camera") == [True]
    await house.go(120, 5)
    assert not house.state("camera").off_duty and len(house.starts) == 2


async def test_early_starts_have_the_gap(house: House, freezer: FrozenDateTimeFactory) -> None:
    now = dt_util.now().replace(hour=12, minute=0, second=0, microsecond=0)
    freezer.move_to(now)
    early = {"rule": "times", "start": "10:00", "end": "12:05", "start_early": 3}
    await house.start(rules=dict.fromkeys(KEYS, early), stagger=10)
    await house.go(160)
    times = [at for _, at in house.starts]
    assert len(times) == 3 and [b - a for a, b in zip(times, times[1:], strict=False)] == [10, 10]


async def test_it_goes_off_duty_again_while_it_waits(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"))
    house.fail("nas", True)
    await house.plugs("on")
    await house.go(300, 5)
    assert house.shown("camera")["waits_for"]
    await house.plugs("off", "camera")
    assert house.due("camera") is None and house.state("camera").note == "Integration unloaded"
    # The ten minutes count anew.
    house.mark()
    await house.plugs("on", "camera")
    assert house.due("camera") == 610


@pytest.mark.parametrize("fails", [False, True])
async def test_one_that_answers_on_the_network(house: House, net: Net, fails: bool) -> None:  # noqa: F811
    """The answer ends its boot delay, not the wait for the other device."""
    camera = {"boot_answer": True, "boot_delay": 60}
    await house.start(
        after={"camera": ("nas",)}, rules={"camera": camera, "nas": {"boot_delay": 30}}, keys=("nas", "camera")
    )
    house.hass.config_entries.async_update_entry(house.entry["camera"], data={"devices": ["camera"], "host": IP})
    if fails:
        house.fail("camera")
    await house.plugs("on")
    await house.go(3)
    net.alive = True
    await house.go(20)
    assert house.starts == [] and house.shown("camera")["waits_for"] == [house.ids["nas"]]
    await house.go(20)
    assert [key for key, _ in house.starts] == ["nas", "camera"] and house.starts[1][1] <= 40
    # One that was not ready yet rests until its boot delay is over, and does not wait for anybody again.
    house.fail("camera", None)
    await house.go(25)
    assert house.loaded("camera") == [True] and len(house.starts) == (3 if fails else 2)
    if fails:
        assert abs(house.starts[2][1] - 60) <= 1


async def test_what_happens_after_the_return_counts_from_the_real_start(house: House) -> None:
    """Its script, and its automations: both wait until the integration really runs."""
    await house.start(after={"camera": ("nas",)}, rules={"nas": {"boot_delay": 40}}, keys=("nas", "camera"))
    await house.plugs("on")
    await house.go(30)
    assert house.state("camera").turn == scripts.RETURNING
    await house.go(20)
    assert house.state("camera").turn == scripts.HERE


# ---------------------------------------------------------------------- what is learned


async def test_the_extra_wait_is_not_learned(house: House) -> None:
    await house.start(after={"camera": ("nas",)}, rules={"nas": {"boot_delay": 60}}, stagger=20)
    await house.plugs("on")
    await house.go(120)
    assert all(house.loaded())
    kept = {key: [s["seconds"] for s in house.state(key).starts] for key in KEYS}
    assert kept == {"router": [10], "nas": [60], "camera": []}


async def test_one_that_was_not_ready_even_then_is_learned(house: House) -> None:
    await house.start(stagger=20, keys=("router", "nas"))
    await house.plugs("on")
    last = max(("router", "nas"), key=house.due)
    house.fail(last)
    await house.go(35)
    house.fail(last, None)
    await house.go(70)
    start = house.state(last).starts[-1]
    assert start["measured"] and 85 <= start["seconds"] <= 100


# ---------------------------------------------------------------------- circles


async def _call(client: Any, kind: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{kind}", **data})
    return await client.receive_json()


async def test_circles_are_refused(house: House, hass: HomeAssistant, hass_ws_client: Any) -> None:
    await house.start(after={"camera": ("nas",), "nas": ("router",)})
    client = await hass_ws_client(hass)

    async def save(key: str, *after: str) -> str | None:
        rule = {"rule": "plug_off", "entity": f"switch.{key}", "start_after": list(after)}
        answer = await _call(client, "rule/set", device_id=house.ids[key], rule=rule)
        await hass.async_block_till_done()
        return None if answer["success"] else answer["error"]["code"]

    assert await save("router", house.ids["nas"]) == "order_loop"
    assert await save("router", house.ids["camera"]) == "order_loop"
    assert await save("router", house.ids["router"]) == "order_together"
    assert await save("router", "nobody") == "order_gone"
    # The panel only offers what works.
    info = (await _call(client, "device", device_id=house.ids["router"]))["result"]
    assert info["can_be_first"] == []
    info = (await _call(client, "device", device_id=house.ids["camera"]))["result"]
    assert set(info["can_be_first"]) == {house.ids["nas"], house.ids["router"]}
    # An empty list is not kept, and then the other way round works.
    assert await save("nas") is None
    assert "start_after" not in house.od.options["devices"][house.ids["nas"]]
    assert await save("router", house.ids["nas"], house.ids["camera"]) is None


async def test_a_circle_over_two_devices_of_one_integration(hass: HomeAssistant) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["one", "two"])
    await add_fake_entry(hass, ["three"])
    one, two, three = (device_id(hass, key) for key in ("one", "two", "three"))
    rule = {"rule": "manual"}
    rules = {one: {**rule, "start_after": [three]}, two: rule, three: {**rule, "start_after": [two]}}
    # The first waits for the third, and that one for the second, which starts together with the first.
    assert refused_order(hass, rules, three) == refused_order(hass, rules, one) == "order_loop"
    assert can_be_first(hass, rules, three) == [] and can_be_first(hass, rules, two) == []


async def test_a_circle_that_is_there_all_the_same_waits_for_nobody(house: House) -> None:
    await house.start(after={"camera": ("nas",), "nas": ("camera",), "router": ("nas",)})
    await house.plugs("on")
    assert house.shown("camera")["waits_for"] == house.shown("nas")["waits_for"] == []
    # One that waits for a device of the circle still does.
    assert house.shown("router")["waits_for"] == [house.ids["nas"]]
    await house.go(20)
    assert all(house.loaded())


async def test_a_device_that_is_gone_keeps_nobody_from_changing_the_rule(
    house: House, hass: HomeAssistant, hass_ws_client: Any
) -> None:
    await house.start(after={"camera": ("nas", "router")})
    rules = {k: v for k, v in house.od.options["devices"].items() if k != house.ids["nas"]}
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": rules})
    await hass.async_block_till_done()
    client = await hass_ws_client(hass)
    rule = {**rules[house.ids["camera"]], "boot_delay": 20}
    assert (await _call(client, "rule/set", device_id=house.ids["camera"], rule=rule))["success"]
    await hass.async_block_till_done()
    file = (await _call(client, "export"))["result"]
    camera = next(r["rule"] for r in file["rules"] if r["device"]["id"] == house.ids["camera"])
    assert camera["start_after"] == [house.ids["router"]]


async def test_a_label_can_be_waited_for_but_does_not_wait(house: House, hass: HomeAssistant) -> None:
    from homeassistant.helpers import label_registry as lr

    label = lr.async_get(hass).async_create("Network").label_id
    await house.start(after={"camera": ("nas",)}, rules={"router": {"rule": "manual"}})
    dr.async_get(hass).async_update_device(house.ids["nas"], labels={label})
    devices = {k: v for k, v in house.od.options["devices"].items() if k != house.ids["nas"]}
    groups = [{"label": label, "rule": "plug_off", "entity": "switch.nas"}]
    hass.config_entries.async_update_entry(house.od, options={**house.od.options, "devices": devices, "groups": groups})
    await house.look()
    await house.plugs("on")
    assert house.shown("camera")["waits_for"] == [house.ids["nas"]]
    await house.go(20)
    assert house.loaded("nas", "camera") == [True, True]
    with pytest.raises(vol.Invalid):
        GROUP_RULE_SCHEMA({**groups[0], "start_after": [house.ids["camera"]]} | {"label": label})


# ---------------------------------------------------------------------- around it


def test_what_a_rule_may_have() -> None:
    rule = {"rule": "plug_off", "entity": "switch.x"}
    assert RULE_SCHEMA({**rule, "start_after": ["a", "b", "c"]})["start_after"] == ["a", "b", "c"]
    assert "start_after" not in RULE_SCHEMA({**rule, "start_after": []})
    for wrong in (["a"] * 2, ["a", "b", "c", "d"], "a", [""], [1], ["x"] * 300_000):
        with pytest.raises(vol.Invalid):
            RULE_SCHEMA({**rule, "start_after": wrong})
    with pytest.raises(vol.Invalid):
        RULE_SCHEMA({"rule": "must_stay_on", "start_after": ["a"]})
    # A part of the rule, not of its condition.
    combined = RULE_SCHEMA(
        {**rule, "start_after": ["a"], "join": "or", "second": {"rule": "dates", "start": "01-01", "end": "02-01"}}
    )
    assert all("start_after" not in condition for condition in conditions(combined)) and parts(combined)


def test_a_copy_for_another_device_has_its_own() -> None:
    rule = {"rule": "plug_off", "entity": "switch.x", "start_after": ["a"]}
    assert "start_after" not in _copied_rule(rule, {})
    assert _copied_rule({**rule, "start_after": ["b"]}, rule)["start_after"] == ["a"]


async def test_a_file(house: House, hass: HomeAssistant, hass_ws_client: Any) -> None:
    await house.start(after={"camera": ("nas",)}, stagger=8)
    client = await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    assert file["settings"]["stagger"] == 8
    # Another house: the same devices by name, with other ids.
    text = json.dumps(file).replace(house.ids["nas"], "nas-there").replace(house.ids["camera"], "camera-there")
    found = (await _call(client, "import/check", text=text))["result"]
    assert {item["name"]: item["status"] for item in found["items"]} == dict.fromkeys(
        ("Router", "Nas", "Camera"), "same"
    )
    # Two that wait for each other are refused.
    looped = json.loads(json.dumps(file))
    for item in looped["rules"]:
        if item["device"]["id"] == house.ids["nas"]:
            item["rule"]["start_after"] = [house.ids["camera"]]
    found = (await _call(client, "import/check", text=json.dumps(looped)))["result"]
    refused = [item for item in found["items"] if item["status"] == "refused"]
    assert [item["problem"] for item in refused] == ["order_loop"]
    # And one whose device is not here.
    gone = json.dumps(file).replace(f'"start_after": ["{house.ids["nas"]}"]', '"start_after": ["elsewhere"]')
    found = (await _call(client, "import/check", text=gone))["result"]
    assert [item["problem"] for item in found["items"] if item["status"] == "refused"] == ["order_gone"]


async def test_use_again_is_refused_when_it_would_make_a_circle(
    house: House, hass: HomeAssistant, hass_ws_client: Any
) -> None:
    await house.start(after={"camera": ("nas",)})
    client = await hass_ws_client(hass)
    for key, after in (("camera", []), ("nas", [house.ids["camera"]])):
        rule = {"rule": "plug_off", "entity": f"switch.{key}", "start_after": after}
        assert (await _call(client, "rule/set", device_id=house.ids[key], rule=rule))["success"]
        await hass.async_block_till_done()
    assert house.shown("camera")["earlier"] == 1
    versions = (await _call(client, "rule/versions", device_id=house.ids["camera"]))["result"]
    today, first = (
        next(v["id"] for v in versions if bool(v["rule"].get("start_after")) is old) for old in (False, True)
    )
    back = await _call(client, "rule/back", device_id=house.ids["camera"], version=first, today=today)
    assert back["error"]["code"] == "order_loop"


async def test_what_a_reader_and_a_download_get(house: House, hass: HomeAssistant) -> None:
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"), stagger=3)
    house.fail("nas", True)
    await house.plugs("on")
    await house.go(20)
    camera = next(d for d in for_reader(house.manager.snapshot())["devices"] if d["id"] == house.ids["camera"])
    assert camera["waits_for"] == [house.ids["nas"]] and "start_after" not in camera["rule"]
    line = {"at": "", "device_id": "x", "name": "Camera", "action": "not_waited", "reason": "Nas was not back"}
    assert log_for_reader([line])[0]["reason"] == "Nas was not back"
    data = await async_get_config_entry_diagnostics(hass, house.od)
    about = next(u for u in data["unloaded"] if u["domain"] == "fake_camera")
    assert about["waits_for"] == [house.ids["nas"]] and about["held_since"] and not about["by_hand"]
    assert data["settings"]["stagger"] == 3
    rule = next(d["rule"] for d in data["devices"] if d["id"] == house.ids["camera"])
    assert rule["start_after"] == [house.ids["nas"]] and "left_out" not in rule


async def test_what_the_editor_says(house: House, hass: HomeAssistant, hass_ws_client: Any) -> None:
    await house.start(after={"camera": ("nas",)}, keys=("nas", "camera"))
    house.fail("nas", True)
    await house.plugs("on")
    client = await hass_ws_client(hass)
    await _call(client, "why", device_id=house.ids["camera"])
    answer = (await client.receive_json())["event"]
    assert '"waits_for": ["Nas"]' in json.dumps(answer) and house.shown("camera")["setup_at"] in json.dumps(answer)


async def test_the_options_flow(house: House, hass: HomeAssistant) -> None:
    await house.start(after={"camera": ("nas",)})
    options = hass.config_entries.options

    async def form(key: str) -> Any:
        flow = await options.async_init(house.od.entry_id)
        flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        return await options.async_configure(flow["flow_id"], {"device": house.ids[key], "rule": "plug_off"})

    flow = await form("router")
    flow = await options.async_configure(
        flow["flow_id"], {"entity": "switch.router", "start_after": [house.ids["camera"]]}
    )
    assert flow["type"] == "create_entry"
    await hass.async_block_till_done()
    assert house.od.options["devices"][house.ids["router"]]["start_after"] == [house.ids["camera"]]
    # The NAS cannot wait for any of them now, so it is not asked.
    flow = await form("nas")
    assert "start_after" not in flow["data_schema"].schema
    options.async_abort(flow["flow_id"])

    flow = await options.async_init(house.od.entry_id)
    flow = await options.async_configure(flow["flow_id"], {"next_step_id": "defaults"})
    flow = await options.async_configure(flow["flow_id"], {"stagger": 12})
    assert flow["type"] == "create_entry" and house.od.options["stagger"] == 12


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 takes the key for a part of the condition, and goes by the plug as before."""
    old = _version("v1.0.1", tmp_path)
    rule = {"rule": "plug_off", "entity": "switch.x"}
    for one in (rule, {**rule, "start_after": ["a"]}):
        assert [c["rule"] for c in old.conditions(one)] == ["plug_off"]
