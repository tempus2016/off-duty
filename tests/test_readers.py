"""Who may look at the panel: administrators, and the users an administrator chose. The server decides."""

from __future__ import annotations

import copy
import json
import re
from collections.abc import Iterator
from datetime import timedelta
from pathlib import Path
from typing import Any
from unittest.mock import AsyncMock, MagicMock, call, patch

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.auth.models import User
from homeassistant.components import frontend, websocket_api
from homeassistant.core import HomeAssistant, ServiceCall
from homeassistant.exceptions import HomeAssistantError, Unauthorized
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers import label_registry as lr
from homeassistant.util import dt as dt_util

from custom_components import off_duty
from custom_components.off_duty import access
from custom_components.off_duty import websocket as ws
from custom_components.off_duty.access import LOG_REASONS, for_reader, log_for_reader, role
from custom_components.off_duty.const import CONF_READERS, DOMAIN, MAX_READERS, PANEL_URL_PATH
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.websocket import NOT_IN_A_FILE

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

# The commands a user who may look can call. Everything else Off Duty registers must be in ADMIN below.
READ = {
    "off_duty/subscribe",
    "off_duty/log",
    "off_duty/timeline",
    "off_duty/timeline/long",
    "off_duty/coming",
    "off_duty/what_if",
    "off_duty/uptime/months",
}
# For administrators only: everything that changes something, and what shows more than the overview does
# (the file of rules, the users, the editor's answers about hosts, templates and calendars).
ADMIN = {
    "off_duty/device",
    "off_duty/preview",
    "off_duty/sentence",
    "off_duty/sentence/names",
    "off_duty/test",
    "off_duty/signal",
    "off_duty/leaving",
    "off_duty/why",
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
    "off_duty/seen",
    "off_duty/charged",
    "off_duty/season_done",
    "off_duty/battery",
    "off_duty/diary",
    "off_duty/diary/note",
    "off_duty/diary/pattern",
    "off_duty/lend",
    "off_duty/plan",
    "off_duty/plan/cancel",
    "off_duty/groups",
    "off_duty/group/set",
    "off_duty/group/remove",
    "off_duty/undo",
    "off_duty/replace",
    "off_duty/replace/look",
    "off_duty/mode/save",
    "off_duty/saved/save",
    "off_duty/saved/remove",
    "off_duty/tags",
    "off_duty/apps",
    "off_duty/tag/link",
    "off_duty/tag/unlink",
    "off_duty/mode/remove",
    "off_duty/mode/turn",
    "off_duty/settings",
    "off_duty/users",
    "off_duty/notify/test",
    "off_duty/summary/send",
    "off_duty/watchdog/set",
    "off_duty/watchdog/test",
    "off_duty/house/save",
    "off_duty/house/remove",
    "off_duty/house/try",
    "off_duty/house/link",
    "off_duty/suggestions/scan",
    "off_duty/suggestions/ignore",
    "off_duty/suggestions/none",
    "off_duty/suggestions/keep",
    "off_duty/suggestions/forgotten",
    "off_duty/suggestions/reset",
    "off_duty/suggestions/watch",
    "off_duty/suggestions/accept",
    "off_duty/guide/seen",
    "off_duty/export",
    "off_duty/import/check",
    "off_duty/import/apply",
    "off_duty/rule/versions",
    "off_duty/rule/back",
    "off_duty/check",
    "off_duty/dependencies",
    "off_duty/yaml",
    "off_duty/tidy/accept",
    "off_duty/tidy/ignore",
    "off_duty/ask/answer",
}
# For every user who is logged in: the dashboard card is for all of them. They answer about the user who calls, and
# asking.py decides who may ask for what. See test_asking.py.
ANYBODY = {"off_duty/ask", "off_duty/ask/subscribe"}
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
    "modes",
    "suggestions",
    "guide",
    "role",
}

PLUG_OFF = {"rule": "plug_off", "entity": "switch.plug"}
# What another integration said when it failed. It names where alerts go, and could hold a key.
MARKER = "POST https://api.invalid/botSECRET123/send failed"
# The lines whose reason can be such a text: a reader gets them without it.
NO_REASON = {
    "notify_failed",
    "unload_failed",
    "turn_on_failed",
    "script_started",
    "script_failed",
    "app_stopped",
    "app_started",
    "app_kept",
    "app_failed",
    "lent_due",
    "updates_read",
    "wake_asked",
    "wake_allowed",
    "wake_refused",
    "wake_unanswered",
    "tag",
} | {
    "checklist_added",
    "checklist_failed",
    "spare_on",
    "spare_was_on",
    "spare_failed",
}
PANEL = Path(access.__file__).parent / "www" / "off-duty-panel.js"


@pytest.fixture(autouse=True)
def no_network() -> Iterator[None]:
    """A rule that asks an address for an answer sends nothing from here."""
    with (
        patch("custom_components.off_duty.pings.async_ping", AsyncMock(return_value=True)),
        patch("custom_components.off_duty.pings._resolve", AsyncMock(return_value=["192.0.2.7"])),
    ):
        yield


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
    """A new command must be put in one of the lists here, or this fails."""
    await add_off_duty(hass, {})
    registered = set(_registered(hass))
    assert not READ & ADMIN and not ANYBODY & (READ | ADMIN)
    assert registered - READ - ADMIN - ANYBODY == set(), "a command that is in no list"
    assert (READ | ADMIN | ANYBODY) - registered == set(), "a command that is gone"


async def test_a_chosen_user_can_only_look(hass: HomeAssistant, hass_ws_client: Any) -> None:
    reader = await _user(hass, "Sim Reader")
    await _house(hass, readers=[reader.id])
    assert role(hass, reader) == "reader"
    for command in _registered(hass):
        assert _refused(hass, reader, command) is (command in ADMIN), command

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
        "watchdog/set": {"address": "https://watchdog.invalid/x"},
        "watchdog/test": {},
        "house/save": {"name": "Cottage", "address": "https://cottage.invalid", "token": "x"},
        "house/remove": {"house": "x"},
        "house/try": {"house": "x"},
        "house/link": {"house": "x"},
        "suggestions/accept": {"device_id": [dev]},
        "suggestions/ignore": {"device_id": dev},
        "suggestions/none": {"device_id": [dev]},
        "device": {"device_id": dev},
        "preview": {"rule": PLUG_OFF},
        "sentence": {"device_id": dev, "ai": "ai_task.sim", "text": "off at night"},
        "sentence/names": {"device_id": dev, "text": "off at night"},
        "test": {"device_id": dev, "rule": PLUG_OFF},
        "why": {"device_id": dev},
        "groups": {},
        "pause": {},
        "maintenance/start": {"device_id": dev},
        "seen": {"device_id": dev},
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
    for command in READ | ADMIN:
        assert _refused(hass, other, command), command
        assert _refused(hass, None, command), command
    client = await _connect(hass, hass_ws_client, other)
    for command in ("subscribe", "log", "timeline", "users", "export"):
        assert (await _call(client, command))["error"]["code"] == "unauthorized", command
    # Opening the panel without being chosen is nothing wrong: no error in the log for what it asks.
    caplog.clear()
    for command in READ:
        more = {
            "off_duty/what_if": {"at": "2026-12-31T23:30"},
            "off_duty/timeline/long": {"span": "year"},
            "off_duty/uptime/months": {"device_id": "x"},
        }.get(command, {})
        await client.send_json_auto_id({"type": command, **more})
        assert (await client.receive_json())["error"]["code"] == "unauthorized"
    assert "Error handling message" not in caplog.text


async def test_nobody_is_chosen_at_first(hass: HomeAssistant, hass_read_only_user: User) -> None:
    od = await add_off_duty(hass, {})
    assert CONF_READERS not in od.options
    user = await _user(hass, "Sim Reader")
    for somebody in (user, hass_read_only_user):
        assert role(hass, somebody) is None
        assert all(_refused(hass, somebody, command) for command in READ | ADMIN)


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
    assert device["boot"] is None and device["unused"] is None and device["better"] is None
    assert device["season"] is None and device["power_check"] is None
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


# ---------------------------------------------------------------------- the log


def _line(action: str, reason: str, name: str = "Lounge Tv") -> dict[str, Any]:
    return {
        "at": "2026-12-25T10:00:00.000001+00:00",
        "device_id": "d1",
        "name": name,
        "action": action,
        "reason": reason,
    }


async def test_what_a_notifier_said_never_reaches_a_reader(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    """An alert that cannot be sent is in the log with what the notifier said. That is for administrators."""

    async def fail(call: ServiceCall) -> None:
        raise HomeAssistantError(MARKER)

    hass.services.async_register("notify", "mobile_app_private_phone", fail)
    reader = await _user(hass, "Sim Reader")
    install_fake(hass)
    await add_fake_entry(hass, ["freezer"])
    dev = device_id(hass, "freezer")
    od = await add_off_duty(
        hass, {dev: {"rule": "must_stay_on"}}, readers=[reader.id], notify=["notify.mobile_app_private_phone"]
    )
    hass.states.async_set("sensor.freezer", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)
    manager = od.runtime_data
    assert [line["action"] for line in manager.log] == ["missing", "notify_failed"]
    assert manager.log[1]["reason"] == f"notify.mobile_app_private_phone: {MARKER}"
    # What an integration said when it would not unload or a switch would not turn on, and a line nobody knows yet.
    manager.log_action(manager.devices[dev], "unload_failed", MARKER)
    manager.log_action(manager.devices[dev], "turn_on_failed", MARKER)
    manager.log_action(manager.devices[dev], "something_new", MARKER)

    admin = await hass_ws_client(hass)
    full = (await _call(admin, "log"))["result"]
    assert [line["reason"] for line in full[:3]] == [MARKER] * 3
    assert full[3]["reason"] == f"notify.mobile_app_private_phone: {MARKER}"

    client = await _connect(hass, hass_ws_client, reader)
    seen = (await _call(client, "log"))["result"]
    # Every line is there, newest first, with its time, device and action.
    assert [line["action"] for line in seen] == [line["action"] for line in full]
    assert [(line["at"], line["device_id"], line["name"]) for line in seen] == [
        (line["at"], line["device_id"], line["name"]) for line in full
    ]
    assert [line["reason"] for line in seen] == ["", "", "", "", "Unavailable for 5 min"]
    assert all(set(line) == {"at", "device_id", "name", "action", "reason"} for line in seen)
    assert (await _call(client, "subscribe"))["success"]
    shown = (await client.receive_json())["event"]
    bars = (await _call(client, "timeline"))["result"]
    for sent in (seen, shown, bars):
        text = json.dumps(sent)
        assert "SECRET" not in text and "api.invalid" not in text and "private_phone" not in text
    # The log itself is not changed by being read.
    assert manager.log[1]["reason"] == f"notify.mobile_app_private_phone: {MARKER}"


def test_a_reason_is_only_shown_for_the_lines_that_were_decided() -> None:
    log = [_line(action, MARKER) for action in sorted(LOG_REASONS | NO_REASON | {"something_new"})]
    seen = {line["action"]: line["reason"] for line in log_for_reader(log)}
    assert {action for action, reason in seen.items() if reason} == LOG_REASONS
    assert all(seen[action] == "" for action in (*NO_REASON, "something_new"))
    # Lines the store had before, in any shape, and keys nobody named.
    odd = [
        None,
        "text",
        {},
        {"action": "unloaded"},
        {**_line("unloaded", "Its plug is off (switch.plug)"), "new": MARKER},
    ]
    assert log_for_reader(odd) == [
        {"at": None, "device_id": None, "name": None, "action": None, "reason": ""},
        {"at": None, "device_id": None, "name": None, "action": "unloaded", "reason": ""},
        _line("unloaded", "Its plug is off (switch.plug)"),
    ]


def test_every_line_the_log_can_have_was_decided() -> None:
    """The panel names every action of the log. A new one must be given its reason or not, here and in access.py."""
    names = re.search(r"const ACTIONS = \{(.*?)\n\};", PANEL.read_text(encoding="utf-8"), re.S)
    known = set(re.findall(r"^  (\w+): N\(", names.group(1), re.M))
    assert len(known) > 40
    assert known == LOG_REASONS | NO_REASON
    assert not LOG_REASONS & NO_REASON


def test_the_address_of_a_rule_is_not_in_a_reason() -> None:
    both = "printer.private does not answer and Its plug is off (switch.plug)"
    lines = [
        _line("unloaded", "192.0.2.7 does not answer"),
        _line("off_duty", both),
        _line("off_duty", "Its plug is off (switch.plug) and printer.private does not answer and 3 more"),
        _line("off_duty", "sensor.x is does not answer"),
    ]
    assert [line["reason"] for line in log_for_reader(lines)] == [
        "Its address does not answer",
        "Its address does not answer and Its plug is off (switch.plug)",
        "Its plug is off (switch.plug) and Its address does not answer and 3 more",
        "sensor.x is does not answer",
    ]
    snapshot = {"devices": [{"id": "d1", "reason": both, "waiting_reason": both, "paused_reason": both}]}
    (device,) = for_reader(snapshot)["devices"]
    assert "private" not in json.dumps(device)
    assert device["reason"] == "Its address does not answer and Its plug is off (switch.plug)"
    # The panel knows the text.
    assert 'N("Its address does not answer")' in PANEL.read_text(encoding="utf-8")


# ---------------------------------------------------------------------- the word and the address


async def test_the_word_and_the_address_of_a_rule_stay_with_administrators(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    reader = await _user(hass, "Sim Reader")
    calendar = {"rule": "calendar", "entity": "calendar.rota", "word": "private word"}
    ping = {"rule": "no_answer", "host": "printer.private", "minutes": 3}
    label = lr.async_get(hass).async_create("Seasonal").label_id
    od, dev = await _house(
        hass, readers=[reader.id], groups=[{"label": label, **calendar, "join": "or", "second": ping}]
    )
    inside = {"join": "or", "conditions": [calendar, ping]}
    rule = {"rule": "combined", "join": "and", "conditions": [calendar, ping, inside], "boot_delay": 30}
    hass.config_entries.async_update_entry(od, options={**od.options, "devices": {dev: rule}})
    await hass.async_block_till_done()

    admin = await hass_ws_client(hass)
    assert (await _call(admin, "subscribe"))["success"]
    full = (await admin.receive_json())["event"]
    assert full["devices"][0]["rule"] == rule

    client = await _connect(hass, hass_ws_client, reader)
    assert (await _call(client, "subscribe"))["success"]
    seen = (await client.receive_json())["event"]
    assert "private" not in json.dumps(seen)
    # The rule is still told: which calendar, and that an address is asked, for how long.
    no_word, no_host = {**calendar, "word": ""}, {**ping, "host": ""}
    assert seen["devices"][0]["rule"] == {
        **rule,
        "conditions": [no_word, no_host, {"join": "or", "conditions": [no_word, no_host]}],
    }
    assert seen["groups"][0]["rule"] == {**no_word, "join": "or", "second": no_host}
    # And the panel has words for a rule without them.
    panel = PANEL.read_text(encoding="utf-8")
    assert 't("when its address does not answer for {minutes} min"' in panel
    assert 'rule.word ? t("during events of {calendar} with' in panel


# ---------------------------------------------------------------------- named at every depth


def _shape(value: Any, path: str = "", found: dict[str, set[str]] | None = None) -> dict[str, set[str]]:
    """The keys of every part of a snapshot, by where the part is. A rule counts as one part, however deep."""
    found = {} if found is None else found
    if isinstance(value, list):
        for item in value:
            _shape(item, path if path.endswith(".rule") else f"{path}[]", found)
    elif isinstance(value, dict):
        found.setdefault(path, set()).update(value)
        for key, item in value.items():
            inner = path if path.endswith(".rule") else f"{path}.{key}".lstrip(".")
            _shape(item, inner, found)
    return found


def _with_something_new(value: Any) -> Any:
    """The same, with a key nobody named in every part of it."""
    if isinstance(value, list):
        return [_with_something_new(item) for item in value]
    if isinstance(value, dict):
        return {**{key: _with_something_new(item) for key, item in value.items()}, "something_new": "private"}
    return value


DEVICE_KEYS = {
    "id", "name", "rule", "integration", "off_duty", "by_hand", "mode", "woken", "woken_until", "reason", "since",
    "held_since", "waiting_until", "waiting_reason", "unloaded", "setup_at", "waits_answer", "waits_for", "tries", "tries_of", "try_at", "note",
    "problem", "health", "from", "missing", "unavailable_since", "switched_off", "off_since", "reloading",
    "not_back", "expected_since", "maintenance", "boot", "boot_auto", "trial", "paused_off", "paused_reason", "automations_off",
    "battery_low", "battery", "quiet", "last_heard", "value_wrong", "value", "value_since", "stuck", "stuck_since", "signal_weak", "signal", "seen", "uptime", "unused", "charge", "exercise", "forgotten", "lent", "asked", "season_start", "sign_in", "updates", "updates_at", "updates_now", "diary", "tags", "planned", "earlier", "better", "power_check", "season",
}  # fmt: skip
RULE_KEYS = {
    "rule", "entity", "attribute", "state", "states", "watts", "minutes", "hours", "start", "end", "days", "on_duty", "weeks", "public_holidays", "start_offset", "end_offset",
    "above", "below", "device", "person", "room", "word", "host", "template", "join", "second", "conditions", "condition", "unless", "boot_delay", "tries",
    "wait", "wait_else", "trial_until", "whole_integration", "mark_only", "automations", "turn_on", "on_fail", "battery_below",
    "quiet_hours", "value_entity", "value_above", "value_below", "value_minutes", "stuck_entity", "stuck_hours",
}  # fmt: skip
# Of times with a pattern of days on and off. Part of a rule, and it has keys of its own.
CYCLE_KEYS = {"cycle", "on", "off", "from"}
# The same for the waits at other hours, and both together.
WAITS_KEYS = {"waits", "from", "to", "minutes"}
NESTED_KEYS = CYCLE_KEYS | WAITS_KEYS
HEALTH_KEYS = {"key", "index", "entity", "since", "stuck", "shared"}
# Exactly what a reader gets, part by part. Something new in the snapshot does not come through until it is
# named in access.py, and then it must be named here too.
READER_SHAPE = {
    "": FOR_READERS,
    "devices[]": DEVICE_KEYS,
    "devices[].rule": RULE_KEYS,
    "devices[].health[]": HEALTH_KEYS,
    "devices[].from": {"kind", "id", "name"},
    # When somebody said "I am on it", by the kind of the alert. Not who.
    "devices[].seen": {
        "missing",
        "not_back",
        "switched_off",
        "battery_low",
        "quiet",
        "value_wrong",
        "stuck",
        "signal_weak",
    },
    "devices[].maintenance": {"since", "until", "reminded", "until_back"},
    "devices[].charge": {"days", "due"},
    "devices[].exercise": {"days", "due"},
    "devices[].planned[]": {"start", "until"},
    "devices[].trial": {"until", "over", "count", "seconds", "real", "unfit", "since", "periods"},
    "devices[].uptime": {
        "percent",
        "days_7",
        "outages_30",
        "outages_7",
        "downtime_30",
        "maintenance_30",
        "since",
        "today",
        "days",
    },  # fmt: skip
    "groups[]": {"kind", "id", "name", "rule", "health", "devices", "earlier"},
    "groups[].rule": RULE_KEYS,
    "groups[].health[]": HEALTH_KEYS,
    "causes[]": {"key", "kind", "name", "since", "behind", "devices", "back", "seen"},
    "week": {"unloaded", "set_up", "failed", "cut_at"},
    "figures": {"tries", "unloaded", "set_up", "since"},
    "energy": {"month", "since", "at", "kwh", "price", "currency", "devices", "none"},
    "energy.devices[]": {"id", "kwh", "hours", "watts", "low", "off", "counted"},
    "energy.none[]": {"id", "why"},
    "pause": {"on", "until", "count", "entity"},
    "holiday": {"devices", "until", "chosen"},
    "modes[]": {"id", "name", "icon", "does", "entity", "on", "since", "devices"},
    "holiday_auto": {"by", "since", "calendar"},
    "suggestions": {"enabled", "at", "ignored", "items"},
}
# What an administrator gets more, part by part: decided, each of them.
ONLY_FOR_ADMINS = {
    # How a mode starts by itself: who has to be away, from which zone, which calendar, and why it is on now.
    "modes[]": {"auto"},
    # That a wake sends it a signal over the network: its rule says so and an address is known. Never the address.
    # And the app its rule stops.
    "devices[]": {"wake_lan", "app"},
    # Which switch a wake turns on, which scripts it starts, that its address is asked during the boot delay or that this grows, and what somebody wrote about it.
    "devices[].rule": {
        "wake_switch",
        "event_switch",
        "wake_lan",
        "spare",
        "signal_entity",
        "run_before",
        "run_after",
        "stop_app",
        "checklist",
        "checklist_off",
        "checklist_back",
        "can_wait",
        "boot_answer",
        "boot_auto",
        "start_after",
        "charge_reminder",
        "exercise_reminder",
        "exercise_text",
        "keep_login",
        "update_check",
        "note",
        "stored_at",
    },
    "groups[].rule": {"note", "wake_lan"},
    "": {
        # Where public holidays come from, and which day the next one is.
        "public_holidays",
        # Their names are somebody's own text.
        "saved_conditions",
        "internet",
        # Which server is called.
        "watchdog",
        # Where the other houses are and what is wrong there: an administrator chose who may look, but only at this one.
        "houses",
        "not_back_minutes",
        "notify",
        "notify_repeat",
        "notify_targets",
        "show_reason",
        "group_alerts",
        "alert_buttons",
        "tests",
        "do_not_disturb",
        "do_not_disturb_from",
        "do_not_disturb_to",
        "summary",
        "summary_day",
        "summary_time",
        "summary_next",
        "never_unload",
        "readers",
        "admins_control",
        "ask_to_wake",
        "power_report",
        "holiday_report",
        "battery_forecast",
        "season_check",
        "stagger",
        "escalate_to",
        "escalate_minutes",
    },  # fmt: skip
    "holiday_auto": {"away", "hours", "persons", "word", "end_home", "near"},
}


def _every_part() -> dict[str, Any]:
    """A snapshot with every part filled in, each with exactly the keys a reader gets and a text in each."""

    def part(path: str) -> dict[str, Any]:
        inner = {p for p in READER_SHAPE if p.startswith(f"{path}.") or p.startswith(f"{path}[]")}
        out: dict[str, Any] = {}
        for key in READER_SHAPE[path]:
            here = f"{path}.{key}".lstrip(".")
            if here in READER_SHAPE:
                out[key] = part(here)
            elif f"{here}[]" in READER_SHAPE:
                out[key] = [part(f"{here}[]")]
            else:
                out[key] = "x"
        assert inner <= {f"{path}.{k}".lstrip(".") for k in out} | {f"{path}.{k}[]".lstrip(".") for k in out}
        return out

    whole = part("")
    for owner in (whole["devices"][0], whole["groups"][0]):
        owner["rule"] = {
            **owner["rule"],
            "second": dict(owner["rule"]),
            "conditions": [dict(owner["rule"])],
            "unless": [dict(owner["rule"])],
        }
    return whole


def test_only_what_is_named_reaches_a_reader_at_any_depth() -> None:
    """Something new in a device, a group, a rule or any other part of the snapshot is not for readers."""
    whole = _every_part()
    seen = for_reader(_with_something_new(copy.deepcopy(whole)))
    assert "something_new" not in json.dumps(seen) and "private" not in json.dumps(seen)
    assert _shape(seen) == READER_SHAPE
    cycle = {"on": 14, "off": 14, "from": "2026-12-23"}
    kept = for_reader({"devices": [{"rule": {"rule": "weeks", "cycle": {**cycle, "something_new": "private"}}}]})
    assert kept["devices"][0]["rule"] == {"rule": "weeks", "cycle": cycle}
    # And nothing that is named got lost on the way.
    assert _shape(for_reader(whole)) == READER_SHAPE


def test_every_key_a_rule_can_have_was_decided() -> None:
    """A new key in a rule must be given to readers, emptied or left out: in access.py and here."""
    parts = (
        *ws._CONDITIONS.values(),
        ws._SECOND,
        ws._WHOLE,
        ws._MARK,
        ws._WAIT,
        ws._TRIAL,
        ws._AUTOMATIONS,
        ws._COMBINED,
        ws._UNLESS,
    )
    can_have = {str(key) for part in parts for key in part} | {"rule", "boot_delay", "tries"}
    # Only sent when a rule is saved: what is kept is `trial_until`. Of a saved condition a reader gets what is in it, never which one it is.
    assert can_have - RULE_KEYS == {"trial_days", "cycle", "waits", "saved"}
    assert set(access._RULE) | set(access._RULE_EMPTIED) == RULE_KEYS
    assert set(access._RULE_EMPTIED) == {"template", "word", "host"}


async def test_the_parts_of_a_full_house_are_all_decided(
    hass: HomeAssistant, hass_ws_client: Any, freezer: FrozenDateTimeFactory
) -> None:
    """The real snapshot of a house with everything in it, held against the lists: a key that somebody adds to
    a device, a group, an alert or a figure fails here until it is given to readers or kept from them."""
    reader = await _user(hass, "Sim Reader")
    install_fake(hass)
    hass.states.async_set("switch.plug", "on")
    hass.states.async_set("switch.freezer_plug", "on")
    for keys in (["lounge_tv", "printer", "lamp"], ["freezer", "leak", "smoke"], ["boiler"]):
        await add_fake_entry(hass, keys)
    ids = {key: device_id(hass, key) for key in ("lounge_tv", "printer", "lamp", "freezer", "leak", "smoke", "boiler")}
    label = lr.async_get(hass).async_create("Seasonal").label_id
    dr.async_get(hass).async_update_device(ids["lamp"], labels={label})
    # An entity that is disabled: a rule that reads it has something wrong with it.
    registry = er.async_get(hass)
    off = registry.async_get_or_create("switch", "other", "disabled", disabled_by=er.RegistryEntryDisabler.USER)
    template = {"rule": "template", "template": "{{ is_state('switch.plug', 'off') }}"}
    several = [
        PLUG_OFF,
        {"rule": "plug_power", "entity": "switch.plug", "watts": 5, "minutes": 2},
        {"rule": "times", "start": "22:00", "end": "06:00", "days": ["mon"], "on_duty": True},
        {"rule": "sun_down", "start_offset": 10, "end_offset": -10},
        {"rule": "sun_down", "below": -6},
        {
            "join": "or",
            "conditions": [
                {"rule": "entity", "entity": off.entity_id, "state": "off"},
                {"rule": "follows", "device": ids["printer"]},
                {"rule": "away", "person": "person.sim", "minutes": 10},
                {"rule": "calendar", "entity": "calendar.rota", "word": "private"},
                {"rule": "no_answer", "host": "printer.private", "minutes": 3},
                template,
            ],
        },
        {"rule": "number", "entity": "sensor.outside", "above": 25},
        {"rule": "idle", "entity": "sensor.mode", "hours": 3, "states": ["home"]},
        {"rule": "room", "room": "study", "minutes": 30},
        {"rule": "gone", "device": ids["printer"], "minutes": 10},
        {"rule": "entity", "entity": "sensor.mode", "states": ["away", "asleep"]},
        {"rule": "attribute", "entity": "sensor.mode", "attribute": "guest", "state": "private"},
        {"rule": "not", "condition": {"rule": "calendar", "entity": "calendar.rota", "word": "private"}},
        {"rule": "weeks", "start": "09:00", "end": "17:00", "weeks": "odd", "public_holidays": "skip"},
        {
            "rule": "weeks",
            "start": "09:00",
            "end": "17:00",
            "cycle": {"on": 14, "off": 14, "from": "2026-12-23"},
        },
    ]
    must = {
        "rule": "must_stay_on",
        "entity": "switch.freezer_plug",
        "turn_on": "always",
        "on_fail": "reload",
        "battery_below": 20,
        "quiet_hours": 12,
        "value_entity": "sensor.freezer_temperature",
        "value_above": -15.0,
        "value_below": -30.0,
        "value_minutes": 30,
        "stuck_entity": "sensor.freezer_mode",
        "stuck_hours": 48,
        "can_wait": True,
        "spare": "switch.private_spare",
        "signal_entity": "sensor.private_signal",
    }
    devices = {
        ids["lounge_tv"]: {
            "rule": "combined",
            "join": "and",
            "conditions": several,
            "boot_delay": 30,
            "tries": 2,
            "wait": 5,
            "waits": [{"from": "23:00", "to": "07:00", "minutes": 5}],
            "wait_else": 0,
            "whole_integration": True,
            "mark_only": True,
            "automations": ["automation.sim"],
            "wake_switch": "switch.private_plug",
            "event_switch": True,
            "run_before": "script.private_before",
            "run_after": "script.private_after",
            "stop_app": "a_private_app",
            "checklist": "todo.private_list",
            "checklist_off": ["a private line"],
            "checklist_back": ["another private line"],
            "note": "a private note",
            "stored_at": "a private place",
            "boot_answer": True,
            "start_after": [ids["printer"]],
            "wake_lan": True,
            "charge_reminder": 90,
            "exercise_reminder": 45,
            "exercise_text": "a private thing to do",
            "keep_login": 14,
            "update_check": True,
        },  # fmt: skip
        ids["printer"]: {
            **PLUG_OFF,
            "boot_auto": True,
            "trial_until": (dt_util.utcnow() + timedelta(days=3)).isoformat(),
        },
        ids["freezer"]: must,
        ids["leak"]: {"rule": "must_stay_on"},
        ids["smoke"]: {"rule": "must_stay_on"},
        ids["boiler"]: {"rule": "must_stay_on"},
    }
    groups = [
        {
            "label": label,
            "rule": "unless",
            "condition": {
                "rule": "dates",
                "start": "06-01",
                "end": "08-31",
                "join": "or",
                "second": several[5]["conditions"][0],
            },
            "unless": [several[-1], template],
            "note": "a private note",
            "wake_lan": True,
        }
    ]
    # It starts by itself, with names in it that are for nobody else.
    auto = {"away": True, "persons": ["person.private"], "zone": "zone.private", "calendar": "calendar.private"}
    mode = {"id": "m1", "name": "Guests", "icon": "mdi:sofa", "does": "on_duty", "devices": [ids["printer"]]}
    modes = [{**mode, "auto": {**auto, "word": "private"}}]
    od = await add_off_duty(hass, devices, groups=groups, readers=[reader.id], energy_price=0.3, modes=modes)
    manager = od.runtime_data
    await manager.async_start_maintenance([ids["boiler"]])
    later = dt_util.utcnow() + timedelta(days=1)
    await manager.async_plan([ids["printer"]], later, later + timedelta(hours=2))
    await manager.async_pause()
    # One integration with all its devices gone: one alert for the three of them.
    for key in ("freezer", "leak", "smoke"):
        hass.states.async_set(f"sensor.{key}", "unavailable")
    await evaluate(hass, od)
    freezer.tick(timedelta(minutes=5))
    await evaluate(hass, od)

    admin = await hass_ws_client(hass)
    assert (await _call(admin, "subscribe"))["success"]
    full = _shape((await admin.receive_json())["event"])
    client = await _connect(hass, hass_ws_client, reader)
    assert (await _call(client, "subscribe"))["success"]
    seen = (await client.receive_json())["event"]
    assert "private" not in json.dumps(seen)
    shape = _shape(seen)

    # The house has these parts for real, so the keys of each are the ones Off Duty writes today.
    for path in (
        "devices[]", "devices[].health[]", "devices[].from", "devices[].maintenance", "devices[].trial",
        "devices[].uptime", "devices[].planned[]", "groups[]", "groups[].health[]", "causes[]", "week", "figures", "energy", "pause",
        "holiday", "holiday_auto", "modes[]",
    ):  # fmt: skip
        assert path in shape, path
    for path, keys in shape.items():
        # A rule only has the keys of its kind, "seen" the alerts somebody is on, the rest every key.
        named = READER_SHAPE[path] | (NESTED_KEYS if path.endswith(".rule") else set())
        assert keys <= named if path.endswith((".rule", "[].seen")) else keys == named, path
    assert shape["devices[].rule"] | shape["groups[].rule"] == RULE_KEYS | NESTED_KEYS
    # Everything an administrator gets is given to a reader too, or kept from them on purpose.
    for path, keys in full.items():
        if (
            path.startswith(
                (
                    "suggestions",
                    "tests",
                    "modes[].auto",
                    "public_holidays",
                    "saved_conditions",
                    "internet",
                    "watchdog",
                    "devices[].boot",
                    "devices[].unused",
                    "devices[].better",
                    "devices[].app",
                    "devices[].diary",
                )
            )
            or path == "devices[].trial.periods[]"
        ):
            continue
        assert keys - READER_SHAPE[path] - NESTED_KEYS - {"role"} == ONLY_FOR_ADMINS.get(path, set()), path


# ---------------------------------------------------------------------- who can still look


async def test_a_reader_who_became_an_administrator_must_be_chosen_again(
    hass: HomeAssistant, hass_ws_client: Any
) -> None:
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    od, _dev = await _house(hass, readers=[reader.id, other.id])
    assert _admin_only(hass) is False

    await hass.auth.async_update_user(reader, group_ids=[GROUP_ID_ADMIN])
    await hass.async_block_till_done()
    # Settings shows "Everything" for them now, and the list says the same.
    assert od.options[CONF_READERS] == [other.id]
    assert role(hass, reader) == "admin"

    await hass.auth.async_update_user(reader, group_ids=[GROUP_ID_USER])
    await hass.async_block_till_done()
    assert od.options[CONF_READERS] == [other.id]
    assert role(hass, reader) is None
    assert all(_refused(hass, reader, command) for command in set(_registered(hass)) - ANYBODY)
    assert _admin_only(hass) is False and role(hass, other) == "reader"


async def test_the_list_is_put_right_when_off_duty_starts_and_that_starts_nothing_again(hass: HomeAssistant) -> None:
    reader, gone = await _user(hass, "Sim Reader"), await _user(hass, "Sim Gone")
    admin, asleep = await _user(hass, "Sim Admin", GROUP_ID_ADMIN), await _user(hass, "Sim Asleep")
    await hass.auth.async_remove_user(gone)
    await hass.auth.async_update_user(asleep, is_active=False)
    starts: list[str] = []
    real = off_duty.async_setup_entry

    async def counted(hass: HomeAssistant, entry: Any) -> bool:
        starts.append(entry.entry_id)
        return await real(hass, entry)

    with patch.object(off_duty, "async_setup_entry", counted):
        od = await add_off_duty(hass, {}, readers=[gone.id, admin.id, reader.id, asleep.id, "never-was-a-user"])
        await hass.async_block_till_done()
        assert od.options[CONF_READERS] == [reader.id]
        # Put right before anything listened for a change of the options: one start, no reload.
        assert len(starts) == 1
        # A list that is right is left alone, and a list that is no list too.
        assert await hass.config_entries.async_reload(od.entry_id)
        await hass.async_block_till_done()
        assert len(starts) == 2 and od.options[CONF_READERS] == [reader.id]
        assert _admin_only(hass) is False
        for odd in (None, "all"):
            hass.config_entries.async_update_entry(od, options={**od.options, CONF_READERS: odd})
            await hass.async_block_till_done()
            assert od.options[CONF_READERS] == odd


async def test_the_sidebar_entry_follows_the_users(hass: HomeAssistant) -> None:
    """The last one who could look is made inactive, or deleted: the entry is for administrators only again."""
    reader, other = await _user(hass, "Sim Reader"), await _user(hass, "Sim Other")
    od = await add_off_duty(hass, {}, readers=[reader.id, other.id])
    assert _admin_only(hass) is False

    await hass.auth.async_update_user(other, is_active=False)
    await hass.async_block_till_done()
    assert od.options[CONF_READERS] == [reader.id] and _admin_only(hass) is False
    # Made active again, they are not chosen any more.
    await hass.auth.async_update_user(other, is_active=True)
    await hass.async_block_till_done()
    assert role(hass, other) is None and od.options[CONF_READERS] == [reader.id]

    await hass.auth.async_remove_user(reader)
    await hass.async_block_till_done()
    assert od.options[CONF_READERS] == [] and _admin_only(hass) is True
    assert frontend.async_panel_exists(hass, PANEL_URL_PATH)


async def test_an_inactive_user_in_the_list_does_not_show_the_sidebar_entry(hass: HomeAssistant) -> None:
    asleep = await _user(hass, "Sim Asleep")
    await hass.auth.async_update_user(asleep, is_active=False)
    od = await add_off_duty(hass, {}, readers=[asleep.id])
    assert _admin_only(hass) is True and od.options[CONF_READERS] == []
    assert not await access.async_any_reader(hass)
