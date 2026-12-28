"""The outages of a must-stay-on device, and what somebody wrote about them (diary.py). The notes are private."""

from __future__ import annotations

import json
from datetime import UTC, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_USER
from homeassistant.const import MATCH_ALL
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.helpers import issue_registry as ir

from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.diary import MAX_NOTE, MAX_OUTAGES, Diary, beside_log, merged
from custom_components.off_duty.undo import remember_device

from .conftest import evaluate
from .test_seen import MUST, PLUG, House

# Nothing else in a test house is called this.
NOTE = "Quillonzz: the garage fuse"
AT = datetime(2026, 11, 3, 14, 0, tzinfo=UTC)
MINUTE = timedelta(minutes=1)
WITH_PLUG = {**MUST, "entity": PLUG}


def filled(count: int, notes: tuple[int, ...] = ()) -> Diary:
    """Outages of a minute, one an hour. `notes`: which of them have a note."""
    diary = Diary()
    for index in range(count):
        start = AT + index * 60 * MINUTE
        diary.look(start, "missing", start, True)
        if index in notes:
            diary.write(start.isoformat(), f"note {index}")
        diary.look(start + MINUTE, None, None, False)
    return diary


@pytest.fixture
def house(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> House:
    freezer.move_to(AT)
    return House(hass, freezer)


async def gone(house: House, key: str = "freezer", minutes: float = 5) -> None:
    await house.set(f"sensor.{key}", "unavailable", minutes)


async def back(house: House, key: str = "freezer") -> None:
    await house.set(f"sensor.{key}", "4")


def diary(house: House, key: str = "freezer") -> Diary:
    return house.state(key).diary


async def call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# --------------------------------------------------------------------- what is kept


def test_the_oldest_without_a_note_goes_first() -> None:
    kept = filled(MAX_OUTAGES + 10, (0, 5))
    assert len(kept.outages) == MAX_OUTAGES and kept.notes == 2
    assert [one.note for one in kept.outages[:3]] == ["note 0", "note 5", ""]
    assert kept.outages[2].start == AT + 12 * 60 * MINUTE


def test_with_a_note_on_each_the_oldest_goes_and_never_the_one_that_goes_on() -> None:
    kept = filled(MAX_OUTAGES, tuple(range(MAX_OUTAGES)))
    start = AT + timedelta(days=30)
    kept.look(start, "missing", start, True)
    assert len(kept.outages) == MAX_OUTAGES and kept.now and kept.now.start == start
    assert kept.outages[0].note == "note 1"


def test_a_clock_that_went_back_makes_no_two_of_the_same() -> None:
    kept = filled(1)
    for _ in range(2):
        kept.look(AT - 60 * MINUTE, "missing", AT - 90 * MINUTE, True)
        kept.look(AT - 59 * MINUTE, None, None, False)
    assert len({one.key for one in kept.outages}) == 3
    assert all(one.end and one.end >= one.start for one in kept.outages)
    assert len(Diary.restored(kept.saved()).outages) == 3


@pytest.mark.parametrize(
    "saved",
    [None, "x", {}, [None, 5, {}], [{"start": "soon", "kind": "missing"}], [{"start": AT.isoformat(), "kind": "x"}]],
)
def test_a_store_that_is_not_right_is_an_empty_diary(saved: Any) -> None:
    assert Diary.restored(saved).outages == []


def test_what_is_stored_comes_back() -> None:
    kept = filled(3, (1,))
    kept.look(AT + timedelta(days=1), "switched_off", AT + timedelta(days=1), True)
    assert Diary.restored(json.loads(json.dumps(kept.saved()))) == kept
    # Only the last one can go on, and a text is never longer than somebody can write.
    raw = [{"start": (AT + n * MINUTE).isoformat(), "kind": "missing", "note": "x" * 900} for n in range(2)]
    first, last = Diary.restored(raw).outages
    assert first.lost and last.goes_on and len(last.note) == MAX_NOTE


# --------------------------------------------------------------------- following a device


async def test_an_outage_begins_with_its_alert_and_ends_when_the_device_is_back(house: House) -> None:
    await house.start({"freezer": MUST})
    await gone(house, minutes=4)
    assert diary(house).outages == []
    await house.wait(1)
    current = diary(house).now
    assert current and (current.start, current.kind) == (AT, "missing")
    await house.wait(30)
    await back(house)
    assert diary(house).now is None and current.end == AT + 35 * MINUTE
    # One that nobody was told about is not in it.
    await gone(house, minutes=3)
    await back(house)
    assert len(diary(house).outages) == 1


async def test_a_switch_that_is_off_and_then_the_device_is_one_outage(house: House) -> None:
    house.hass.states.async_set(PLUG, "on")
    await house.start({"freezer": WITH_PLUG})
    await house.set(PLUG, "off", 5)
    current = diary(house).now
    assert current and (current.start, current.kind) == (AT, "switched_off")
    await house.set("sensor.freezer", "unavailable")
    await house.set(PLUG, "on")
    # Its plug is on again, and the device is not there yet: the same outage, with another alert after a while.
    assert not house.state("freezer").switched_off and diary(house).now is current
    await house.wait(5)
    assert house.state("freezer").missing and diary(house).now is current and current.kind == "missing"
    await back(house)
    assert len(diary(house).outages) == 1 and current.end == AT + 10 * MINUTE


async def test_work_on_the_device_does_not_end_its_outage(house: House) -> None:
    await house.start({"freezer": MUST})
    await gone(house)
    current = diary(house).now
    await house.manager.async_start_maintenance([house.ids["freezer"]])
    await house.wait(20)
    assert not house.state("freezer").missing and diary(house).now is current
    await house.manager.async_end_maintenance([house.ids["freezer"]])
    await house.wait(5)
    assert house.state("freezer").missing and diary(house).now is current
    await house.manager.async_start_maintenance([house.ids["freezer"]])
    await back(house)
    assert current.end == AT + 30 * MINUTE and len(diary(house).outages) == 1


async def test_it_goes_on_through_a_reload_and_a_restart(house: House, hass_storage: dict[str, Any]) -> None:
    await house.start({"freezer": MUST})
    await gone(house)
    assert house.manager.write_outage(house.ids["freezer"], AT.isoformat(), NOTE)
    assert await house.hass.config_entries.async_reload(house.od.entry_id)
    await house.wait()
    assert (diary(house).now.start, diary(house).now.note) == (AT, NOTE)
    # A restart: everything is unavailable at first, and nothing is said until Home Assistant has started.
    house.hass.set_state(CoreState.starting)
    assert await house.hass.config_entries.async_reload(house.od.entry_id)
    await house.wait()
    assert diary(house).now.note == NOTE
    house.hass.set_state(CoreState.running)
    assert await house.hass.config_entries.async_reload(house.od.entry_id)
    await back(house)
    assert [(one.note, one.goes_on) for one in diary(house).outages] == [(NOTE, False)]


# --------------------------------------------------------------------- writing


async def test_writing_changing_and_taking_away(house: House, hass_ws_client: Any, monkeypatch: Any) -> None:
    await house.start({"freezer": MUST})
    await gone(house)
    client = await hass_ws_client(house.hass)
    dev, start = house.ids["freezer"], AT.isoformat()
    saves: list[int] = []
    real = house.manager._save
    monkeypatch.setattr(house.manager, "_save", lambda: (saves.append(1), real()))
    assert (await call(client, "diary/note", device_id=dev, outage=start, note=f"  {NOTE}\n"))["success"]
    assert len(saves) == 1
    # The same again writes nothing.
    assert (await call(client, "diary/note", device_id=dev, outage=start, note=NOTE))["success"]
    assert len(saves) == 1
    assert (await call(client, "diary", device_id=dev))["result"] == [
        {"start": start, "kind": "missing", "end": None, "lost": False, "note": NOTE}
    ]
    assert house.manager._device_snapshot(house.state("freezer"))["diary"] == {
        "count": 1,
        "now": {"start": start, "note": NOTE},
        "last": None,
    }
    # Over: the overview has nothing to say. Missing again: the last note is there.
    await back(house)
    assert house.manager._device_snapshot(house.state("freezer"))["diary"] == {"count": 1, "now": None, "last": None}
    await gone(house)
    shown = house.manager._device_snapshot(house.state("freezer"))["diary"]
    assert shown["last"] == {"start": start, "note": NOTE} and shown["now"]["note"] == ""
    assert (await call(client, "diary/note", device_id=dev, outage=start, note=""))["success"]
    assert diary(house).notes == 0


async def test_what_is_refused(house: House, hass_ws_client: Any, caplog: pytest.LogCaptureFixture) -> None:
    await house.start({"freezer": MUST})
    await gone(house)
    client = await hass_ws_client(house.hass)
    dev, start = house.ids["freezer"], AT.isoformat()
    for note in (NOTE + "x" * MAX_NOTE, 5, None, [NOTE]):
        said = await call(client, "diary/note", device_id=dev, outage=start, note=note)
        assert said["error"]["code"] == "invalid_format"
    for device, outage in ((dev, "2020-01-01T00:00:00+00:00"), (dev, "x"), ("nobody", start)):
        said = await call(client, "diary/note", device_id=device, outage=outage, note=NOTE)
        assert said["error"] == {"code": "not_found", "message": "This outage is not kept any more."}
    assert (await call(client, "diary", device_id="nobody"))["error"]["code"] == "not_found"
    assert diary(house).notes == 0 and all(
        "Quillonzz" not in record.getMessage()
        # What the browser sends, for whoever turns on debugging of Home Assistant's own websocket.
        for record in caplog.records
        if record.name != "homeassistant.components.websocket_api.http.connection"
    )
    assert (await call(client, "diary/note", device_id=dev, outage=start, note="x" * MAX_NOTE))["success"]


# --------------------------------------------------------------------- the rule changes


async def _rule(house: House, rule: dict[str, Any] | None) -> None:
    options = {**house.od.options, "devices": {house.ids["freezer"]: rule} if rule else {}}
    house.hass.config_entries.async_update_entry(house.od, options=options)
    await house.hass.async_block_till_done()
    await evaluate(house.hass, house.od)


async def test_another_rule_keeps_them(house: House) -> None:
    await house.start({"freezer": MUST})
    await gone(house)
    house.manager.write_outage(house.ids["freezer"], AT.isoformat(), NOTE)
    await _rule(house, {**MUST, "battery_below": 20})
    assert diary(house).now.note == NOTE
    # A rule that does not look for outages: nobody sees how this one ends, and that is what it says.
    await _rule(house, {"rule": "manual"})
    (one,) = diary(house).outages
    assert (one.note, one.end, one.lost, diary(house).now) == (NOTE, None, True, None)
    assert house.manager._device_snapshot(house.state("freezer"))["diary"]["count"] == 1
    await _rule(house, MUST)
    await house.wait(6)
    assert [(one.note, one.goes_on) for one in diary(house).outages] == [(NOTE, False), ("", True)]


async def test_deleted_with_the_rule_and_back_with_the_undo(house: House, hass_ws_client: Any) -> None:
    await house.start({"freezer": MUST})
    await gone(house)
    dev = house.ids["freezer"]
    house.manager.write_outage(dev, AT.isoformat(), NOTE)
    client = await hass_ws_client(house.hass)
    undo = (await call(client, "rule/remove", device_id=dev))["result"]["undo"]
    await house.hass.async_block_till_done()
    assert house.manager.devices == {}
    assert (await call(client, "undo", undo=undo))["success"]
    await house.hass.async_block_till_done()
    await house.wait()
    assert [(one.start, one.note, one.goes_on) for one in diary(house).outages] == [(AT, NOTE, True)]


async def test_deleted_for_good(house: House, hass_storage: dict[str, Any]) -> None:
    await house.start({"freezer": MUST, "pump": MUST})
    await gone(house)
    house.manager.write_outage(house.ids["freezer"], AT.isoformat(), NOTE)
    await house.manager._save_now()
    assert NOTE in json.dumps(hass_storage[DOMAIN])
    remember_device(house.hass, house.manager, house.ids["freezer"])
    options = {**house.od.options, "devices": {house.ids["pump"]: MUST}}
    house.hass.config_entries.async_update_entry(house.od, options=options)
    await house.hass.async_block_till_done()
    await house.manager._save_now()
    assert "Quillonzz" not in json.dumps(hass_storage[DOMAIN])


def test_an_undo_keeps_what_was_written_since() -> None:
    copy = filled(2, (0, 1))
    start = AT + timedelta(days=1)
    copy.look(start, "missing", start, True)
    now = Diary.restored(copy.saved())
    now.unwatched()
    now.write(AT.isoformat(), "changed since")
    both = merged(copy.saved(), now)
    assert [one.note for one in both.outages] == ["changed since", "note 1", ""]
    # In between another rule did not look: it goes on, as the copy has it.
    assert both.now and both.now.start == start
    # A device that began again with nothing gets everything back.
    assert merged(copy.saved(), Diary()) == copy and merged(None, copy) == copy


# --------------------------------------------------------------------- private


def test_the_log_of_an_administrator_has_them_beside_it() -> None:
    kept = {"a": filled(2, (1,))}
    at = [AT + 60 * MINUTE + timedelta(minutes=m) for m in (0.5, 1, 5)]
    log = [{"at": t.isoformat(), "device_id": "a", "action": "missing", "reason": "x"} for t in at]
    other = [{**log[0], "device_id": "b"}, {**log[0], "action": "battery_low"}, {**log[0], "at": "x"}]
    shown = beside_log([*log, *other], kept)
    start = (AT + 60 * MINUTE).isoformat()
    assert [line.get("outage") for line in shown] == [start, start, None, None, None, None]
    assert shown[0]["outage_note"] == "note 1" and "outage" not in log[0]
    assert all("outage" not in line and "outage_note" not in line for line in log_for_reader(shown))


async def test_a_note_is_in_the_panel_of_an_administrator_and_nowhere_else(
    house: House, hass_ws_client: Any, caplog: pytest.LogCaptureFixture
) -> None:
    hass = house.hass
    caplog.set_level("DEBUG")
    heard: list[str] = []
    hass.bus.async_listen(MATCH_ALL, lambda event: heard.append(f"{event.event_type} {event.data}"))
    reader = await hass.auth.async_create_user("Sim Sam", group_ids=[GROUP_ID_USER])
    await house.start({"freezer": MUST}, readers=[reader.id], show_reason=True)
    await gone(house)
    client = await hass_ws_client(hass)
    dev = house.ids["freezer"]
    assert (await call(client, "diary/note", device_id=dev, outage=AT.isoformat(), note=NOTE))["success"]
    # Back, and missing again: that is when the last note is shown, and when the messages go out.
    await back(house)
    await gone(house)
    now = diary(house).now
    assert (await call(client, "diary/note", device_id=dev, outage=now.key, note=f"{NOTE} again"))["success"]

    snapshot, log = house.manager.snapshot(), (await call(client, "log"))["result"]
    assert json.dumps(snapshot).count("Quillonzz") == 2 and json.dumps(log).count("Quillonzz") >= 3
    export = await call(client, "export")
    assert export["success"]
    diagnostics = await async_get_config_entry_diagnostics(hass, house.od)
    assert '"diary": {"outages": 2, "notes": 2}' in json.dumps(diagnostics)
    token = hass.auth.async_create_access_token(await hass.auth.async_create_refresh_token(reader, "http://x"))
    looking = await hass_ws_client(hass, token)
    for command in ("diary", "diary/note"):
        more = {"outage": now.key, "note": "x"} if command.endswith("note") else {}
        assert (await call(looking, command, device_id=dev, **more))["error"]["code"] == "unauthorized"
    said = {
        "messages": house.sent,
        "issues": [
            str(issue.as_dict() if hasattr(issue, "as_dict") else issue) for issue in ir.async_get(hass).issues.values()
        ],
        "log": house.manager.log,
        "reader": for_reader(snapshot),
        "reader log": await call(looking, "log"),
        "states": [str(state.as_dict()) for state in hass.states.async_all()],
        "export": export,
        "diagnostics": diagnostics,
        "titles": [entry.title for entry in hass.config_entries.async_entries()],
        "events": heard,
        "home assistant log": [r.getMessage() for r in caplog.records if "off_duty" in r.name],
    }
    assert house.sent and said["issues"] and heard
    for where, what in said.items():
        assert "Quillonzz" not in str(what), where
