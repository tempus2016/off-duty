"""Wakes a device over the network: Wake-on-LAN, for a rule that has `wake_lan`.

A device that sleeps with its network card on starts when that card sees its own hardware address sixteen times in a
row. This sends that, three times, as a broadcast in every network Home Assistant uses.

When it is sent (the manager decides, `_calls_for`):

- When somebody or something wakes the device: the panel, the card, the button, the action, voice. After its plug,
  when the wake has to turn that on first: a network card without power hears nothing.
- When the device comes back by itself and nothing says whether it is on: a time, a date, the sun, a calendar, a
  person, another device or what was set by hand ended. Not when the rule reads a plug or an entity: then the
  device, or its power, has just been seen coming on. And not for a pause, a trial or a rule that broke.

The address comes from the device in Home Assistant, at the moment of sending. It is never stored, logged or shown:
the editor only learns that there is one. Nothing ever answers this signal, so nobody can say that it arrived.
"""

from __future__ import annotations

import asyncio
import logging
import socket
from asyncio import sleep

from homeassistant.components import network
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr

from .const import (
    DOMAIN,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_DATES,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_MANUAL,
    RULE_ROOM,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TIMES,
    RULE_WEEKS,
)
from .devices import hardware

_LOGGER = logging.getLogger(__name__)

# The kinds of rule that say nothing about whether the device is on when they end.
UNSEEN = frozenset(
    {
        RULE_AWAY,
        RULE_CALENDAR,
        RULE_DATES,
        RULE_FOLLOWS,
        RULE_GONE,
        RULE_MANUAL,
        RULE_ROOM,
        RULE_SUN_DOWN,
        RULE_SWITCH,
        RULE_TIMES,
        RULE_WEEKS,
    }
)
# One can get lost, and nobody would know.
SIGNALS = 3
GAP_SECONDS = 1
# How long a network card needs at most after its plug was turned on.
POWER_SECONDS = 10
# The usual port. What listens looks for the address, not for the port.
PORT = 9
# A device has one network card for the cable and one for wireless. More than this is no device to wake.
MAX_ADDRESSES = 4
# Why nothing was sent, for the log. Never with an address.
NO_ADDRESS = "Home Assistant does not know its network card"
NOT_TAKEN = "The network did not take it"


@callback
def addresses(hass: HomeAssistant, device_id: str) -> list[bytes]:
    """The hardware addresses of the network cards of this device."""
    registry = dr.async_get(hass)
    device = hardware(registry, registry.async_get(device_id))
    if device is None or device.entry_type is dr.DeviceEntryType.SERVICE:
        return []
    found = {_address(value) for kind, value in device.connections if kind == dr.CONNECTION_NETWORK_MAC}
    known = sorted(address for address in found if address)
    return known if len(known) <= MAX_ADDRESSES else []


def _address(text: str) -> bytes | None:
    """An address as it is sent. None for anything but the address of one network card."""
    try:
        address = bytes.fromhex("".join(c for c in text if c not in ":-."))
    except ValueError:
        return None
    # The lowest bit of the first byte marks an address of many cards at once, as ff:ff:ff:ff:ff:ff is.
    return address if len(address) == 6 and any(address) and not address[0] & 1 else None


def signal(address: bytes) -> bytes:
    return b"\xff" * 6 + address * 16


@callback
def async_call(hass: HomeAssistant, device_id: str, reason: str, wait: float = 0) -> None:
    """Send the signal in the background, `wait` seconds from now. The manager of then writes in the log how it went.

    Outside the manager, so a reload of Off Duty in between loses nothing. One that is on its way is enough.
    """
    calls: dict[str, asyncio.Task[None]] = hass.data.setdefault(DOMAIN, {}).setdefault("calls", {})
    if device_id in calls:
        return

    async def call() -> None:
        try:
            if wait:
                await sleep(wait)
            wanted = addresses(hass, device_id)
            problem = "" if await _send(hass, wanted) else NOT_TAKEN if wanted else NO_ADDRESS
        finally:
            calls.pop(device_id, None)
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            entry.runtime_data.called(device_id, problem, reason)

    calls[device_id] = hass.async_create_background_task(call(), "off_duty wake over the network", eager_start=False)


async def _send(hass: HomeAssistant, wanted: list[bytes]) -> bool:
    """Send to these addresses. Whether the network took at least one signal for one of its networks."""
    sent = False
    if not wanted:
        return sent
    try:
        targets = await network.async_get_ipv4_broadcast_addresses(hass)
        with _socket() as sock:
            for number in range(SIGNALS):
                if number:
                    await sleep(GAP_SECONDS)
                for target in targets:
                    for address in wanted:
                        try:
                            # Without waiting: a datagram is taken at once or not at all.
                            sock.sendto(signal(address), (str(target), PORT))
                            sent = True
                        except OSError as err:
                            _LOGGER.debug("A signal to wake a device was not sent: %s", err.strerror)
    except OSError as err:
        _LOGGER.warning("Could not send a signal to wake a device: %s", err.strerror)
    return sent


def _socket() -> socket.socket:
    sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
    sock.setblocking(False)
    sock.setsockopt(socket.SOL_SOCKET, socket.SO_BROADCAST, 1)
    return sock
