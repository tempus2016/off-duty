"""Several states in one entity condition: off duty while an entity is in any of them."""

from __future__ import annotations

from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.data_entry_flow import FlowResultType

from custom_components.off_duty.access import for_reader
from custom_components.off_duty.diagnostics import Aliases, redacted_rule
from custom_components.off_duty.names import why
from custom_components.off_duty.past import Deadline, replay
from custom_components.off_duty.planned import describe
from custom_components.off_duty.rules import PowerTrack, rule_says_off, state_among, states_of

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

NOW = datetime(2026, 12, 28, 12, 0, tzinfo=UTC)
RECEIVER = "media_player.receiver"
ONE = {"rule": "entity", "entity": RECEIVER, "state": "off"}
SEVERAL = {"rule": "entity", "entity": RECEIVER, "states": ["off", "Standby", "idle"]}
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


def _says(rule: dict, state: str | None) -> tuple[bool, str]:
    return rule_says_off(
        rule, entity_state=state, sun_state=None, switch_on=False, local=NOW, now=NOW, track=PowerTrack()
    )


def test_any_of_them_will_do_and_the_reason_names_the_one() -> None:
    assert states_of(ONE) == ["off"]
    assert states_of(SEVERAL) == ["off", "Standby", "idle"]
    assert _says(SEVERAL, "off") == (True, f"{RECEIVER} is off")
    assert _says(SEVERAL, "STANDBY") == (True, f"{RECEIVER} is Standby")
    assert _says(SEVERAL, "idle") == (True, f"{RECEIVER} is idle")
    for state in ("on", "stand", "", "unavailable", None):
        assert _says(SEVERAL, state) == (False, ""), state
    assert state_among(ONE, "OFF") == "off"


def test_the_words_of_the_calendar() -> None:
    assert describe(SEVERAL, {}) == f"Off duty {RECEIVER} is off, Standby or idle."
    assert describe({**SEVERAL, "states": ["off", "idle"]}, {}) == f"Off duty {RECEIVER} is off or idle."
    assert describe(ONE, {}) == f"Off duty {RECEIVER} is off."


def test_the_past_is_judged_the_same_way() -> None:
    begin = NOW - timedelta(hours=5)
    points = [
        (begin.timestamp() + 3600 * hour, state)
        for hour, state in enumerate(["on", "standby", "idle", "unavailable", "on"])
    ]
    found = replay(SEVERAL, points, begin, NOW, Deadline(5))
    # From standby to idle is no change, and unavailable keeps the last answer.
    assert [(round((at - begin.timestamp()) / 3600), off) for at, off in found if off is not None] == [
        (0, False),
        (1, True),
        (4, False),
    ]


async def test_from_one_state_to_the_next(hass: HomeAssistant) -> None:
    install_fake(hass)
    hass.states.async_set(RECEIVER, "on")
    entry = await add_fake_entry(hass, ["speakers"])
    dev = device_id(hass, "speakers")
    od = await add_off_duty(hass, {dev: {**SEVERAL, "boot_delay": 0}})
    await evaluate(hass, od)
    state = od.runtime_data.devices[dev]
    assert not state.off_duty

    hass.states.async_set(RECEIVER, "standby")
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.NOT_LOADED
    since, lines = state.since, len(od.runtime_data.log)

    # Another one of them: still the same period off duty, with the reason of now.
    hass.states.async_set(RECEIVER, "idle")
    await evaluate(hass, od)
    assert state.off_duty and state.since == since and len(od.runtime_data.log) == lines
    assert state.reason == f"{RECEIVER} is idle"

    # Without a state the last answer stands.
    hass.states.async_set(RECEIVER, "unavailable")
    await evaluate(hass, od)
    assert state.off_duty and state.reason == f"{RECEIVER} is idle"

    hass.states.async_set(RECEIVER, "playing")
    await evaluate(hass, od)
    await evaluate(hass, od)
    assert not state.off_duty and entry.state is ConfigEntryState.LOADED


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def test_saving(hass: HomeAssistant, hass_ws_client: Any) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["speakers"])
    dev = device_id(hass, "speakers")
    od = await add_off_duty(hass, {dev: PLUG_OFF})
    client = await hass_ws_client(hass)

    async def error(rule: dict) -> str | None:
        answer = await _call(client, "rule/set", device_id=dev, rule=rule)
        await hass.async_block_till_done()
        return None if answer["success"] else answer["error"]["code"]

    bare = {"rule": "entity", "entity": RECEIVER}
    for wrong in (
        bare,
        {**ONE, "states": ["idle", "standby"]},
        {**bare, "states": []},
        # One state has one way to be written down.
        {**bare, "states": ["off"]},
        {**bare, "states": "off"},
        {**bare, "states": ["off", "OFF "]},
        {**bare, "states": ["off", "Unavailable"]},
        {**bare, "states": ["off", " "]},
        {**bare, "states": ["off", None]},
        {**bare, "states": ["off", ["idle"]]},
        {**bare, "states": [str(n) for n in range(11)]},
        {**bare, "states": ["off"] * 300_000},
        {**PLUG_OFF, "states": ["off", "idle"]},
        # Nor as the second condition, or in a group.
        {**PLUG_OFF, "join": "or", "second": bare},
        {"rule": "combined", "join": "or", "conditions": [PLUG_OFF, {"join": "and", "conditions": [PLUG_OFF, bare]}]},
    ):
        assert await error(wrong) == "invalid_format"
    assert od.options["devices"][dev] == PLUG_OFF

    assert await error({**bare, "states": [str(n) for n in range(10)]}) is None
    assert await error({**bare, "states": [" off", "Standby "]}) is None
    assert od.options["devices"][dev] == {**bare, "states": ["off", "Standby"]}
    assert await error({**PLUG_OFF, "join": "and", "second": SEVERAL}) is None
    assert od.options["devices"][dev]["second"] == SEVERAL
    assert await error(ONE) is None
    assert od.options["devices"][dev] == ONE


async def test_the_rule_of_a_label_checks_them_too(hass: HomeAssistant, hass_ws_client: Any) -> None:
    from homeassistant.helpers import label_registry as lr

    await add_off_duty(hass, {})
    label = lr.async_get(hass).async_create("Sim Seasonal").label_id
    client = await hass_ws_client(hass)
    twice = await _call(client, "group/set", label=label, rule={**SEVERAL, "states": ["off", "Off"]})
    assert twice["error"]["code"] == "invalid_format"
    assert (await _call(client, "group/set", label=label, rule=SEVERAL))["success"]


@pytest.mark.parametrize(
    ("typed", "saved"),
    [
        (["off"], {"state": "off"}),
        (["off", " standby ", "idle"], {"states": ["off", "standby", "idle"]}),
        (["off", "Off"], {"state": "off"}),
    ],
)
async def test_the_options_flow(hass: HomeAssistant, typed: list[str], saved: dict) -> None:
    install_fake(hass)
    await add_fake_entry(hass, ["speakers"])
    dev = device_id(hass, "speakers")
    od = await add_off_duty(hass, {})
    options = hass.config_entries.options
    flow = await options.async_init(od.entry_id)
    flow = await options.async_configure(flow["flow_id"], {"next_step_id": "add_device"})
    flow = await options.async_configure(flow["flow_id"], {"device": dev, "rule": "entity"})
    for wrong, key in (
        ([], "state"),
        (["off", ""], "state"),
        (["off", "Unknown"], "state"),
        ([str(n) for n in range(11)], "states_too_many"),
    ):
        flow = await options.async_configure(flow["flow_id"], {"entity": RECEIVER, "state": wrong})
        assert flow["errors"] == {"state": key}
    result = await options.async_configure(flow["flow_id"], {"entity": RECEIVER, "state": typed})
    assert result["type"] is FlowResultType.CREATE_ENTRY
    assert od.options["devices"][dev] == {"rule": "entity", "entity": RECEIVER, **saved}


async def test_the_reason_for_the_name_of_an_integration(hass: HomeAssistant) -> None:
    await add_off_duty(hass, {})
    assert await why(hass, [ONE], None) == f"{RECEIVER}: off"
    hass.states.async_set(RECEIVER, "standby", {"friendly_name": "Receiver"})
    assert await why(hass, [SEVERAL], None) == "Receiver: Standby"
    # The last answer stands, and nobody knows any more which one it was.
    hass.states.async_set(RECEIVER, "unavailable", {"friendly_name": "Receiver"})
    assert await why(hass, [SEVERAL], None) == "Receiver: off / Standby / idle"


async def test_who_sees_them(hass: HomeAssistant) -> None:
    shown = redacted_rule({**SEVERAL, "states": ["off", "Grandma", "Grandpa"]}, Aliases(hass))
    assert shown["states"] == ["off", "state_1", "state_2"]
    assert redacted_rule({**SEVERAL, "states": "Grandma"}, Aliases(hass))["states"] is None
    device = {"id": "a", "rule": SEVERAL}
    assert for_reader({"devices": [device]})["devices"][0]["rule"] == SEVERAL
