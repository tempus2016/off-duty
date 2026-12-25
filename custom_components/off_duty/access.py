"""Who may look at the panel. The server decides this, never the panel.

An administrator may do everything. A user an administrator chose in Settings (the option `readers`, a list
of user ids) may look: the overview, the timeline and the log, and nothing that changes anything. Everybody
else gets nothing. Every command that changes something keeps `websocket_api.require_admin`; only the few
commands that are for looking use `require_read`. A test goes through every command Off Duty registers and
fails for one that is in neither list, so a new command is for administrators until somebody says otherwise.
"""

from __future__ import annotations

from collections.abc import Callable
from functools import wraps
from typing import Any

from homeassistant.auth.models import User
from homeassistant.components import websocket_api
from homeassistant.core import HomeAssistant, callback

from .const import CONF_READERS, CONF_TEMPLATE, DOMAIN

ADMIN = "admin"
READER = "reader"
# What the panel is told when somebody who was looking may not look any more.
NOBODY = "none"

# What somebody who may only look gets of what the panel shows: the devices and what they are doing. Named one
# by one: something new in the snapshot is for administrators until it is added here. The two numbers are
# in the texts of the overview ("Alerts after 5 min").
_FOR_READERS = (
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
)


@callback
def readers(hass: HomeAssistant) -> list[str]:
    """The ids of the users who may look. Read from the options, so it also holds while Off Duty reloads."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        found = entry.options.get(CONF_READERS)
        return [user for user in found if isinstance(user, str)] if isinstance(found, list) else []
    return []


@callback
def role(hass: HomeAssistant, user: User | None) -> str | None:
    """What a user is to Off Duty: an administrator, somebody who may look, or nobody (None)."""
    if user is None or not user.is_active:
        return None
    if user.is_admin:
        return ADMIN
    return READER if user.id in readers(hass) else None


@callback
def may_read(hass: HomeAssistant, connection: websocket_api.ActiveConnection) -> bool:
    return role(hass, connection.user) is not None


def require_read(func: Callable[..., None]) -> Callable[..., None]:
    """For a command that only shows something: for administrators and for the users who may look.

    Anybody else gets the answer `unauthorized`, as from a command for administrators. It is sent, not
    raised: Home Assistant writes an error in its log for every one that is raised, and while somebody may
    look the sidebar entry is there for every user, so a user who was not chosen opening it is nothing wrong.
    """

    @wraps(func)
    def with_reader(hass: HomeAssistant, connection: websocket_api.ActiveConnection, msg: dict[str, Any]) -> None:
        if not may_read(hass, connection):
            connection.send_error(msg["id"], websocket_api.ERR_UNAUTHORIZED, "Unauthorized")
            return
        func(hass, connection, msg)

    return with_reader


def _without_templates(rule: Any) -> Any:
    """A rule without the text of its templates: somebody may have written anything in one."""
    if isinstance(rule, dict):
        return {key: "" if key == CONF_TEMPLATE else _without_templates(value) for key, value in rule.items()}
    if isinstance(rule, list):
        return [_without_templates(item) for item in rule]
    return rule


async def async_any_reader(hass: HomeAssistant) -> bool:
    """Whether a user of the list is still there. One that was deleted is no reason to show the sidebar entry."""
    chosen = readers(hass)
    return bool(chosen) and any([await hass.auth.async_get_user(user_id) for user_id in chosen])


def for_reader(snapshot: dict[str, Any]) -> dict[str, Any]:
    """What the panel shows, for somebody who may only look.

    Without the settings, where alerts go, who else may look, the suggestions (those are things to decide)
    and the first time guide. Of holiday mode by itself only what started the holiday that runs, and its calendar.
    """
    out = {key: snapshot[key] for key in _FOR_READERS if key in snapshot}
    # A longer boot delay and a rule nobody needs are suggestions too.
    out["devices"] = [
        {**device, "rule": _without_templates(device["rule"]), "boot": None, "unused": None}
        for device in out["devices"]
    ]
    out["groups"] = [{**group, "rule": _without_templates(group["rule"])} for group in out["groups"]]
    auto = snapshot["holiday_auto"]
    # The calendar is named in the line about a holiday that an event started. The word it looks for is not.
    out["holiday_auto"] = {key: auto.get(key) for key in ("by", "since", "calendar")}
    out["suggestions"] = {"enabled": False, "at": None, "ignored": 0, "items": []}
    out["guide"] = False
    out["role"] = READER
    return out
