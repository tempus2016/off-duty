"""The last versions of each rule, so somebody can see what a rule was and go back to it.

WHERE THEY COME FROM

A rule is changed in many ways: the editor, for several devices at once, a file that is imported, a suggestion, the
settings of Home Assistant, an undo. All of them change the options, and that starts Off Duty again. So there is one
place that looks, when Off Duty starts (`async_look`): is the newest version that is kept still the rule of today?
If not, the rule of today is one more version. A new way to change a rule needs nothing here.

What is not a change:

- a reload or a restart: the rule is the same;
- an entity that got another id. It is rewritten in every version (`renamed`), so an old one still works;
- an update of Off Duty that keeps rules in another shape: every version goes through the steps of migrate.py, as the
  rules themselves do.

A rule that is deleted takes its versions with it. For an undo they are in the copy of undo.py, and it puts them back
as they were: what was undone is no version.

WHERE THEY ARE KEPT

In a file of their own, `.storage/off_duty.history`. The stored data of Off Duty is written every few seconds when much
is going on, and this only when a rule changes. And a history that cannot be read must never keep Off Duty from
starting: without it the rules work as ever. An Off Duty from before this leaves the file alone.

    {"options_version": [1, 1],
     "rules": {"<device id>": [{"id": "...", "at": "2026-12-28T09:12:00+00:00", "rule": {...}}, ...],
               "label:seasonal": [...], "area:guest_room": [...]}}

The oldest first; the last one is the rule of today. `at` is None for a rule that was there before its versions were
kept: nobody knows since when. At most `MAX_VERSIONS` of a rule, and at most `MAX_SIZE` characters of all of them.

PRIVATE: a version has the note somebody wrote, the place where the device is kept, addresses and templates. They are
for administrators in the panel, and in no log, event, export or diagnostics.

This lives in `hass.data` for as long as Home Assistant runs, not with a manager: an entity can get another id while
Off Duty is starting, or could not start.
"""

from __future__ import annotations

import logging
from typing import Any
from uuid import uuid4

from homeassistant.config_entries import HANDLERS
from homeassistant.core import HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers.storage import Store
from homeassistant.util import dt as dt_util

from .const import CONF_DEVICES, CONF_GROUPS, CONF_LABEL, DOMAIN, STORAGE_KEY
from .groups import rule_of, target
from .migrate import ENTRY_STEPS, _run
from .rule_health import renamed

_LOGGER = logging.getLogger(__name__)

MAX_VERSIONS = 10
# Of all versions of all rules together. 200 rules with ten versions each are a tenth of this; only long templates
# come near it. The oldest versions go first, and never the rule of today.
MAX_SIZE = 4_000_000

type Version = dict[str, Any]


class _Store(Store[dict[str, Any]]):
    """A file from another minor version is used as it is: what is in it is looked at piece by piece anyway."""

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        return old_data


def key_of(group: dict[str, Any]) -> str:
    """What the rule of a label or a room is kept under."""
    return "{}:{}".format(*target(group))


def _all(devices: dict[str, dict], groups: list[dict]) -> dict[str, dict[str, Any]]:
    """Every rule of the options, by what it is kept under here."""
    return {**{key_of(group): rule_of(group) for group in groups}, **devices}


def _options_version() -> tuple[int, int]:
    flow = HANDLERS[DOMAIN]
    return flow.VERSION, flow.MINOR_VERSION


class History:
    def __init__(self, hass: HomeAssistant) -> None:
        self._store = _Store(hass, 1, f"{STORAGE_KEY}.history")
        self._loaded = False
        # The file is from a newer Off Duty, or could not be read: it stays as it is, and what changes from now on is
        # only known until Home Assistant stops.
        self._hands_off = False
        # There was no file: the rules of today were there before, and nobody knows since when.
        self._first = False
        self._dirty = False
        self._renames: list[tuple[str, str]] = []
        self._versions: dict[str, list[Version]] = {}

    async def _async_load(self) -> None:
        self._loaded = True
        try:
            data = await self._store.async_load()
        except (HomeAssistantError, OSError, ValueError, TypeError, KeyError) as err:
            # Said without what was wrong in the file itself: that may be private.
            _LOGGER.warning("The earlier versions of the rules could not be read: %s", type(err).__name__)
            self._hands_off = self._first = True
            return
        if data is None:
            self._first = True
            return
        found = data.get("rules") if isinstance(data, dict) else None
        self._versions = {
            key: good
            for key, versions in (found if isinstance(found, dict) else {}).items()
            if (good := [one for one in versions if _is_one(one)] if isinstance(versions, list) else [])
        }
        self._update(data.get("options_version") if isinstance(data, dict) else None)

    def _update(self, written: Any) -> None:
        """Bring versions an older Off Duty wrote up to the shape rules have now."""
        now = _options_version()
        try:
            old = (int(written[0]), int(written[1]))
        except (TypeError, ValueError, IndexError, KeyError):
            old = now
        if old >= now:
            return
        for key, versions in self._versions.items():
            for index, one in enumerate(versions):
                group = ":" in key
                options = (
                    {CONF_GROUPS: [{**one["rule"], CONF_LABEL: "x"}]} if group else {CONF_DEVICES: {"x": one["rule"]}}
                )
                try:
                    options = _run(ENTRY_STEPS, old, now, options)
                    rule = rule_of(options[CONF_GROUPS][0]) if group else options[CONF_DEVICES]["x"]
                except Exception as err:  # noqa: BLE001
                    # It stays as it was written. Going back to it is refused when it is no rule any more.
                    _LOGGER.warning("An earlier version of a rule could not be updated: %s", type(err).__name__)
                    continue
                versions[index] = {**one, "rule": rule}
        self._dirty = True

    async def async_look(self, devices: dict[str, dict], groups: list[dict]) -> None:
        """Off Duty starts with these rules: keep a version of each one that is not what it was."""
        if not self._loaded:
            await self._async_load()
        self._follow()
        rules = _all(devices, groups)
        now = dt_util.utcnow().isoformat()
        for key in [key for key in self._versions if key not in rules]:
            del self._versions[key]
            self._dirty = True
        for key, rule in rules.items():
            versions = self._versions.get(key, [])
            if versions and versions[-1]["rule"] == rule:
                continue
            one = {"id": uuid4().hex, "at": None if self._first else now, "rule": rule}
            # Another list, not this one with one more: the copy for an undo may hold it.
            self._versions[key] = [*versions, one][-MAX_VERSIONS:]
            self._dirty = True
        self._first = False
        if self._dirty:
            self._shorten()
            await self._async_save()

    def _shorten(self) -> None:
        """Drop the oldest versions while all of them together are too long."""
        # Not as JSON: a text that cannot be written must not keep Off Duty from starting.
        sizes = {one["id"]: len(repr(one)) for versions in self._versions.values() for one in versions}
        total = sum(sizes.values())
        if total <= MAX_SIZE:
            return
        earlier = [(one["at"] or "", key, one) for key, versions in self._versions.items() for one in versions[:-1]]
        for _, key, one in sorted(earlier, key=lambda item: item[0]):
            if total <= MAX_SIZE:
                break
            self._versions[key] = [other for other in self._versions[key] if other is not one]
            total -= sizes[one["id"]]

    async def _async_save(self) -> None:
        self._dirty = False
        if not self._hands_off:
            await self._store.async_save(self._data())

    @callback
    def _data(self) -> dict[str, Any]:
        return {"options_version": list(_options_version()), "rules": self._versions}

    @callback
    def async_renamed(self, pairs: list[tuple[str, str]]) -> None:
        """Entities got another id: that is no change of a rule. The rules themselves are rewritten in renames.py."""
        self._renames += pairs
        if not self._loaded:
            # Off Duty has not started yet. It is done when it does.
            return
        if self._follow() and not self._hands_off:
            self._dirty = False
            # A moment later: most of the time Off Duty starts again for this, and looks.
            self._store.async_delay_save(self._data, 2)

    def _follow(self) -> bool:
        pairs, self._renames = self._renames, []
        changed = False
        for key, versions in self._versions.items():
            now = versions
            for old, new in pairs:
                now = [{**one, "rule": renamed(one["rule"], old, new)} for one in now]
            # Two that only differed in the old id are the same now.
            now = [one for at, one in enumerate(now) if not at or one["rule"] != now[at - 1]["rule"]]
            if now != versions:
                self._versions[key] = now
                changed = self._dirty = True
        return changed

    def of(self, key: str) -> list[Version]:
        """The versions of a rule, the oldest first. The last one is the rule of today."""
        return list(self._versions.get(key, []))

    def earlier(self, key: str) -> int:
        """How many versions of a rule there are to go back to."""
        return max(0, len(self._versions.get(key, [])) - 1)

    @property
    def counts(self) -> dict[str, int]:
        """For the diagnostics: numbers, and nothing that is in them."""
        return {"rules": len(self._versions), "versions": sum(map(len, self._versions.values()))}

    def copy(self, keys: list[str] | None = None) -> dict[str, list[Version]]:
        """The versions of these rules, or of all, for an undo. A version is replaced, never changed in place."""
        return {key: list(versions) for key, versions in self._versions.items() if keys is None or key in keys}

    @callback
    def put_back(self, copy: dict[str, list[Version]]) -> None:
        """An undo puts these rules back: their versions are again what they were. Written when Off Duty starts again."""
        self._versions.update({key: list(versions) for key, versions in copy.items()})
        self._dirty = True

    async def async_remove(self) -> None:
        """Off Duty is removed, and every version with it."""
        self._versions, self._renames = {}, []
        self._loaded, self._first, self._dirty, self._hands_off = False, False, False, False
        await self._store.async_remove()


def _is_one(one: Any) -> bool:
    """The file is only a file: what is no version is left out."""
    return (
        isinstance(one, dict)
        and isinstance(one.get("id"), str)
        and isinstance(one.get("rule"), dict)
        and (one.get("at") is None or (isinstance(one["at"], str) and dt_util.parse_datetime(one["at"]) is not None))
    )


@callback
def history(hass: HomeAssistant) -> History:
    data = hass.data.setdefault(DOMAIN, {})
    if "history" not in data:
        data["history"] = History(hass)
    return data["history"]
