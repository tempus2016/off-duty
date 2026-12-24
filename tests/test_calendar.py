"""The calendar rule: a device is off duty during the events of a calendar, or only the ones with a word."""

from __future__ import annotations

from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.calendar import CalendarEntity
from homeassistant.components.calendar import CalendarEvent as Appointment
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import entity_registry as er
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import (
    MockModule,
    MockPlatform,
    async_fire_time_changed,
    mock_integration,
    mock_platform,
)

from custom_components.off_duty.calendars import AHEAD, REFRESH, _moment, async_fetch
from custom_components.off_duty.names import why
from custom_components.off_duty.rules import CalendarEvent, PowerTrack, combine, event_now, has_word, rule_says_off

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 23, 12, 0, tzinfo=UTC)
ROTA = "calendar.shift_rota"
ANY = {"rule": "calendar", "entity": ROTA}
NIGHTS = {"rule": "calendar", "entity": ROTA, "word": "nights"}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


class Rota(CalendarEntity):
    """A calendar as an integration makes one: its state shows one event, the one going on or else the next."""

    _attr_name = "Shift rota"
    _attr_unique_id = "rota"
    _attr_should_poll = False

    def __init__(self) -> None:
        self.events: list[Appointment] = []
        self.fail = False
        self.reads = 0

    @property
    def event(self) -> Appointment | None:
        now = dt_util.now()
        coming = sorted((e for e in self.events if e.end_datetime_local > now), key=lambda e: e.start_datetime_local)
        return coming[0] if coming else None

    async def async_get_events(self, hass: HomeAssistant, start_date: datetime, end_date: datetime):
        # Only what a rule reads, the day to come. Off Duty's own calendar reads weeks, for what is planned.
        self.reads += end_date - start_date <= AHEAD + timedelta(hours=1)
        if self.fail:
            raise HomeAssistantError("the calendar's server does not answer")
        return [e for e in self.events if e.start_datetime_local < end_date and e.end_datetime_local > start_date]

    def add(self, summary: str, start: datetime | date, end: datetime | date) -> None:
        self.events.append(Appointment(start=start, end=end, summary=summary))
        self.async_write_ha_state()


MADE: list[Rota] = []


@pytest.fixture(autouse=True)
async def remove_the_calendars() -> Any:
    """A calendar keeps a timer for the start or end of its next event."""
    yield
    for rota in MADE:
        if rota.hass is not None:
            await rota.async_remove()
    MADE.clear()


async def _rota(hass: HomeAssistant) -> Rota:
    rota = Rota()
    MADE.append(rota)

    async def setup_platform(hass: HomeAssistant, config: Any, add_entities: Any, discovery_info: Any = None) -> None:
        add_entities([rota])

    mock_integration(hass, MockModule("rota"))
    mock_platform(hass, "rota.calendar", MockPlatform(async_setup_platform=setup_platform))
    assert await async_setup_component(hass, "calendar", {"calendar": {"platform": "rota"}})
    await hass.async_block_till_done()
    assert hass.states.get(ROTA).state == "off"
    return rota


async def _printer(hass: HomeAssistant, rule: dict[str, Any]):
    rota = await _rota(hass)
    install_fake(hass)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {dev: rule})
    await settle(hass, od)
    return rota, printer, od, od.runtime_data.devices[dev]


async def settle(hass: HomeAssistant, od: Any) -> None:
    """A pass, the reading of the calendars it started, and the pass after that."""
    await evaluate(hass, od)
    await hass.async_block_till_done(wait_background_tasks=True)
    await evaluate(hass, od)


async def _later(hass: HomeAssistant) -> None:
    """Let the pass run that a change of state asked for: it waits a second after the pass before it."""
    async_fire_time_changed(hass, dt_util.utcnow() + timedelta(seconds=2))
    await hass.async_block_till_done(wait_background_tasks=True)


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


def _event(summary: str, start_hours: float, end_hours: float, all_day: bool = False) -> CalendarEvent:
    return CalendarEvent(NOW + timedelta(hours=start_hours), NOW + timedelta(hours=end_hours), summary, all_day)


# ---------------------------------------------------------------------- the pure checks


def test_the_word_is_looked_for_in_the_name_whatever_the_capitals() -> None:
    assert has_word("Nights", "nights")
    assert has_word("Late NIGHTS (ward 3)", "Nights")
    assert has_word("Straße", "STRASSE")
    assert not has_word("Days", "nights")
    assert not has_word("", "nights")
    # Without a word every event counts, also one without a name.
    assert has_word("", None) and has_word("Days", "")


def test_which_event_is_going_on() -> None:
    days, nights, later = _event("Days", -2, 2), _event("Nights", -1, 6), _event("Nights", 30, 40)
    assert event_now([days, nights, later], NOW) == nights, "of two, the one that ends last"
    assert event_now([days, later], NOW, "nights") is None
    assert event_now([days, nights, later], NOW, "nights") == nights
    # It starts at its start and is over at its end.
    assert event_now([_event("Nights", 0, 1)], NOW, "nights") is not None
    assert event_now([_event("Nights", -1, 0)], NOW, "nights") is None
    # From 19:00 to 07:00 the next day: midnight is a moment like any other.
    shift = CalendarEvent(datetime(2026, 12, 28, 19, tzinfo=UTC), datetime(2026, 12, 29, 7, tzinfo=UTC), "Nights")
    assert event_now([shift], datetime(2026, 12, 28, 23, 59, 59, tzinfo=UTC), "nights")
    assert event_now([shift], datetime(2026, 12, 29, 0, 0, tzinfo=UTC), "nights")
    assert event_now([shift], datetime(2026, 12, 29, 7, 0, tzinfo=UTC), "nights") is None
    assert event_now([], NOW) is None


def test_the_reason_names_the_calendar() -> None:
    answer = {"sun_state": None, "switch_on": False, "local": NOW, "now": NOW, "track": PowerTrack()}
    assert rule_says_off(ANY, **answer, entity_state="on", calendar_name="Shift rota") == (
        True,
        "During an event of Shift rota",
    )
    assert rule_says_off(ANY, **answer, entity_state="off", calendar_name="Shift rota") == (False, "")
    # With a word the state of the calendar does not count: it may show another event.
    events = [_event("Days", -1, 1)]
    assert rule_says_off(NIGHTS, **answer, entity_state="on", events=events) == (False, "")
    events.append(_event("Nights", -1, 1))
    assert rule_says_off(NIGHTS, **answer, entity_state="off", events=events, calendar_name="Shift rota") == (
        True,
        "During an event of Shift rota",
    )
    # Without the name of the calendar: its entity id.
    assert rule_says_off(ANY, **answer, entity_state="on")[1] == f"During an event of {ROTA}"
    both = {**PLUG_OFF, "join": "and", "second": ANY}
    assert combine(both, [(True, "Its plug is off (switch.plug)"), (True, "During an event of Shift rota")])[1] == (
        "Its plug is off (switch.plug) and during an event of Shift rota"
    )


async def test_a_day_is_a_whole_day_where_home_assistant_is(hass: HomeAssistant) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    assert _moment("2026-12-24") == (datetime(2026, 12, 24, 0, 0, tzinfo=UTC), True)
    assert _moment("2026-07-01") == (datetime(2026, 6, 30, 23, 0, tzinfo=UTC), True)
    assert _moment(date(2026, 7, 1)) == (datetime(2026, 6, 30, 23, 0, tzinfo=UTC), True)
    assert _moment("2026-07-01T19:00:00+01:00") == (datetime(2026, 7, 1, 18, 0, tzinfo=UTC), False)
    assert _moment("2026-12-24T00:00:00+00:00") == (datetime(2026, 12, 24, 0, 0, tzinfo=UTC), False)
    assert _moment("some day") is None


# ---------------------------------------------------------------------- with a real calendar


async def test_off_duty_during_an_event(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    rota, printer, od, state = await _printer(hass, ANY)
    assert not state.off_duty and printer.state is ConfigEntryState.LOADED

    now = dt_util.now()
    rota.add("Days", now + timedelta(minutes=1), now + timedelta(hours=8))
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert not state.off_duty, "the event has not started"

    freezer.tick(timedelta(minutes=2))
    rota.async_write_ha_state()
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert state.off_duty and state.reason == "During an event of Shift rota"
    assert printer.state is ConfigEntryState.NOT_LOADED
    assert od.runtime_data.attributes(state)["rule"] == "calendar"
    assert rota.reads == 0, "without a word the state of the calendar says enough"

    freezer.tick(timedelta(hours=8))
    rota.async_write_ha_state()
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert not state.off_duty
    assert od.runtime_data.log[-1]["reason"] == "Rule no longer applies"


async def test_the_rule_listens_to_its_calendar(hass: HomeAssistant) -> None:
    rota, _printer_entry, od, state = await _printer(hass, ANY)
    assert ROTA in od.runtime_data._tracked_entities()
    now = dt_util.now()
    rota.add("Days", now - timedelta(minutes=1), now + timedelta(hours=8))
    # No pass is asked for here: the change of the calendar starts one.
    await _later(hass)
    assert state.off_duty


async def test_with_a_word_only_those_events_count(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    rota, printer, od, state = await _printer(hass, NIGHTS)
    now = dt_util.now()
    rota.add("Days", now - timedelta(hours=1), now + timedelta(hours=8))
    await settle(hass, od)
    assert hass.states.get(ROTA).state == "on"
    assert not state.off_duty, "an event without the word"

    # The calendar goes on showing Days, which began first: its state says nothing about this event.
    rota.add("Late NIGHTS", now + timedelta(minutes=30), now + timedelta(hours=10))
    await settle(hass, od)
    assert hass.states.get(ROTA).attributes["message"] == "Days"
    assert not state.off_duty, "it has not started"

    freezer.tick(timedelta(minutes=31))
    await evaluate(hass, od)
    assert state.off_duty and state.reason == "During an event of Shift rota"
    assert printer.state is ConfigEntryState.NOT_LOADED

    # Days ends, Nights goes on.
    freezer.tick(timedelta(hours=8))
    rota.async_write_ha_state()
    await settle(hass, od)
    assert state.off_duty
    freezer.tick(timedelta(hours=2))
    rota.async_write_ha_state()
    await settle(hass, od)
    assert not state.off_duty


async def test_an_all_day_event_runs_from_midnight_to_midnight(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    freezer.move_to("2026-07-01 21:30:00+00:00")  # 22:30 in London
    rota, _printer_entry, od, state = await _printer(hass, NIGHTS)
    rota.add("Nights off", date(2026, 7, 2), date(2026, 7, 3))
    await settle(hass, od)
    assert not state.off_duty
    events = await async_fetch(hass, ROTA, dt_util.utcnow(), dt_util.utcnow() + AHEAD)
    assert events == [
        CalendarEvent(datetime(2026, 7, 1, 23, tzinfo=UTC), datetime(2026, 7, 2, 23, tzinfo=UTC), "Nights off", True)
    ]

    freezer.move_to("2026-07-01 23:00:30+00:00")  # just after midnight in London
    await evaluate(hass, od)
    assert state.off_duty
    freezer.move_to("2026-07-02 22:59:00+00:00")
    await settle(hass, od)
    assert state.off_duty
    freezer.move_to("2026-07-02 23:00:30+00:00")
    await settle(hass, od)
    assert not state.off_duty


async def test_the_events_are_read_now_and_then_and_when_the_calendar_changes(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    rota, _printer_entry, od, state = await _printer(hass, NIGHTS)
    assert rota.reads == 1
    for _ in range(8):
        freezer.tick(timedelta(seconds=15))
        await settle(hass, od)
    assert rota.reads == 1, "not on every pass"
    freezer.tick(REFRESH)
    await settle(hass, od)
    assert rota.reads == 2

    # An event that is added changes the state of the calendar: read again at once.
    now = dt_util.now()
    rota.add("Nights", now - timedelta(minutes=1), now + timedelta(hours=1))
    await _later(hass)
    await _later(hass)
    assert rota.reads == 3
    assert state.off_duty

    # One that leaves the state as it is, is seen at the next reading.
    rota.events.append(Appointment(start=now + timedelta(hours=1), end=now + timedelta(hours=3), summary="More nights"))
    freezer.tick(REFRESH)
    await settle(hass, od)
    freezer.tick(timedelta(hours=1))
    await evaluate(hass, od)
    assert state.off_duty


async def test_a_calendar_that_cannot_be_read_keeps_the_last_answer(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    rota, printer, od, state = await _printer(hass, NIGHTS)
    now = dt_util.now()
    rota.add("Nights", now - timedelta(minutes=1), now + timedelta(hours=1))
    await settle(hass, od)
    assert state.off_duty

    # The events that were read stand, so the end of this one is still seen.
    rota.fail = True
    freezer.tick(timedelta(minutes=30))
    await settle(hass, od)
    assert state.off_duty
    freezer.tick(timedelta(minutes=31))
    await settle(hass, od)
    assert not state.off_duty

    # After a day without an answer nothing is known any more: the last answer stands.
    rota.fail = False
    rota.add("Nights", dt_util.now() - timedelta(minutes=1), dt_util.now() + timedelta(hours=1))
    await settle(hass, od)
    assert state.off_duty
    rota.fail = True
    freezer.tick(AHEAD + timedelta(minutes=1))
    await settle(hass, od)
    assert state.off_duty and not state.problem
    rota.fail = False
    freezer.tick(REFRESH)
    await settle(hass, od)
    assert not state.off_duty


@pytest.mark.parametrize("rule", [ANY, NIGHTS])
async def test_an_unavailable_calendar_keeps_the_last_answer(hass: HomeAssistant, rule: dict[str, Any]) -> None:
    rota, _printer_entry, od, state = await _printer(hass, rule)
    now = dt_util.now()
    rota.add("Nights", now - timedelta(minutes=1), now + timedelta(hours=1))
    await settle(hass, od)
    assert state.off_duty
    for lost in ("unavailable", "unknown"):
        hass.states.async_set(ROTA, lost)
        await settle(hass, od)
        assert state.off_duty and not state.problem, lost


async def test_a_calendar_that_is_gone_leaves_the_device_on_duty(hass: HomeAssistant) -> None:
    rota, printer, od, state = await _printer(hass, ANY)
    now = dt_util.now()
    rota.add("Days", now - timedelta(minutes=1), now + timedelta(hours=8))
    await settle(hass, od)
    assert state.off_duty and printer.state is ConfigEntryState.NOT_LOADED

    er.async_get(hass).async_remove(ROTA)
    await hass.async_block_till_done()
    assert hass.states.get(ROTA) is None
    await settle(hass, od)
    assert not state.off_duty and state.problem == "calendar_gone"
    assert od.runtime_data.log[-1]["reason"] == "Its rule no longer works"
    assert od.runtime_data.snapshot()["devices"][0]["problem"] == "calendar_gone"

    # With a second condition joined by "or", that one still works.
    hass.states.async_set("switch.plug", "off")
    both = {**NIGHTS, "join": "or", "second": PLUG_OFF}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {state.device_id: both}})
    await hass.async_block_till_done()
    await settle(hass, od)
    state = od.runtime_data.devices[state.device_id]
    assert state.problem == "calendar_gone" and state.off_duty


async def test_while_home_assistant_starts_a_missing_calendar_is_not_gone(hass: HomeAssistant) -> None:
    install_fake(hass)
    printer = await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {dev: ANY})
    state = od.runtime_data.devices[dev]
    state.checks[0].off, state.checks[0].reason = True, "During an event of Shift rota"
    await evaluate(hass, od)
    assert state.off_duty and not state.problem, "its integration may not have made the calendar yet"
    assert printer.state is ConfigEntryState.LOADED


async def test_as_a_second_condition(hass: HomeAssistant) -> None:
    hass.states.async_set("switch.plug", "off")
    rota, _printer_entry, od, state = await _printer(hass, {**PLUG_OFF, "join": "and", "second": NIGHTS})
    assert not state.off_duty
    now = dt_util.now()
    rota.add("Nights", now - timedelta(minutes=1), now + timedelta(hours=1))
    await settle(hass, od)
    assert state.off_duty
    assert state.reason == "Its plug is off (switch.plug) and during an event of Shift rota"
    assert od.runtime_data._word_calendars == {ROTA}


# ---------------------------------------------------------------------- saving and the editor


async def test_saving_refuses_a_calendar_that_cannot_work(hass: HomeAssistant, hass_ws_client: Any) -> None:
    await _rota(hass)
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)

    async def refused(rule: dict[str, Any]) -> str:
        answer = await _call(client, "rule/set", device_id=dev, rule=rule)
        assert not answer["success"]
        return answer["error"]["code"]

    assert await refused({"rule": "calendar"}) == "invalid_format"
    assert await refused({"rule": "calendar", "entity": "switch.plug"}) == "invalid_format"
    assert await refused({**ANY, "word": " "}) == "invalid_format"
    assert await refused({**ANY, "word": "x" * 101}) == "invalid_format"
    assert await refused({"rule": "calendar", "entity": "calendar.gone"}) == "calendar_gone"
    assert await refused({**PLUG_OFF, "join": "or", "second": {"rule": "calendar", "entity": "calendar.gone"}}) == (
        "calendar_gone"
    )
    # A calendar of the integration that would be unloaded could never say that the event is over.
    own = er.async_get(hass).async_get_or_create(
        "calendar", FAKE, "its_own", config_entry=hass.config_entries.async_entries(FAKE)[0]
    )
    hass.states.async_set(own.entity_id, "off")
    assert await refused({"rule": "calendar", "entity": own.entity_id}) == "own_entity"
    assert od.options["devices"] == {}

    assert (await _call(client, "rule/set", device_id=dev, rule=ANY))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == ANY
    assert (await _call(client, "rule/set", device_id=dev, rule={**ANY, "word": "  Nights "}))["success"]
    await hass.async_block_till_done()
    assert od.options["devices"][dev] == {**ANY, "word": "Nights"}
    second = {**PLUG_OFF, "join": "and", "second": NIGHTS}
    assert (await _call(client, "rule/set", device_id=dev, rule=second))["success"]


async def test_the_editor_gets_the_coming_events(hass: HomeAssistant, hass_ws_client: Any) -> None:
    await hass.config.async_set_time_zone("Europe/London")
    rota, _printer_entry, od, state = await _printer(hass, ANY)
    now = dt_util.now().replace(microsecond=0)
    rota.add("Nights", now + timedelta(days=2), now + timedelta(days=2, hours=12))
    rota.add("Days", now - timedelta(hours=1), now + timedelta(hours=1))
    rota.add("Holiday", (now + timedelta(days=5)).date(), (now + timedelta(days=7)).date())
    rota.add("Next year", now + timedelta(days=40), now + timedelta(days=41))
    client = await hass_ws_client(hass)

    answer = await _call(client, "device", device_id=state.device_id)
    assert answer["result"]["calendars"] == {}, "only when the editor asks"
    answer = await _call(client, "device", device_id=state.device_id, calendars=[ROTA, "calendar.gone"])
    events = answer["result"]["calendars"]
    assert list(events) == [ROTA], "one that cannot be read is left out"
    assert [(e["summary"], e["all_day"]) for e in events[ROTA]] == [
        ("Days", False),
        ("Nights", False),
        ("Holiday", True),
    ]
    assert datetime.fromisoformat(events[ROTA][1]["start"]) == now + timedelta(days=2)
    assert datetime.fromisoformat(events[ROTA][1]["end"]) == now + timedelta(days=2, hours=12)
    midnight = dt_util.start_of_local_day((now + timedelta(days=5)).date())
    assert datetime.fromisoformat(events[ROTA][2]["start"]) == midnight
    answer = await _call(client, "device", device_id=state.device_id, calendars=["switch.plug"])
    assert answer["error"]["code"] == "invalid_format"


async def test_the_options_flow_saves_a_calendar_rule(hass: HomeAssistant) -> None:
    await _rota(hass)
    install_fake(hass)
    await add_fake_entry(hass, ["office_printer"])
    dev = device_id(hass, "office_printer")
    od = await add_off_duty(hass, {})

    async def rule_step() -> str:
        flow = await hass.config_entries.options.async_init(od.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"device": dev, "rule": "calendar"})
        assert flow["step_id"] == "rule"
        return flow["flow_id"]

    result = await hass.config_entries.options.async_configure(await rule_step(), {"entity": "calendar.gone"})
    assert result["errors"] == {"entity": "calendar_gone"}
    result = await hass.config_entries.options.async_configure(result["flow_id"], {"entity": ROTA})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == ANY
    await hass.async_block_till_done()
    result = await hass.config_entries.options.async_configure(await rule_step(), {"entity": ROTA, "word": " Nights "})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {**ANY, "word": "Nights"}


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await _rota(hass)
    await add_off_duty(hass, {})
    assert await why(hass, [ANY], None) == "event in Shift rota"
    assert await why(hass, [NIGHTS], None) == "event in Shift rota"
    assert await why(hass, [{"rule": "calendar", "entity": "calendar.gone"}], None) == "event in calendar.gone"
