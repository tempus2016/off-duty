"""Asks hosts on the home network whether they answer, for the no_answer rule and for the end of a boot delay.

A ping is sent to every host once a minute, on its own schedule: the rules only read the last answer, so a
host that is slow to answer never holds up the other devices. A ping that could not be sent (the name is
not known, no permission) is not "no answer": a typing mistake must not unload anything.

While the boot delay of a device runs, its address can be asked every few seconds: see `Arrival`.

Off Duty must not become something that pings the internet every minute. A host is checked when its rule
is saved, and its name is looked up before every ping: an address outside the home network is never pinged.
"""

from __future__ import annotations

import asyncio
import ipaddress
import logging
import re
import socket
from collections.abc import Callable, Collection, Coroutine
from dataclasses import dataclass
from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntry
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.event import async_call_later, async_track_time_interval
from homeassistant.util import dt as dt_util
from icmplib import ICMPLibError, SocketPermissionError, async_ping

from .const import (
    DOMAIN,
    HOST_INVALID,
    HOST_OUTSIDE,
    MAX_HOST_LENGTH,
    PING_FAILED,
    PING_NO_NAME,
    PING_NO_PERMISSION,
    PING_OUTSIDE,
)

_LOGGER = logging.getLogger(__name__)

INTERVAL = timedelta(seconds=60)
# Two requests half a second apart: one lost packet on the Wi-Fi is not a device that is off.
PING_COUNT = 2
PING_INTERVAL = 0.5
PING_TIMEOUT = 1
LOOKUP_TIMEOUT = 5
# During a boot delay: the seconds between two pings, and how long after the first answer it has to answer again.
ARRIVAL_SECONDS = 5
ARRIVAL_SURE_SECONDS = 3
# A host of a no_answer rule that was silent this long ago at most has only just come back.
QUIET_LATELY = INTERVAL + timedelta(seconds=30)

# Private and link-local addresses, and the range providers and VPNs share out (100.64.0.0/10).
OWN_NETWORKS = tuple(
    ipaddress.ip_network(network)
    for network in ("10.0.0.0/8", "172.16.0.0/12", "192.168.0.0/16", "169.254.0.0/16", "100.64.0.0/10")
) + (ipaddress.ip_network("fc00::/7"), ipaddress.ip_network("fe80::/10"))
# Names that only exist inside a home network. A name without a dot is one of those too.
OWN_ENDINGS = (".local", ".lan", ".home", ".home.arpa", ".internal")
_NAME = re.compile(r"^(?=.*[a-z])[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?(\.[a-z0-9]([a-z0-9-]{0,61}[a-z0-9])?)*$")


# What comes after the % of a link-local address: fe80::1%eth0.
_ZONE = re.compile(r"^fe[0-9a-f:]*%[a-z0-9_-]{1,15}$")


def _address(text: str) -> ipaddress.IPv4Address | ipaddress.IPv6Address | None:
    try:
        address = ipaddress.ip_address(text.split("%")[0])
    except ValueError:
        return None
    return getattr(address, "ipv4_mapped", None) or address


def own_network(text: str) -> bool:
    """True for an address of a home network: private or link-local, never one of the internet."""
    address = _address(text)
    return address is not None and any(
        address in network for network in OWN_NETWORKS if network.version == address.version
    )


def clean_host(text: str) -> str:
    """A host as it is kept in a rule: without spaces around it, in small letters."""
    return str(text).strip().lower()


def refused_host(host: str) -> str | None:
    """Why a rule cannot ask this host, as an error key, or None.

    An address has to be one of a home network. A name has to be one that only a home network knows: without
    a dot, or ending in .local, .lan, .home, .home.arpa or .internal.
    """
    if _address(host) is not None:
        if "%" in host and not _ZONE.match(host):
            # After it comes the name of a network interface, and only for IPv6. A name server would be asked for
            # anything else.
            return HOST_INVALID
        return None if own_network(host) else HOST_OUTSIDE
    if len(host) > MAX_HOST_LENGTH or not _NAME.match(host):
        return HOST_INVALID
    return None if "." not in host or host.endswith(OWN_ENDINGS) else HOST_OUTSIDE


@dataclass
class Answer:
    """What is known about one host."""

    # What the last ping that could be sent said. None when none could be sent yet.
    answers: bool | None = None
    # Why the last ping could not be sent, as a key (PING_NO_NAME, ...), or empty.
    problem: str = ""
    # Since when `answers` is what it is.
    since: datetime | None = None


async def _privileged(hass: HomeAssistant) -> bool | None:
    """How pings can be sent here: with a raw socket (True), without one (False), or not at all (None).

    Found out once, the way Home Assistant's own ping integration does.
    """
    data = hass.data.setdefault(DOMAIN, {})
    if "ping_privileged" not in data:
        found: bool | None = None
        for privileged in (True, False):
            try:
                await async_ping("127.0.0.1", count=0, timeout=0, privileged=privileged)
            except SocketPermissionError:
                continue
            found = privileged
            break
        _LOGGER.debug("Pings can be sent with privileged=%s", found)
        data["ping_privileged"] = found
    return data["ping_privileged"]


async def _resolve(hass: HomeAssistant, host: str) -> list[str]:
    """The addresses a name has now. None when it is not known, or the lookup takes too long."""
    try:
        async with asyncio.timeout(LOOKUP_TIMEOUT):
            infos = await hass.loop.getaddrinfo(host, None, type=socket.SOCK_DGRAM)
    except (OSError, TimeoutError):
        return []
    return [str(info[4][0]) for info in infos]


class Pings:
    """Pings the hosts of the no_answer rules once a minute and keeps what they said."""

    def __init__(self, hass: HomeAssistant, entry: ConfigEntry, changed: Callable[[], None], save: Callable[[], None]):
        self.hass = hass
        # name -> the address it last had. A device that is off often has no name on the network any more.
        self.addresses: dict[str, str] = {}
        self._entry = entry
        self._changed = changed
        self._save = save
        self._hosts: set[str] = set()
        self._answers: dict[str, Answer] = {}
        # When each of them last did not answer.
        self._silent_at: dict[str, datetime] = {}
        # The devices whose boot delay ends when they answer, by device id.
        self.arrivals: dict[str, Arrival] = {}
        self._asking = False
        self._unsub: Callable[[], None] | None = None

    @callback
    def start(self, hosts: set[str]) -> None:
        """Ask these hosts now, and then once a minute."""
        self._hosts = set(hosts)
        self.addresses = {name: address for name, address in self.addresses.items() if name in hosts}
        if not hosts:
            return
        self._unsub = async_track_time_interval(self.hass, self._due, INTERVAL)
        self._due()

    @callback
    def stop(self) -> None:
        if self._unsub:
            self._unsub()
            self._unsub = None
        self.stop_arrivals()

    @callback
    def stop_arrivals(self, but: Collection[str] = ()) -> None:
        """Ask these devices no more, except the ones in `but`."""
        for device_id in [d for d in self.arrivals if d not in but]:
            self.arrivals.pop(device_id).stop()

    @callback
    def quiet_lately(self, host: str | None) -> bool:
        """Whether a host that is asked every minute did not answer the last time but one, or the last time."""
        at = self._silent_at.get(host or "")
        return at is not None and dt_util.utcnow() - at <= QUIET_LATELY

    def answer(self, host: str) -> Answer | None:
        """What this host last said, or None while it was not asked yet."""
        return self._answers.get(host)

    @callback
    def _due(self, _now: datetime | None = None) -> None:
        if not self._asking:
            self._asking = True
            self._entry.async_create_background_task(self.hass, self._ask_all(), "off_duty pings")

    async def _ask_all(self) -> None:
        try:
            hosts = sorted(self._hosts)
            found = await asyncio.gather(*(self._ask(host) for host in hosts))
        finally:
            self._asking = False
        changed = False
        for host, (answers, problem) in zip(hosts, found, strict=True):
            old = self._answers.get(host)
            if old is not None and answers is None:
                # A ping that could not be sent says nothing: what the host said before stands.
                new = Answer(old.answers, problem, old.since)
            elif old is not None and answers == old.answers:
                new = Answer(answers, "", old.since)
            else:
                new = Answer(answers, problem, dt_util.utcnow())
            changed |= old != new
            if answers is False:
                self._silent_at[host] = dt_util.utcnow()
            self._answers[host] = new
        if changed:
            self._changed()

    async def async_ask(self, host: str) -> Answer:
        """What this host says, for the rule editor: the last answer of a host that is asked every minute, or a ping now."""
        if (known := self._answers.get(host)) is not None:
            return known
        answers, problem = await self._ask(host, remember=False)
        return Answer(answers, problem, dt_util.utcnow())

    async def ask_now(self, host: str) -> tuple[bool | None, str]:
        """What this host says at this moment, whatever it said before. Nothing about it is kept."""
        return await self._ask(host, remember=False)

    def background(self, work: Coroutine[Any, Any, None]) -> asyncio.Task[None]:
        """Something that ends with Off Duty."""
        return self._entry.async_create_background_task(self.hass, work, "off_duty ping")

    async def _ask(self, host: str, remember: bool = True) -> tuple[bool | None, str]:
        """(whether the host answers, "") or (None, why no ping could be sent)."""
        if (privileged := await _privileged(self.hass)) is None:
            return None, PING_NO_PERMISSION
        address, problem = await self._lookup(host, remember)
        if address is None:
            return None, problem
        try:
            result = await async_ping(
                address, count=PING_COUNT, interval=PING_INTERVAL, timeout=PING_TIMEOUT, privileged=privileged
            )
        except (ICMPLibError, OSError) as err:
            _LOGGER.debug("Could not ping %s (%s): %s", host, address, err)
            return None, PING_FAILED
        if not result.packets_sent:
            # Home Assistant itself has no network: that says nothing about the device.
            return None, PING_FAILED
        return bool(result.is_alive), ""

    async def _lookup(self, host: str, remember: bool) -> tuple[str | None, str]:
        """The address to ping for this host, or None and why not."""
        if _address(host) is not None:
            return (host, "") if own_network(host) else (None, PING_OUTSIDE)
        found = await _resolve(self.hass, host)
        if not all(own_network(address) for address in found):
            # Never pinged, also not at an address it had before.
            return None, PING_OUTSIDE
        if found:
            address = next((a for a in found if ":" not in a), found[0])
            if remember and self.addresses.get(host) != address:
                self.addresses[host] = address
                self._save()
            return address, ""
        # A device that is off is not announced on the network any more: ask the address it had.
        if own_network(self.addresses.get(host, "")):
            return self.addresses[host], ""
        return None, PING_NO_NAME


class Arrival:
    """Asks one device every few seconds whether it answers yet, while its boot delay runs.

    One answer is not enough. A device that is being switched off, or that restarts, still answers for a moment,
    and one that was on all the time says nothing new. So an answer only counts from a device that was silent
    before, and only when it answers again some seconds later. Until then the boot delay goes on, and at its end
    nobody asks any more.

    Never two pings at the same time: the next one is planned when the answer of the last one is there.
    """

    def __init__(
        self,
        pings: Pings,
        about: object,
        host: Callable[[], str | None],
        silent: bool,
        went_silent: Callable[[], None],
        arrived: Callable[[datetime], None],
    ):
        self._pings = pings
        # The boot delay it is for: an answer never counts for another one.
        self.about = about
        # Looked up each time: a router can hand out another address, and only knows it once the device is there.
        self._host = host
        # It did not answer since the boot delay began, or right before.
        self.silent = silent or pings.quiet_lately(host())
        self._went_silent = went_silent
        self._arrived = arrived
        # When it answered for the first time, while it has to do so again.
        self._answered_at: datetime | None = None
        self._stopped = False
        self._cancel: Callable[[], None] | None = None
        self._task: asyncio.Task[None] | None = None

    @callback
    def start(self, _now: datetime | None = None) -> None:
        """Ask now."""
        self._cancel = None
        if not self._stopped:
            self._task = self._pings.background(self._look())

    @callback
    def stop(self) -> None:
        self._stopped = True
        if self._cancel:
            self._cancel()
            self._cancel = None
        if self._task:
            self._task.cancel()

    async def _look(self) -> None:
        began = dt_util.utcnow()
        host = self._host()
        answers, problem = await self._pings.ask_now(host) if host else (None, "")
        if self._stopped:
            return
        now = dt_util.utcnow()
        wait = max(1.0, ARRIVAL_SECONDS - (now - began).total_seconds())
        if answers and self.silent:
            if self._answered_at:
                self._stopped = True
                self._arrived(self._answered_at)
                return
            self._answered_at, wait = now, ARRIVAL_SURE_SECONDS
        elif not answers:
            self._answered_at = None
            if problem in (PING_NO_PERMISSION, PING_OUTSIDE):
                # That does not change in a minute.
                return
            if not self.silent and (answers is False or problem == PING_NO_NAME):
                # A device that is off is not announced on the network, so its name leads nowhere either. Any other
                # ping that could not be sent says nothing.
                self.silent = True
                self._went_silent()
        self._cancel = async_call_later(self._pings.hass, wait, self.start)
