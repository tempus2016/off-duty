"""The outside watchdog: something outside the house notices when Home Assistant or Off Duty stops.

A service such as Healthchecks or Uptime Kuma gives somebody an address. Off Duty asks for it every `EVERY`, and the
service warns when that stops. The warning comes from the service: Off Duty cannot say that it is gone itself.

A call only happens at the end of a pass that went well (`passed`, called by the manager). So it says what it should: Home
Assistant runs, and Off Duty still gets to the end of its work. A pass that hangs or fails is never followed by a call.
There is no timer of its own: passes come every 30 seconds, and one of them finds that it is time.
A pause, holiday mode and work on a device change nothing about that, and neither does a device that is missing.
No call while Home Assistant starts or stops. After a start the first pass calls at once. A reload of Off Duty takes
seconds, and the time of the last call is kept in `hass.data` over it. So an orderly restart is a gap of minutes, which
is what the grace time of the service is for: see docs/alerts-and-notifications.md.

The address is as private as a password, because whoever has it can say that all is well. It is in the options, with the
rules, and from there only its host gets out (`shown`): never in a log line, an error, the diagnostics, an export or the
log of Off Duty. The errors of aiohttp have the address in their text, so none of them leaves `_ask`: what went wrong is
one of the codes below. In the commands it is `object` in the schema, because Home Assistant writes a value that does not
fit a schema in its log.

Nothing of this house is in the call: no body, no query of ours, no cookies, and not the name and version of Home
Assistant that its own HTTP session sends. The answer is not read, only its status. A redirect is only followed on the
same host, and never from https to http. A server at home is fine (Uptime Kuma often is one), so an administrator can make
Off Duty call one inside the network, and learns no more than its status.
"""

from __future__ import annotations

import asyncio
import logging
import re
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import SSRFRedirectError, async_create_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from yarl import URL

from .const import CONF_WATCHDOG, DOMAIN, SIGNAL_UPDATE

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

EVERY = timedelta(minutes=5)
# The first failure of a row is tried again sooner: a service allows some minutes, and one lost call is nothing.
AGAIN = timedelta(minutes=1)
# Failing for this long gives one line in the log of Home Assistant.
LOG_AFTER = timedelta(minutes=10)
# The whole call, with looking up the name and redirects.
SECONDS = 10
MAX_ADDRESS = 500
MAX_REDIRECTS = 3
_AGENT = "watchdog"

# What came of a call.
ARRIVED = "arrived"
TIMEOUT = "timeout"
NOT_FOUND = "not_found"
NO_CONNECTION = "no_connection"
CERTIFICATE = "certificate"
ELSEWHERE = "elsewhere"
STATUS = "status"
OFFLINE = "offline"
FAILED = "failed"
_WITHOUT_INTERNET = frozenset({TIMEOUT, NOT_FOUND, NO_CONNECTION})

# For the log, where the address must not be. The panel has texts of its own.
_WHY = {
    TIMEOUT: "it does not answer in time",
    NOT_FOUND: "its server is not found",
    NO_CONNECTION: "its server cannot be reached",
    CERTIFICATE: "its certificate is not trusted",
    ELSEWHERE: "it sends on to another server",
    STATUS: "it answers with status {status}",
    FAILED: "the call fails",
}

NOT_AN_ADDRESS = "watchdog_address"
WITH_USER = "watchdog_user"
TOO_LONG = "watchdog_long"
NOT_SET = "watchdog_not_set"
SAID = {
    NOT_AN_ADDRESS: "Enter a whole address that begins with https:// or http://.",
    WITH_USER: "That address has a user name or a password in it. Off Duty does not send those.",
    TOO_LONG: f"An address can have {MAX_ADDRESS} characters at most.",
    NOT_SET: "There is no address to call.",
}

# The characters an address can have (RFC 3986). What is typed is sent as it is.
_CHARACTERS = re.compile(r"[A-Za-z0-9\-._~:/?#\[\]@!$&'()*+,;=%]+")


class Refused(Exception):
    """An address that cannot be used, and why: one of the codes above. Never with the address in it."""

    def __init__(self, code: str) -> None:
        super().__init__(code)
        self.code = code


def checked(text: Any) -> str:
    """The address somebody typed, or "" for none. Raises Refused."""
    text = text.strip() if isinstance(text, str) else None
    if text == "":
        return ""
    if text is not None and len(text) > MAX_ADDRESS:
        raise Refused(TOO_LONG)
    url = _url(text) if text and _CHARACTERS.fullmatch(text) else None
    if url is None:
        raise Refused(NOT_AN_ADDRESS)
    if url.raw_user is not None or url.raw_password is not None:
        raise Refused(WITH_USER)
    return text


def _url(text: str) -> URL | None:
    """An address as aiohttp takes it, or None when it is not one on the web."""
    try:
        url = URL(text, encoded=True)
        return url if url.scheme in ("http", "https") and url.host and url.port else None
    except ValueError:
        return None


@dataclass
class _Known:
    """What is known of the calls to one address. In memory only, and it outlives a reload of Off Duty."""

    address: str = field(repr=False)
    # When the last call began, and what came of it: ARRIVED or why not.
    called: datetime | None = None
    code: str | None = None
    status: int | None = None
    arrived: datetime | None = None
    # Of the failures in a row: since when, and how many. Not those without internet.
    failing_since: datetime | None = None
    fails: int = 0
    logged: bool = False


class Watchdog:
    """Calls the address after a pass that went well, when it is time."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager) -> None:
        self.hass = hass
        self.manager = manager
        self.address = str(manager.entry.options.get(CONF_WATCHDOG) or "")
        self._task: asyncio.Task[None] | None = None
        if not self.address:
            # Taken away: the old one is not kept anywhere.
            forget(hass)

    @property
    def _known(self) -> _Known:
        data = self.hass.data.setdefault(DOMAIN, {})
        known = data.get("watchdog")
        if known is None or known.address != self.address:
            known = data["watchdog"] = _Known(self.address)
        return known

    def shown(self) -> dict[str, Any]:
        """For the settings of an administrator. The host is all there is of the address."""
        if not self.address:
            return {"host": ""}
        known = self._known
        url = _url(self.address)
        return {
            "host": (url.host if url else None) or "?",
            "code": known.code,
            "status": known.status,
            "called": known.called.isoformat() if known.called else None,
            "arrived": known.arrived.isoformat() if known.arrived else None,
        }

    @callback
    def passed(self, now: datetime) -> None:
        """A pass went well. Call when it is time."""
        if self.address and self._due(now):
            self._start()

    def _due(self, now: datetime) -> bool:
        known = self._known
        if known.called is None:
            return True
        # A clock that was put back must not stop the calls until it is as late again.
        return not timedelta(0) <= now - known.called < (AGAIN if known.fails == 1 else EVERY)

    @callback
    def _start(self) -> asyncio.Task[None]:
        """The call that is going on, or a new one: never two at once."""
        if self._task is None or self._task.done():
            # Of the entry: a reload ends it, and the next pass then finds that it is still time.
            self._task = self.manager.entry.async_create_background_task(
                self.hass, self._async_call(), "off_duty outside watchdog"
            )
        return self._task

    async def async_test(self) -> dict[str, Any]:
        """Call now. Raises Refused when there is nothing to call."""
        if not self.address:
            raise Refused(NOT_SET)
        # Not awaited itself: a reload that ends it must not end the command.
        await asyncio.wait({self._start()})
        return self.shown()

    async def _async_call(self) -> None:
        known, began = self._known, dt_util.utcnow()
        code, status = await self._ask(known.address)
        if code in _WITHOUT_INTERNET and self.manager.internet_up is False:
            code = OFFLINE
        said = known.code, known.status
        known.called, known.code, known.status = began, code, status
        if code == ARRIVED:
            known.arrived, known.failing_since, known.fails, known.logged = began, None, 0, False
        elif code == OFFLINE:
            # Not a fault of the address, and nobody has to do anything about it.
            known.failing_since, known.fails = None, 0
        else:
            known.fails += 1
            known.failing_since = known.failing_since or began
            if not known.logged and began - known.failing_since >= LOG_AFTER:
                known.logged = True
                _LOGGER.warning(
                    "The calls to the outside watchdog have not arrived for %d minutes: %s. This is said once. "
                    "The settings of Off Duty show when they arrive again",
                    (began - known.failing_since).total_seconds() // 60,
                    _WHY[code].format(status=status),
                )
        if said != (code, status):
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    async def _ask(self, address: str) -> tuple[str, int | None]:
        """Get the address, and say what came of it. An error stays in here: its text has the address."""
        session = async_create_clientsession(
            # Its own: the one Home Assistant shares has the cookies of other integrations.
            self.hass,
            auto_cleanup=False,
            cookie_jar=aiohttp.DummyCookieJar(),
        )
        try:
            async with asyncio.timeout(SECONDS):
                return await _get(session, _url(address))
        except TimeoutError:
            return TIMEOUT, None
        except SSRFRedirectError:
            # Home Assistant itself refuses a redirect to the machine it runs on, before `_get` sees it.
            return ELSEWHERE, None
        except aiohttp.ClientConnectorDNSError:
            return NOT_FOUND, None
        except aiohttp.ClientSSLError:
            return CERTIFICATE, None
        except aiohttp.ClientConnectionError:
            return NO_CONNECTION, None
        except Exception:  # noqa: BLE001 - whatever it is, its text may have the address
            return FAILED, None
        finally:
            session.detach()


async def _get(session: aiohttp.ClientSession, url: URL | None) -> tuple[str, int | None]:
    for _ in range(MAX_REDIRECTS + 1):
        if url is None:
            return FAILED, None
        response = await session.get(url, headers={"User-Agent": _AGENT}, allow_redirects=False)
        # Closed at once: how it goes on after the status is not read.
        response.close()
        if 200 <= response.status < 300:
            return ARRIVED, response.status
        if response.status not in (301, 302, 303, 307, 308):
            return STATUS, response.status
        there = url.join(URL(response.headers.get("Location", ""), encoded=True))
        if there.host != url.host or there.scheme not in ("https", url.scheme) or there.raw_user is not None:
            return ELSEWHERE, response.status
        url = there
    return ELSEWHERE, None


@callback
def forget(hass: HomeAssistant) -> None:
    """Off Duty is removed."""
    hass.data.get(DOMAIN, {}).pop("watchdog", None)
