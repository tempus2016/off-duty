"""Undo: a rule that was deleted comes back as it was, with what Off Duty knew about its devices."""

from __future__ import annotations

from datetime import date, timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import issue_registry as ir
from homeassistant.helpers import label_registry as lr
from pytest_homeassistant_custom_component.common import MockConfigEntry, async_fire_time_changed

from custom_components.off_duty.const import DOMAIN, UNDO_DEVICE_GONE, UNDO_GONE, UNDO_OTHER_RULE
from custom_components.off_duty.undo import KEEP
from custom_components.off_duty.websocket import _REFUSED

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake
from .test_stay_on import SENSOR, Freezer

PANEL = (Path(__file__).parents[1] / "custom_components/off_duty/www/off-duty-panel.js").read_text()

# With keys the panel shows nowhere: they come back too.
PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug", "boot_delay": 30, "tries": 2, "from_later": {"a": [1, 2]}}
OTHER = {"rule": "plug_off", "entity": "switch.other"}


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _delete(hass: HomeAssistant, client: Any, dev: str) -> str:
    answer = await _call(client, "rule/remove", device_id=dev)
    assert answer["success"]
    await hass.async_block_till_done()
    return answer["result"]["undo"]


async def _undo(hass: HomeAssistant, client: Any, token: str) -> dict[str, Any]:
    answer = await _call(client, "undo", undo=token)
    await hass.async_block_till_done()
    return answer


def _known(od: MockConfigEntry, dev: str) -> dict[str, Any]:
    """What Off Duty knows about a device. Without when its rule last had it off duty: that is now, on every pass."""
    saved = od.runtime_data.devices[dev].saved()
    return {key: value for key, value in saved.items() if key != "used_at"} | {"used": saved.get("used_at") is not None}


def _log(od: MockConfigEntry) -> list[tuple[str, str]]:
    return [(line["name"], line["action"]) for line in od.runtime_data.log]


@pytest.fixture
async def home(hass: HomeAssistant) -> dict[str, str]:
    """Three devices, each with an integration of its own, and a plug that is off."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    hass.states.async_set("switch.other", "on")
    for key in ("lounge_tv", "patio_lights", "fountain"):
        await add_fake_entry(hass, [key])
    return {key: device_id(hass, key) for key in ("lounge_tv", "patio_lights", "fountain")}


@pytest.fixture
def cold(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Freezer:
    return Freezer(hass, freezer)


# ---------------------------------------------------------------------- the rule of a device


async def test_the_rule_and_what_was_known_come_back(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    entry = hass.config_entries.async_entries("fake_tv")[0]
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.NOT_LOADED
    client = await hass_ws_client(hass)
    # Some time goes by: what was counted is older than the delete.
    freezer.tick(timedelta(hours=3))
    async_fire_time_changed(hass)
    await hass.async_block_till_done()
    before = _known(od, tv)
    assert before["off_duty"] and before["since"] and before["used"] and before["rule_since"]

    token = await _delete(hass, client, tv)
    await evaluate(hass, od)
    assert od.options["devices"] == {}
    assert entry.state is ConfigEntryState.LOADED

    freezer.tick(timedelta(seconds=5))
    assert (await _undo(hass, client, token))["success"]
    assert od.options["devices"] == {tv: PLUG_OFF}
    # As it was, before anything is judged again.
    assert _known(od, tv) == before
    await evaluate(hass, od)
    assert entry.state is ConfigEntryState.NOT_LOADED
    assert _known(od, tv) == before
    # Not a new change: the device was off duty all along, as far as the log goes.
    assert [action for name, action in _log(od) if action == "off_duty"] == ["off_duty"]
    # And it is still there after a restart of Off Duty.
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()
    assert _known(od, tv) == before


async def test_what_was_set_by_hand_comes_back(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: OTHER})
    await od.runtime_data.async_set([tv], date(2099, 1, 2), False)
    override = dict(od.runtime_data.overrides[tv])
    client = await hass_ws_client(hass)

    token = await _delete(hass, client, tv)
    assert od.runtime_data.overrides == {}
    assert (await _undo(hass, client, token))["success"]
    assert od.runtime_data.overrides == {tv: override}
    assert od.runtime_data.devices[tv].off_duty


async def test_a_switch_rule_comes_back_as_it_stood(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: {"rule": "switch"}})
    await od.runtime_data.async_set_switch(tv, True)
    await hass.async_block_till_done()
    assert od.runtime_data.devices[tv].off_duty
    client = await hass_ws_client(hass)

    token = await _delete(hass, client, tv)
    assert (await _undo(hass, client, token))["success"]
    assert od.runtime_data.devices[tv].switch_on
    assert od.runtime_data.devices[tv].off_duty


async def test_a_trial_goes_on(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: {"rule": "plug_off", "entity": "switch.plug", "trial_until": "2099-01-01"}})
    await evaluate(hass, od)
    before = _known(od, tv)
    assert before["trial"]
    client = await hass_ws_client(hass)

    token = await _delete(hass, client, tv)
    assert (await _undo(hass, client, token))["success"]
    assert _known(od, tv) == before


async def test_work_on_a_must_stay_on_device_goes_on(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: {"rule": "must_stay_on"}})
    await od.runtime_data.async_start_maintenance([tv])
    await hass.async_block_till_done()
    before = _known(od, tv)
    assert before["maintenance"]["since"]
    client = await hass_ws_client(hass)

    token = await _delete(hass, client, tv)
    assert tv not in od.runtime_data.devices
    assert (await _undo(hass, client, token))["success"]
    after = _known(od, tv)
    assert after["maintenance"] == before["maintenance"]
    assert od.runtime_data.devices[tv].maintenance


async def test_an_open_alert_is_back_and_not_sent_again(cold: Freezer, hass_ws_client: Any) -> None:
    await cold.start()
    client = await hass_ws_client(cold.hass)
    cold.hass.states.async_set(SENSOR, "unavailable")
    await cold.wait(1)
    await cold.wait(301)
    assert cold.sent == ["Freezer is missing"]
    issues = ir.async_get(cold.hass)
    assert issues.async_get_issue(DOMAIN, f"missing_{cold.dev}")
    before = cold.od.runtime_data.devices[cold.dev].saved()

    token = await _delete(cold.hass, client, cold.dev)
    assert issues.async_get_issue(DOMAIN, f"missing_{cold.dev}") is None
    assert (await _undo(cold.hass, client, token))["success"]
    await cold.wait(30)
    state = cold.od.runtime_data.devices[cold.dev]
    assert state.missing and state.saved()["unavailable_since"] == before["unavailable_since"]
    assert issues.async_get_issue(DOMAIN, f"missing_{cold.dev}")
    assert cold.sent == ["Freezer is missing"]


async def test_a_device_falls_back_on_its_label_and_gets_its_own_rule_again(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(tv, labels={label})
    od = await add_off_duty(hass, {tv: PLUG_OFF}, groups=[{"label": label, **OTHER}])
    await evaluate(hass, od)
    before = _known(od, tv)
    assert before["off_duty"]
    client = await hass_ws_client(hass)

    token = await _delete(hass, client, tv)
    await evaluate(hass, od)
    # The rule of its label now, and that one says on duty.
    assert od.runtime_data.devices[tv].rule == OTHER
    assert not od.runtime_data.devices[tv].off_duty
    assert (await _undo(hass, client, token))["success"]
    assert _known(od, tv) == before


# ---------------------------------------------------------------------- when it is refused


async def test_refused_when_the_device_has_another_rule(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    client = await hass_ws_client(hass)
    token = await _delete(hass, client, tv)
    assert (await _call(client, "rule/set", device_id=tv, rule=OTHER))["success"]
    await hass.async_block_till_done()

    answer = await _undo(hass, client, token)
    assert answer["error"]["code"] == UNDO_OTHER_RULE
    assert answer["error"]["message"] == _REFUSED[UNDO_OTHER_RULE]
    assert od.options["devices"] == {tv: OTHER}


async def test_refused_when_the_device_is_gone(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    client = await hass_ws_client(hass)
    token = await _delete(hass, client, tv)
    dr.async_get(hass).async_remove_device(tv)
    await hass.async_block_till_done()

    answer = await _undo(hass, client, token)
    assert answer["error"]["code"] == UNDO_DEVICE_GONE
    assert od.options["devices"] == {}


async def test_gone_after_a_while(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str], freezer: FrozenDateTimeFactory
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    client = await hass_ws_client(hass)
    token = await _delete(hass, client, tv)
    freezer.tick(KEEP + timedelta(seconds=1))

    answer = await _undo(hass, client, token)
    assert answer["error"]["code"] == UNDO_GONE
    assert answer["error"]["message"] == _REFUSED[UNDO_GONE]
    assert od.options["devices"] == {}
    # Nothing is kept for longer than that.
    assert hass.data["off_duty"]["undo"] == {}


async def test_only_once_and_only_what_was_deleted(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    client = await hass_ws_client(hass)
    assert (await _undo(hass, client, "nothing"))["error"]["code"] == UNDO_GONE
    # A device without a rule: nothing to bring back.
    answer = await _call(client, "rule/remove", device_id=home["fountain"])
    assert answer["success"] and answer["result"]["undo"] is None

    token = await _delete(hass, client, tv)
    assert (await _undo(hass, client, token))["success"]
    assert (await _undo(hass, client, token))["error"]["code"] == UNDO_GONE
    assert od.options["devices"] == {tv: PLUG_OFF}


async def test_it_survives_a_reload_of_off_duty(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    await evaluate(hass, od)
    before = _known(od, tv)
    client = await hass_ws_client(hass)
    token = await _delete(hass, client, tv)
    # The delete reloaded it once. Another setting is changed meanwhile: once more.
    await hass.config_entries.async_reload(od.entry_id)
    await hass.async_block_till_done()

    assert (await _undo(hass, client, token))["success"]
    assert _known(od, tv) == before


async def test_an_undo_during_the_reload_waits_for_it(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv = home["lounge_tv"]
    od = await add_off_duty(hass, {tv: PLUG_OFF})
    client = await hass_ws_client(hass)
    # Not waited for: Off Duty is still reloading when the undo arrives.
    token = (await _call(client, "rule/remove", device_id=tv))["result"]["undo"]

    assert (await _undo(hass, client, token))["success"]
    assert od.options["devices"] == {tv: PLUG_OFF}


async def test_two_deletes_can_both_be_undone(hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]) -> None:
    tv, lights = home["lounge_tv"], home["patio_lights"]
    od = await add_off_duty(hass, {tv: PLUG_OFF, lights: OTHER})
    client = await hass_ws_client(hass)
    first = await _delete(hass, client, tv)
    second = await _delete(hass, client, lights)
    assert od.options["devices"] == {}

    assert (await _undo(hass, client, first))["success"]
    assert (await _undo(hass, client, second))["success"]
    assert od.options["devices"] == {tv: PLUG_OFF, lights: OTHER}


async def test_undo_is_for_administrators(
    hass: HomeAssistant, hass_ws_client: Any, hass_read_only_access_token: str
) -> None:
    await add_off_duty(hass, {})
    client = await hass_ws_client(hass, hass_read_only_access_token)
    assert (await _call(client, "undo", undo="x"))["error"]["code"] == "unauthorized"


# ---------------------------------------------------------------------- the rule of a label or a room


async def test_the_rule_of_a_label_comes_back_in_its_place(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    tv, lights, fountain = home.values()
    labels = lr.async_get(hass)
    seasonal, summer = labels.async_create("Seasonal").label_id, labels.async_create("Summer").label_id
    for dev in (tv, lights):
        dr.async_get(hass).async_update_device(dev, labels={seasonal})
    dr.async_get(hass).async_update_device(fountain, labels={summer})
    groups = [
        {"label": seasonal, "rule": "plug_off", "entity": "switch.plug", "from_later": 1},
        {"label": summer, **OTHER},
    ]
    od = await add_off_duty(hass, {}, groups=groups)
    await evaluate(hass, od)
    before = {dev: _known(od, dev) for dev in (tv, lights)}
    assert all(saved["off_duty"] for saved in before.values())
    client = await hass_ws_client(hass)

    answer = await _call(client, "group/remove", label=seasonal)
    await hass.async_block_till_done()
    await evaluate(hass, od)
    assert od.options["groups"] == groups[1:]
    assert set(od.runtime_data.devices) == {fountain}
    # One of its devices gets a rule of its own meanwhile: that one stays.
    assert (await _call(client, "rule/set", device_id=lights, rule=OTHER))["success"]
    await hass.async_block_till_done()
    await evaluate(hass, od)

    assert (await _undo(hass, client, answer["result"]["undo"]))["success"]
    assert od.options["groups"] == groups
    assert od.options["devices"] == {lights: OTHER}
    assert _known(od, tv) == before[tv]
    assert od.runtime_data.devices[lights].rule == OTHER
    assert not od.runtime_data.devices[lights].off_duty


async def test_the_last_rule_of_a_label_comes_back(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    label = lr.async_get(hass).async_create("Seasonal").label_id
    groups = [{"label": label, **OTHER}]
    od = await add_off_duty(hass, {}, groups=groups)
    client = await hass_ws_client(hass)
    answer = await _call(client, "group/remove", label=label)
    await hass.async_block_till_done()
    assert "groups" not in od.options

    assert (await _undo(hass, client, answer["result"]["undo"]))["success"]
    assert od.options["groups"] == groups


async def test_refused_when_the_label_has_another_rule(
    hass: HomeAssistant, hass_ws_client: Any, home: dict[str, str]
) -> None:
    label = lr.async_get(hass).async_create("Seasonal").label_id
    od = await add_off_duty(hass, {}, groups=[{"label": label, **OTHER}])
    client = await hass_ws_client(hass)
    answer = await _call(client, "group/remove", label=label)
    await hass.async_block_till_done()
    new = {"rule": "sun_down"}
    assert (await _call(client, "group/set", label=label, rule=new))["success"]
    await hass.async_block_till_done()

    refused = await _undo(hass, client, answer["result"]["undo"])
    assert refused["error"]["code"] == UNDO_OTHER_RULE
    assert od.options["groups"] == [{"label": label, **new}]
    # A label without a rule: nothing to bring back.
    answer = await _call(client, "group/remove", area="nowhere")
    assert answer["success"] and answer["result"]["undo"] is None


# ---------------------------------------------------------------------- the panel


def test_the_panel_knows_why_an_undo_is_refused() -> None:
    for key in (UNDO_GONE, UNDO_OTHER_RULE, UNDO_DEVICE_GONE):
        assert f'N("{_REFUSED[key]}")' in PANEL
