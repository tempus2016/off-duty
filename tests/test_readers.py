"""Who may look at the panel: administrators, and the users an administrator chose. The server decides."""

from __future__ import annotations

import json
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.components import frontend, websocket_api
from homeassistant.core import HomeAssistant
from homeassistant.exceptions import Unauthorized

from custom_components.off_duty.access import for_reader, role
from custom_components.off_duty.const import CONF_READERS, DOMAIN, MAX_READERS, PANEL_URL_PATH
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.websocket import NOT_IN_A_FILE

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

# The commands a user who may look can call. Everything else Off Duty registers must be in ADMIN below.
READ = {"off_duty/subscribe", "off_duty/log", "off_duty/timeline"}
# For administrators only: everything that changes something, and what shows more than the overview does
# (the file of rules, the users, the editor's answers about hosts, templates and calendars).
ADMIN = {
    "off_duty/device",
    "off_duty/preview",
    "off_duty/rule/set",
    "off_duty/rule/remove",
    "off_duty/rules/boot_delay",
    "off_duty/rules/remove",
    "off_duty/wait/skip",
    "off_duty/try/now",
    "off_duty/trial/end",
    "off_duty/pause",
    "off_duty/resume",
    "off_duty/maintenance/start",
    "off_duty/maintenance/end",
    "off_duty/groups",
    "off_duty/group/set",
    "off_duty/group/remove",
    "off_duty/undo",
    "off_duty/settings",
    "off_duty/users",
    "off_duty/notify/test",
    "off_duty/summary/send",
    "off_duty/suggestions/scan",
    "off_duty/suggestions/ignore",
    "off_duty/suggestions/keep",
    "off_duty/suggestions/reset",
    "off_duty/suggestions/watch",
    "off_duty/suggestions/accept",
    "off_duty/guide/seen",
    "off_duty/export",
    "off_duty/import/check",
    "off_duty/import/apply",
}
# What a user who may look gets of the snapshot, and nothing else.
FOR_READERS = {
    "devices",
    "boot_delay",
    "missing_minutes",
    "causes",
    "week",
    "figures",
    "energy",
    "log_size",
    "groups",
    "pause",
    "holiday",
    "holiday_auto",
    "suggestions",
    "guide",
    "role",
}

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}


@pytest.fixture(autouse=True)
def somebody_owns_the_house(hass_owner_user: User) -> None:
    """Or the first user a test makes would be the owner, who is an administrator whatever the groups say."""


def _registered(hass: HomeAssistant) -> dict[str, Any]:
    """Every command Off Duty registered, from Home Assistant's own list: not from a list written here."""
    return {
        command: handler
        for command, (handler, _schema) in hass.data[websocket_api.DOMAIN].items()
        if command.startswith(f"{DOMAIN}/")
    }


async def _user(hass: HomeAssistant, name: str, group: str = GROUP_ID_USER) -> User:
    return await hass.auth.async_create_user(name, group_ids=[group])


async def _connect(hass: HomeAssistant, hass_ws_client: Any, user: User) -> Any:
    refresh = await hass.auth.async_create_refresh_token(user, "http://example.com")
    return await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


async def _settings(client: Any, **data: Any) -> dict[str, Any]:
    return await _call(client, "settings", boot_delay=60, missing_minutes=5, **data)


def _refused(hass: HomeAssistant, user: User | None, command: str) -> bool:
    """Whether a command turns the user away before it does anything at all.

    A command for administrators raises, which Home Assistant answers with `unauthorized`. One for looking
    sends that answer itself, and nothing else.
    """
    connection = MagicMock(user=user)
    try:
        _registered(hass)[command](hass, connection, {"id": 1, "type": command})
    except Unauthorized:
        assert not connection.mock_calls
        return True
    except Exception:  # noqa: BLE001 - it got past the door, which is all that is asked here
        return False
    return connection.mock_calls == [call.send_error(1, "unauthorized", "Unauthorized")]


async def _house(hass: HomeAssistant, **options: Any) -> tuple[Any, str]:
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["lounge_tv"])
    od = await add_off_duty(hass, {}, **options)
    dev = device_id(hass, "lounge_tv")
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: PLUG_OFF}})
    await hass.async_block_till_done()
    await evaluate(hass, od)
    return od, dev


# ---------------------------------------------------------------------- every command


async def test_every_command_is_for_looking_or_for_administrators(hass: HomeAssistant) -> None:
    """A new command must be put in one of the two lists here, or this fails."""
    await add_off_duty(hass, {})
    registered = set(_registered(hass))
    assert not READ & ADMIN
    assert registered - READ - ADMIN == set(), "a command that is in neither list"
    assert (READ | ADMIN) - registered == set(), "a command that is gone"


async def test_a_chosen_user_can_only_look(hass: HomeAssistant, hass_ws_client: Any) -> None:
    reader = await _user(hass, "Sim Reader")
    await _house(hass, readers=[reader.id])
    assert role(hass, reader) == "reader"
    for command in _registered(hass):
        assert _refused(hass, reader, command) is (command not in READ), command

    client = await _connect(hass, hass_ws_client, reader)
    assert (await _call(client, "log"))["success"]
    assert (await _call(client, "subscribe"))["success"]
    assert (await client.receive_json())["event"]["role"] == "reader"
    # Over the wire too, each with a message that would work for an administrator.
    dev = device_id(hass, "lounge_tv")
    for command, data in {
        "rule/remove": {"device_id": dev},
        "rule/set": {"device_id": dev, "rule": {"rule": "manual"}},
        "settings": {"boot_delay": 60, "missing_minutes": 5, "readers": []},
        "users": {},
        "export": {},
        "import/check": {"text": "{}"},
        "undo": {"undo": "x"},
        "guide/seen": {},
        "summary/send": {},
        "suggestions/accept": {"device_id": [dev]},
        "suggestions/ignore": {"device_id": dev},
        "device": {"device_id": dev},
        "preview": {"rule": PLUG_OFF},
        "groups": {},
        "pause": {},
        "maintenance/start": {"device_id": dev},
    }.items():
        answer = await _call(client, command, **data)
        assert answer["success"] is False and answer["error"]["code"] == "unauthorized", command


async def test_timeline_is_for_looking(hass: HomeAssistant, hass_ws_client: Any) -> None:
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    od, _dev = await _house(hass, readers=[reader.id])
    # No recorder here: what the timeline reads is tested in test_timeline.py.
    with patch.object(od.runtime_data.timeline, "async_read", AsyncMock(return_value={"devices": []})):
        assert (await _call(await _connect(hass, hass_ws_client, reader), "timeline"))["result"] == {"devices": []}
        answer = await _call(await _connect(hass, hass_ws_client, other), "timeline")
    assert answer["error"]["code"] == "unauthorized"


async def test_a_user_who_was_not_chosen_gets_nothing(
    hass: HomeAssistant, hass_ws_client: Any, caplog: pytest.LogCaptureFixture
) -> None:
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    await _house(hass, readers=[reader.id])
    assert role(hass, other) is None
    for command in _registered(hass):
        assert _refused(hass, other, command), command
        assert _refused(hass, None, command), command
    client = await _connect(hass, hass_ws_client, other)
    for command in ("subscribe", "log", "timeline", "users", "export"):
        assert (await _call(client, command))["error"]["code"] == "unauthorized", command
    # Opening the panel without being chosen is nothing wrong: no error in the log for what it asks.
    caplog.clear()
    for command in READ:
        await client.send_json_auto_id({"type": command})
        assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert "Error handling message" not in caplog.text


async def test_nobody_is_chosen_at_first(hass: HomeAssistant, hass_read_only_user: User) -> None:
    od = await add_off_duty(hass, {})
    assert CONF_READERS not in od.options
    user = await _user(hass, "Sim Reader")
    for somebody in (user, hass_read_only_user):
        assert role(hass, somebody) is None
        assert all(_refused(hass, somebody, command) for command in _registered(hass))


async def test_an_administrator_is_never_turned_away(hass: HomeAssistant) -> None:
    admin = await _user(hass, "Sim Admin", GROUP_ID_ADMIN)
    await add_off_duty(hass, {})
    assert role(hass, admin) == "admin"
    assert not any(_refused(hass, admin, command) for command in _registered(hass))
    admin.is_active = False
    assert role(hass, admin) is None


# ---------------------------------------------------------------------- what a reader is sent


async def test_what_a_reader_is_sent(hass: HomeAssistant, hass_ws_client: Any) -> None:
    reader = await _user(hass, "Sim Reader")
    od, dev = await _house(
        hass,
        readers=[reader.id],
        notify=["notify.mobile_app_private_phone"],
        holiday_persons=["person.private"],
        holiday_calendar="calendar.private",
        holiday_word="private trip",
        summary=True,
        groups=[{"label": "x", "rule": "template", "template": "{{ 'private text' }}"}],
    )
    template = {"rule": "template", "template": "{{ is_state('switch.plug', 'off') and 'private text' }}"}
    both = {"rule": "combined", "join": "and", "conditions": [PLUG_OFF, {"join": "or", "conditions": [template] * 2}]}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: both}})
    await hass.async_block_till_done()

    admin = await hass_ws_client(hass)
    assert (await _call(admin, "subscribe"))["success"]
    full = (await admin.receive_json())["event"]
    assert full["role"] == "admin"
    assert full["readers"] == [reader.id]
    assert "private" in json.dumps(full)

    client = await _connect(hass, hass_ws_client, reader)
    assert (await _call(client, "subscribe"))["success"]
    seen = (await client.receive_json())["event"]
    assert set(seen) == FOR_READERS
    assert seen["role"] == "reader"
    # No settings, no places alerts go to, no list of users, no guide and nothing to decide.
    for key in ("notify", "notify_targets", "readers", "not_back_minutes", "show_reason", "summary", "never_unload"):
        assert key not in seen, key
    assert seen["guide"] is False
    assert seen["suggestions"] == {"enabled": False, "at": None, "ignored": 0, "items": []}
    assert seen["holiday_auto"] == {"by": None, "since": None, "calendar": "calendar.private"}
    text = json.dumps(seen).replace("calendar.private", "")
    assert "private" not in text and reader.id not in text
    # The device is there as the overview shows it, with its rule but for the text of the templates.
    (device,) = seen["devices"]
    assert device["id"] == dev and device["name"] == "Lounge Tv"
    assert device["boot"] is None and device["unused"] is None
    assert device["rule"]["conditions"][0] == PLUG_OFF
    assert device["rule"]["conditions"][1]["conditions"] == [{"rule": "template", "template": ""}] * 2
    assert seen["groups"][0]["rule"] == {"rule": "template", "template": ""}
    # What the administrator got is not changed by that.
    assert full["devices"][0]["rule"] == both


def test_something_new_in_the_snapshot_is_not_for_readers() -> None:
    snapshot = {
        "devices": [],
        "groups": [],
        "holiday_auto": {"by": None, "since": None, "calendar": "calendar.private"},
        "boot_delay": 60,
        "something_new": "private",
    }
    assert set(for_reader(snapshot)) <= FOR_READERS


# ---------------------------------------------------------------------- taken off the list


async def test_a_reader_who_is_taken_off_the_list_gets_nothing_more(hass: HomeAssistant, hass_ws_client: Any) -> None:
    reader = await _user(hass, "Sim Reader")
    od, dev = await _house(hass, readers=[reader.id])
    admin = await hass_ws_client(hass)
    client = await _connect(hass, hass_ws_client, reader)
    assert (await _call(client, "subscribe"))["success"]
    assert (await client.receive_json())["event"]["devices"][0]["id"] == dev

    assert (await _settings(admin, readers=[]))["success"]
    await hass.async_block_till_done()
    assert od.options[CONF_READERS] == []
    # One last message, with nothing in it but that it is over.
    assert (await client.receive_json())["event"] == {"role": "none"}
    assert (await _call(client, "log"))["error"]["code"] == "unauthorized"
    assert (await _call(client, "subscribe"))["error"]["code"] == "unauthorized"
    # What changes after that is not sent any more: the next thing that comes is the answer to a question.
    await od.runtime_data.async_set([dev], None, False)
    await hass.async_block_till_done()
    assert (await _call(client, "timeline"))["error"]["code"] == "unauthorized"


async def test_an_administrator_who_is_one_no_more_gets_nothing_more(
    hass: HomeAssistant, hass_ws_client: Any, hass_admin_user: User
) -> None:
    od, dev = await _house(hass)
    client = await hass_ws_client(hass)
    assert (await _call(client, "subscribe"))["success"]
    assert (await client.receive_json())["event"]["role"] == "admin"
    await hass.auth.async_update_user(hass_admin_user, group_ids=[GROUP_ID_USER])
    await od.runtime_data.async_set([dev], None, False)
    await hass.async_block_till_done()
    assert (await client.receive_json())["event"] == {"role": "none"}


# ---------------------------------------------------------------------- the setting


async def test_the_list_is_saved_cleaned_and_kept(hass: HomeAssistant, hass_ws_client: Any) -> None:
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    admin_user = await _user(hass, "Sim Admin", GROUP_ID_ADMIN)
    gone = await _user(hass, "Sim Gone")
    system = await hass.auth.async_create_system_user("Sim System")
    od, _dev = await _house(hass)
    await hass.auth.async_remove_user(gone)
    admin = await hass_ws_client(hass)

    chosen = [reader.id, gone.id, "never-was-a-user", admin_user.id, system.id]
    assert (await _settings(admin, readers=chosen))["success"]
    await hass.async_block_till_done()
    # The deleted one, the unknown one, the administrator and Home Assistant's own user are not kept.
    assert od.options[CONF_READERS] == [reader.id]
    assert role(hass, reader) == "reader" and role(hass, other) is None

    # A reload, and a save of something else, keep the list.
    assert await hass.config_entries.async_reload(od.entry_id)
    assert (await _settings(admin, show_reason=True))["success"]
    await hass.async_block_till_done()
    assert od.options[CONF_READERS] == [reader.id]
    assert od.runtime_data.snapshot()["readers"] == [reader.id]

    users = (await _call(admin, "users"))["result"]
    assert {"id": reader.id, "name": "Sim Reader", "admin": False} in users
    assert {"id": admin_user.id, "name": "Sim Admin", "admin": True} in users
    assert not {gone.id, system.id} & {user["id"] for user in users}
    # Administrators first.
    assert [user["admin"] for user in users] == sorted((user["admin"] for user in users), reverse=True)


@pytest.mark.parametrize("bad", ["x", [1], ["a", "a"], [""], ["u" * 65], [str(n) for n in range(MAX_READERS + 1)]])
async def test_a_list_that_is_no_list_of_users_is_refused(hass: HomeAssistant, hass_ws_client: Any, bad: Any) -> None:
    od = await add_off_duty(hass, {})
    answer = await _settings(await hass_ws_client(hass), readers=bad)
    assert answer["error"]["code"] == "invalid_format"
    assert CONF_READERS not in od.options


async def test_old_options_and_odd_ones_load(hass: HomeAssistant) -> None:
    user = await _user(hass, "Sim Reader")
    od = await add_off_duty(hass, {})
    assert od.runtime_data.snapshot()["readers"] == []
    for odd in (None, "all", {"a": 1}, [None, 7, user.id]):
        hass.config_entries.async_update_entry(od, options={**od.options, CONF_READERS: odd})
        await hass.async_block_till_done()
        assert od.runtime_data.snapshot()["readers"] == ([user.id] if isinstance(odd, list) else [])
        assert role(hass, user) == ("reader" if isinstance(odd, list) else None)


async def test_the_list_is_never_in_a_file_and_only_counted_in_the_diagnostics(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    reader = await _user(hass, "Sim Reader")
    od, _dev = await _house(hass, readers=[reader.id])
    admin = await hass_ws_client(hass)
    assert CONF_READERS in NOT_IN_A_FILE
    file = (await _call(admin, "export"))["result"]
    assert reader.id not in json.dumps(file)
    # A file that names users is refused, and one without them leaves the list alone.
    with_users = {**file, "settings": {**file["settings"], CONF_READERS: ["somebody"]}}
    assert (await _call(admin, "import/check", text=json.dumps(with_users)))["success"] is False
    file["settings"]["show_reason"] = True
    assert (await _call(admin, "import/apply", text=json.dumps(file), settings=True))["success"]
    await hass.async_block_till_done()
    assert od.options["show_reason"] is True and od.options[CONF_READERS] == [reader.id]

    download = await async_get_config_entry_diagnostics(hass, od)
    assert reader.id not in json.dumps(download)
    assert download["settings"][CONF_READERS] == 1


# ---------------------------------------------------------------------- the sidebar entry


def _admin_only(hass: HomeAssistant) -> bool:
    return hass.data[frontend.DATA_PANELS][PANEL_URL_PATH].require_admin


async def test_the_sidebar_entry_is_for_everybody_only_while_somebody_is_chosen(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    reader = await _user(hass, "Sim Reader")
    od = await add_off_duty(hass, {})
    assert _admin_only(hass) is True
    admin = await hass_ws_client(hass)

    changes: list[bool] = []
    hass.bus.async_listen(
        frontend.EVENT_PANELS_UPDATED, lambda _e: changes.append(PANEL_URL_PATH in hass.data[frontend.DATA_PANELS])
    )
    assert (await _settings(admin, readers=[reader.id]))["success"]
    await hass.async_block_till_done()
    assert _admin_only(hass) is False
    # Taken away and added again in one go: nobody who asks in between finds it gone.
    assert changes and frontend.async_panel_exists(hass, PANEL_URL_PATH)

    # A reload for something else leaves it alone.
    changes.clear()
    assert (await _settings(admin, show_reason=True))["success"]
    await hass.async_block_till_done()
    assert changes == [] and _admin_only(hass) is False

    assert (await _settings(admin, readers=[]))["success"]
    await hass.async_block_till_done()
    assert _admin_only(hass) is True and frontend.async_panel_exists(hass, PANEL_URL_PATH)
    assert od.options[CONF_READERS] == []


async def test_a_deleted_user_in_the_list_does_not_show_the_sidebar_entry(hass: HomeAssistant) -> None:
    gone = await _user(hass, "Sim Gone")
    await hass.auth.async_remove_user(gone)
    od = await add_off_duty(hass, {}, readers=[gone.id])
    assert _admin_only(hass) is True
    assert role(hass, gone) is None or gone.id in od.options[CONF_READERS]
    # Whoever has that id is nobody: no connection can be that user.
    assert await hass.auth.async_get_user(gone.id) is None


async def test_the_sidebar_entry_is_right_from_the_start(hass: HomeAssistant) -> None:
    reader = await _user(hass, "Sim Reader")
    await add_off_duty(hass, {}, readers=[reader.id])
    assert _admin_only(hass) is False
