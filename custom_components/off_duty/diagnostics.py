"""Diagnostics: the watched devices, their state and the action log."""

from __future__ import annotations

from typing import Any

from homeassistant.core import HomeAssistant

from . import OffDutyConfigEntry
from .manager import unloaded_entries


async def async_get_config_entry_diagnostics(hass: HomeAssistant, entry: OffDutyConfigEntry) -> dict[str, Any]:
    manager = entry.runtime_data
    return {
        "options": dict(entry.options),
        "devices": {
            device_id: {
                **manager.attributes(state),
                "name": state.name,
                "off_duty": state.off_duty,
                "missing": state.missing,
                "entry_id": state.entry_id,
            }
            for device_id, state in manager.devices.items()
        },
        "overrides": manager.overrides,
        "unloaded": {
            k: {"setup_at": v["setup_at"].isoformat() if v.get("setup_at") else None}
            for k, v in unloaded_entries(hass).items()
        },
        "log": manager.log[-50:],
    }
