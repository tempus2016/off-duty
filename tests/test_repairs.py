"""The buttons on the Repairs issues: each choice, through Home Assistant's own dialog for fixing an issue."""

from __future__ import annotations

import json
import re
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType, UnknownStep
from homeassistant.helpers import issue_registry as ir
from homeassistant.setup import async_setup_component

from custom_components.off_duty.const import DOMAIN

from .conftest import FakeSensor, add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_stay_on import SENSOR, Freezer
from .test_tries import FAIL, _asleep, _later, _log, _wake

ROOT = Path(__file__).parent.parent / "custom_components/off_duty"
CHOICES = ["again", "change_rule", "ignore"]


@pytest.fixture
async def flows(hass: HomeAssistant) -> Any:
    """What Settings > Repairs talks to."""
    assert await async_setup_component(hass, "repairs", {})
    data = hass.data["repairs"]
    # A dictionary until Home Assistant 2026.12.
    return data["flow_manager"] if isinstance(data, dict) else data.flow_manager


@pytest.fixture
def cold(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


def _issue(hass: HomeAssistant, kind: str, dev: str) -> ir.IssueEntry | None:
    return ir.async_get(hass).async_get_issue(DOMAIN, f"{kind}_{dev}")


async def _open(flows: Any, kind: str, dev: str) -> dict[str, Any]:
    return await flows.async_init(DOMAIN, data={"issue_id": f"{kind}_{dev}"})


async def _choose(hass: HomeAssistant, flows: Any, shown: dict[str, Any], choice: str) -> dict[str, Any]:
    result = await flows.async_configure(shown["flow_id"], {"next_step_id": choice})
    await hass.async_block_till_done()
    return result


async def _not_back(hass: HomeAssistant, freezer: FrozenDateTimeFactory, fail: Any = "error", **rule: Any):
    """A TV that did not come back: its integration failed, and the alert is out."""
    tv, od, state = await _asleep(hass, {"rule": "plug_off", "entity": "switch.plug", "tries": 1, **rule})
    await _wake(hass, freezer, od, fail)
    # Past every try a rule may ask for here, and then past the wait for the alert.
    for seconds in (75, 135, 11 * 60):
        await _later(hass, freezer, od, seconds)
    assert state.not_back and _issue(hass, "not_back", state.device_id)
    return tv, od, state


# ---------------------------------------------------------------------- did not come back


async def test_the_issue_has_three_choices(hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any) -> None:
    tv, od, state = await _not_back(hass, freezer)
    issue = _issue(hass, "not_back", state.device_id)
    assert issue.is_fixable and issue.data == {"device_id": state.device_id}
    shown = await _open(flows, "not_back", state.device_id)
    assert shown["type"] is FlowResultType.MENU
    assert shown["menu_options"] == CHOICES
    # With what the integration said when it did not start.
    assert shown["step_id"] == "not_started"
    about = shown["description_placeholders"]
    assert (about["name"], about["minutes"], about["error"]) == ("Lounge Tv", "10", "device said no")
    assert re.fullmatch(r"\d\d:\d\d", about["since"])


async def test_an_integration_that_runs_has_no_error_to_show(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeSensor, "_attr_available", False)
    tv, od, state = await _not_back(hass, freezer, None)
    assert tv.state is ConfigEntryState.LOADED
    shown = await _open(flows, "not_back", state.device_id)
    assert (shown["step_id"], shown["menu_options"]) == ("init", CHOICES)


async def test_try_again_that_works_ends_the_issue(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    hass.data.pop(FAIL)
    result = await _choose(hass, flows, shown, "again")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert tv.state is ConfigEntryState.LOADED
    assert not state.not_back and (state.tries, state.try_at) == (0, None)
    assert not _issue(hass, "not_back", state.device_id)
    assert _log(od)[-2:] == [("set_up", "Back on duty"), ("found", "Back online")]

    # The next time it does not come back, the issue is there again.
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 11 * 60)
    assert state.not_back and _issue(hass, "not_back", state.device_id).dismissed_version is None


async def test_try_again_that_fails_leaves_the_issue_and_goes_on_trying(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    tv, od, state = await _not_back(hass, freezer, tries=3)
    assert (state.tries, state.try_at) == (0, None)
    shown = await _open(flows, "not_back", state.device_id)
    result = await _choose(hass, flows, shown, "again")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "not_started")
    assert result["description_placeholders"]["name"] == "Lounge Tv"
    assert tv.state is ConfigEntryState.SETUP_ERROR
    assert state.not_back and _issue(hass, "not_back", state.device_id)
    # A new row of tries, as after the boot delay.
    assert state.tries == 1 and state.try_at is not None
    assert _log(od)[-1] == ("not_started", "Try 2 in 1 min")
    hass.data.pop(FAIL)
    await _later(hass, freezer, od, 61)
    assert tv.state is ConfigEntryState.LOADED
    await evaluate(hass, od)
    assert not state.not_back and not _issue(hass, "not_back", state.device_id)


async def test_try_again_does_not_wait_for_home_assistants_own_next_try(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    tv, od, state = await _not_back(hass, freezer, True)
    assert tv.state is ConfigEntryState.SETUP_RETRY
    shown = await _open(flows, "not_back", state.device_id)
    assert shown["description_placeholders"]["error"] == "device is off"
    result = await _choose(hass, flows, shown, "again")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "not_started")
    assert tv.state is ConfigEntryState.SETUP_RETRY and state.not_back

    hass.data.pop(FAIL)
    result = await _choose(hass, flows, await _open(flows, "not_back", state.device_id), "again")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert tv.state is ConfigEntryState.LOADED and not state.not_back


async def test_try_again_restarts_an_integration_that_runs_without_its_device(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any, monkeypatch: pytest.MonkeyPatch
) -> None:
    monkeypatch.setattr(FakeSensor, "_attr_available", False)
    tv, od, state = await _not_back(hass, freezer, None)
    shown = await _open(flows, "not_back", state.device_id)
    result = await _choose(hass, flows, shown, "again")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "no_answer")
    assert tv.state is ConfigEntryState.LOADED and state.not_back

    monkeypatch.setattr(FakeSensor, "_attr_available", True)
    result = await _choose(hass, flows, await _open(flows, "not_back", state.device_id), "again")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not state.not_back and not _issue(hass, "not_back", state.device_id)


async def test_try_again_never_restarts_an_integration_with_devices_of_others(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    """A device that is only marked, because its integration has a device without a rule."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    both = await add_fake_entry(hass, ["lounge_tv", "freezer"])
    dev = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {dev: {"rule": "plug_off", "entity": "switch.plug"}})
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert state.off_duty and both.state is ConfigEntryState.LOADED
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("sensor.lounge_tv", "unavailable")
    await evaluate(hass, od)
    await _later(hass, freezer, od, 11 * 60)
    assert state.not_back

    setups: list[str] = []
    hass.bus.async_listen("component_loaded", lambda event: setups.append(event.data["component"]))
    shown = await _open(flows, "not_back", dev)
    result = await _choose(hass, flows, shown, "again")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "cannot_start")
    assert both.state is ConfigEntryState.LOADED
    # Nothing was unloaded: the state of the other device was never taken away.
    assert hass.states.get("sensor.lounge_tv").state == "unavailable"
    assert state.not_back and _issue(hass, "not_back", dev)


async def test_change_its_rule_gives_the_way_to_the_rule(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    result = await _choose(hass, flows, shown, "change_rule")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "change_rule")
    assert result["description_placeholders"]["url"] == f"/off-duty?edit={state.device_id}"
    assert state.not_back and _issue(hass, "not_back", state.device_id).dismissed_version is None
    assert tv.state is ConfigEntryState.SETUP_ERROR


async def test_ignore_lasts_until_it_is_back(hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any) -> None:
    sent: list[str] = []

    async def record(call: Any) -> None:
        sent.append(call.data["title"])

    hass.services.async_register("notify", "mobile_app_pixel", record)
    tv, od, state = await _asleep(
        hass,
        {"rule": "plug_off", "entity": "switch.plug", "tries": 1},
        notify=["notify.mobile_app_pixel"],
        notify_repeat=1,
    )
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 11 * 60)
    await _later(hass, freezer, od, 3700)
    assert sent == ["Lounge Tv did not come back"] * 2

    shown = await _open(flows, "not_back", state.device_id)
    result = await _choose(hass, flows, shown, "ignore")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "ignored")
    # The issue stays, as with Ignore in Repairs: out of sight, and nothing is said again.
    assert _issue(hass, "not_back", state.device_id).dismissed_version is not None
    assert state.not_back
    for _ in range(3):
        await _later(hass, freezer, od, 3700)
    assert len(sent) == 2
    # Also after Off Duty started again.
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _issue(hass, "not_back", state.device_id).dismissed_version is not None

    # Back: the issue is gone. The next time is a new problem, and is told.
    hass.data.pop(FAIL)
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert not _issue(hass, "not_back", state.device_id)
    state = od.runtime_data.devices[state.device_id]
    hass.states.async_set("switch.plug", "off")
    await evaluate(hass, od)
    await _wake(hass, freezer, od, "error")
    await _later(hass, freezer, od, 11 * 60)
    assert state.not_back and _issue(hass, "not_back", state.device_id).dismissed_version is None
    assert sent[2:] == ["Lounge Tv is back online", "Lounge Tv did not come back"]


# ---------------------------------------------------------------------- what changed while the dialog was open


@pytest.mark.parametrize("choice", CHOICES)
async def test_a_device_that_came_back_meanwhile(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any, choice: str
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    hass.data.pop(FAIL)
    await hass.config_entries.async_reload(tv.entry_id)
    await evaluate(hass, od)
    assert not state.not_back
    result = await _choose(hass, flows, shown, choice)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "back")
    assert result["description_placeholders"]["name"] == "Lounge Tv"
    assert not _issue(hass, "not_back", state.device_id)
    # And there is nothing to open any more.
    with pytest.raises(UnknownStep):
        await _open(flows, "not_back", state.device_id)


@pytest.mark.parametrize("choice", CHOICES)
async def test_a_device_that_lost_its_rule_meanwhile(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any, choice: str
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {}})
    await hass.async_block_till_done()
    result = await _choose(hass, flows, shown, choice)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "gone")
    assert not _issue(hass, "not_back", state.device_id)


async def test_a_device_that_was_deleted_meanwhile(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    await hass.config_entries.async_remove(tv.entry_id)
    await hass.async_block_till_done()
    result = await _choose(hass, flows, shown, "again")
    assert result["type"] is FlowResultType.ABORT and result["reason"] in ("gone", "cannot_start")


@pytest.mark.parametrize("choice", CHOICES)
async def test_off_duty_is_not_running(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any, choice: str
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    await hass.config_entries.async_unload(od.entry_id)
    await hass.async_block_till_done()
    result = await _choose(hass, flows, shown, choice)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "not_running")


async def test_off_duty_started_again_in_the_middle(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    tv, od, state = await _not_back(hass, freezer)
    shown = await _open(flows, "not_back", state.device_id)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    again = od.runtime_data.devices[state.device_id]
    assert again is not state and again.not_back
    assert _issue(hass, "not_back", state.device_id).is_fixable
    hass.data.pop(FAIL)
    result = await _choose(hass, flows, shown, "again")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert tv.state is ConfigEntryState.LOADED and not again.not_back
    assert not _issue(hass, "not_back", state.device_id)


async def test_an_ignored_issue_stays_ignored_and_keeps_its_id(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, flows: Any
) -> None:
    """Somebody ignored it before the buttons came: raising it again as fixable does not bring it back."""
    tv, od, state = await _not_back(hass, freezer)
    ir.async_ignore_issue(hass, DOMAIN, f"not_back_{state.device_id}", True)
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    issue = _issue(hass, "not_back", state.device_id)
    assert issue.dismissed_version is not None and issue.is_fixable


# ---------------------------------------------------------------------- must stay on


async def _missing(cold: Freezer) -> None:
    await cold.start()
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.wait(1)
    await cold.wait(301)
    assert _issue(cold.hass, "missing", cold.dev).is_fixable


async def test_missing_working_on_it(cold: Freezer, flows: Any) -> None:
    await _missing(cold)
    shown = await _open(flows, "missing", cold.dev)
    assert (shown["type"], shown["menu_options"]) == (FlowResultType.MENU, ["working", "ignore"])
    assert shown["description_placeholders"] == {"name": "Freezer", "minutes": "5"}
    result = await _choose(cold.hass, flows, shown, "working")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    state = cold.od.runtime_data.devices[cold.dev]
    assert state.maintenance and state.maintenance_until is None and not state.missing
    assert not _issue(cold.hass, "missing", cold.dev)
    # Nothing is said while the work goes on, and the alert comes back after it.
    await cold.wait(3600)
    assert not _issue(cold.hass, "missing", cold.dev)
    await cold.od.runtime_data.async_end_maintenance([cold.dev])
    await cold.wait(301)
    assert _issue(cold.hass, "missing", cold.dev)


async def test_missing_ignore(cold: Freezer, flows: Any) -> None:
    await _missing(cold)
    result = await _choose(cold.hass, flows, await _open(flows, "missing", cold.dev), "ignore")
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "ignored")
    state = cold.od.runtime_data.devices[cold.dev]
    assert state.missing and not state.maintenance
    assert _issue(cold.hass, "missing", cold.dev).dismissed_version is not None


@pytest.mark.parametrize("choice", ["working", "ignore"])
async def test_missing_but_back_meanwhile(cold: Freezer, flows: Any, choice: str) -> None:
    await _missing(cold)
    shown = await _open(flows, "missing", cold.dev)
    cold.hass.states.async_set(SENSOR, "-18")
    await cold.wait(1)
    result = await _choose(cold.hass, flows, shown, choice)
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "over")
    assert not cold.od.runtime_data.devices[cold.dev].maintenance


async def test_switched_off_working_on_it(cold: Freezer, flows: Any) -> None:
    await cold.start()
    await cold.plug("off", 1)
    await cold.wait(310)
    assert cold.issue
    shown = await _open(flows, "switched_off", cold.dev)
    assert shown["menu_options"] == ["working", "ignore"]
    result = await _choose(cold.hass, flows, shown, "working")
    assert result["type"] is FlowResultType.CREATE_ENTRY
    state = cold.od.runtime_data.devices[cold.dev]
    assert state.maintenance and not state.switched_off and not cold.issue


async def test_still_worked_on_the_work_is_finished(cold: Freezer, flows: Any) -> None:
    await cold.start()
    await cold.od.runtime_data.async_start_maintenance([cold.dev])
    await cold.wait(24 * 3600)
    assert _issue(cold.hass, "worked_on", cold.dev).is_fixable
    shown = await _open(flows, "worked_on", cold.dev)
    assert (shown["type"], shown["step_id"]) == (FlowResultType.FORM, "done")
    assert shown["description_placeholders"] == {"name": "Freezer"}
    result = await flows.async_configure(shown["flow_id"], {})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert not cold.od.runtime_data.devices[cold.dev].maintenance
    assert not _issue(cold.hass, "worked_on", cold.dev)


async def test_still_worked_on_but_done_meanwhile(cold: Freezer, flows: Any) -> None:
    await cold.start()
    await cold.od.runtime_data.async_start_maintenance([cold.dev])
    await cold.wait(24 * 3600)
    shown = await _open(flows, "worked_on", cold.dev)
    await cold.od.runtime_data.async_end_maintenance([cold.dev])
    result = await flows.async_configure(shown["flow_id"], {})
    assert (result["type"], result["reason"]) == (FlowResultType.ABORT, "over")


# ---------------------------------------------------------------------- texts


def test_every_step_and_ending_has_its_text() -> None:
    """Each issue with buttons has a text for each step, choice and ending its dialog can show."""
    issues = json.loads((ROOT / "strings.json").read_text(encoding="utf-8"))["issues"]
    common = {"gone", "not_running"}
    wanted = {
        "not_back": (
            {"init": CHOICES, "not_started": CHOICES},
            {"back", "not_started", "no_answer", "cannot_start", "change_rule", "ignored"},
        ),
        "missing": ({"init": ["working", "ignore"]}, {"over", "ignored"}),
        "switched_off": ({"init": ["working", "ignore"]}, {"over", "ignored"}),
        "worked_on": ({"done": None}, {"over"}),
    }
    for key, issue in issues.items():
        if key not in wanted:
            # Nothing to press: these say what to do.
            assert "description" in issue and "fix_flow" not in issue, key
            continue
        steps, endings = wanted[key]
        # Home Assistant shows the dialog in place of a description.
        assert "description" not in issue, key
        flow = issue["fix_flow"]
        assert set(flow["abort"]) == endings | common, key
        assert set(flow["step"]) == set(steps), key
        for step, choices in steps.items():
            assert flow["step"][step]["title"] and flow["step"][step]["description"]
            if choices:
                assert list(flow["step"][step]["menu_options"]) == choices
    source = (ROOT / "repairs.py").read_text(encoding="utf-8")
    ended = set(re.findall(r'(?:_end|AbortFlow)\("(\w+)"', source))
    assert ended == {"back", "change_rule", "ignored", "over", "gone", "not_running"}
    # The others are the answers of the manager.
    manager = (ROOT / "manager.py").read_text(encoding="utf-8")
    body = manager[manager.index("async def async_start_again") : manager.index("def _may_restart")]
    answers = {word for line in re.findall(r"\n +return (.+)", body) for word in re.findall(r'"(\w+)"', line)}
    assert answers - {"back"} <= set(issues["not_back"]["fix_flow"]["abort"]) and len(answers) >= 4
