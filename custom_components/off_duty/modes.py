"""Modes: named switches beside holiday mode, such as Guests, Night or Workshop closed.

While a mode is on it decides for its devices in place of their rules: it has them off duty, or it keeps them on duty.
When it is turned off their rules decide again, at once.

- What goes before a mode, and what after it, is in the docstring of `OffDutyManager._evaluate_device`.
- When two modes that are on disagree about a device, it is on duty.
- A device that must stay on is never in one. When it gets that rule later, the mode leaves it alone.
- A device whose rule was deleted keeps its place in the mode, so that an undo of that brings it back as it was. Nothing
  is done with it, and saving the mode in the panel takes it out.
- Nobody knows when a mode ends: what is worked out ahead is only certain where the rule says the same (`coming.walk`).

The modes are in the options (`modes`), and which of them are on in the store (key `modes`, only there when one is). An
Off Duty from before this knows neither key and leaves every device to its rule. Nothing of a mode is in a rule.
"""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass, field
from datetime import datetime
from typing import Any

import voluptuous as vol
from homeassistant.util import dt as dt_util

from .const import CONF_MODES

MAX_MODES = 8
MAX_NAME = 40
# As many devices as a holiday can name.
MAX_DEVICES = 5000
DEFAULT_ICON = "mdi:tune-variant"
# What a mode does with its devices.
OFF, ON = "off_duty", "on_duty"

# Why a mode cannot be saved, as the key of the text that says so.
MODE_NAME = "mode_name"
MODE_NO_DEVICES = "mode_no_devices"
MODE_TOO_MANY = "mode_too_many"

NAME = vol.All(str, vol.Length(max=200), lambda text: " ".join(text.split()), vol.Length(min=1, max=MAX_NAME))
ICON = vol.All(str, vol.Length(max=80), vol.Match(r"^[a-z0-9-]+:[a-z0-9-]+$"))
# What a mode is, without its id. The length of the list first: every item of it is looked at after that.
FIELDS = {
    vol.Required("name"): NAME,
    vol.Optional("icon", default=DEFAULT_ICON): ICON,
    vol.Required("does"): vol.In((OFF, ON)),
    vol.Required("devices"): vol.All(list, vol.Length(max=MAX_DEVICES), [vol.All(str, vol.Length(min=1, max=64))]),
}
_MODE = vol.Schema({vol.Required("id"): vol.All(str, vol.Length(min=1, max=64)), **FIELDS}, extra=vol.REMOVE_EXTRA)


@dataclass(frozen=True)
class Mode:
    id: str
    name: str
    icon: str
    does: str
    devices: frozenset[str] = field(repr=False)

    @property
    def off(self) -> bool:
        return self.does == OFF

    @property
    def reason(self) -> str:
        return f"The mode {self.name} is on"


def saved(options: Any) -> list[dict[str, Any]]:
    """The modes as the options have them. The options are only a file: what is not a mode is left out."""
    found: list[dict[str, Any]] = []
    listed = options.get(CONF_MODES)
    for one in listed[:MAX_MODES] if isinstance(listed, list) else []:
        try:
            mode = _MODE(one)
        except vol.Invalid:
            continue
        if all(mode["id"] != other["id"] for other in found):
            found.append(mode)
    return found


def refused(others: Iterable[dict[str, Any]], name: str, devices: list[str]) -> str | None:
    """Why a mode with this name and these devices cannot be beside the others, or None."""
    others = list(others)
    if any(other["name"].casefold() == name.casefold() for other in others):
        return MODE_NAME
    if not devices:
        return MODE_NO_DEVICES
    return MODE_TOO_MANY if len(others) >= MAX_MODES else None


class Modes:
    """The modes of now, and which of them are on. The options do not change while a manager runs."""

    def __init__(self, options: Any) -> None:
        self.all = [
            Mode(one["id"], one["name"], one["icon"], one["does"], frozenset(one["devices"])) for one in saved(options)
        ]
        # Which are on, by id, and since when.
        self.on: dict[str, datetime] = {}

    def restore(self, stored: Any) -> None:
        """From what `saved` returned. A mode that was deleted since is forgotten, and so its devices go to their rules."""
        known = {mode.id for mode in self.all}
        for mode_id, at in stored.items() if isinstance(stored, dict) else ():
            if mode_id in known:
                since = dt_util.parse_datetime(at) if isinstance(at, str) else None
                self.on[mode_id] = since if since and since.tzinfo else dt_util.utcnow()

    def saved(self) -> dict[str, str]:
        return {mode_id: at.isoformat() for mode_id, at in self.on.items()}

    def get(self, mode_id: str) -> Mode | None:
        return next((mode for mode in self.all if mode.id == mode_id), None)

    def of(self, device_id: str) -> Mode | None:
        """The mode that decides for this device now, or None. One that keeps it on duty goes first."""
        found = [mode for mode in self.all if mode.id in self.on and device_id in mode.devices]
        return next((mode for mode in found if not mode.off), found[0] if found else None)
