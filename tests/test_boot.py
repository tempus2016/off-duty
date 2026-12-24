"""Off Duty times how long a device takes to answer after its rule ends, and suggests a boot delay (`boot.py`)."""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import async_fire_time_changed

from custom_components.off_duty import boot
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.manager import DeviceState

from .conftest import FAKE, FakeSensor, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
FAIL = f"{FAKE}_fail"
AT = "2026-12-24T07:03:00.000123+00:00"


def _starts(*seconds: int, measured: bool = True) -> list[dict[str, Any]]:
    return [{"at": AT, "seconds": s, "measured": measured} for s in seconds]


async def _asleep(hass: HomeAssistant, rule: dict = PLUG_OFF, **options: Any):
    """A TV whose integration Off Duty has unloaded, because its plug is off."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): rule}, **options)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.NOT_LOADED
    return tv, od, od.runtime_data.devices[device_id(hass, "lounge_tv")]


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, seconds: float) -> None:
    freezer.tick(timedelta(seconds=seconds))
    await evaluate(hass, od)


async def _plug(hass: HomeAssistant, od: Any, state: str) -> None:
    hass.states.async_set("switch.plug", state)
    await evaluate(hass, od)


async def _sleep(hass: HomeAssistant, od: Any, tv: Any) -> None:
    hass.data.pop(FAIL, None)
    await _plug(hass, od, "off")
    assert tv.state is ConfigEntryState.NOT_LOADED


async def _late_start(hass: HomeAssistant, freezer: FrozenDateTimeFactory, od: Any, tv: Any, after: int) -> None:
    """The plug goes on, the first try fails, and the device answers `after` seconds after the plug went on."""
    hass.data[FAIL] = "error"
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.SETUP_ERROR
    hass.data.pop(FAIL)
    freezer.tick(timedelta(seconds=after - 61))
    # Somebody, or Home Assistant, sets it up again.
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED


def _noted(state: DeviceState) -> list[tuple[int, bool]]:
    return [(s["seconds"], s["measured"]) for s in state.starts]


def _shown(od: Any, dev: str) -> dict[str, Any]:
    return next(d for d in od.runtime_data.snapshot()["devices"] if d["id"] == dev)


# ---------------------------------------------------------------------- what to suggest


@pytest.mark.parametrize(
    ("seconds", "rounded"),
    [(0, 0), (1, 10), (60, 60), (61, 70), (118.75, 120), (120, 120), (121, 150), (137.5, 150), (890, 900), (2000, 900)],
)
def test_a_suggestion_is_a_round_number(seconds: float, rounded: int) -> None:
    assert boot.rounded(seconds) == rounded


def test_the_starts_of_the_mockup_ask_for_two_minutes() -> None:
    found = boot.learned(_starts(80, 95, 110, 90, 100, 85, 105, 95), 60)
    assert (found["about"], found["low"], found["high"], found["suggest"]) == (95, 80, 110, 120)
    assert found["failing"]
    assert found["starts"][0] == {"seconds": 80, "measured": True}


def test_the_longest_start_is_always_covered() -> None:
    assert boot.suggested([70, 70, 300]) == 300
    assert boot.suggested([70, 70, 301]) == 330
    assert boot.suggested([880, 890, 895]) == 900


def test_nothing_is_suggested_without_three_starts_that_took_too_long() -> None:
    assert boot.learned([], 60) is None
    two = boot.learned(_starts(95, 100), 60)
    assert (two["suggest"], two["failing"], two["within"]) == (None, False, 100)
    # Ready in time, eight times: how much shorter would also work is not known.
    assert boot.learned(_starts(*[60] * 8, measured=False), 60)["suggest"] is None
    # Measured, but the delay of now covers them.
    assert boot.learned(_starts(95, 100, 110), 110)["suggest"] is None
    assert boot.learned(_starts(95, 100, 110), 120)["suggest"] is None
    # Only two of them took longer than the delay of now.
    assert boot.learned(_starts(95, 105, 110), 100)["suggest"] is None
    assert boot.learned(_starts(101, 105, 110), 100)["suggest"] == 150


def test_failing_means_the_last_three_in_a_row() -> None:
    late = _starts(95, 100, 110)
    fine = _starts(60, measured=False)
    assert boot.learned(fine + late, 60)["failing"]
    mixed = boot.learned(late + fine, 60)
    assert mixed["suggest"] == 150 and not mixed["failing"]


def test_what_is_not_a_start_is_dropped_from_the_store() -> None:
    good = {"at": AT, "seconds": 95, "measured": True}
    assert boot.kept(None) == [] and boot.kept("x") == [] and boot.kept({"a": 1}) == []
    assert boot.kept([good, "x", {}, {"seconds": "soon"}, {"seconds": -1}, {"seconds": 5000}, {"seconds": True}]) == [
        good
    ]
    assert boot.kept([{"seconds": 61.4}]) == [{"at": None, "seconds": 61, "measured": False}]
    assert len(boot.kept([good] * 20)) == boot.KEEP == 8


# ---------------------------------------------------------------------- timing a start


async def test_a_first_try_that_works_says_ready_within_the_delay(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    await _plug(hass, od, "on")
    assert state.boot_from is not None and state.starts == []
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert _noted(state) == [(60, False)]
    assert state.boot_from is None
    found = _shown(od, state.device_id)["boot"]
    assert (found["within"], found["suggest"], found["card"]) == (60, None, False)


async def test_a_start_home_assistant_had_to_try_again_is_measured(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    assert state.starts == [] and state.boot_tried is not None and state.boot_failed
    await _later(hass, freezer, od, 15)
    assert state.starts == []
    hass.data.pop(FAIL)
    # Home Assistant tries again by itself, and this time the device is there.
    freezer.tick(timedelta(seconds=24))
    async_fire_time_changed(hass)
    await hass.async_block_till_done(wait_background_tasks=True)
    assert tv.state is ConfigEntryState.LOADED
    # Off Duty looks a little later: the time is that of the entity, not of the look.
    await _later(hass, freezer, od, 9)
    assert _noted(state) == [(100, True)]


async def test_a_start_on_a_later_try_of_off_duty_is_measured(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    hass.data[FAIL] = "error"
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert (tv.state, state.tries) == (ConfigEntryState.SETUP_ERROR, 1)
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert _noted(state) == [(122, True)]


async def test_an_integration_that_loads_before_its_device_answers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    tv, od, state = await _asleep(hass)
    entity = er.async_entries_for_device(er.async_get(hass), state.device_id)[0].entity_id
    monkeypatch.setattr(FakeSensor, "available", False)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert hass.states.get(entity).state == "unavailable"
    assert state.starts == [] and not state.boot_failed
    await _later(hass, freezer, od, 20)
    assert state.starts == []
    freezer.tick(timedelta(seconds=14))
    hass.states.async_set(entity, "42")
    await _later(hass, freezer, od, 5)
    assert _noted(state) == [(95, True)]


async def test_states_written_a_moment_after_the_start_are_still_in_time(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    tv, od, state = await _asleep(hass)
    entity = er.async_entries_for_device(er.async_get(hass), state.device_id)[0].entity_id
    monkeypatch.setattr(FakeSensor, "available", False)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    freezer.tick(timedelta(seconds=8))
    hass.states.async_set(entity, "42")
    await evaluate(hass, od)
    assert _noted(state) == [(60, False)]


async def test_a_diagnostic_entity_does_not_say_that_the_device_answers(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    tv = await add_fake_entry(hass, ["lounge_tv"])
    dev = device_id(hass, "lounge_tv")
    ent_reg = er.async_get(hass)
    entity = er.async_entries_for_device(ent_reg, dev)[0].entity_id
    # The same device has a diagnostic entity of another integration that is always there, and a disabled one.
    how = {
        "uptime": {"entity_category": er.EntityCategory.DIAGNOSTIC},
        "gone": {"disabled_by": er.RegistryEntryDisabler.USER},
    }
    for key, change in how.items():
        other = ent_reg.async_get_or_create("sensor", "other", key, device_id=dev)
        ent_reg.async_update_entity(other.entity_id, **change)
        hass.states.async_set(other.entity_id, "1")
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    state = od.runtime_data.devices[dev]
    await _plug(hass, od, "off")
    monkeypatch.setattr(FakeSensor, "available", False)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED and state.starts == []
    freezer.tick(timedelta(seconds=39))
    hass.states.async_set(entity, "42")
    await evaluate(hass, od)
    assert _noted(state) == [(100, True)]


async def test_a_device_with_its_own_boot_delay_and_a_wait_that_was_cut_short(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass, {**PLUG_OFF, "boot_delay": 20})
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 21)
    assert _noted(state) == [(20, False)]
    # Off Duty looked late: the wait before the try was longer than the delay, and that is what is known.
    await _sleep(hass, od, tv)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 33)
    assert _noted(state)[-1] == (33, False)


# ---------------------------------------------------------------------- what is not timed


async def test_a_wake_by_hand_is_not_timed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    hass.data[FAIL] = "error"
    await od.runtime_data.async_wake([state.device_id])
    await hass.async_block_till_done()
    assert tv.state is ConfigEntryState.SETUP_ERROR and state.boot_from is None
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    assert state.starts == []
    # The plug goes on while it is awake: that changes nothing any more.
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert state.starts == []


async def test_set_by_hand_that_ends_is_not_timed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    await od.runtime_data.async_set([state.device_id], None, False)
    # The plug went on hours ago, while the device was off duty by hand.
    await _plug(hass, od, "on")
    assert state.off_duty and state.boot_from is None
    await _later(hass, freezer, od, 7200)
    await od.runtime_data.async_clear([state.device_id])
    await hass.async_block_till_done()
    assert not state.off_duty and state.boot_from is None
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED and state.starts == []


async def test_off_duty_again_before_it_answered_is_not_timed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert state.boot_tried is not None
    await _plug(hass, od, "off")
    assert state.boot_from is None and state.boot_tried is None
    # The next start counts from its own beginning.
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 600)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert _noted(state) == [(60, False)]


async def test_a_start_off_duty_gave_up_on_is_not_timed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, {**PLUG_OFF, "tries": 1}, not_back_minutes=0)
    hass.data[FAIL] = "error"
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.SETUP_ERROR and state.boot_from is None
    hass.data.pop(FAIL)
    freezer.tick(timedelta(seconds=60))
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED and state.starts == []


async def test_a_start_that_ended_in_an_alert_is_not_timed(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass, not_back_minutes=2)
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    await _later(hass, freezer, od, 125)
    assert state.not_back and state.boot_from is None
    hass.data.pop(FAIL)
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED and state.starts == []


async def test_a_device_somebody_switched_on_much_later_is_not_timed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass, not_back_minutes=0)
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    await _later(hass, freezer, od, 900)
    assert state.boot_from is None
    hass.data.pop(FAIL)
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED and state.starts == []


async def test_a_reload_of_off_duty_ends_the_timing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    state.starts = _starts(95)
    hass.data[FAIL] = True
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert state.boot_tried is not None
    hass.config_entries.async_update_entry(od, options={**od.options, "missing_minutes": 6})
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    # What was measured before is still there, the start that was going on is not.
    assert _noted(state) == [(95, True)] and state.boot_from is None
    hass.data.pop(FAIL)
    freezer.tick(timedelta(seconds=30))
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert tv.state is ConfigEntryState.LOADED
    assert _noted(state) == [(95, True)]


async def test_a_restart_of_home_assistant_is_not_a_start(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_storage: dict[str, Any]
) -> None:
    tv, od, state = await _asleep(hass)
    state.starts = _starts(95)
    await _plug(hass, od, "on")
    assert state.boot_from is not None
    assert await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    assert hass_storage[DOMAIN]["data"]["states"][state.device_id]["starts"] == _starts(95)
    assert "boot_from" not in hass_storage[DOMAIN]["data"]["states"][state.device_id]
    # A restart: Home Assistant set every integration up itself.
    hass.data[DOMAIN].pop("unloaded", None)
    await hass.config_entries.async_setup(tv.entry_id)
    await hass.config_entries.async_setup(od.entry_id)
    await hass.async_block_till_done()
    state = od.runtime_data.devices[state.device_id]
    await _later(hass, freezer, od, 61)
    assert _noted(state) == [(95, True)]


async def test_a_device_that_shares_its_integration_is_not_timed(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    tv = await add_fake_entry(hass, ["lounge_tv", "soundbar"])
    od = await add_off_duty(hass, {device_id(hass, "lounge_tv"): PLUG_OFF})
    state = od.runtime_data.devices[device_id(hass, "lounge_tv")]
    await evaluate(hass, od)
    # Marked only: the integration was never unloaded, so nothing starts.
    assert tv.state is ConfigEntryState.LOADED and state.off_duty
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert state.boot_from is None and state.starts == []


# ---------------------------------------------------------------------- keeping them


async def test_only_the_last_eight_starts_are_kept(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    tv, od, state = await _asleep(hass)
    for after in range(70, 180, 10):
        await _late_start(hass, freezer, od, tv, after)
        await _sleep(hass, od, tv)
    assert _noted(state) == [(after, True) for after in range(100, 180, 10)]
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    assert _noted(state) == [*[(after, True) for after in range(110, 180, 10)], (60, False)]


def test_the_starts_are_stored_and_an_old_store_loads() -> None:
    state = DeviceState("tv", "TV", dict(PLUG_OFF), starts=_starts(95, 100), boot_ignored=120)
    state.boot_from = state.boot_tried = datetime.fromisoformat(AT)
    saved = state.saved()
    assert (saved["starts"], saved["boot_ignored"]) == (_starts(95, 100), 120)
    assert not {"boot_from", "boot_tried", "boot_failed"} & set(saved)
    for reloading in (True, False):
        again = DeviceState("tv", "TV", dict(PLUG_OFF))
        again.restore(saved, reloading)
        assert (again.starts, again.boot_ignored, again.boot_from) == (_starts(95, 100), 120, None)
    # Another rule: the device still boots the way it did.
    other = DeviceState("tv", "TV", {"rule": "sun_down", "boot_delay": 30})
    other.restore(saved, True)
    assert other.starts == _starts(95, 100)
    # Written before starts were timed, or edited by hand.
    old = {k: v for k, v in saved.items() if k not in ("starts", "boot_ignored")}
    for stored in (old, {**old, "starts": None, "boot_ignored": None}, {**old, "starts": "x", "boot_ignored": "x"}):
        again = DeviceState("tv", "TV", dict(PLUG_OFF))
        again.restore(stored, False)
        assert (again.starts, again.boot_ignored) == ([], 0)


# ---------------------------------------------------------------------- the panel


async def test_three_late_starts_in_a_row_are_a_suggestion(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, hass_ws_client: Any
) -> None:
    tv, od, state = await _asleep(hass)
    dev = state.device_id
    for number, after in enumerate((80, 110, 95)):
        assert _shown(od, dev)["boot"] is None if number == 0 else not _shown(od, dev)["boot"]["suggest"]
        await _late_start(hass, freezer, od, tv, after)
        await _sleep(hass, od, tv)
    found = _shown(od, dev)["boot"]
    assert found == {
        "starts": [{"seconds": s, "measured": True} for s in (80, 110, 95)],
        "delay": 60,
        "within": 110,
        "suggest": 120,
        "about": 95,
        "low": 80,
        "high": 110,
        "failing": True,
        "ignored": False,
        "card": True,
    }
    # The delay is never changed by Off Duty itself.
    assert od.options["devices"][dev] == PLUG_OFF and od.options["boot_delay"] == 60

    # Ignored: gone from the overview, still in the editor, and counted with what Settings can bring back.
    client = await hass_ws_client(hass)
    await client.send_json_auto_id({"type": "off_duty/suggestions/ignore", "device_id": dev})
    assert (await client.receive_json())["success"]
    found = _shown(od, dev)["boot"]
    assert (found["suggest"], found["ignored"], found["card"]) == (120, True, False)
    assert od.runtime_data.snapshot()["suggestions"]["ignored"] == 1
    assert dev not in od.runtime_data.scanner.ignored
    # A longer one is news again.
    await _late_start(hass, freezer, od, tv, 200)
    await _sleep(hass, od, tv)
    found = _shown(od, dev)["boot"]
    assert (found["suggest"], found["ignored"], found["card"]) == (210, False, True)
    await client.send_json_auto_id({"type": "off_duty/suggestions/ignore", "device_id": dev})
    assert (await client.receive_json())["success"]
    od.runtime_data.scanner.async_forget_ignored()
    assert _shown(od, dev)["boot"]["card"]
    assert od.runtime_data.snapshot()["suggestions"]["ignored"] == 0

    # Somebody takes the suggestion: saved like any other change of the rule.
    await client.send_json_auto_id(
        {"type": "off_duty/rule/set", "device_id": dev, "rule": {**PLUG_OFF, "boot_delay": 200}}
    )
    assert (await client.receive_json())["success"]
    await hass.async_block_till_done()
    found = _shown(od, dev)["boot"]
    assert (found["delay"], found["within"], found["suggest"], found["card"]) == (200, 200, None, False)
    assert len(found["starts"]) == 4


async def test_one_start_in_time_takes_the_suggestion_out_of_the_overview(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    tv, od, state = await _asleep(hass)
    for after in (80, 110, 95):
        await _late_start(hass, freezer, od, tv, after)
        await _sleep(hass, od, tv)
    await _plug(hass, od, "on")
    await _later(hass, freezer, od, 61)
    found = _shown(od, state.device_id)["boot"]
    assert (found["suggest"], found["failing"], found["card"]) == (120, False, False)


async def test_no_card_when_suggestions_are_off_or_the_rule_is_of_a_label(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    await add_fake_entry(hass, ["lounge_tv"])
    await add_fake_entry(hass, ["trailer"])
    await add_fake_entry(hass, ["router"])
    tv, trailer, router = (device_id(hass, key) for key in ("lounge_tv", "trailer", "router"))
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(trailer, labels={label})
    rules = {tv: PLUG_OFF, router: {"rule": "must_stay_on"}}
    od = await add_off_duty(hass, rules, groups=[{"label": label, **PLUG_OFF}])
    for state in od.runtime_data.devices.values():
        state.starts = _starts(95, 100, 110)
    assert _shown(od, tv)["boot"]["card"]
    # One boot delay for all the devices of a label: measured, shown in the editor of the device, no card.
    found = _shown(od, trailer)["boot"]
    assert (found["suggest"], found["card"]) == (150, False)
    assert _shown(od, router)["boot"] is None

    hass.config_entries.async_update_entry(od, options={**od.options, "suggestions": False})
    await hass.async_block_till_done()
    found = _shown(od, tv)["boot"]
    assert (found["suggest"], found["card"]) == (150, False)
