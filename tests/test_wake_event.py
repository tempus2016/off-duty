"""An event wakes a device: an exception with a calendar, an early start, its plug (`event_switch`) and the signal."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import calendars
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import CONF_DEVICES, DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import FOR_AN_EVENT, unloaded_entries
from custom_components.off_duty.rules import CalendarEvent, events_of
from custom_components.off_duty.transfer import _acts
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_is_not import _version
from .test_wake_lan import MAC, Air, _give, air  # noqa: F401
from .test_wake_switch import PLUG, Plugs, plugs  # noqa: F401

LOADED, NOT_LOADED = ConfigEntryState.LOADED, ConfigEntryState.NOT_LOADED
CALENDAR = "calendar.family"
FILM = {"rule": "calendar", "entity": CALENDAR, "word": "film"}
# What the editor saves for "Film night wakes the TV", for a TV that is off duty while its plug is off.
TV = {
    "rule": "unless",
    "condition": {"rule": "plug_off", "entity": PLUG},
    "unless": [FILM],
    "wake_switch": PLUG,
    "event_switch": True,
    "start_early": 10,
}
# The same for a device that is off duty all year.
YEAR = {**TV, "condition": {"rule": "dates", "start": "01-01", "end": "12-31"}}
START = ("on_duty", "An exception of its rule holds")
TURNED_ON = ("turned_on", FOR_AN_EVENT)


def at(clock: str) -> datetime:
    hour, minute, *second = map(int, clock.split(":"))
    return datetime(2026, 6, 6, hour, minute, *second, tzinfo=UTC)


class Home:
    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.events = [CalendarEvent(at("20:00"), at("22:00"), "Film night")]
        self.entry: Any = None
        self.od: Any = None

    async def fetch(self, _hass: Any, _entity: str, start: datetime, end: datetime) -> list[CalendarEvent]:
        return [event for event in self.events if event.end > start and event.start < end]

    def show(self) -> None:
        """The state of the calendar, as Home Assistant has it."""
        now = dt_util.utcnow()
        on = any(event.start <= now < event.end for event in self.events)
        self.hass.states.async_set(CALENDAR, "on" if on else "off", {"events": str(self.events)})

    async def start(self, rule: dict, plug: str = "off", **options: Any) -> Any:
        install_fake(self.hass)
        self.hass.states.async_set(PLUG, plug)
        self.show()
        self.entry = await add_fake_entry(self.hass, ["lounge_tv"])
        _give(self.hass, "lounge_tv", MAC)
        self.od = await add_off_duty(self.hass, {device_id(self.hass, "lounge_tv"): rule}, **options)
        await self.settle()
        await evaluate(self.hass, self.od)
        await self.settle()
        return self.state

    async def settle(self) -> None:
        await self.hass.async_block_till_done(wait_background_tasks=True)

    @property
    def state(self) -> Any:
        return self.od.runtime_data.devices[device_id(self.hass, "lounge_tv")]

    async def to(self, clock: str) -> None:
        """Let the time go by until then, in steps that are no longer than a minute."""
        end = at(clock)
        while (now := dt_util.utcnow()) < end:
            self.freezer.move_to(min(end, now + timedelta(minutes=1)))
            self.show()
            async_fire_time_changed(self.hass)
            await self.settle()

    async def plug(self, value: str) -> None:
        self.hass.states.async_set(PLUG, value)
        await self.settle()
        await evaluate(self.hass, self.od)
        await self.settle()

    def lines(self, *actions: str) -> list[tuple[str, str]]:
        found = [(line["action"], line["reason"]) for line in self.od.runtime_data.log]
        return [line for line in found if line[0] in actions] if actions else found


@pytest.fixture
async def home(
    hass: HomeAssistant,
    freezer: FrozenDateTimeFactory,
    monkeypatch: pytest.MonkeyPatch,
    plugs: Plugs,  # noqa: F811
) -> Home:
    await hass.config.async_set_time_zone("UTC")
    freezer.move_to(at("19:00"))
    home = Home(hass, freezer)
    monkeypatch.setattr(calendars, "async_fetch", home.fetch)
    return home


# ---------------------------------------------------------------------- film night


async def test_film_night_wakes_the_tv(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(TV)
    assert state.off_duty and home.entry.state is NOT_LOADED
    await home.to("19:49:30")
    assert plugs.on == [] and state.off_duty
    await home.to("19:50:05")
    # Its plug goes on, and that ends its rule. It is not by hand: the integration waits its boot delay.
    assert plugs.on == [PLUG] and not state.off_duty and not state.woken
    assert home.entry.state is NOT_LOADED
    assert not unloaded_entries(home.hass)[home.entry.entry_id].get("by_hand")
    await home.to("19:52")
    assert home.entry.state is LOADED
    await home.to("22:30")
    # After the event its plug is still on: nothing turns it off, and the TV stays on duty.
    assert plugs.on == [PLUG] and plugs.off == [] and not state.off_duty and state.event_at is None
    assert [x for x in home.lines() if x[0] in ("turned_on", "set_up")] == [TURNED_ON, ("set_up", "Back on duty")]


async def test_with_another_rule_it_runs_early_and_goes_off_duty_again(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(YEAR)
    await home.to("19:50:30")
    # It has power, and gets its boot delay before its integration starts.
    assert plugs.on == [PLUG] and state.off_duty and home.entry.state is NOT_LOADED
    await home.to("19:51:10")
    assert home.entry.state is LOADED and state.off_duty
    await home.to("20:00:30")
    assert not state.off_duty and home.lines("on_duty") == [START]
    await home.to("22:00:30")
    assert state.off_duty and home.entry.state is NOT_LOADED
    assert plugs.on == [PLUG] and plugs.off == []


@pytest.mark.parametrize("rule", [TV, YEAR], ids=["the plug of its rule", "another rule"])
async def test_without_an_early_start_the_plug_goes_on_when_the_event_begins(
    home: Home,
    plugs: Plugs,  # noqa: F811
    rule: dict,
) -> None:
    state = await home.start({k: v for k, v in rule.items() if k != "start_early"})
    await home.to("19:59:50")
    assert plugs.on == []
    await home.to("20:00:20")
    assert plugs.on == [PLUG] and not state.off_duty and home.entry.state is NOT_LOADED
    await home.to("20:01:30")
    assert home.entry.state is LOADED
    assert home.lines("turned_on", "set_up") == [TURNED_ON, ("set_up", "Back on duty")]


async def test_without_the_choice_nothing_is_turned_on(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start({k: v for k, v in TV.items() if k != "event_switch"})
    await home.to("21:00")
    assert plugs.on == [] and not state.off_duty


async def test_only_an_event_with_the_word_and_only_an_exception(home: Home, plugs: Plugs) -> None:  # noqa: F811
    home.events = [CalendarEvent(at("20:00"), at("21:00"), "Dentist")]
    state = await home.start(TV)
    await home.to("20:30")
    assert plugs.on == [] and state.off_duty
    # Another kind of exception is no event, nor is one that holds while there is none.
    assert events_of({**TV, "unless": [{"rule": "times", "start": "20:00", "end": "22:00"}]}) == []
    assert events_of({**TV, "unless": [{"rule": "not", "condition": FILM}]}) == []
    assert events_of(TV) == [(1, FILM)]


async def test_a_plug_that_is_on_is_left_alone(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(YEAR, plug="on")
    await home.to("19:50:10")
    assert plugs.on == [] and home.entry.state is LOADED and state.off_duty
    await home.to("20:30")
    assert plugs.on == [] and not state.off_duty and home.lines("turned_on") == []


# ---------------------------------------------------------------------- once


@pytest.mark.parametrize("rule", [TV, YEAR], ids=["the plug of its rule", "another rule"])
async def test_whoever_turns_it_off_again_meant_that(home: Home, plugs: Plugs, rule: dict) -> None:  # noqa: F811
    state = await home.start(rule)
    await home.to("19:53")
    await home.plug("off")
    await home.to("19:58")
    assert plugs.on == [PLUG]
    await home.to("20:10")
    # It stays on duty for the event, as with any exception, but its plug is not turned on again.
    assert plugs.on == [PLUG] and not state.off_duty
    await home.plug("off")
    await home.to("21:30")
    assert plugs.on == [PLUG]


async def test_the_next_event_does_it_again(home: Home, plugs: Plugs) -> None:  # noqa: F811
    home.events.append(CalendarEvent(at("23:00"), at("23:30"), "Another film"))
    await home.start(TV)
    await home.to("22:10")
    await home.plug("off")
    assert home.state.off_duty and home.state.event_at is None
    await home.to("22:49")
    assert plugs.on == [PLUG]
    await home.to("22:51")
    assert plugs.on == [PLUG, PLUG]


async def test_an_event_that_is_moved_to_later(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(YEAR)
    await home.to("19:52")
    assert plugs.on == [PLUG]
    home.events = [CalendarEvent(at("21:00"), at("23:00"), "Film night")]
    await home.to("19:59")
    # The start is called off, as for any end that moves away. Nothing turns the plug off.
    assert state.off_duty and home.entry.state is NOT_LOADED and plugs.off == []
    await home.plug("off")
    await home.to("20:49")
    assert plugs.on == [PLUG] and state.off_duty
    await home.to("20:51")
    assert plugs.on == [PLUG, PLUG]


async def test_an_event_that_is_moved_a_little_is_still_the_same(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(YEAR)
    await home.to("19:52")
    home.events = [CalendarEvent(at("20:04"), at("22:00"), "Film night")]
    await home.to("19:59")
    await home.plug("off")
    assert state.event_at == at("20:04")
    await home.to("20:10")
    assert plugs.on == [PLUG] and not state.off_duty


async def test_an_event_that_is_removed(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(YEAR)
    await home.to("19:45")
    home.events = []
    await home.to("20:30")
    assert plugs.on == [] and state.off_duty
    # Removed while it is going on: off duty again.
    home.events = [CalendarEvent(at("20:31"), at("22:00"), "Film night")]
    await home.to("20:33")
    assert not state.off_duty and plugs.on == [PLUG]
    home.events = []
    await home.to("20:40")
    assert state.off_duty and plugs.on == [PLUG] and plugs.off == []


async def test_an_event_that_is_added_while_it_should_go_on(home: Home, plugs: Plugs) -> None:  # noqa: F811
    home.events = []
    state = await home.start(TV)
    await home.to("20:20")
    home.events = [CalendarEvent(at("20:00"), at("22:00"), "Film night")]
    await home.to("20:27")
    assert plugs.on == [PLUG] and not state.off_duty


# ---------------------------------------------------------------------- a restart


async def test_a_reload_during_the_event_turns_nothing_on(home: Home, plugs: Plugs) -> None:  # noqa: F811
    await home.start(YEAR)
    await home.to("19:53")
    await home.plug("off")
    for clock in ("19:55", "20:30"):
        assert await home.hass.config_entries.async_reload(home.od.entry_id)
        await home.settle()
        await home.to(clock)
        assert home.state.event_at == at("20:00")
    assert plugs.on == [PLUG] and not home.state.off_duty


async def test_an_event_that_began_while_home_assistant_was_off(
    hass: HomeAssistant,
    home: Home,
    plugs: Plugs,  # noqa: F811
) -> None:
    await home.start({k: v for k, v in YEAR.items() if k != "start_early"})
    assert home.state.off_duty
    await hass.config_entries.async_unload(home.od.entry_id)
    home.freezer.move_to(at("20:30"))
    # Its plug is the last to come after the start.
    hass.states.async_set(PLUG, "unavailable")
    hass.states.async_set(CALENDAR, "unavailable")
    hass.set_state(CoreState.starting)
    await hass.config_entries.async_setup(home.od.entry_id)
    await home.settle()
    assert plugs.on == [] and home.state.off_duty
    home.show()
    await evaluate(hass, home.od)
    await home.settle()
    await evaluate(hass, home.od)
    assert plugs.on == [] and not home.state.off_duty
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await home.settle()
    await home.to("20:32")
    assert plugs.on == []
    await home.plug("off")
    assert plugs.on == [PLUG] and home.lines("turned_on", "turn_on_failed") == [TURNED_ON]
    await home.plug("off")
    await home.to("20:50")
    assert plugs.on == [PLUG]


# ---------------------------------------------------------------------- when it goes wrong


async def test_a_plug_that_does_not_come(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start({**TV, "condition": YEAR["condition"]}, plug="unavailable")
    await home.to("19:54")
    assert home.lines("turn_on_failed") == []
    await home.to("20:10")
    # Five minutes at the early start, and five more when the event begins.
    assert home.lines("turn_on_failed") == [("turn_on_failed", "Its plug does not answer")] * 2
    assert plugs.on == [] and not state.off_duty and home.entry.state is LOADED


async def test_a_call_that_fails_is_tried_once_more_when_the_event_begins(home: Home, plugs: Plugs) -> None:  # noqa: F811
    plugs.how = "fails"
    state = await home.start({**YEAR, "wake_lan": True})
    await home.to("19:58")
    assert plugs.on == [PLUG] and state.event_at is None
    assert home.lines("turn_on_failed") == [("turn_on_failed", "no route to the plug")]
    plugs.how = "works"
    await home.to("20:01")
    assert plugs.on == [PLUG, PLUG] and home.lines("turned_on") == [TURNED_ON]


# ---------------------------------------------------------------------- the signal over the network


async def test_the_signal_goes_after_the_plug(home: Home, plugs: Plugs, air: Air) -> None:  # noqa: F811
    await home.start({**TV, "wake_lan": True})
    await home.to("20:30")
    assert plugs.on == [PLUG] and air.calls == 1 and 10 in air.waits
    assert home.lines("signal_sent", "turned_on") == [TURNED_ON, ("signal_sent", FOR_AN_EVENT)]


async def test_a_signal_without_a_plug_goes_at_the_early_start(home: Home, air: Air) -> None:  # noqa: F811
    """Its rule reads a plug, but an event says nothing about that plug."""
    await home.start({**TV, "wake_lan": True, "event_switch": False})
    await home.to("19:49")
    assert air.calls == 0
    await home.to("19:51")
    assert air.calls == 1 and home.lines("signal_sent") == [("signal_sent", "Its rule ends soon")]
    await home.to("20:30")
    assert air.calls == 1


async def test_a_plug_that_is_on_leaves_the_signal(home: Home, air: Air) -> None:  # noqa: F811
    await home.start({**YEAR, "wake_lan": True}, plug="on")
    await home.to("20:30")
    assert air.calls == 1


# ---------------------------------------------------------------------- what goes first


@pytest.mark.parametrize("how", ["by hand", "holiday", "pause", "trial"])
async def test_what_goes_before_an_event(home: Home, plugs: Plugs, how: str) -> None:  # noqa: F811
    rule = {**TV, "trial_until": "2026-06-10T00:00:00+00:00"} if how == "trial" else TV
    state = await home.start(rule)
    if how == "by hand":
        await home.hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    elif how == "holiday":
        await home.od.runtime_data.async_start_holiday([state.device_id], None)
    elif how == "pause":
        await home.od.runtime_data.async_pause()
    await home.to("20:30")
    assert plugs.on == []


async def test_set_by_hand_until_the_middle_of_the_event(home: Home, plugs: Plugs) -> None:  # noqa: F811
    state = await home.start(TV)
    await home.hass.services.async_call(DOMAIN, "set", {"device_id": [state.device_id]}, blocking=True)
    await home.to("20:30")
    await home.hass.services.async_call(DOMAIN, "clear", {"device_id": [state.device_id]}, blocking=True)
    await home.settle()
    assert plugs.on == [PLUG] and not state.off_duty


async def test_two_devices_on_one_plug(hass: HomeAssistant, home: Home, plugs: Plugs) -> None:  # noqa: F811
    install_fake(hass, "fake_radio")
    other = await add_fake_entry(hass, ["radio"], "fake_radio")
    hass.states.async_set(PLUG, "off")
    install_fake(hass)
    home.show()
    home.entry = await add_fake_entry(hass, ["lounge_tv"])
    ids = [device_id(hass, "lounge_tv"), device_id(hass, "radio", "fake_radio")]
    home.od = await add_off_duty(hass, dict.fromkeys(ids, YEAR), stagger=20)
    await home.settle()
    await home.to("19:50:30")
    # The second one finds it on, and gets its boot delay all the same.
    assert plugs.on == [PLUG] and home.lines("turned_on") == [TURNED_ON]
    assert home.entry.state is NOT_LOADED and other.state is NOT_LOADED
    # Not by hand: they start one after the other.
    await home.to("19:51:05")
    assert [home.entry.state, other.state].count(LOADED) == 1
    await home.to("19:52")
    assert home.entry.state is LOADED and other.state is LOADED


# ---------------------------------------------------------------------- the rule


def test_what_a_rule_may_have() -> None:
    assert RULE_SCHEMA(dict(TV)) == TV
    for wrong in ({"wake_switch": None}, {"unless": [{"rule": "not", "condition": FILM}]}, {"event_switch": False}):
        rule = {k: v for k, v in {**TV, **wrong}.items() if v is not None}
        assert "event_switch" not in RULE_SCHEMA(rule)
    plain = {"rule": "plug_off", "entity": PLUG, "wake_switch": PLUG, "event_switch": True}
    assert RULE_SCHEMA(plain) == {"rule": "plug_off", "entity": PLUG, "wake_switch": PLUG}
    with pytest.raises(Exception, match="event_switch|wake_switch"):
        GROUP_RULE_SCHEMA({k: v for k, v in TV.items() if k != "start_early"})
    with pytest.raises(Exception, match="event_switch"):
        RULE_SCHEMA({"rule": "must_stay_on", "event_switch": True})


def test_an_import_says_that_it_acts_by_itself() -> None:
    def acts(old: dict | None, **more: Any) -> list[str]:
        return [act["what"] for act in _acts(None, SimpleNamespace(rule={**TV, **more}), old)]  # type: ignore[arg-type]

    assert acts(None) == ["wake_switch", "event_switch"]
    assert acts(TV) == [] and acts(TV, wake_switch="switch.other") == ["wake_switch", "event_switch"]
    assert acts({**TV, "event_switch": False}) == ["event_switch"]


def test_another_device_does_not_get_it() -> None:
    found = _copied_rule(dict(TV), {})
    assert found["unless"] == [FILM] and not {"event_switch", "wake_switch", "start_early"} & set(found)
    # Its own choice goes when the rule it gets has no event any more.
    assert "event_switch" not in _copied_rule({"rule": "plug_off", "entity": PLUG}, TV)


async def test_the_word_and_the_choice_stay_private(hass: HomeAssistant, home: Home, plugs: Plugs) -> None:  # noqa: F811
    home.events = [CalendarEvent(at("20:00"), at("22:00"), "Film night with Alex")]
    await home.start(TV)
    await home.to("20:30")
    manager = home.od.runtime_data
    seen = json.dumps([for_reader(manager.snapshot()), [log_for_reader(line) for line in manager.log]])
    assert "event_switch" not in seen and "Alex" not in seen and '"film"' not in seen
    assert "Alex" not in json.dumps(manager.log) and "film" not in json.dumps(manager.log)
    found = json.dumps(await async_get_config_entry_diagnostics(hass, home.od), default=str)
    assert "event_switch" in found and "Alex" not in found and "film" not in found.lower()
    assert home.od.options[CONF_DEVICES]


@pytest.mark.parametrize("plug", ["on", "off", "unavailable"])
def test_the_version_before_it_unloads_nothing(tmp_path: Path, plug: str) -> None:
    old = _version("v1.0.1", tmp_path)
    now = at("19:00")
    off, _ = old.rule_says_off(
        TV, entity_state=plug, sun_state=None, switch_on=False, local=now, now=now, track=old.PowerTrack()
    )
    assert off is False
