"""Other houses: what Off Duty says in another Home Assistant, to look at here. Read only.

For somebody with two houses. An administrator gives the address of the other Home Assistant and a long-lived token of a
user there who may only look at the panel (a reader, see access.py). This Home Assistant, never the browser, keeps one
connection to each house, logs in and sends one command: `off_duty/subscribe`. Nothing else is ever sent, so nothing can
be woken, changed or saved over there. The design is in SECOND-HOUSE.md of the notes.

What came from there is for the overview of administrators here and for nothing else: not for a count, an alert, the
summary, holiday mode, a mode or a voice. It is in memory only. `for_reader` in access.py does not name it, and that is
also why there is no loop: a house gets what a reader gets, so it never gets the other houses of this one.

ONLY A READER'S TOKEN
Every message says in `role` for whom it was made. Anything but `reader` is refused and thrown away: `admin`, and no role
at all, which is a version from before there were readers and answers administrators only. A token of an ordinary user can
still do in that house what that user can. Home Assistant has no token that can only read.

THE TOKEN AND THE ADDRESS
Both are in the options, with the rules. Only the origin of the address is kept (scheme, host and port). `shown` gives the
host and nothing more, and `link` the address of the panel there, to administrators who open a row. Another address needs
the token again (`checked`), or it could be sent to a server of somebody else. The errors of aiohttp have the address in
their text, so none of them leaves `_ask`: what went wrong is one of the codes below. In the commands both are `object` in
the schema, because Home Assistant writes a value that does not fit a schema in its log.

aiohttp follows redirects when it opens a WebSocket, and the token would go to wherever that ends. `_no_redirect` stops
them all. Certificates are always checked.

WHEN IT TRIES
After Home Assistant has started, and then until it works, with waits that grow. A token that is rejected, or that is an
administrator's, stops that (`STOPS`), over a restart as well: Home Assistant warns about failed logins and can ban the
address they come from. A new token, or somebody who presses *Try again*, starts it.

WHAT COMES FROM THERE IS NOT TRUSTED
The size of a message, the number of devices and the length of a name have a limit, and `_taken` picks out by name what is
shown: names, times, and yes or no. No reasons, rules or ids. Those have entities of the other house in them, and this Home
Assistant would look them up in its own. What another version sends besides is left out.
"""

from __future__ import annotations

import asyncio
import random
import re
import unicodedata
from collections.abc import Callable, Mapping
from dataclasses import dataclass, field
from datetime import datetime
from typing import TYPE_CHECKING, Any
from uuid import uuid4

import aiohttp
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers.aiohttp_client import SSRFRedirectError, async_create_clientsession
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util
from homeassistant.util.json import json_loads
from yarl import URL

from .access import READER
from .const import CONF_HOUSES, CONF_RULE, DOMAIN, PANEL_URL_PATH, RULE_MUST_STAY_ON, SIGNAL_UPDATE
from .watchdog import (
    CERTIFICATE,
    ELSEWHERE,
    FAILED,
    NO_CONNECTION,
    NOT_FOUND,
    STATUS,
    TIMEOUT,
    Refused,
)
from .watchdog import checked as checked_address

if TYPE_CHECKING:
    from .manager import OffDutyManager

MAX_HOUSES = 3
MAX_NAME = 40
MAX_TOKEN = 2000
# A reader's snapshot takes 1 to 3 kB for a device.
MAX_MESSAGE = 4 * 1024 * 1024
MAX_DEVICES = 1000
MAX_DEVICE_NAME = 100
# Of each list. The number beside it counts all of them.
MAX_ROWS = 100

# For the connection, and for the login.
SECONDS = 10
# For the first answer of Off Duty there.
FIRST = 20
# A ping of the WebSocket protocol. Without an answer in half that time the connection is over.
PING = 30
# At most one message in this time is looked at.
PACE = 1
# Nothing new for this long: connect again. Off Duty there may have been turned off, which nobody tells.
QUIET = 15 * 60
# Between two tries, in seconds. The last one goes on.
WAITS = (30, 60, 120, 300, 600, 900)
_AGENT = "Off Duty"

# What came of a try, besides the codes of watchdog.py.
CONNECTED = "connected"
REJECTED = "rejected"
ADMIN = "admin"
NOT_ALLOWED = "not_allowed"
NO_OFF_DUTY = "no_off_duty"
SILENT = "silent"
NOT_HOME_ASSISTANT = "not_home_assistant"
TOO_MUCH = "too_much"
NONSENSE = "nonsense"
CLOSED = "closed"
STOPS = frozenset({REJECTED, ADMIN})

NO_NAME = "house_name"
NO_TOKEN = "house_token"
TOO_MANY = "house_many"
GONE = "house_gone"
SAID = {
    NO_NAME: "Enter a name.",
    NO_TOKEN: "Enter the token of a user in the other house.",
    TOO_MANY: f"There can be {MAX_HOUSES} other houses at most.",
    GONE: "That house is not in the settings any more.",
}
# For the answer to somebody who saves one. The panel has these texts in its languages.
NOT_REACHED = "house_not_reached"
WHY = {
    REJECTED: "The other house rejects this token.",
    ADMIN: "This token belongs to an administrator. Use one of a user who can only look at the panel there.",
    NOT_ALLOWED: "That user may not look at Off Duty in the other house.",
    NO_OFF_DUTY: "Off Duty is not there, or that Home Assistant is still starting.",
    SILENT: "Off Duty does not run in the other house at the moment.",
    NOT_HOME_ASSISTANT: "There is no Home Assistant at that address.",
    TOO_MUCH: "The other house sends something this version of Off Duty cannot read.",
    NONSENSE: "The other house sends something this version of Off Duty cannot read.",
    CLOSED: "The other house cannot be reached.",
    TIMEOUT: "The other house does not answer.",
    NOT_FOUND: "That server was not found.",
    NO_CONNECTION: "The other house cannot be reached.",
    CERTIFICATE: "The certificate of that server is not trusted.",
    ELSEWHERE: "That address sends on to another one. Enter the address it ends at.",
    STATUS: "That server refuses the connection. The answer had status {status}.",
    FAILED: "The other house cannot be reached.",
}

# A token of Home Assistant is a JWT.
_TOKEN = re.compile(r"[A-Za-z0-9\-._~+/=]+")
# Marks that change the direction of the text around them.
_DIRECTION = re.compile("[\u061c\u200e\u200f\u202a-\u202e\u2066-\u2069]")
# What is wrong with a device that must stay on, in the order the panel names them, and since when.
_WRONG = {
    "value_wrong": "value_since",
    "stuck": "stuck_since",
    "battery_low": None,
    "quiet": None,
    "signal_weak": None,
}


class Broken(Exception):
    """The connection is no good. With one of the codes, and never with a text from there."""

    def __init__(self, code: str, status: int | None = None) -> None:
        super().__init__(code)
        self.code = code
        self.status = status


class _Redirect(Exception):
    """The address sends on to another one."""


def saved(options: Mapping[str, Any]) -> list[dict[str, str]]:
    """The houses in the options. One that is not whole is left out."""
    found = options.get(CONF_HOUSES)
    return [
        one
        for one in (found if isinstance(found, list) else [])
        if isinstance(one, dict) and all(isinstance(one.get(key), str) for key in ("id", "name", "address", "token"))
    ][:MAX_HOUSES]


def checked(options: Mapping[str, Any], house_id: str | None, name: Any, address: Any, token: Any) -> dict[str, str]:
    """A house as somebody typed it. Raises Refused, with a code and never with what was typed.

    For one that is there already, an empty address and an empty token stay as they are. Not a new address with the old
    token: that would send the token to another server. With another address or token it gets another id as well, so
    nothing that was known of the old one is taken for the new one.
    """
    old = next((one for one in saved(options) if one["id"] == house_id), None)
    if house_id is not None and old is None:
        raise Refused(GONE)
    if old is None and len(saved(options)) >= MAX_HOUSES:
        raise Refused(TOO_MANY)
    name = " ".join(_plain(name, MAX_NAME).split())
    if not name:
        raise Refused(NO_NAME)
    if old and address == "":
        address = old["address"]
    else:
        # What somebody copied from the browser may have a page behind it. Refused when there is nothing.
        address = str(URL(checked_address(address or None), encoded=True).origin())
    token = token.strip() if isinstance(token, str) else ""
    if old and not token and address == old["address"]:
        token = old["token"]
    if not token or len(token) > MAX_TOKEN or not _TOKEN.fullmatch(token):
        raise Refused(NO_TOKEN)
    same = old is not None and (address, token) == (old["address"], old["token"])
    return {"id": old["id"] if old and same else uuid4().hex, "name": name, "address": address, "token": token}


def _plain(text: Any, longest: int) -> str:
    """A text from outside on one line: no control characters, and none that turn the text around it."""
    if not isinstance(text, str):
        return ""
    # Cut first, or a text of megabytes is gone through for a name.
    text = _DIRECTION.sub("", text[: longest * 4])
    text = "".join(" " if unicodedata.category(c) in ("Cc", "Cs", "Zl", "Zp") else c for c in text).strip()
    return text if len(text) <= longest else f"{text[: longest - 1]}…"


def _moment(text: Any) -> str | None:
    if not isinstance(text, str) or len(text) > 40:
        return None
    try:
        at = dt_util.parse_datetime(text)
        return dt_util.as_utc(at).isoformat() if at and at.tzinfo else None
    except (ValueError, OverflowError):
        return None


def _part(found: Any) -> dict[str, Any]:
    return found if isinstance(found, dict) else {}


def _wrong(device: dict[str, Any], must_stay_on: bool) -> tuple[list[str], str | None]:
    """What needs attention about a device there, as its own panel has it, and since when."""
    kinds: list[str] = []
    since = None
    if not must_stay_on:
        if device.get("not_back") is True:
            kinds, since = ["not_back"], _moment(device.get("expected_since"))
    elif not _part(device.get("maintenance")):
        gone, off = _moment(device.get("unavailable_since")), _moment(device.get("off_since"))
        if device.get("missing") is True or gone:
            kinds, since = ["missing"], gone
        elif device.get("switched_off") is True or off:
            kinds, since = ["switched_off"], off
        for kind, when in _WRONG.items():
            if device.get(kind) is True:
                kinds.append(kind)
                since = since or (_moment(device.get(when)) if when else None)
    health = device.get("health")
    if (isinstance(health, list) and health) or any(
        _part(device.get(one)).get("due") is True for one in ("charge", "exercise")
    ):
        # Its rule has a problem, or a reminder is due. Which one is for the panel there.
        kinds.append("look")
    return kinds, since


def _taken(event: dict[str, Any]) -> dict[str, Any]:
    """What is shown of a house, picked out of a reader's snapshot. Raises Broken when it is none."""
    devices = event.get("devices")
    if not isinstance(devices, list):
        raise Broken(NONSENSE)
    if len(devices) > MAX_DEVICES:
        raise Broken(TOO_MUCH)
    off: list[dict[str, Any]] = []
    wrong: list[dict[str, Any]] = []
    for device in devices:
        if not isinstance(device, dict):
            continue
        name = _plain(device.get("name"), MAX_DEVICE_NAME)
        must_stay_on = _part(device.get("rule")).get(CONF_RULE) == RULE_MUST_STAY_ON
        kinds, since = _wrong(device, must_stay_on)
        if kinds:
            wrong.append({"name": name, "kinds": kinds, "since": since})
        if device.get("off_duty") is True and not must_stay_on and "not_back" not in kinds:
            off.append({"name": name, "since": _moment(device.get("since"))})
    for rows in (off, wrong):
        rows.sort(key=lambda row: row["name"].casefold())
    return {
        "off": off[:MAX_ROWS],
        "off_count": len(off),
        "wrong": wrong[:MAX_ROWS],
        "wrong_count": len(wrong),
        "paused": _part(event.get("pause")).get("on") is True,
        "holiday": bool(_part(event.get("holiday")).get("devices")),
    }


@dataclass
class _Known:
    """What is known of a house. In memory only, and it outlives a reload of Off Duty."""

    # What came of the last try. None: there was none yet.
    code: str | None = None
    status: int | None = None
    # Since when it is not reached.
    since: datetime | None = None
    # When it was last known that `data` is how it is.
    at: datetime | None = None
    data: dict[str, Any] | None = field(default=None, repr=False)
    task: asyncio.Task[None] | None = field(default=None, repr=False)


class Houses:
    """The connections to the other houses."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, save: Callable[[], None]) -> None:
        self.hass = hass
        self._save = save
        self.all = saved(manager.entry.options)
        known = self._known
        for house_id in [one for one in known if one not in {house["id"] for house in self.all}]:
            _drop(known.pop(house_id))
        for house in self.all:
            known.setdefault(house["id"], _Known())

    @property
    def _known(self) -> dict[str, _Known]:
        return self.hass.data.setdefault(DOMAIN, {}).setdefault("houses", {})

    @callback
    def restore(self, stopped: Any) -> None:
        """The houses that are not tried any more, from the store."""
        for house in self.all:
            known, code = self._known[house["id"]], _part(stopped).get(house["id"])
            if known.code is None and isinstance(code, str) and code in STOPS:
                known.code = code

    def saved(self) -> dict[str, str]:
        """For the store: only which house is not tried any more, and why."""
        found = {house["id"]: self._known.get(house["id"]) for house in self.all}
        return {house_id: known.code for house_id, known in found.items() if known and known.code in STOPS}

    @callback
    def start(self) -> None:
        """Home Assistant has started, or Off Duty is back from a reload."""
        for house in self.all:
            if self._known[house["id"]].code not in STOPS:
                self._start(house)

    @callback
    def stop(self) -> None:
        for house in self.all:
            if known := self._known.get(house["id"]):
                _drop(known)

    @callback
    def again(self, house_id: str) -> None:
        """Somebody asks for a try now. Raises Refused when there is no such house."""
        house = self._house(house_id)
        # So that it shows when the answer is the same as before.
        self._known[house_id].code = None
        self._save()
        self._start(house)
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def link(self, house_id: str) -> str:
        """The address of the panel there. Raises Refused when there is no such house."""
        return f"{self._house(house_id)['address']}/{PANEL_URL_PATH}"

    def _house(self, house_id: str) -> dict[str, str]:
        house = next((one for one in self.all if one["id"] == house_id), None)
        if house is None:
            raise Refused(GONE)
        return house

    def shown(self) -> list[dict[str, Any]]:
        """For administrators. The host is all there is of the address, and nothing is there of the token."""
        rows = []
        for house in self.all:
            known, url = self._known[house["id"]], URL(house["address"], encoded=True)
            rows.append(
                {
                    "id": house["id"],
                    "name": house["name"],
                    "host": url.host or "?",
                    "plain": url.scheme != "https",
                    "code": known.code,
                    "status": known.status,
                    "stopped": known.code in STOPS,
                    "since": known.since.isoformat() if known.since else None,
                    "at": known.at.isoformat() if known.at else None,
                    "data": known.data,
                }
            )
        return rows

    @callback
    def _start(self, house: dict[str, str]) -> None:
        """One connection to a house, never two: what went on ends first."""
        known = self._known[house["id"]]
        before = known.task
        _drop(known)
        # Not a task of the entry: a reload would wait until the connection is closed.
        known.task = self.hass.async_create_background_task(
            self._async_run(house, known, before), "off_duty other house"
        )

    async def _async_run(self, house: dict[str, str], known: _Known, before: asyncio.Task[None] | None) -> None:
        if before and not before.done():
            await asyncio.wait({before})
        fails = 0
        while True:
            heard = known.at

            @callback
            def came(data: dict[str, Any]) -> None:
                self._came(known, data)

            code, status = await async_ask(self.hass, house, came)
            if code == CONNECTED:
                # Quiet for a long time. Whether all is well shows when it connects again.
                continue
            self._failed(known, code, status)
            if code in STOPS:
                self._save()
                return
            if known.at != heard:
                fails = 0
            await asyncio.sleep(WAITS[min(fails, len(WAITS) - 1)] * random.uniform(0.8, 1.2))  # noqa: S311 - no secret
            fails += 1

    @callback
    def _came(self, known: _Known, data: dict[str, Any]) -> None:
        news = (known.code, known.data) != (CONNECTED, data)
        known.code, known.status, known.since = CONNECTED, None, None
        known.at, known.data = dt_util.utcnow(), data
        if news:
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    @callback
    def _failed(self, known: _Known, code: str, status: int | None) -> None:
        if known.code == CONNECTED:
            # Until now it was as it is shown: a ping would have told.
            known.at = dt_util.utcnow()
        if known.since is None:
            known.since = dt_util.utcnow()
        if code in STOPS or code == NOT_ALLOWED:
            # Who may not look any more keeps nothing of it.
            known.data = None
        news = (known.code, known.status) != (code, status)
        known.code, known.status = code, status
        if news:
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)


@callback
def _drop(known: _Known) -> None:
    if known.task and not known.task.done():
        known.task.cancel()


@callback
def forget(hass: HomeAssistant) -> None:
    """Off Duty is removed."""
    for known in hass.data.get(DOMAIN, {}).pop("houses", {}).values():
        _drop(known)


async def async_check(hass: HomeAssistant, house: dict[str, str]) -> tuple[str, int | None]:
    """Whether a house answers as it should, before it is saved. CONNECTED, or why not."""
    return await async_ask(hass, house, None)


async def async_ask(
    hass: HomeAssistant, house: dict[str, str], came: Callable[[dict[str, Any]], None] | None
) -> tuple[str, int | None]:
    """Connect and tell `came` what is there each time it changes, until that ends. Without `came`: only the first time.

    Returns why it ended: CONNECTED when nothing is wrong. An error stays in here, because its text has the address.
    """
    session = async_create_clientsession(
        # Its own: the one Home Assistant shares has the cookies of other integrations.
        hass,
        auto_cleanup=False,
        cookie_jar=aiohttp.DummyCookieJar(),
        middlewares=(_no_redirect,),
    )
    try:
        await _talk(session, house, came)
    except Broken as err:
        return err.code, err.status
    except TimeoutError:
        return TIMEOUT, None
    except (_Redirect, SSRFRedirectError):
        return ELSEWHERE, None
    except aiohttp.WSServerHandshakeError as err:
        # 200 is a page: something is there, but it is no Home Assistant.
        return (NOT_HOME_ASSISTANT, None) if err.status in (101, 200, 404) else (STATUS, err.status)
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
    return CONNECTED, None


async def _no_redirect(request: aiohttp.ClientRequest, handler: aiohttp.ClientHandlerType) -> aiohttp.ClientResponse:
    response = await handler(request)
    if 300 <= response.status < 400:
        response.close()
        raise _Redirect
    return response


async def _talk(
    session: aiohttp.ClientSession, house: dict[str, str], came: Callable[[dict[str, Any]], None] | None
) -> None:
    async with asyncio.timeout(SECONDS):
        ws = await session.ws_connect(
            URL(house["address"], encoded=True) / "api/websocket",
            headers={"User-Agent": _AGENT},
            heartbeat=PING,
            max_msg_size=MAX_MESSAGE,
            # How long closing may take: a reload does not wait for it, but the next connection does.
            timeout=aiohttp.ClientWSTimeout(ws_close=1),
        )
    try:
        async with asyncio.timeout(SECONDS):
            if (await _read(ws, NOT_HOME_ASSISTANT)).get("type") != "auth_required":
                raise Broken(NOT_HOME_ASSISTANT)
            await ws.send_json({"type": "auth", "access_token": house["token"]})
            answer = (await _read(ws, NOT_HOME_ASSISTANT)).get("type")
            if answer != "auth_ok":
                raise Broken(REJECTED if answer == "auth_invalid" else NOT_HOME_ASSISTANT)
        await ws.send_json({"id": 1, "type": "off_duty/subscribe"})
        try:
            async with asyncio.timeout(FIRST):
                data = await _next(ws)
        except TimeoutError:
            raise Broken(SILENT) from None
        while came:
            came(data)
            # The rest waits in the connection meanwhile, so a house that sends without end cannot keep us busy.
            await asyncio.sleep(PACE)
            try:
                async with asyncio.timeout(QUIET):
                    data = await _next(ws)
            except TimeoutError:
                return
    finally:
        await ws.close()


async def _next(ws: aiohttp.ClientWebSocketResponse) -> dict[str, Any]:
    """The next snapshot, as far as it is shown."""
    while True:
        message = await _read(ws, NONSENSE)
        if message.get("id") != 1:
            continue
        if message.get("type") == "result" and message.get("success") is not True:
            code = _part(message.get("error")).get("code")
            raise Broken({"unknown_command": NO_OFF_DUTY, "unauthorized": NOT_ALLOWED}.get(code, FAILED))
        if message.get("type") != "event":
            continue
        event = _part(message.get("event"))
        role = event.get("role")
        if role == "none":
            raise Broken(NOT_ALLOWED)
        if role != READER:
            raise Broken(ADMIN)
        return _taken(event)


async def _read(ws: aiohttp.ClientWebSocketResponse, otherwise: str) -> dict[str, Any]:
    """The next message. `otherwise`: what it means when it is none of Home Assistant."""
    message = await ws.receive()
    if message.type is aiohttp.WSMsgType.TEXT:
        try:
            found = json_loads(message.data)
        except ValueError:
            found = None
        if isinstance(found, dict):
            return found
        raise Broken(otherwise)
    if message.type is aiohttp.WSMsgType.BINARY:
        raise Broken(otherwise)
    error = message.data
    if isinstance(error, aiohttp.WebSocketError) and error.code == aiohttp.WSCloseCode.MESSAGE_TOO_BIG:
        raise Broken(TOO_MUCH)
    raise Broken(CLOSED)
