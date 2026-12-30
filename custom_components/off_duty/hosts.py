"""Finds the address of a device on the home network, for the no_answer rule.

Home Assistant has no one place for it, so this looks where it usually is: the settings of the device's
integration, a router that tracks the device by its MAC address, and the device's own web page. Only an
address a rule may ask is taken (pings.py), and only one that is this device's: the host of an integration
with many devices is the hub's. Nothing is asked here, and the address is never kept: a router can hand out another one.
"""

from __future__ import annotations

from collections.abc import Iterator
from typing import Any
from urllib.parse import urlsplit

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, State, callback
from homeassistant.helpers import device_registry as dr

from .const import NEVER_UNLOAD
from .devices import hardware, is_own_entity, siblings
from .pings import clean_host, refused_host

# Where integrations keep the address of their device.
_KEYS = ("host", "hostname", "ip_address", "ip", "address", "url")


def host_in(value: Any) -> str | None:
    """The host in a setting: an address, a name, either with a port, or a web address. None for one a rule cannot ask."""
    if not isinstance(value, str) or not (text := clean_host(value)):
        return None
    if text.startswith("homeassistant://"):
        return None  # a page of Home Assistant's own
    if refused_host(text) is not None:
        try:
            text = urlsplit(text if "://" in text else f"//{text}").hostname or ""
        except ValueError:
            return None
        if refused_host(text) is not None:
            return None
    # Home Assistant itself, which always answers.
    return None if text == "localhost" else text


def _in_settings(entry: ConfigEntry) -> Iterator[Any]:
    for settings in (entry.options, entry.data):
        yield from (settings.get(key) for key in _KEYS)


def _trackers(hass: HomeAssistant, device: dr.DeviceEntry) -> Iterator[State]:
    """The device trackers of a router that see this device, by its MAC address."""
    macs = {dr.format_mac(mac) for kind, mac in device.connections if kind == dr.CONNECTION_NETWORK_MAC}
    for state in hass.states.async_all("device_tracker") if macs else ():
        mac = state.attributes.get("mac")
        if isinstance(mac, str) and dr.format_mac(mac) in macs:
            yield state


@callback
def find_trackers(hass: HomeAssistant, device_id: str) -> list[str]:
    """The device trackers of other integrations that say whether this device is on the network."""
    registry = dr.async_get(hass)
    if (device := hardware(registry, registry.async_get(device_id))) is None:
        return []
    return [s.entity_id for s in _trackers(hass, device) if not is_own_entity(hass, device_id, s.entity_id)]


@callback
def find_tracker(hass: HomeAssistant, device_id: str) -> str | None:
    """The first of those, or None."""
    return next(iter(find_trackers(hass, device_id)), None)


@callback
def find_host(hass: HomeAssistant, device_id: str) -> str | None:
    """The address of this device, or None when Home Assistant does not know it."""
    registry = dr.async_get(hass)
    # A channel of a relay is at the address of the relay.
    device = hardware(registry, registry.async_get(device_id))
    if device is None or device.entry_type is dr.DeviceEntryType.SERVICE:
        return None
    entry = hass.config_entries.async_get_entry(device.config_entry_id)
    # The device the entry connects to: the only one, or the one all the others are reached through. The address
    # of a hub is not the address of its devices.
    main = (entry is None or entry.domain not in NEVER_UNLOAD) and all(
        other.via_device_id == device.id for other in siblings(hass, device.id)
    )
    if entry and main and (host := next(filter(None, map(host_in, _in_settings(entry))), None)):
        return host
    for state in _trackers(hass, device):
        if host := host_in(state.attributes.get("ip")):
            return host
    return host_in(device.configuration_url) if main else None
