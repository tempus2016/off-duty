"""Undo: a rule that was deleted can be put back for a short time, with what Off Duty knew about its devices.

The rules of several devices that were deleted in one go are one thing to put back: all of them, or none.

Deleting a rule changes the options, and that reloads Off Duty. The new manager has no state for a device
without a rule, and writes the store without it: `since`, the waits, the tries, when the rule was last used,
what was set by hand, a trial, work on a must-stay-on device are all gone a moment after the delete.

So the delete keeps a copy here: the rule as the options had it (every key, also ones this version does not
know), and for each device that had it what `DeviceState.saved` returned, its override and its switch. The copy
lives in `hass.data`: not in the manager, which is gone with the reload, and not in the store, so a restart
of Home Assistant forgets it. After `KEEP` it is dropped.

Putting it back (`off_duty/undo` in websocket.py) hands the states to the manager that is about to stop
(`OffDutyManager.bring_back`), which writes them to the store with its own. Then the options get the rule
again, Off Duty reloads, and the next manager carries on from the store as after any reload.

What somebody did in the meantime wins over the copy. Work on a must-stay-on device that was started or
ended since stays as it is now (`OffDutyManager.bring_back`), and so does what was set by hand since
(`by_hand`): putting an older state over those would end a maintenance while somebody has their hands in the
device, and Off Duty would switch it on.

A mode (modes.py) that was deleted comes back as it was, also when it was on, by hand or by itself. It has nothing to do with a rule: only the
mode is in the copy.

The earlier versions of a rule (versions.py) go with it, and are in the copy as well. So does what its NFC tags do
(tags.py): that comes back but for a tag somebody linked with something else meanwhile.

Not brought back, because Off Duty never kept it per rule: the log is as it happened (it shows the
integration being set up and unloaded again), and an alert that was open is raised again without a new
notification.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import CONF_RULE, DOMAIN, RULE_SWITCH
from .groups import target
from .modes import saved
from .saved_conditions import saved as saved_conditions
from .saved_conditions import used_of
from .tags import saved as saved_tags
from .versions import history, key_of

if TYPE_CHECKING:
    from .manager import OffDutyManager

# How long a deleted rule is kept. The panel offers the undo for 10 seconds; the rest is for a slow
# connection, and for somebody who reaches the button with the keyboard just in time.
KEEP = timedelta(seconds=30)


@dataclass
class Deleted:
    """A rule that was deleted, and what Off Duty knew about its devices at that moment."""

    until: datetime
    # The rules of devices that were deleted in one go, as the options had them: one, or several chosen together.
    rules: dict[str, dict[str, Any]] = field(default_factory=dict)
    # Or the rule of a label or a room, as the options had it, and its place in the list: the first one wins.
    group: dict[str, Any] | None = None
    index: int = 0
    # For each device that had the rule: what its state would have written to the store.
    states: dict[str, dict[str, Any]] = field(default_factory=dict)
    overrides: dict[str, dict[str, Any]] = field(default_factory=dict)
    switches: dict[str, bool] = field(default_factory=dict)
    # Or an import: the options as they were before it, and as it left them. See transfer.py.
    # Not in a repr: the options also have the address of the outside watchdog, and tokens of other houses.
    options: dict[str, Any] | None = field(default=None, repr=False)
    after: dict[str, Any] | None = field(default=None, repr=False)
    # What was set by hand for those devices right after the import: it ends that for a rule of another kind.
    left: dict[str, dict[str, Any]] | None = None
    # Or a mode, as the options had it, its place in the list, and since when it was on. See modes.py.
    mode: dict[str, Any] | None = None
    mode_since: datetime | None = None
    # And what it remembers about starting by itself. See auto_modes.py.
    mode_auto: dict[str, Any] | None = None
    # The saved conditions those rules use, as the options had them: one can be deleted as well meanwhile. Or the one that
    # was deleted itself, with nothing else in here. See saved_conditions.py.
    saved: list[dict[str, Any]] = field(default_factory=list)
    # What the NFC tags of those devices do. See tags.py.
    tags: list[dict[str, str]] = field(default_factory=list)
    # The earlier versions of those rules. See versions.py.
    versions: dict[str, list[dict[str, Any]]] = field(default_factory=dict)


@callback
def _kept(hass: HomeAssistant) -> dict[str, Deleted]:
    """What can still be put back, by the key the panel got. What is too old is dropped here."""
    kept: dict[str, Deleted] = hass.data.setdefault(DOMAIN, {}).setdefault("undo", {})
    now = dt_util.utcnow()
    for key in [key for key, deleted in kept.items() if deleted.until <= now]:
        del kept[key]
    return kept


def _remember(hass: HomeAssistant, manager: OffDutyManager, deleted: Deleted, device_ids: list[str]) -> str:
    for device_id in device_ids:
        state = manager.devices[device_id]
        deleted.states[device_id] = state.saved()
        if device_id in manager.overrides:
            deleted.overrides[device_id] = dict(manager.overrides[device_id])
        if state.rule.get(CONF_RULE) == RULE_SWITCH:
            deleted.switches[device_id] = state.switch_on
    # Of an import every rule: it puts all of them back.
    only = (
        None if deleted.options is not None else [*deleted.rules, *([key_of(deleted.group)] if deleted.group else [])]
    )
    deleted.versions = history(hass).copy(only)
    if deleted.rules or deleted.group:
        deleted.saved = used_of(manager.entry.options, [*deleted.rules.values(), deleted.group or {}])
    deleted.tags = [link for link in saved_tags(manager.entry.options) if link["device"] in device_ids]
    key = uuid4().hex
    _kept(hass)[key] = deleted
    return key


@callback
def remember_device(hass: HomeAssistant, manager: OffDutyManager, device_id: str) -> str | None:
    """Keep the rule of a device that is about to be deleted. Returns the key to put it back with."""
    return remember_devices(hass, manager, [device_id])


@callback
def remember_devices(hass: HomeAssistant, manager: OffDutyManager, device_ids: list[str]) -> str | None:
    """Keep the rules of devices that are about to be deleted together. Returns the one key to put them back with."""
    watched = manager.watched
    rules = {device_id: watched[device_id] for device_id in device_ids if device_id in watched}
    if not rules:
        return None
    deleted = Deleted(dt_util.utcnow() + KEEP, rules=rules)
    return _remember(hass, manager, deleted, [device_id for device_id in rules if device_id in manager.devices])


@callback
def remember_group(hass: HomeAssistant, manager: OffDutyManager, wanted: tuple[str, str]) -> str | None:
    """Keep the rule of a label or a room that is about to be deleted. Returns the key to put it back with."""
    groups = manager.groups
    index = next((at for at, group in enumerate(groups) if target(group) == wanted), None)
    if index is None:
        return None
    deleted = Deleted(dt_util.utcnow() + KEEP, group=groups[index], index=index)
    mine = [k for k, s in manager.devices.items() if s.source and (s.source.kind, s.source.id) == wanted]
    return _remember(hass, manager, deleted, mine)


@callback
def remember_mode(hass: HomeAssistant, manager: OffDutyManager, mode_id: str) -> str | None:
    """Keep a mode that is about to be deleted. Returns the key to put it back with."""
    index, mode = next(
        ((at, one) for at, one in enumerate(saved(manager.entry.options)) if one["id"] == mode_id), (0, None)
    )
    if mode is None:
        return None
    since = manager.modes.on.get(mode_id)
    auto = manager.auto_modes.saved().get(mode_id)
    deleted = Deleted(dt_util.utcnow() + KEEP, mode=mode, index=index, mode_since=since, mode_auto=auto)
    return _remember(hass, manager, deleted, [])


@callback
def remember_saved(hass: HomeAssistant, manager: OffDutyManager, saved_id: str) -> str:
    """Keep a saved condition that is about to be deleted. Returns the key to put it back with."""
    mine = [one for one in saved_conditions(manager.entry.options) if one["id"] == saved_id]
    return _remember(hass, manager, Deleted(dt_util.utcnow() + KEEP, saved=mine), [])


@callback
def remember_import(hass: HomeAssistant, manager: OffDutyManager, after: dict[str, Any], replaced: list[str]) -> str:
    """Keep the rules and settings as they are just before an import changes them. Returns the key to undo it with.

    With what Off Duty knows about the devices whose rule the import replaces, and what was set by hand for
    them: the manager that follows may drop that for a rule of another kind.
    """
    deleted = Deleted(dt_util.utcnow() + KEEP, options=dict(manager.entry.options), after=after)
    return _remember(hass, manager, deleted, [device_id for device_id in replaced if device_id in manager.devices])


@callback
def by_hand(deleted: Deleted, manager: OffDutyManager, back: list[str]) -> dict[str, dict[str, Any]]:
    """What was set by hand before, for the devices where nobody set or ended anything by hand since.

    A device that is still watched (by the imported rule, or by the rule of its label or room) can be set by
    hand, or woken, after the copy was taken. Then what it has now stays.
    """
    then = deleted.overrides if deleted.left is None else deleted.left
    return {
        device_id: override
        for device_id, override in deleted.overrides.items()
        if device_id in back
        and (device_id not in manager.devices or manager.overrides.get(device_id) == then.get(device_id))
    }


@callback
def kept(hass: HomeAssistant, key: str) -> Deleted | None:
    """The deleted rule this key is for, while it can still be put back."""
    return _kept(hass).get(key)


@callback
def forget(hass: HomeAssistant, key: str) -> None:
    _kept(hass).pop(key, None)
