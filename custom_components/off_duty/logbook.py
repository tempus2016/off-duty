"""What Home Assistant's activity (the logbook) says about a script Off Duty started, and about what that did."""

from __future__ import annotations

from collections.abc import Callable
from typing import Any

from homeassistant.core import HomeAssistant, callback

from .const import DOMAIN, EVENT_SCRIPT


@callback
def async_describe_events(
    hass: HomeAssistant, async_describe_event: Callable[[str, str, Callable[[Any], dict[str, Any]]], None]
) -> None:
    @callback
    def describe(event: Any) -> dict[str, Any]:
        name = event.data.get("name")
        why = f"{name} goes off duty" if event.data.get("when") == "before" else f"{name} is back"
        # In English, as every line an integration writes there.
        return {"name": "Off Duty", "message": f"started {event.data.get('entity_id')} because {why}"}

    async_describe_event(DOMAIN, EVENT_SCRIPT, describe)
