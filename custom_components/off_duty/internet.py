"""Whether the internet is there, by one entity somebody chose, and which devices need it.

Off Duty asks nobody on the internet itself. The setting names a binary sensor that is on while there is a
connection: Home Assistant's own Ping, or the one of a router. Without it nothing here does anything.

While that sensor says "off", the devices of integrations that work through the cloud (`iot_class` of the
integration begins with "cloud") share one alert when they go missing: see causes.py. A device at home is never
in it.

A cloud device and that sensor rarely change in the same second. So the first alert of a cloud device waits
`WAIT_SECONDS` at most for the sensor, and not at all when the sensor has had its time already: see `may_follow`.

A sensor that is unavailable, unknown or gone says nothing about the internet. Then every alert is as if there
was no setting, and an alert about the internet that is open ends when one of its devices is back.
"""

from __future__ import annotations

from datetime import datetime, timedelta

from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import IntegrationNotLoaded, async_get_loaded_integration

from .const import DOMAIN, TICK_SECONDS

WAIT_SECONDS = 60
_CONNECTIVITY = "connectivity"

# Why something cannot say whether the internet is there, as error keys.
INTERNET_GONE = "internet_gone"
INTERNET_KIND = "internet_kind"
INTERNET_CLOUD = "internet_cloud"
INTERNET_UNLOADS = "internet_unloads"


def is_up(hass: HomeAssistant, entity_id: str) -> bool | None:
    """What the sensor says: True, False, or None when it says nothing."""
    state = hass.states.get(entity_id) if entity_id else None
    return {"on": True, "off": False}.get(state.state) if state else None


def _in_the_cloud(hass: HomeAssistant, domain: str) -> bool:
    try:
        iot_class = async_get_loaded_integration(hass, domain).iot_class
    except IntegrationNotLoaded:
        return False
    return bool(iot_class and iot_class.startswith("cloud"))


def needs_internet(hass: HomeAssistant, device_id: str) -> bool:
    """Whether the integration of the device says that it works through the cloud. When in doubt it does not."""
    device = dr.async_get(hass).async_get(device_id)
    entry = hass.config_entries.async_get_entry(device.config_entry_id) if device and device.config_entry_id else None
    return entry is not None and _in_the_cloud(hass, entry.domain)


def may_follow(hass: HomeAssistant, entity_id: str, gone_since: datetime, due: datetime, now: datetime) -> bool:
    """Whether the sensor may still be about to say that the internet is down, so that the alert is worth a wait.

    Not when it says nothing, and not when it said "on" all along, also `WAIT_SECONDS` after the device went: it
    looked by then. The last pass before the time is up is the one that tells, so it is never more than that.
    """
    state = hass.states.get(entity_id) if entity_id else None
    if state is None or state.state != "on":
        return False
    wait = timedelta(seconds=WAIT_SECONDS)
    if state.last_changed <= gone_since and state.last_reported >= gone_since + wait:
        return False
    return now + timedelta(seconds=TICK_SECONDS) <= due + wait


def refused_internet(hass: HomeAssistant, entity_id: str, unloads: set[str]) -> str | None:
    """Why this entity cannot say whether the internet is there, as an error key, or None.

    `unloads`: the config entries Off Duty may unload.
    """
    entity = er.async_get(hass).async_get(entity_id)
    state = hass.states.get(entity_id)
    if state is None and (entity is None or entity.disabled_by is not None):
        return INTERNET_GONE
    kind = state.attributes.get("device_class") if state else None
    if entity is not None:
        kind = kind or entity.device_class or entity.original_device_class
        if entity.platform == DOMAIN:
            return INTERNET_KIND
        if entity.config_entry_id in unloads:
            return INTERNET_UNLOADS
        if _in_the_cloud(hass, entity.platform):
            return INTERNET_CLOUD
    # A helper made with a template often has no class.
    return None if kind in (None, _CONNECTIVITY) else INTERNET_KIND
