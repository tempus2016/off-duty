"""The blueprints in `blueprints/automation/off_duty/`: ready-made automations people import.

- Every file is a blueprint Home Assistant accepts, with the address it is imported from.
- Every input has a selector that only offers the right things, and a default unless it must be chosen.
- With example inputs each one makes an automation that Home Assistant accepts, while Off Duty is set up.
- One run of each, from the thing that happens to the thing it does.
- The page in the documentation lists each of them with its inputs and its import button.
"""

from __future__ import annotations

import asyncio
import json
from datetime import timedelta
from pathlib import Path
from typing import Any
from urllib.parse import quote

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.components.automation.config import AUTOMATION_BLUEPRINT_SCHEMA, async_validate_config_item
from homeassistant.components.blueprint.errors import MissingInput
from homeassistant.components.blueprint.models import Blueprint, BlueprintInputs, DomainBlueprints
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.setup import async_setup_component
from homeassistant.util import dt as dt_util
from homeassistant.util.yaml import load_yaml_dict
from pytest_homeassistant_custom_component.common import (
    MockConfigEntry,
    async_capture_events,
    async_fire_time_changed,
    async_mock_service,
)

from custom_components.off_duty.const import EVENT_MISSING, EVENT_SWITCHED_OFF

from .test_triggers import FREEZER, _house

REPO = Path(__file__).parent.parent
FOLDER = REPO / "blueprints/automation"
MISSING, WAKE, HOLIDAY = (
    "off_duty/tell_me_when_missing.yaml",
    "off_duty/wake_before_needed.yaml",
    "off_duty/holiday_when_away.yaml",
)
WAKE_TV = "button.off_duty_lounge_tv_wake"
PEOPLE = ["person.alex", "person.sam"]
# What somebody would fill in. Inputs that are left out take their default.
EXAMPLES: dict[str, dict[str, Any]] = {
    MISSING: {"devices": [FREEZER], "in_home_assistant": True},
    WAKE: {
        "wake_buttons": [WAKE_TV],
        "when": [{"trigger": "state", "entity_id": "input_button.start_print"}],
    },
    HOLIDAY: {"people": PEOPLE},
}
# The inputs that have no default: the form does not save without them.
MUST_CHOOSE = {MISSING: {"devices"}, WAKE: {"wake_buttons", "when"}, HOLIDAY: {"people"}}


def _files() -> list[str]:
    return sorted(str(path.relative_to(FOLDER)) for path in FOLDER.glob("**/*.yaml"))


def _blueprint(path: str) -> Blueprint:
    """Read with Home Assistant's own loader, which knows `!input`, and checked by its own schema."""
    return Blueprint(
        load_yaml_dict(str(FOLDER / path)), path=path, expected_domain="automation", schema=AUTOMATION_BLUEPRINT_SCHEMA
    )


@pytest.fixture(autouse=True)
def blueprints_of_the_repo(monkeypatch: pytest.MonkeyPatch) -> None:
    """Home Assistant finds the blueprints of this repo, as if they were imported."""

    def load(self: DomainBlueprints, path: str) -> Blueprint:
        return _blueprint(path)

    monkeypatch.setattr(DomainBlueprints, "_load_blueprint", load)


async def _automation(hass: HomeAssistant, path: str, **inputs: Any) -> None:
    config = {"alias": "Made", "use_blueprint": {"path": path, "input": {**EXAMPLES[path], **inputs}}}
    assert await async_setup_component(hass, "automation", {"automation": [config]})
    await hass.async_block_till_done()
    state = hass.states.get("automation.made")
    assert state is not None and state.state == "on", "Home Assistant refused the automation"


async def _settle() -> None:
    """Let what is running run until it waits. Not `async_block_till_done`: that waits for a run that is waiting
    for hours, as the ones of these blueprints do.
    """
    for _ in range(100):
        await asyncio.sleep(0)


async def evaluate(hass: HomeAssistant, od: Any) -> None:
    await od.runtime_data.async_evaluate()
    await _settle()


async def _plug(hass: HomeAssistant, od: Any, state: str, entity: str) -> None:
    hass.states.async_set(entity, state)
    await evaluate(hass, od)


async def _later(hass: HomeAssistant, freezer: FrozenDateTimeFactory, **time: float) -> None:
    freezer.tick(timedelta(**time))
    async_fire_time_changed(hass)
    await _settle()


# ---------------------------------------------------------------------- the files


def test_there_are_the_three_of_the_mockup() -> None:
    assert _files() == sorted([MISSING, WAKE, HOLIDAY]) == sorted(EXAMPLES)
    assert [_blueprint(path).name for path in (MISSING, WAKE, HOLIDAY)] == [
        "Off Duty: tell me when a must stay on device is missing",
        "Off Duty: wake a device before I need it",
        "Off Duty: holiday mode when everybody is away",
    ]


@pytest.mark.parametrize("path", _files())
def test_it_is_a_blueprint_home_assistant_accepts(path: str) -> None:
    blueprint = _blueprint(path)
    about = blueprint.metadata
    assert blueprint.domain == "automation" and blueprint.validate() is None
    # Where "Re-import blueprint" gets the newest one from.
    assert about["source_url"] == f"https://github.com/tempus2016/off-duty/blob/main/blueprints/automation/{path}"
    # The triggers it uses need the Home Assistant that Off Duty itself needs.
    assert about["homeassistant"]["min_version"] == json.loads((REPO / "hacs.json").read_text())["homeassistant"]
    assert about["description"] and about["author"] == "tempus2016"
    text = (FOLDER / path).read_text()
    # John's rule: the keys of today.
    for old in ("\ntrigger:", "\ncondition:", "\naction:", "platform:", "service:"):
        assert old not in text, old
    assert "\ntriggers:" in text and "\nactions:" in text and "\nmode:" in text


@pytest.mark.parametrize("path", _files())
def test_every_input_has_a_name_and_a_selector(path: str) -> None:
    inputs = _blueprint(path).inputs
    for key, described in inputs.items():
        assert described["name"] and len(described["selector"]) == 1, key
    assert {key for key, described in inputs.items() if "default" not in described} == MUST_CHOOSE[path]
    assert set(EXAMPLES[path]) >= MUST_CHOOSE[path]


def test_the_inputs_offer_only_the_right_things() -> None:
    missing, wake, holiday = (_blueprint(path).inputs for path in (MISSING, WAKE, HOLIDAY))
    # Only the Missing sensors, of devices that must stay on: what the two triggers take.
    assert missing["devices"]["selector"]["entity"]["filter"] == [
        {"integration": "off_duty", "domain": ["binary_sensor"], "device_class": ["problem"]}
    ]
    assert missing["devices"]["selector"]["entity"]["multiple"] is True
    assert missing["phones"]["selector"]["device"]["filter"] == [{"integration": "mobile_app"}]
    assert missing["notify_entities"]["selector"]["entity"]["filter"] == [{"domain": ["notify"]}]
    # Only Off Duty's buttons, and the wake buttons are the only ones it has.
    assert wake["wake_buttons"]["selector"]["entity"]["filter"] == [{"integration": "off_duty", "domain": ["button"]}]
    assert "trigger" in wake["when"]["selector"] and "condition" in wake["only_if"]["selector"]
    assert holiday["people"]["selector"]["entity"]["filter"] == [{"domain": ["person"]}]


def test_the_wake_buttons_are_off_dutys_only_buttons() -> None:
    """The input of the wake blueprint offers every button of Off Duty: another kind must get its own filter."""
    text = (REPO / "custom_components/off_duty/button.py").read_text()
    assert text.count("ButtonEntity):") == 1 and "class WakeButton(" in text


@pytest.mark.parametrize("path", _files())
async def test_the_automation_it_makes_is_accepted(hass: HomeAssistant, path: str) -> None:
    """With Off Duty set up, so that its triggers and actions are known."""
    await _house(hass)
    assert await async_setup_component(hass, "automation", {})
    blueprint = _blueprint(path)
    inputs = BlueprintInputs(blueprint, {"use_blueprint": {"path": path, "input": EXAMPLES[path]}})
    inputs.validate()
    made = inputs.async_substitute()
    assert "use_blueprint" not in made and "blueprint" not in made

    checked = await async_validate_config_item(hass, "made", {"alias": "Made", **made})
    assert checked is not None and checked.validation_status == "ok", checked.validation_error
    # And through the front door: what Home Assistant does with the file and the form.
    config = {"id": "made", "alias": "Made", "use_blueprint": {"path": path, "input": EXAMPLES[path]}}
    checked = await async_validate_config_item(hass, "made", config)
    assert checked.validation_status == "ok", checked.validation_error


def test_an_input_that_must_be_chosen_is_missed() -> None:
    for path in _files():
        with pytest.raises(MissingInput):
            BlueprintInputs(_blueprint(path), {"use_blueprint": {"path": path, "input": {}}}).validate()


# ---------------------------------------------------------------------- tell me when it is missing


async def _missing(hass: HomeAssistant, od: Any, freezer: FrozenDateTimeFactory) -> None:
    """The freezer's integration stops, and five minutes pass."""
    events = async_capture_events(hass, EVENT_MISSING)
    assert await hass.config_entries.async_unload(hass.config_entries.async_entries("fake_freezer")[0].entry_id)
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=6))
    await evaluate(hass, od)
    assert [e.data["missing"] for e in events] == [True] and hass.states.get(FREEZER).state == "on"


async def _found(hass: HomeAssistant, od: Any) -> None:
    assert await hass.config_entries.async_setup(hass.config_entries.async_entries("fake_freezer")[0].entry_id)
    await evaluate(hass, od)
    assert hass.states.get(FREEZER).state == "off"


def _said(calls: list) -> list[tuple[str, str]]:
    return [(call.data["title"], call.data["message"]) for call in calls]


async def test_missing_is_told_said_again_and_told_when_back(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    freezer.move_to("2026-12-01 10:00:00+00:00")
    _tv, od, ids = await _house(hass)
    shown = async_mock_service(hass, "persistent_notification", "create")
    await _automation(hass, MISSING)

    await _missing(hass, od, freezer)
    since = dt_util.as_local(od.runtime_data.devices[ids["freezer"]].unavailable_since).strftime("%H:%M")
    first = ("Freezer is missing", f"It must stay on. It is unavailable since {since}.")
    assert _said(shown) == [first]
    # One notification per device: the next one takes its place.
    assert shown[0].data["notification_id"] == f"off_duty_blueprint_{ids['freezer']}"

    # Every 4 hours, as long as it lasts.
    await _later(hass, freezer, hours=3, minutes=50)
    assert len(shown) == 1
    await _later(hass, freezer, minutes=11)
    assert _said(shown) == [first, first]
    await _later(hass, freezer, hours=4, seconds=1)
    assert _said(shown) == [first] * 3

    await _found(hass, od)
    assert _said(shown)[3:] == [("Freezer is back", f"It is back since {dt_util.now().strftime('%H:%M')}.")]
    # And that was it: the run is over.
    await _later(hass, freezer, hours=9)
    assert len(shown) == 4
    assert hass.states.get("automation.made").attributes["current"] == 0


async def test_said_once_and_not_told_when_back(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, _ids = await _house(hass)
    shown = async_mock_service(hass, "persistent_notification", "create")
    await _automation(hass, MISSING, again_hours=0, tell_back=False)

    await _missing(hass, od, freezer)
    await _later(hass, freezer, hours=30)
    assert [title for title, _ in _said(shown)] == ["Freezer is missing"]
    # The run waits for the end, so that a second outage is a second run and not a second copy.
    assert hass.states.get("automation.made").attributes["current"] == 1
    await _found(hass, od)
    assert len(shown) == 1 and hass.states.get("automation.made").attributes["current"] == 0


async def test_switched_off_is_told_in_its_own_words(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, _ids = await _house(hass)
    shown = async_mock_service(hass, "persistent_notification", "create")
    await _automation(hass, MISSING)
    events = async_capture_events(hass, EVENT_SWITCHED_OFF)

    hass.states.async_set("switch.freezer_plug", "off")
    for _ in range(40):
        freezer.tick(timedelta(seconds=15))
        await evaluate(hass, od)
        if events:
            break
    assert len(shown) == 1
    title, message = _said(shown)[0]
    assert title == "Freezer is switched off" and message.startswith("It must stay on. It is off since ")

    await _plug(hass, od, "on", "switch.freezer_plug")
    assert [title for title, _ in _said(shown)] == ["Freezer is switched off", "Freezer is back"]


async def test_a_reload_of_off_duty_does_not_end_the_run(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """Its sensor is unavailable for a moment: that is neither back nor over."""
    _tv, od, _ids = await _house(hass)
    shown = async_mock_service(hass, "persistent_notification", "create")
    await _automation(hass, MISSING)
    await _missing(hass, od, freezer)

    assert await hass.config_entries.async_reload(od.entry_id)
    await _settle()
    assert hass.states.get(FREEZER).state == "on"
    assert [title for title, _ in _said(shown)] == ["Freezer is missing"]
    await _later(hass, freezer, hours=4, seconds=1)
    assert [title for title, _ in _said(shown)] == ["Freezer is missing"] * 2

    # Somebody works on it: the sensor goes off, but the freezer is not back.
    await hass.services.async_call(
        "off_duty", "start_maintenance", {"device_id": [_ids["freezer"]], "minutes": 60}, blocking=True
    )
    await _settle()
    assert hass.states.get(FREEZER).state == "off"
    assert len(shown) == 2 and hass.states.get("automation.made").attributes["current"] == 0


async def test_another_device_is_not_told(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, _ids = await _house(hass)
    shown = async_mock_service(hass, "persistent_notification", "create")
    # The sensor of a device that is not in the list: the TV has no Missing sensor, so any other entity.
    await _automation(hass, MISSING, devices=["binary_sensor.off_duty_lounge_tv"])
    await _missing(hass, od, freezer)
    assert shown == []


async def test_phones_and_notify_entities_are_told(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, ids = await _house(hass)
    app = MockConfigEntry(domain="mobile_app", title="Sim Phone")
    app.add_to_hass(hass)
    devices = dr.async_get(hass)
    phone = devices.async_get_or_create(
        config_entry_id=app.entry_id, identifiers={("mobile_app", "1")}, name="Sim Phone"
    )
    to_phone = async_mock_service(hass, "notify", "mobile_app_sim_phone")
    to_entity = async_mock_service(hass, "notify", "send_message")
    shown = async_mock_service(hass, "persistent_notification", "create")
    await _automation(
        hass,
        MISSING,
        phones=[phone.id],
        notify_entities=["notify.sim_chat", "notify.sim_mail"],
        in_home_assistant=False,
    )

    await _missing(hass, od, freezer)
    assert _said(to_phone) == _said(to_entity) and _said(to_phone)[0][0] == "Freezer is missing"
    assert len(to_phone) == len(to_entity) == 1 and shown == []
    # The same tag: the message that it is back takes the place of the alert on the phone.
    assert to_phone[0].data["data"] == {"tag": f"off_duty_blueprint_{ids['freezer']}"}
    assert to_entity[0].data["entity_id"] == ["notify.sim_chat", "notify.sim_mail"]


# ---------------------------------------------------------------------- wake a device before I need it


async def test_a_print_is_sent_and_the_device_wakes(hass: HomeAssistant) -> None:
    _tv, od, ids = await _house(hass, plug="off")
    state = od.runtime_data.devices[ids["tv"]]
    assert state.off_duty
    turned_on = async_mock_service(hass, "homeassistant", "turn_on")
    await _automation(hass, WAKE)

    hass.states.async_set("input_button.start_print", "2026-12-01T10:00:00+00:00")
    await _settle()
    assert state.woken and not state.off_duty and state.woken_until is None
    # Nothing is turned on, and nothing is waited for, when no plug is chosen.
    assert turned_on == []


async def test_the_plug_is_turned_on_first_and_given_time(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, ids = await _house(hass, plug="off")
    state = od.runtime_data.devices[ids["tv"]]
    # A rule that is not about the plug, so that the plug alone does not bring the TV back.
    hass.states.async_set("input_boolean.asleep", "on")
    hass.config_entries.async_update_entry(
        od,
        options={
            **od.options,
            "devices": {
                **od.options["devices"],
                ids["tv"]: {"rule": "entity", "entity": "input_boolean.asleep", "state": "on"},
            },
        },
    )
    await _settle()
    await evaluate(hass, od)
    state = od.runtime_data.devices[ids["tv"]]
    assert state.off_duty
    turned_on = async_mock_service(hass, "homeassistant", "turn_on")
    await _automation(hass, WAKE, turn_on=["switch.plug"], start_seconds=45, awake_minutes=90)

    hass.states.async_set("input_button.start_print", "pressed")
    await _settle()
    assert [call.data["entity_id"] for call in turned_on] == [["switch.plug"]]
    assert state.off_duty and not state.woken
    # Pressed again while it starts: still one run.
    hass.states.async_set("input_button.start_print", "pressed again")
    await _later(hass, freezer, seconds=40)
    assert state.off_duty and len(turned_on) == 1
    await _later(hass, freezer, seconds=6)
    assert state.woken and not state.off_duty
    # Awake for 90 minutes, then the rule decides again.
    assert state.woken_until is not None
    assert timedelta(minutes=89) < state.woken_until - dt_util.utcnow() <= timedelta(minutes=90)


async def test_only_if_the_conditions_hold(hass: HomeAssistant) -> None:
    _tv, od, ids = await _house(hass, plug="off")
    state = od.runtime_data.devices[ids["tv"]]
    hass.states.async_set("input_boolean.guests", "off")
    only_if = [{"condition": "state", "entity_id": "input_boolean.guests", "state": "on"}]
    await _automation(hass, WAKE, only_if=only_if)

    hass.states.async_set("input_button.start_print", "1")
    await _settle()
    assert state.off_duty and not state.woken
    hass.states.async_set("input_boolean.guests", "on")
    hass.states.async_set("input_button.start_print", "2")
    await _settle()
    assert state.woken and not state.off_duty


# ---------------------------------------------------------------------- holiday mode when everybody is away


async def test_a_day_away_starts_the_holiday_and_the_first_one_home_ends_it(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    _tv, od, ids = await _house(hass)
    manager = od.runtime_data
    # The devices chosen last time in the panel.
    manager.remember_holiday_devices([ids["tv"]])
    for person in PEOPLE:
        hass.states.async_set(person, "home")
    await _automation(hass, HOLIDAY)

    hass.states.async_set("person.alex", "not_home")
    await _later(hass, freezer, hours=30)
    assert manager.on_holiday == []
    # Everybody is away from here. Being at work is away too, and does not start the count again.
    hass.states.async_set("person.sam", "not_home")
    await _later(hass, freezer, hours=12)
    hass.states.async_set("person.sam", "Work")
    await _later(hass, freezer, hours=11, minutes=59)
    assert manager.on_holiday == []
    await _later(hass, freezer, minutes=2)
    assert manager.on_holiday == [ids["tv"]] and manager.devices[ids["tv"]].off_duty

    hass.states.async_set("person.sam", "home")
    await _settle()
    assert manager.on_holiday == [] and not manager.devices[ids["tv"]].off_duty


async def test_the_second_one_home_ends_nothing(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """A holiday that somebody starts while one person is home is not ended by the other one coming in."""
    _tv, od, ids = await _house(hass)
    manager = od.runtime_data
    hass.states.async_set("person.alex", "home")
    hass.states.async_set("person.sam", "not_home")
    await _automation(hass, HOLIDAY)
    await manager.async_start_holiday([ids["tv"]], None)

    hass.states.async_set("person.sam", "home")
    await _settle()
    assert manager.on_holiday == [ids["tv"]]


async def test_it_can_be_left_to_end_by_hand(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    _tv, od, ids = await _house(hass)
    manager = od.runtime_data
    manager.remember_holiday_devices([ids["tv"]])
    for person in PEOPLE:
        hass.states.async_set(person, "not_home")
    await _automation(hass, HOLIDAY, away_hours=2, end_when_home=False)
    # Away already when the automation starts: the count starts with the next change, not with a holiday.
    assert manager.on_holiday == []
    hass.states.async_set("person.alex", "home")
    await _settle()
    hass.states.async_set("person.alex", "not_home")
    await _later(hass, freezer, hours=2, seconds=1)
    assert manager.on_holiday == [ids["tv"]]

    hass.states.async_set("person.alex", "home")
    await _settle()
    assert manager.on_holiday == [ids["tv"]]


async def test_people_nobody_knows_about_start_no_holiday(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
    """A person without a device tracker is unknown for ever: that is not being away."""
    _tv, od, ids = await _house(hass)
    manager = od.runtime_data
    manager.remember_holiday_devices([ids["tv"]])
    hass.states.async_set("person.alex", "home")
    hass.states.async_set("person.sam", "unknown")
    await _automation(hass, HOLIDAY, away_hours=1)

    hass.states.async_set("person.alex", "unknown")
    await _later(hass, freezer, hours=3)
    assert manager.on_holiday == []
    # One of them is known to be away: the other one is left out.
    hass.states.async_set("person.alex", "not_home")
    await _later(hass, freezer, hours=1, seconds=1)
    assert manager.on_holiday == [ids["tv"]]


# ---------------------------------------------------------------------- the documentation


def test_the_documentation_has_each_with_its_inputs_and_import_button() -> None:
    page = (REPO / "docs/blueprints.md").read_text()
    assert '{ "Blueprints" = "blueprints.md" }' in (REPO / "zensical.toml").read_text()
    assert "blueprints" in (REPO / "README.md").read_text().lower()
    for path in _files():
        blueprint = _blueprint(path)
        address = blueprint.metadata["source_url"]
        button = f"https://my.home-assistant.io/redirect/blueprint_import/?blueprint_url={quote(address, safe='')}"
        assert button in page, path
        # The heading is the name without "Off Duty: ", and the description links to it.
        heading = blueprint.name.removeprefix("Off Duty: ")
        heading = heading[0].upper() + heading[1:]
        assert f"\n## {heading}\n" in page, heading
        anchor = heading.lower().replace(" ", "-")
        assert f"https://tempus2016.github.io/off-duty/blueprints/#{anchor}" in blueprint.metadata["description"]
        for key, described in blueprint.inputs.items():
            assert f"| {described['name']} |" in page, (path, key)


async def test_a_phone_without_notifications_is_the_last_to_fail(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory
) -> None:
    """Home Assistant stops a run at an action that does not exist. The other ways were told by then."""
    _tv, od, _ids = await _house(hass)
    app = MockConfigEntry(domain="mobile_app", title="Old Phone")
    app.add_to_hass(hass)
    gone = dr.async_get(hass).async_get_or_create(
        config_entry_id=app.entry_id, identifiers={("mobile_app", "2")}, name="Old Phone"
    )
    to_entity = async_mock_service(hass, "notify", "send_message")
    shown = async_mock_service(hass, "persistent_notification", "create")
    await _automation(hass, MISSING, phones=[gone.id], notify_entities=["notify.sim_chat"])

    await _missing(hass, od, freezer)
    assert len(to_entity) == len(shown) == 1
    assert hass.states.get("automation.made").attributes["current"] == 0
