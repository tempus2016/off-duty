"""The versions of what Off Duty keeps, and the steps from one version to the next.

Off Duty keeps two things:

- the stored data (`.storage/off_duty`): the log and what it knows about each device. Its version
  is `STORAGE_VERSION`.`STORAGE_MINOR_VERSION` in `const.py`;
- the config entry: the rules and settings, in its options. Its version is `VERSION`.`MINOR_VERSION`
  of `OffDutyConfigFlow`.

HOW TO CHANGE THE SHAPE OF EITHER ONE

1. Raise the version by one:
   - the minor version when the older Off Duty can still work with the new shape (a new key, a new
     value it ignores). Home Assistant lets the older code load such data after a downgrade.
   - the major version (and put the minor one back to 1) when it cannot. Home Assistant then refuses
     to give the data to older code, and Off Duty does not start there until it is updated again.
2. Add a step to `STORE_STEPS` or `ENTRY_STEPS` below: `((major, minor), function)`, where the version
   is the one the step produces. Keep the list in order. The function gets the old dictionary and
   returns the new one; it has no Home Assistant objects and must not wait for anything.
3. A step must also accept data that already has the new shape, in part or in whole: after a
   downgrade and a second update it runs again, on what the older code wrote in between.
4. Add the old shape as a new fixture in `tests/fixtures/` and extend `tests/test_migrate.py`. Never
   edit a fixture that is there already: each one is what a released version really wrote.

Nothing else is needed. Before a step changes anything, a copy of the old data is saved next to it in
`.storage` (`off_duty.backup_store_v1_1`, `off_duty.backup_options_v1_1`), and Off Duty's own log gets a
line. A step that raises leaves the old data untouched.
"""

from __future__ import annotations

import logging
from collections.abc import Callable
from copy import deepcopy
from pathlib import Path
from typing import Any

from homeassistant.config_entries import HANDLERS, ConfigEntry
from homeassistant.core import HomeAssistant
from homeassistant.helpers.storage import Store

from .const import DOMAIN, STORAGE_KEY, STORAGE_MINOR_VERSION, STORAGE_VERSION

_LOGGER = logging.getLogger(__name__)

type Version = tuple[int, int]
type Step = Callable[[dict[str, Any]], dict[str, Any]]

# The stored data. No step yet: 1.1 is the first shape there is.
STORE_STEPS: list[tuple[Version, Step]] = []

# The options of the config entry (its data is empty). No step yet either.
ENTRY_STEPS: list[tuple[Version, Step]] = []

STORE = "store"
OPTIONS = "options"
BACKUP_PREFIX = f"{STORAGE_KEY}.backup_"


def text(version: Version) -> str:
    return f"{version[0]}.{version[1]}"


def updates(hass: HomeAssistant) -> list[dict[str, str]]:
    """What was updated since the manager last looked, for one line each in Off Duty's log."""
    return hass.data.setdefault(DOMAIN, {}).setdefault("updated", [])


def _run(steps: list[tuple[Version, Step]], old: Version, new: Version, data: dict[str, Any]) -> dict[str, Any]:
    data = deepcopy(data)
    for version, step in steps:
        if old < version <= new:
            data = step(data)
    return data


async def _keep_copy(hass: HomeAssistant, what: str, version: Version, data: dict[str, Any]) -> None:
    """Save the data as it was, under its own version. A copy of that version from before is replaced."""
    major, minor = version
    copy: Store[dict[str, Any]] = Store(hass, major, f"{BACKUP_PREFIX}{what}_v{major}_{minor}", minor_version=minor)
    await copy.async_save(data)


class OffDutyStore(Store[dict[str, Any]]):
    """The stored data, brought up to this version when an older Off Duty wrote it.

    Data with a higher major version is never given to this code: Home Assistant raises
    UnsupportedStorageVersionError and leaves the file alone.
    """

    def __init__(self, hass: HomeAssistant) -> None:
        super().__init__(hass, STORAGE_VERSION, STORAGE_KEY, minor_version=STORAGE_MINOR_VERSION)

    async def _async_migrate_func(
        self, old_major_version: int, old_minor_version: int, old_data: dict[str, Any]
    ) -> dict[str, Any]:
        old, new = (old_major_version, old_minor_version), (self.version, self.minor_version)
        if old > new:
            # A downgrade within the same major version. This code can work with the data, but it writes
            # the file again in its own shape, and Home Assistant gives it the lower version.
            await _keep_copy(self.hass, STORE, old, old_data)
            _LOGGER.warning(
                "The stored data is from a newer Off Duty (version %s, this one writes %s). It is used as it is. "
                "A copy is saved as %s%s_v%s_%s in .storage",
                text(old),
                text(new),
                BACKUP_PREFIX,
                STORE,
                *old,
            )
            return old_data
        data = _run(STORE_STEPS, old, new, old_data)
        await _keep_copy(self.hass, STORE, old, old_data)
        updates(self.hass).append({"what": STORE, "old": text(old), "new": text(new)})
        return data

    async def async_remove(self) -> None:
        """Remove the stored data, and the copies of older versions with it."""
        await super().async_remove()

        def remove_copies() -> None:
            for path in Path(self.path).parent.glob(f"{BACKUP_PREFIX}*"):
                path.unlink(missing_ok=True)

        await self.hass.async_add_executor_job(remove_copies)


async def async_migrate_entry(hass: HomeAssistant, entry: ConfigEntry) -> bool:
    """Bring the rules and settings of an older Off Duty up to this version."""
    flow = HANDLERS[DOMAIN]
    old, new = (entry.version, entry.minor_version), (flow.VERSION, flow.MINOR_VERSION)
    if old[0] > new[0]:
        _LOGGER.error(
            "The rules and settings are from a newer Off Duty (version %s, this one knows %s) and cannot be used. "
            "Nothing was changed: update Off Duty again, or restore the backup from before the update",
            text(old),
            text(new),
        )
        return False
    if old > new:
        # A downgrade within the same major version: this code can work with them. They are left as they are.
        _LOGGER.info("The rules and settings are from a newer Off Duty (version %s): used as they are", text(old))
        return True
    options = _run(ENTRY_STEPS, old, new, dict(entry.options))
    # Home Assistant keeps no copy of an entry itself, and the rules are what nobody wants to make again.
    await _keep_copy(hass, OPTIONS, old, {"data": dict(entry.data), "options": dict(entry.options)})
    hass.config_entries.async_update_entry(entry, options=options, version=new[0], minor_version=new[1])
    updates(hass).append({"what": OPTIONS, "old": text(old), "new": text(new)})
    return True
