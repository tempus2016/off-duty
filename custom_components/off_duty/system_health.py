"""What Off Duty says on Home Assistant's system information page.

A few figures, worked out from what is in memory: nothing is read from disk or from the recorder. The
page is copied into issue reports, so it names no device and no entity.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.util import dt as dt_util

from .const import DOMAIN, PANEL_URL_PATH

if TYPE_CHECKING:
    from homeassistant.components.system_health import SystemHealthRegistration

    from .manager import OffDutyManager

# The lines of Off Duty's own log that say something went wrong, and what the page says about each. The
# last one of these is "the last error": the log is stored, so it is still known after a restart.
ERRORS: dict[str, str] = {
    "unload_failed": "An integration could not be unloaded",
    "set_up_failed": "An integration did not start",
    "not_back": "A device did not come back",
    "missing": "A device that must stay on went missing",
    "cause": "Several devices that must stay on went missing together",
    "switched_off": "A device that must stay on was switched off",
    "value_wrong": "A value of a device that must stay on was past its limit",
    "stuck": "A value of a device that must stay on was stuck",
    "turn_on_failed": "A switch could not be turned on",
    "notify_failed": "A notification could not be sent",
}
WEEK = timedelta(days=7)


@callback
def async_register(hass: HomeAssistant, register: SystemHealthRegistration) -> None:
    """Called by Home Assistant once, the first time somebody opens the page."""
    register.async_register_info(system_health_info, f"/{PANEL_URL_PATH}")


def last_error(log: list[dict[str, Any]]) -> dict[str, Any] | None:
    """The last line of the log that is an error: when, and which kind. No device and no reason."""
    for line in reversed(log):
        if isinstance(line, dict) and line.get("action") in ERRORS:
            return {"at": line.get("at"), "action": line["action"]}
    return None


def counts(manager: OffDutyManager, now: datetime) -> dict[str, int]:
    """How many devices are watched, off duty, unloaded and so on."""
    states = list(manager.devices.values())
    must = [s for s in states if s.must_stay_on]
    since = (now - WEEK).isoformat()
    return {
        "watched": len(states),
        "off_duty": sum(s.off_duty for s in states),
        "unloaded": sum(s.unloaded for s in states),
        "must_stay_on": len(must),
        "need_attention": sum(
            s.missing or s.switched_off or s.battery_low or s.quiet or s.value_wrong or s.stuck or s.signal_weak
            for s in must
        ),
        "worked_on": sum(s.maintenance for s in must),
        "not_back": sum(s.not_back for s in states),
        "on_trial": sum(s.on_trial for s in states),
        "rule_problems": sum(bool(s.problem or s.health) for s in states),
        # Counted from the log, which keeps a limited number of lines: in a very busy week it is "at least".
        "turned_on_this_week": sum(
            line.get("action") == "turned_on" and str(line.get("at") or "") >= since for line in manager.log
        ),
    }


def _when(at: datetime | None, now: datetime) -> str:
    """A moment in local time, as short as it can be said."""
    if at is None:
        return "?"
    at, now = dt_util.as_local(at), dt_util.as_local(now)
    if at.date() == now.date():
        return f"Today {at:%H:%M}"
    if timedelta(0) <= now - at < timedelta(days=6):
        return f"{at:%a %H:%M}"
    return f"{at:%Y-%m-%d %H:%M}"


def _last_scan(manager: OffDutyManager, now: datetime) -> str:
    scanner = manager.scanner
    if not scanner.enabled:
        return "Switched off"
    if scanner.at is None:
        return "Not yet"
    parts = [_when(scanner.at, now)]
    if scanner.took is not None:
        parts.append(f"{scanner.took:.1f} s")
    parts.append(f"{len(scanner.items)} found")
    return " · ".join(parts)


def _info(manager: OffDutyManager) -> dict[str, Any]:
    now = dt_util.utcnow()
    count = counts(manager, now)
    must = count["must_stay_on"]
    if not must:
        stay_on = "0"
    elif count["need_attention"]:
        stay_on = f"{must}, {count['need_attention']} need attention"
    else:
        stay_on = f"{must}, all fine"
    error = last_error(manager.log)
    if error:
        at = dt_util.parse_datetime(str(error["at"] or ""))
        error_text = f"{_when(at, now)} · {ERRORS[error['action']]}"
    else:
        error_text = "None"
    return {
        "watched": count["watched"],
        "off_duty": f"{count['off_duty']} ({count['unloaded']} unloaded)",
        "must_stay_on": stay_on,
        "last_scan": _last_scan(manager, now),
        "last_error": error_text,
        "turned_on": count["turned_on_this_week"],
    }


async def system_health_info(hass: HomeAssistant) -> dict[str, Any]:
    """The lines for the page. Never raises: Off Duty may be reloading, or may not have started."""
    try:
        entries = hass.config_entries.async_entries(DOMAIN)
        if not entries:
            return {"status": "Not set up"}
        entry = entries[0]
        manager = getattr(entry, "runtime_data", None)
        if entry.state is not ConfigEntryState.LOADED or manager is None:
            return {"status": f"Not running ({entry.state.value})"}
        return _info(manager)
    except Exception as err:  # noqa: BLE001 - the page is for when things are wrong: it must still open
        return {"status": f"Could not be read ({type(err).__name__})"}
