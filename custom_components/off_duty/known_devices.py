"""What is known about some kinds of devices, as hints for the rule editor.

The facts are in known_devices.json, which comes with Off Duty: nothing is loaded from the internet. Each entry is
one fact with the page or the code it was read in, so that anybody can check it. There is no entry without a source,
and none with a figure somebody guessed or measured at home: what the device does here is measured by boot.py.

An entry is about an `integration`, and if need be only about one `manufacturer` or the models that match `model`. It
says one of three things:

- `boot_delay`: the seconds the maker says the device can take to start.
- `one_thing`: the devices of one entry of this integration are parts of one thing, that go off together.
- `leaves_network`: it can leave the network when it is switched off, so that its silence says something.

`where` is the place in the source, for whoever checks the entry. Off Duty does not show it.

Hints only. Nothing here changes a rule: the editor offers to fill in the field, and somebody still has to save.
"""

from __future__ import annotations

import json
import logging
import re
from pathlib import Path
from typing import Any

import voluptuous as vol
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr

from .boot import LONGEST
from .const import CONF_RULE, DOMAIN, NEVER_UNLOAD, RULE_MUST_STAY_ON
from .devices import above, devices_of_entry, hardware

_LOGGER = logging.getLogger(__name__)

FILE = Path(__file__).with_name("known_devices.json")
MAX_ENTRIES = 500

BOOT_DELAY = "boot_delay"
ONE_THING = "one_thing"
LEAVES_NETWORK = "leaves_network"
FACTS = (BOOT_DELAY, ONE_THING, LEAVES_NETWORK)

_KEY = f"{DOMAIN}_known_devices"


def _pattern(value: Any) -> str:
    """A pattern for the whole name of a model, that says something about it."""
    text = vol.All(str, vol.Length(min=3, max=200))(value)
    # An "or" outside brackets would leave one side of it open.
    if not (text.startswith("^") and text.endswith("$")) or "|" in re.sub(r"\([^()]*\)", "", text):
        raise vol.Invalid("a pattern goes from ^ to $")
    try:
        found = re.compile(text)
    except re.error as err:
        raise vol.Invalid("not a pattern") from err
    if any(found.match(name) for name in ("", "0", "x", "Another model 123")):
        raise vol.Invalid("a pattern that matches any model")
    return text


def _yes(value: Any) -> bool:
    if value is not True:
        raise vol.Invalid("true, or leave it out")
    return True


def _seconds(value: Any) -> int:
    if type(value) is not int or not 1 <= value <= LONGEST:
        raise vol.Invalid(f"whole seconds from 1 to {LONGEST}")
    return value


def _one_fact(entry: dict[str, Any]) -> dict[str, Any]:
    if sum(fact in entry for fact in FACTS) != 1:
        raise vol.Invalid(f"one of {', '.join(FACTS)}")
    return entry


_TEXT = vol.All(str, vol.Length(min=1, max=300))
_ENTRY = vol.All(
    vol.Schema(
        {
            vol.Required("integration"): vol.All(str, vol.Match(r"^[a-z0-9_]+$")),
            vol.Optional("manufacturer"): _TEXT,
            vol.Optional("model"): _pattern,
            vol.Optional(BOOT_DELAY): _seconds,
            vol.Optional(ONE_THING): _yes,
            vol.Optional(LEAVES_NETWORK): _yes,
            vol.Required("source"): vol.All(_TEXT, vol.Match(r"^https://[a-z0-9.-]+\.[a-z]+/\S+$")),
            vol.Required("where"): _TEXT,
        }
    ),
    _one_fact,
)
SCHEMA = vol.All(list, vol.Length(max=MAX_ENTRIES), [_ENTRY])


def read(file: Path = FILE) -> list[dict[str, Any]]:
    """The entries of the file, or none when anything is wrong with it. Reads a file: not in the event loop."""
    try:
        return SCHEMA(json.loads(file.read_text(encoding="utf-8")))
    except (OSError, ValueError, RecursionError, vol.Invalid) as err:
        _LOGGER.warning("The list of known devices cannot be read, so the editor has no hints: %s", err)
        return []


async def async_load(hass: HomeAssistant) -> None:
    """Read the file once for as long as Home Assistant runs."""
    hass.data[_KEY] = await hass.async_add_executor_job(read)


def facts(entries: list[dict[str, Any]], domain: str, manufacturer: str | None, model: str | None) -> dict[str, dict]:
    """What the entries say about a device: each fact with its source. The first entry that fits is the one."""
    found: dict[str, dict[str, Any]] = {}
    for entry in entries:
        if entry["integration"] != domain:
            continue
        if "manufacturer" in entry and entry["manufacturer"].casefold() != (manufacturer or "").casefold():
            continue
        if "model" in entry and not re.match(entry["model"], model or ""):
            continue
        for fact in FACTS:
            if fact in entry:
                found.setdefault(fact, {"value": entry[fact], "source": entry["source"]})
    return found


def hints(hass: HomeAssistant, device_id: str, rules: dict[str, dict[str, Any]]) -> dict[str, dict[str, Any]]:
    """What the editor may offer for this device. Whether it says anything new is for the editor to see.

    `rules` has the rule of every watched device, to know which of the others must stay on.
    """
    registry = dr.async_get(hass)
    device = registry.async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device else None
    if entry is None or entry.domain in NEVER_UNLOAD:
        return {}
    if (thing := hardware(registry, device)) is None:
        return {}
    found = facts(hass.data.get(_KEY, []), entry.domain, thing.manufacturer, thing.model)
    if ONE_THING in found:
        others = [d.id for d in devices_of_entry(registry, entry.entry_id, rules) if d.id != device_id]
        # Only from the thing itself: that a probe is off says nothing about the thermometer it is plugged into. Only
        # when a device would follow, and never when that would put one that must stay on in the same boat.
        if (
            above(device) is not None
            or all(d in rules for d in others)
            or any(rules.get(d, {}).get(CONF_RULE) == RULE_MUST_STAY_ON for d in others)
        ):
            del found[ONE_THING]
    return found
