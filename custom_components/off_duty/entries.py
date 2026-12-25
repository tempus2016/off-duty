"""Setting up and unloading config entries without waiting for ever.

Home Assistant puts no limit on how long an integration may take to start or to stop, and one that connects
without a timeout can hang for hours. Off Duty looks at its devices one pass at a time, so waiting for that
one would leave every other device alone: no alert for a freezer, nothing set up again.
"""

from __future__ import annotations

import asyncio
import logging
from collections.abc import Callable, Coroutine
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN

_LOGGER = logging.getLogger(__name__)

# How long one pass waits for one integration, in seconds. It goes on by itself after that.
LIMIT = 30


def busy_entries(hass: HomeAssistant) -> dict[str, asyncio.Task[bool]]:
    """Entries that were still starting or stopping when Off Duty stopped waiting for them.

    Off Duty leaves them alone until that is over. Kept in hass.data: a reload of Off Duty does not end it.
    """
    return hass.data.setdefault(DOMAIN, {}).setdefault("busy", {})


async def async_in_time(
    hass: HomeAssistant, entry_id: str, call: Coroutine[Any, Any, bool], late: Callable[[], None] | None = None
) -> bool | None:
    """Wait for `call`, which starts or stops this entry. None when it takes longer than LIMIT: it is not cancelled.

    `late` is called when one that took longer worked in the end.
    """
    task = hass.async_create_task(call, f"off_duty {entry_id}")
    if not task.done():
        await asyncio.wait({task}, timeout=LIMIT)
    if task.done():
        return task.result()
    entry = hass.config_entries.async_get_entry(entry_id)
    _LOGGER.warning("%s takes longer than %s s to start or stop, not waiting for it", entry and entry.title, LIMIT)
    busy = busy_entries(hass)
    busy[entry_id] = task

    @callback
    def over(task: asyncio.Task[bool]) -> None:
        busy.pop(entry_id, None)
        if task.cancelled():
            return
        if err := task.exception():
            _LOGGER.warning("%s could not start or stop: %s", entry and entry.title, err)
        elif task.result() and late:
            late()

    task.add_done_callback(over)
    return None
