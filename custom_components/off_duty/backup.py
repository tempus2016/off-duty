"""What Home Assistant's backups call before and after one is made.

The stored data in a backup must not look as if Home Assistant lost its power at that moment: whoever puts it back
one day would get a message about a power cut that never was. See power.py.
"""

from __future__ import annotations

from homeassistant.core import HomeAssistant

from .const import DOMAIN


async def _set(hass: HomeAssistant, backing_up: bool) -> None:
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        await entry.runtime_data.async_backing_up(backing_up)


async def async_pre_backup(hass: HomeAssistant) -> None:
    await _set(hass, True)


async def async_post_backup(hass: HomeAssistant) -> None:
    await _set(hass, False)
