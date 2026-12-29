"""The reminder to run a device that suffers from standing still (`exercise_reminder`), beside the one to charge it."""

from __future__ import annotations

import json
from datetime import timedelta
from pathlib import Path
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.models import User
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import MATCH_ALL
from homeassistant.core import HomeAssistant
from homeassistant.util import dt as dt_util

from custom_components.off_duty import access
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.buttons import EVENT
from custom_components.off_duty.const import MAX_EXERCISE_TEXT_LENGTH
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.manager import DeviceState
from custom_components.off_duty.rules import conditions, without_texts
from custom_components.off_duty.websocket import GROUP_RULE_SCHEMA, RULE_SCHEMA, _copied_rule

from .conftest import FAKE
from .test_charge import DAY, HOUR, PHONE, PLUG, SECOND, START, House
from .test_is_not import _version
from .test_readers import _connect
from .test_transfer import _file

PLAIN = {"rule": "plug_off", "entity": PLUG}
TODO = "MARKERTODO print a page"
RUN = {**PLAIN, "exercise_reminder": 45, "exercise_text": TODO}
BOTH = {**RUN, "charge_reminder": 45}
WWW = Path(access.__file__).parent / "www"


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    return House(hass, freezer)


def lines(house: House) -> list[tuple[str, str]]:
    return [(x["action"], x["reason"]) for x in house.manager.log if x["action"].startswith(("charge", "exercise"))]


async def ask(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# --------------------------------------------------------------------- the reminder


async def test_it_reminds_and_turns_nothing_on(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start(RUN)
    await house.switch(False)
    await house.pass_time(44 * DAY)
    assert house.told() == []
    calls: list[str] = []
    hass.bus.async_listen("call_service", lambda event: calls.append(event.data["domain"]))
    await house.pass_time(2 * DAY)
    assert house.told() == [("Time to run Robot Mower", "Robot Mower: off duty for 45 days.")]
    assert set(calls) == {"notify"} and hass.states.get(PLUG).state == "off"
    assert house.state.off_duty and hass.config_entries.async_entries(FAKE)[0].state is ConfigEntryState.NOT_LOADED
    (seen,) = house.manager.snapshot()["devices"]
    assert seen["exercise"] == {"days": 46, "due": True} and seen["charge"] is None

    client = await _connect(hass, hass_ws_client, hass_admin_user)
    # The other reminder is not the one that is due, and one nobody knows is refused.
    assert (await ask(client, "charged", device_id=house.ids[0]))["success"]
    assert house.state.exercise.due
    refused = await ask(client, "charged", device_id=house.ids[0], reminder="off")
    assert refused["error"]["code"] == "invalid_format"
    assert (await ask(client, "charged", device_id=house.ids[0], reminder="exercise"))["success"]
    await hass.async_block_till_done()
    assert not house.state.exercise.due and house.state.exercise.days == 0
    assert lines(house) == [("exercise_due", "Off duty for 45 days"), ("exercise_over", "Somebody ran it")]
    assert house.sent[-1][1] == {"message": "clear_notification", "data": {"tag": "off_duty_charge"}}
    house.sent.clear()
    await house.pass_time(46 * DAY)
    assert len(house.told()) == 1


async def test_done_on_the_phone(house: House, hass: HomeAssistant) -> None:
    await house.start(RUN, notify=[PHONE, SECOND])
    await house.switch(False)
    await house.pass_time(46 * DAY)
    (button,) = house.sent[0][1]["data"]["actions"]
    assert button["title"] == "Done" and button["authenticationRequired"]
    await house.pass_time(6 * DAY)
    options = dict(house.od.options)
    hass.bus.async_fire(EVENT, {"action": button["action"]})
    await hass.async_block_till_done()
    assert not house.state.exercise.due and house.od.options == options


# --------------------------------------------------------------------- both


async def test_both_on_one_day_are_one_message(house: House) -> None:
    await house.start(BOTH, names=("robot_mower", "bike"))
    await house.switch(False)
    await house.pass_time(46 * DAY)
    ((_, sent),) = house.sent
    assert sent["title"] == "4 reminders" and "actions" not in sent["data"]
    assert sent["message"].splitlines()[:2] == [
        "Robot Mower · Charge its battery · Off duty for 45 days",
        "Robot Mower · Time to run it · Off duty for 45 days",
    ]


async def test_several_to_run(house: House) -> None:
    await house.start(RUN, names=("robot_mower", "bike"))
    await house.switch(False)
    await house.pass_time(46 * DAY)
    assert house.told() == [
        ("Time to run 2 devices", "Robot Mower: off duty for 45 days.\nBike: off duty for 45 days."),
    ]


async def test_each_is_done_for_itself(house: House) -> None:
    await house.start(BOTH)
    await house.switch(False)
    await house.pass_time(46 * DAY)
    house.sent.clear()
    assert house.manager.async_charged(house.ids[0], "exercise")
    await house.hass.async_block_till_done()
    # The message stays for the other one.
    assert house.sent == [] and house.state.charge.due and house.state.charge.days == 46
    assert not house.manager.async_charged(house.ids[0], "exercise")
    assert house.manager.async_charged(house.ids[0])
    await house.hass.async_block_till_done()
    assert len(house.sent) == 1 and house.state.charge.days == 0


async def test_a_day_on_duty_ends_both(house: House) -> None:
    await house.start(BOTH)
    await house.switch(False)
    await house.pass_time(46 * DAY)
    house.sent.clear()
    await house.switch(True)
    await house.pass_time(25 * HOUR, HOUR)
    assert not house.state.charge.due and not house.state.exercise.due
    assert [action for action, _ in lines(house)].count("exercise_over") == 1
    assert [sent["message"] for _, sent in house.sent] == ["clear_notification"]


async def test_other_days_for_each(house: House) -> None:
    await house.start({**BOTH, "exercise_reminder": 7, "charge_reminder": 30})
    await house.switch(False)
    titles = []
    for _ in range(31):
        await house.pass_time(DAY)
        titles += [title for title, _ in house.told()]
        house.manager.async_charged(house.ids[0], "exercise")
        await house.hass.async_block_till_done()
        house.sent.clear()
    assert titles[-1] == "Charge the battery of Robot Mower" and titles.count("Time to run Robot Mower") == 4


async def test_not_asked_about_in_the_week_of_it(house: House) -> None:
    """ "Do you still have it?" comes at another time than a reminder, and Done is an answer to it."""
    await house.start({**RUN, "exercise_reminder": 90})
    await house.switch(False)
    told, shown = [], []
    for passed in range(1, 290):
        await house.pass_time(DAY)
        if house.told():
            told.append(passed)
        if house.manager.snapshot()["devices"][0]["forgotten"]:
            shown.append(passed)
    assert shown and len(told) == 3 and all(abs(day - other) >= 7 for day in shown for other in told)
    house.manager.async_charged(house.ids[0], "exercise")
    await house.pass_time(60 * DAY)
    assert not house.manager.snapshot()["devices"][0]["forgotten"]


# --------------------------------------------------------------------- what it survives


async def test_a_reload_a_restart_and_a_store_from_before(house: House) -> None:
    await house.start(BOTH)
    await house.switch(False)
    await house.pass_time(40 * DAY)
    await house.reload()
    assert house.state.exercise.days == house.state.charge.days == 40
    saved = json.loads(json.dumps(house.state.saved()))
    # From before there was this reminder: it counts from when the device went off duty, and the other goes on.
    del saved["exercise"]
    state = DeviceState(house.ids[0], "Robot Mower", BOTH)
    state.restore(saved, reloading=False)
    house.freezer.tick(2 * DAY)
    house.manager._count_reminders(state, dt_util.utcnow())
    assert state.charge.days == 42 and state.exercise.days == 42


async def test_undo_brings_the_count_and_the_text_back(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start(RUN)
    await house.switch(False)
    await house.pass_time(40 * DAY)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    undo = (await ask(client, "rule/remove", device_id=house.ids[0]))["result"]["undo"]
    await hass.async_block_till_done()
    assert (await ask(client, "undo", undo=undo))["success"]
    await hass.async_block_till_done()
    await house.look()
    assert house.state.exercise.days == 40 and house.state.rule == RUN


# --------------------------------------------------------------------- the rule


@pytest.mark.parametrize("days", [6, 366, 0, "x", None])
def test_from_a_week_to_a_year(days: Any) -> None:
    with pytest.raises(Exception, match="exercise_reminder"):
        RULE_SCHEMA({**RUN, "exercise_reminder": days})


def test_what_a_rule_may_say() -> None:
    assert RULE_SCHEMA({**RUN, "exercise_text": f" {TODO}\n"}) == RUN
    assert GROUP_RULE_SCHEMA(RUN) == RUN
    bare = {**PLAIN, "exercise_reminder": 45}
    assert RULE_SCHEMA({**RUN, "exercise_text": " "}) == bare
    # What to do says nothing without when.
    for schema in (RULE_SCHEMA, GROUP_RULE_SCHEMA):
        assert schema({**PLAIN, "exercise_text": TODO}) == PLAIN
    longest = "ż" * MAX_EXERCISE_TEXT_LENGTH
    assert RULE_SCHEMA({**bare, "exercise_text": longest})["exercise_text"] == longest
    for wrong in (longest + "x", 5, None):
        with pytest.raises(Exception, match="exercise_text"):
            RULE_SCHEMA({**bare, "exercise_text": wrong})
    assert f"const MAX_EXERCISE_TEXT = {MAX_EXERCISE_TEXT_LENGTH};" in (WWW / "off-duty-panel.js").read_text()
    for key, value in (("exercise_reminder", 45), ("exercise_text", TODO)):
        with pytest.raises(Exception, match=key):
            RULE_SCHEMA({"rule": "must_stay_on", key: value})
    # Beside the conditions, never in one.
    winter = {"rule": "dates", "start": "11-01", "end": "03-31"}
    for rule in ({**PLAIN, "join": "or", "second": winter}, {"rule": "unless", "condition": PLAIN, "unless": [winter]}):
        written = RULE_SCHEMA({**rule, "exercise_reminder": 45, "exercise_text": TODO})
        assert written == {**rule, "exercise_reminder": 45, "exercise_text": TODO}
        assert conditions(written) == conditions(rule)
    assert without_texts(RUN) == bare


def test_a_copy_leaves_it_out_and_keeps_its_own() -> None:
    assert _copied_rule(RUN, {}) == PLAIN
    own = {"exercise_reminder": 30, "exercise_text": "Theirs"}
    assert _copied_rule(RUN, {"rule": "manual", **own}) == {**PLAIN, **own}


async def test_a_file_has_it_as_it_has_the_note(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start(RUN)
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    file = (await ask(client, "export"))["result"]
    assert file["rules"][0]["rule"] == RUN
    device = {"id": house.ids[0], "name": "Robot Mower", "integration": FAKE}
    other = {**RUN, "exercise_text": "Something else"}
    (found,) = (await ask(client, "import/check", text=json.dumps(_file([(device, other)]))))["result"]["items"]
    assert not found.get("acts") and found["rule"] == other


async def test_the_options_flow_keeps_and_empties_it(house: House, hass: HomeAssistant) -> None:
    await house.start(RUN)
    configure = hass.config_entries.options.async_configure

    async def fill(**fields: Any) -> tuple[Any, Any]:
        flow = await hass.config_entries.options.async_init(house.od.entry_id)
        for step in ({"next_step_id": "add_device"}, {"device": house.ids[0], "rule": "plug_off"}):
            flow = await configure(flow["flow_id"], step)
        shown = {str(k): (k.description or {}).get("suggested_value") for k in flow["data_schema"].schema}
        done = await configure(flow["flow_id"], {"entity": PLUG, **fields})
        await hass.async_block_till_done()
        return (shown["exercise_reminder"], shown["exercise_text"]), done.get("errors")

    saved = lambda: house.od.options["devices"][house.ids[0]]  # noqa: E731
    assert await fill(exercise_reminder=30, exercise_text=" Run it dry ") == ((45, TODO), None)
    assert saved() == {**PLAIN, "exercise_reminder": 30, "exercise_text": "Run it dry"}
    assert (await fill(exercise_reminder=30, exercise_text="x" * 101))[1] == {"exercise_text": "text_long"}
    # A text without the days is not kept, as in the panel.
    assert (await fill(exercise_text="Run it dry"))[0] == (30, "Run it dry")
    assert saved() == PLAIN


async def test_writing_what_to_do_does_not_end_a_wake(
    house: House, hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    await house.start(RUN)
    await house.switch(False)
    await house.do("wake", device_id=[house.ids[0]])
    client = await _connect(hass, hass_ws_client, hass_admin_user)
    rule = {**RUN, "exercise_text": "Something else"}
    assert (await ask(client, "rule/set", device_id=house.ids[0], rule=rule))["success"]
    await hass.async_block_till_done()
    await house.look()
    assert house.state.woken and not house.state.off_duty


# --------------------------------------------------------------------- private


async def test_what_to_do_is_for_administrators_who_look(
    house: House, hass: HomeAssistant, caplog: pytest.LogCaptureFixture
) -> None:
    """While the reminder is due, and done: what everybody else gets does not say it."""
    caplog.set_level("DEBUG", "custom_components.off_duty")
    heard: list[str] = []
    hass.bus.async_listen(MATCH_ALL, lambda event: heard.append(f"{event.event_type} {event.data}"))
    await house.start(BOTH, notify=[PHONE, "notify.persistent_notification"], show_reason=True)
    await house.switch(False)
    await house.pass_time(46 * DAY)
    snapshot = house.manager.snapshot()
    assert TODO in json.dumps(snapshot, default=str)
    (reader,) = for_reader(snapshot)["devices"]
    assert reader["exercise"] == {"days": 46, "due": True}
    assert not {"exercise_reminder", "exercise_text"} & set(reader["rule"])
    diagnostics = await async_get_config_entry_diagnostics(hass, house.od)
    said = {
        "reader": for_reader(snapshot),
        "log": house.manager.log,
        "log of a reader": log_for_reader(house.manager.log),
        "diagnostics": diagnostics,
        "messages": house.sent,
        "states": [state.as_dict() for state in hass.states.async_all()],
        "events": heard,
        "titles": [entry.title for entry in hass.config_entries.async_entries()],
        "home assistant log": [r.getMessage() for r in caplog.records if "off_duty" in r.name],
    }
    house.manager.async_charged(house.ids[0], "exercise")
    await hass.async_block_till_done()
    assert house.sent and heard and "exercise_text" in json.dumps(diagnostics, default=str)
    for where, what in said.items():
        assert "marker" not in str(what).casefold(), where


async def test_a_reader_sees_none_that_is_not_due(house: House) -> None:
    await house.start(RUN)
    await house.switch(False)
    await house.pass_time(timedelta(days=3))
    assert for_reader(house.manager.snapshot())["devices"][0]["exercise"] is None


def test_an_older_version_reads_the_same_rule(tmp_path: Path) -> None:
    """1.0.1 takes the keys for a part of the condition, and goes by the plug as before."""
    old = _version("v1.0.1", tmp_path)
    for plug, off in (("on", False), ("off", True)):
        for rule in (BOTH, {**BOTH, "join": "and", "second": PLAIN}):
            said = [
                old.rule_says_off(
                    condition,
                    entity_state=plug,
                    sun_state=None,
                    switch_on=False,
                    local=START,
                    now=START,
                    track=old.PowerTrack(),
                )
                for condition in old.conditions(rule)
            ]
            assert old.combine(rule, said)[0] is off
