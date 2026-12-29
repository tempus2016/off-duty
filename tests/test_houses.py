"""Other houses: the connection, what is taken from it, what goes wrong, and that the token and the address stay private.

Every connection goes to a small server on 127.0.0.1, or to the Home Assistant of the test itself. Never anywhere else.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import re
import ssl
import subprocess
import sys
from collections.abc import AsyncIterator, Awaitable, Callable, Iterator
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import patch

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from homeassistant.auth.const import GROUP_ID_ADMIN, GROUP_ID_USER
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.setup import async_setup_component

from custom_components.off_duty import houses
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import CONF_HOUSES, CONF_READERS, DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.houses import (
    ADMIN,
    CLOSED,
    CONNECTED,
    GONE,
    MAX_DEVICES,
    MAX_HOUSES,
    NO_NAME,
    NO_OFF_DUTY,
    NO_TOKEN,
    NONSENSE,
    NOT_ALLOWED,
    NOT_HOME_ASSISTANT,
    REJECTED,
    SAID,
    SILENT,
    TOO_MANY,
    TOO_MUCH,
    WHY,
    _taken,
    checked,
)
from custom_components.off_duty.system_health import system_health_info
from custom_components.off_duty.watchdog import (
    CERTIFICATE,
    ELSEWHERE,
    FAILED,
    NO_CONNECTION,
    NOT_AN_ADDRESS,
    NOT_FOUND,
    STATUS,
    TIMEOUT,
    WITH_USER,
    Refused,
)
from custom_components.off_duty.websocket import NOT_IN_A_FILE, SETTINGS

from .conftest import add_fake_entry, add_off_duty, device_id, evaluate, install_fake

TOKEN = "zebra.fish-4711_x"
SINCE = "2026-12-29T10:00:00+00:00"
PANEL = Path(houses.__file__).parent / "www" / "off-duty-panel.js"


def _device(name: str, **more: Any) -> dict[str, Any]:
    return {"id": name.lower(), "name": name, "off_duty": False, "rule": {"rule": "plug_off"}, **more}


def _event(*devices: dict[str, Any], **more: Any) -> dict[str, Any]:
    return {"role": "reader", "devices": list(devices), **more}


TV = _device("Sim TV", off_duty=True, since=SINCE)
BOILER = _device("Sim Boiler", rule={"rule": "must_stay_on"}, missing=True, unavailable_since=SINCE)


class House:
    """Another Home Assistant, as far as Off Duty asks it anything. What it does wrong can be set."""

    def __init__(self) -> None:
        self.logins: list[dict[str, Any]] = []
        self.asked: list[dict[str, Any]] = []
        self.headers: list[dict[str, str]] = []
        self.open: list[web.WebSocketResponse] = []
        self.most = 0
        self.event: Any = _event(TV, BOILER)
        self.result: dict[str, Any] = {"success": True, "result": None}
        self.greeting: Any = {"type": "auth_required", "ha_version": "2026.12.4"}
        self.answer: Any = {"type": "auth_ok", "ha_version": "2026.12.4"}
        # Instead of a WebSocket.
        self.instead: Callable[[web.Request], web.Response] | None = None
        self.hang = False
        # It does not answer a ping any more.
        self.deaf = False
        self.server: TestServer | None = None

    async def handle(self, request: web.Request) -> web.StreamResponse:
        self.headers.append(dict(request.headers))
        if self.instead:
            return self.instead(request)
        assert request.path == "/api/websocket"
        ws = web.WebSocketResponse(autoping=not self.deaf)
        await ws.prepare(request)
        self.open.append(ws)
        self.most = max(self.most, len(self.open))
        try:
            if self.hang:
                await ws.receive()
                return ws
            await self.send(ws, self.greeting)
            self.logins.append(await ws.receive_json())
            await self.send(ws, self.answer)
            if self.answer.get("type") != "auth_ok":
                return ws
            self.asked.append(await ws.receive_json())
            await self.send(ws, {"id": 1, "type": "result", **self.result})
            if self.event is not None:
                await self.tell(self.event, ws)
            async for message in ws:
                if message.type is aiohttp.WSMsgType.TEXT:
                    self.asked.append(message.json())
        except (TypeError, ConnectionError, aiohttp.ClientError):
            pass
        finally:
            self.open.remove(ws)
        return ws

    async def send(self, ws: web.WebSocketResponse, what: Any) -> None:
        if isinstance(what, bytes):
            await ws.send_bytes(what)
        else:
            await ws.send_str(what if isinstance(what, str) else json.dumps(what))

    async def tell(self, event: Any, ws: web.WebSocketResponse | None = None) -> None:
        ws = ws or self.open[-1]
        await self.send(ws, event if isinstance(event, (str, bytes)) else {"id": 1, "type": "event", "event": event})

    @property
    def address(self) -> str:
        return f"http://127.0.0.1:{self.server.port}"

    def option(self, **more: Any) -> dict[str, str]:
        return {"id": "h1", "name": "Cottage", "address": self.address, "token": TOKEN, **more}


async def _serve(found: House, **more: Any) -> None:
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", found.handle)
    found.server = TestServer(app, host="127.0.0.1", **more)
    await found.server.start_server()


async def _hang_up(hass: HomeAssistant) -> None:
    """Before a server stops: it waits for whoever is connected."""
    tasks = [known.task for known in hass.data.get(DOMAIN, {}).get("houses", {}).values() if known.task]
    houses.forget(hass)
    if tasks:
        await asyncio.wait(tasks)


@pytest.fixture
async def house(hass: HomeAssistant, socket_enabled: None) -> AsyncIterator[House]:
    found = House()
    await _serve(found)
    yield found
    await _hang_up(hass)
    for ws in list(found.open):
        await ws.close()
    await found.server.close()


@pytest.fixture
def expected_lingering_timers() -> bool:
    """aiohttp starts the timer of its ping again when the last bytes come in after a close. It then finds nothing to do."""
    return True


@pytest.fixture(autouse=True)
def quick() -> Iterator[None]:
    """No waiting in a test. The tries are as far apart as ever, unless a test says otherwise."""
    with patch.object(houses, "PACE", 0):
        yield


async def _until(what: Callable[[], Any]) -> None:
    async with asyncio.timeout(5):
        while not what():
            await asyncio.sleep(0.005)


async def _add(hass: HomeAssistant, *there: dict[str, str], **options: Any) -> Any:
    return await add_off_duty(hass, {}, **{CONF_HOUSES: list(there), **options})


def _shown(od: Any, index: int = 0) -> dict[str, Any]:
    return od.runtime_data.snapshot()["houses"][index]


async def _came(od: Any, code: str | None = None) -> dict[str, Any]:
    await _until(lambda: _shown(od)["code"] == code if code else _shown(od)["code"])
    return _shown(od)


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    """All that was logged, but for the debug log of Home Assistant's websocket, which has every command in it as it came,
    and the logs of the server of these tests."""
    lines = [
        r
        for r in caplog.records
        if r.name not in ("aiohttp.access", "asyncio")
        and not (r.name.startswith("homeassistant.components.websocket_api") and r.levelno == logging.DEBUG)
    ]
    return "\n".join(f"{r.getMessage()} {r.exc_info or ''} {r.exc_text or ''}" for r in lines)


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# ---------------------------------------------------------------------- the good way


async def test_what_is_asked_and_what_is_shown(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    shown = await _came(od, CONNECTED)
    assert shown["data"] == {
        "off": [{"name": "Sim TV", "since": SINCE}],
        "off_count": 1,
        "wrong": [{"name": "Sim Boiler", "kinds": ["missing"], "since": SINCE}],
        "wrong_count": 1,
        "paused": False,
        "holiday": False,
    }
    assert (shown["name"], shown["host"], shown["plain"], shown["stopped"]) == ("Cottage", "127.0.0.1", True, False)
    # The login and one command, and nothing else.
    assert house.logins == [{"type": "auth", "access_token": TOKEN}]
    assert house.asked == [{"id": 1, "type": "off_duty/subscribe"}]
    # No version of this Home Assistant, no cookie, and the token is not in a header.
    [headers] = house.headers
    assert headers["User-Agent"] == "Off Duty" and "Cookie" not in headers and TOKEN not in str(headers)


async def test_a_change_there_is_shown_here(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    await house.tell(_event(pause={"on": True}, holiday={"devices": ["x"]}))
    await _until(lambda: _shown(od)["data"]["paused"])
    data = _shown(od)["data"]
    assert data["holiday"] and (data["off_count"], data["wrong_count"]) == (0, 0)
    assert len(house.logins) == 1


async def test_the_same_again_is_no_news(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    with patch.object(houses, "async_dispatcher_send") as send:
        before = hass.data[DOMAIN]["houses"]["h1"].at
        await house.tell(_event(TV, BOILER, week={"unloaded": 7}))
        await _until(lambda: hass.data[DOMAIN]["houses"]["h1"].at != before)
        assert not send.called


async def test_nothing_happens_without_a_house(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    with patch.object(houses, "async_ask") as ask:
        await evaluate(hass, od)
    assert not ask.called and od.runtime_data.snapshot()["houses"] == []


async def test_it_counts_for_nothing_here(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    await evaluate(hass, od)
    manager = od.runtime_data
    snapshot = manager.snapshot()
    assert snapshot["devices"] == [] and not snapshot["causes"] and not manager.log
    states = json.dumps([state.as_dict() for state in hass.states.async_all()], default=str)
    assert "Sim TV" not in states and "Cottage" not in states
    # And it is nowhere on disk.
    assert "Sim TV" not in json.dumps(manager._data(), default=str)


# ---------------------------------------------------------------------- what is taken


def test_what_needs_attention_there() -> None:
    must = {"rule": "must_stay_on"}
    data = _taken(
        _event(
            _device("a", rule=must, missing=True, unavailable_since=SINCE, battery_low=True),
            _device("b", rule=must, switched_off=True, off_since=SINCE),
            _device("c", rule=must, unavailable_since=SINCE),
            _device("d", rule=must, maintenance={"since": SINCE}, missing=True),
            _device(
                "e", rule=must, value_wrong=True, value_since=SINCE, stuck=True, stuck_since="2026-01-01T00:00:00Z"
            ),
            _device("f", rule=must, quiet=True, signal_weak=True),
            _device("g", not_back=True, expected_since=SINCE, off_duty=True),
            _device("h", off_duty=True, since=SINCE, health=[{"key": "entity_gone"}]),
            _device("i", charge={"due": True}),
            _device("j", exercise={"due": False}, health=[]),
            _device("k", rule=must),
        )
    )
    assert [(row["name"], row["kinds"], row["since"]) for row in data["wrong"]] == [
        ("a", ["missing", "battery_low"], SINCE),
        ("b", ["switched_off"], SINCE),
        ("c", ["missing"], SINCE),
        ("e", ["value_wrong", "stuck"], SINCE),
        ("f", ["quiet", "signal_weak"], None),
        ("g", ["not_back"], SINCE),
        ("h", ["look"], None),
        ("i", ["look"], None),
    ]
    # One whose rule has a problem is off duty all the same, as in the panel there.
    assert [row["name"] for row in data["off"]] == ["h"]


def test_only_what_is_named_is_taken() -> None:
    """No reason, rule, id, entity, room or text of a newer version, at any depth."""
    marker = "SIMMARKER"
    odd = {"new_key": marker, "kind": marker}
    device = _device(
        "Sim TV",
        off_duty=True,
        since=SINCE,
        reason=marker,
        note=marker,
        integration=marker,
        rule={"rule": marker, "entity": marker},
        mode=marker,
        maintenance=odd,
        health=[odd],
        charge={"due": True, **odd},
        **odd,
    )
    device["id"] = marker
    data = _taken(_event(device, pause={"on": True, **odd}, holiday={"devices": [marker], **odd}, causes=[odd], **odd))
    assert marker not in json.dumps(data) and data["off_count"] == 1


@pytest.mark.parametrize("odd", [None, 7, "x", [], {}, [1], {"on": "yes"}, True, 1e308])
def test_a_key_of_another_type_counts_as_not_there(odd: Any) -> None:
    keys = (
        "id",
        "name",
        "off_duty",
        "since",
        "rule",
        "missing",
        "unavailable_since",
        "off_since",
        "switched_off",
        "not_back",
        "expected_since",
        "maintenance",
        "value_wrong",
        "value_since",
        "stuck",
        "stuck_since",
        "battery_low",
        "quiet",
        "signal_weak",
        "health",
        "charge",
        "exercise",
    )
    for key in keys:
        for must in ("must_stay_on", "plug_off"):
            json.dumps(_taken(_event({**_device("a", rule={"rule": must}), key: odd}, pause=odd, holiday=odd)))
    json.dumps(_taken(_event(odd, odd)))


@pytest.mark.parametrize(
    ("text", "shown"),
    [
        ("x" * 500, "x" * 99 + "…"),
        ("a\nb\tc\x00d", "a b c d"),
        ("safe\u202egpj.exe", "safegpj.exe"),
        ("<img src=x onerror=boom()>", "<img src=x onerror=boom()>"),
        ("👩\u200d🔧 مصباح", "👩\u200d🔧 مصباح"),
        (None, ""),
    ],
)
def test_a_name_from_there(text: Any, shown: str) -> None:
    assert _taken(_event(_device("a", off_duty=True) | {"name": text}))["off"][0]["name"] == shown


@pytest.mark.parametrize(
    "text", ["soon", "2026-12-29T10:00:00", "2026-13-45T99:00:00Z", "0001-01-01T00:00:00+14:00", "9" * 5000, ""]
)
def test_a_time_that_is_none(text: str) -> None:
    assert _taken(_event(_device("a", off_duty=True, since=text)))["off"][0]["since"] is None


def test_long_lists_are_counted_and_cut() -> None:
    data = _taken(_event(*(_device(f"Sim {n}", off_duty=True) for n in range(MAX_DEVICES))))
    assert data["off_count"] == MAX_DEVICES and len(data["off"]) == houses.MAX_ROWS


# ---------------------------------------------------------------------- what goes wrong


@pytest.mark.parametrize(
    ("wrong", "code", "data"),
    [
        ({"answer": {"type": "auth_invalid", "message": "Invalid access token or password"}}, REJECTED, False),
        ({"event": _event(TV) | {"role": "admin"}}, ADMIN, False),
        # From before there were readers: it answers administrators only.
        ({"event": {"devices": [TV]}}, ADMIN, False),
        ({"event": {"role": "none"}}, NOT_ALLOWED, False),
        ({"result": {"success": False, "error": {"code": "unauthorized"}}}, NOT_ALLOWED, False),
        ({"result": {"success": False, "error": {"code": "unknown_command"}}}, NO_OFF_DUTY, False),
        ({"result": {"success": False, "error": {"code": ["odd"]}}}, FAILED, False),
        ({"result": {"success": False, "error": "odd"}}, FAILED, False),
        ({"event": None}, SILENT, False),
        ({"event": _event() | {"devices": "none"}}, NONSENSE, False),
        ({"event": _event(*[{}] * (MAX_DEVICES + 1))}, TOO_MUCH, False),
        ({"event": "x" * (houses.MAX_MESSAGE + 1)}, TOO_MUCH, False),
        ({"event": "{not json"}, NONSENSE, False),
        ({"event": "[" * 100_000}, NONSENSE, False),
        ({"event": b"\x00\x01"}, NONSENSE, False),
        ({"greeting": "hello"}, NOT_HOME_ASSISTANT, False),
        ({"greeting": {"type": "welcome"}}, NOT_HOME_ASSISTANT, False),
        ({"answer": {"type": "odd"}}, NOT_HOME_ASSISTANT, False),
        ({"hang": True}, TIMEOUT, False),
        ({"instead": lambda _: web.Response(text="a page")}, NOT_HOME_ASSISTANT, False),
        ({"instead": lambda _: web.Response(status=404)}, NOT_HOME_ASSISTANT, False),
        ({"instead": lambda _: web.Response(status=403)}, STATUS, False),
    ],
)
async def test_each_thing_that_goes_wrong(
    hass: HomeAssistant,
    hass_ws_client: Any,
    house: House,
    caplog: pytest.LogCaptureFixture,
    wrong: dict[str, Any],
    code: str,
    data: bool,
) -> None:
    caplog.set_level(logging.DEBUG)
    for key, value in wrong.items():
        setattr(house, key, value)
    with patch.object(houses, "FIRST", 0.2), patch.object(houses, "SECONDS", 1 if code != TIMEOUT else 0.2):
        od = await _add(hass, house.option())
        shown = await _came(od)
        assert (shown["code"], shown["data"]) == (code, None) and shown["since"]
        assert shown["status"] == (403 if code == STATUS else None)
        assert shown["stopped"] is (code in (REJECTED, ADMIN))
        # The token only goes to something that says it is a Home Assistant.
        assert bool(house.logins) is not (code == TIMEOUT or "greeting" in wrong or "instead" in wrong)
        # The same when somebody saves it: it says why, and nothing is saved.
        client = await hass_ws_client(hass)
        typed = {"name": "Farm", "address": house.address, "token": TOKEN + "2"}
        answer = await _call(client, "house/save", **typed)
    assert answer["error"]["code"] == houses.NOT_REACHED and answer["error"]["message"] == WHY[code]
    assert answer["error"]["translation_placeholders"]["code"] == code
    assert len(od.options[CONF_HOUSES]) == 1
    assert TOKEN not in json.dumps(answer) and TOKEN not in _logged(caplog)
    assert str(house.server.port) not in _logged(caplog)


@pytest.mark.parametrize("status", [301, 302, 303, 307, 308])
@pytest.mark.parametrize("name", ["localhost", "127.0.0.1"])
async def test_a_redirect_is_never_followed(hass: HomeAssistant, house: House, status: int, name: str) -> None:
    """The token would go to whoever is at the end of it."""
    thief = House()
    await _serve(thief)
    there = f"http://{name}:{thief.server.port}/api/websocket"
    house.instead = lambda _: web.Response(status=status, headers={"Location": there})
    od = await _add(hass, house.option())
    assert (await _came(od))["code"] == ELSEWHERE
    assert not thief.headers and not thief.logins
    await thief.server.close()


async def test_a_redirect_on_the_same_server_is_not_followed_either(hass: HomeAssistant, house: House) -> None:
    house.instead = lambda _: web.Response(status=302, headers={"Location": "/other"})
    od = await _add(hass, house.option())
    assert (await _came(od))["code"] == ELSEWHERE and len(house.headers) == 1


async def test_a_certificate_nobody_trusts(hass: HomeAssistant, socket_enabled: None, tmp_path: Path) -> None:
    made = ["openssl", "req", "-x509", "-newkey", "rsa:2048", "-nodes", "-days", "2", "-subj", "/CN=127.0.0.1"]
    made += ["-addext", "subjectAltName=IP:127.0.0.1", "-keyout", str(tmp_path / "k"), "-out", str(tmp_path / "c")]
    try:
        subprocess.run(made, check=True, capture_output=True)
    except FileNotFoundError:
        pytest.skip("no openssl here")
    context = ssl.SSLContext(ssl.PROTOCOL_TLS_SERVER)
    context.load_cert_chain(tmp_path / "c", tmp_path / "k")
    found = House()
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", found.handle)
    found.server = TestServer(app, host="127.0.0.1", scheme="https")
    await found.server.start_server(ssl=context)
    # The server of the test finds it an error that nobody trusts it.
    hass.loop.set_exception_handler(lambda *_: None)
    od = await _add(hass, found.option(address=f"https://127.0.0.1:{found.server.port}"))
    shown = await _came(od)
    assert (shown["code"], shown["plain"]) == (CERTIFICATE, False) and not found.headers
    await found.server.close()


async def test_a_server_that_is_not_there(hass: HomeAssistant, house: House) -> None:
    option = house.option()
    await house.server.close()
    od = await _add(hass, option)
    assert (await _came(od))["code"] == NO_CONNECTION


_KEY = SimpleNamespace(host=TOKEN, port=443, ssl=True, is_ssl=True)


@pytest.mark.parametrize(
    ("error", "code"),
    [
        (aiohttp.ClientConnectorDNSError(_KEY, OSError(TOKEN)), NOT_FOUND),
        (aiohttp.ClientConnectorCertificateError(_KEY, ssl.CertificateError(TOKEN)), CERTIFICATE),
        (aiohttp.ClientConnectorError(_KEY, OSError(TOKEN)), NO_CONNECTION),
        (aiohttp.InvalidURL(TOKEN), FAILED),
        (ValueError(TOKEN), FAILED),
        (RecursionError(TOKEN), FAILED),
    ],
)
async def test_no_error_gets_out_with_its_text(
    hass: HomeAssistant, caplog: pytest.LogCaptureFixture, error: Exception, code: str
) -> None:
    caplog.set_level(logging.DEBUG)
    with patch.object(houses, "_talk", side_effect=error):
        od = await _add(hass, {"id": "h1", "name": "Cottage", "address": "https://sim.invalid", "token": TOKEN})
        assert (await _came(od))["code"] == code
        assert TOKEN not in json.dumps(od.runtime_data.snapshot(), default=str)
    assert TOKEN not in _logged(caplog) and "sim.invalid" not in _logged(caplog)


# ---------------------------------------------------------------------- tries


async def test_closed_in_the_middle_and_back(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    with patch.object(houses, "WAITS", (0.3,)):
        await house.open[0].close()
        shown = await _came(od, CLOSED)
        # What was known last stays, with the time it is from.
        assert shown["data"]["off_count"] == 1 and shown["at"] and shown["since"]
        house.event = _event()
        shown = await _came(od, CONNECTED)
    assert shown["since"] is None and shown["data"]["off_count"] == 0
    assert len(house.logins) == 2 and house.most == 1


async def test_a_line_that_is_dead_is_noticed(hass: HomeAssistant, house: House) -> None:
    house.deaf = True
    with patch.object(houses, "PING", 0.1):
        od = await _add(hass, house.option())
        await _came(od, CONNECTED)
        assert (await _came(od, CLOSED))["data"]["off_count"] == 1


async def test_a_ping_keeps_it_open(hass: HomeAssistant, house: House) -> None:
    with patch.object(houses, "PING", 0.05):
        od = await _add(hass, house.option())
        await _came(od, CONNECTED)
        await asyncio.sleep(0.4)
        assert _shown(od)["code"] == CONNECTED and len(house.logins) == 1


async def test_the_waits_grow_and_begin_anew(hass: HomeAssistant, house: House) -> None:
    waits: list[float] = []
    real = asyncio.sleep

    async def sleep(seconds: float) -> None:
        if seconds:
            waits.append(seconds)
        if len(waits) == 9:
            house.instead = None
        if len(waits) > 10:
            await real(3600)
        await real(0)

    house.instead = lambda _: web.Response(status=502)
    with patch.object(houses, "asyncio", SimpleNamespace(**{**vars(asyncio), "sleep": sleep})):
        od = await _add(hass, house.option())
        await _until(lambda: _shown(od)["code"] == CONNECTED)
        await house.open[0].close()
        await _until(lambda: len(waits) >= 10)
    for wait, wanted in zip(waits, (30, 60, 120, 300, 600, 900, 900, 900, 900, 30), strict=False):
        assert wanted * 0.8 <= wait <= wanted * 1.2
    assert len({round(wait / 900, 6) for wait in waits[5:9]}) > 1, "with some chance in them"


async def test_quiet_for_long_it_asks_again(hass: HomeAssistant, house: House) -> None:
    with patch.object(houses, "QUIET", 0.1), patch.object(houses, "FIRST", 0.2):
        od = await _add(hass, house.option())
        await _until(lambda: len(house.logins) == 3)
        assert _shown(od)["code"] == CONNECTED and house.most == 1
        # Off Duty there was turned off meanwhile, which nobody tells.
        house.event = None
        assert (await _came(od, SILENT))["data"]["off_count"] == 1


@pytest.mark.parametrize(
    "wrong", [{"answer": {"type": "auth_invalid"}}, {"event": _event() | {"role": "admin"}}], ids=["rejected", "admin"]
)
async def test_a_token_that_is_no_good_is_not_tried_again(
    hass: HomeAssistant, hass_ws_client: Any, house: House, wrong: dict[str, Any]
) -> None:
    for key, value in wrong.items():
        setattr(house, key, value)
    with patch.object(houses, "WAITS", (0.01,)):
        od = await _add(hass, house.option())
        code = (await _came(od))["code"]
        await asyncio.sleep(0.1)
        assert len(house.logins) == 1
        # Nor after a reload, nor after a restart, which only leaves what is in the store.
        assert await hass.config_entries.async_reload(od.entry_id)
        await asyncio.sleep(0.05)
        assert _shown(od)["code"] == code and len(house.logins) == 1
        assert od.runtime_data._data()["houses"] == {"h1": code}
        assert await hass.config_entries.async_unload(od.entry_id)
        hass.data[DOMAIN].pop("houses")
        assert await hass.config_entries.async_setup(od.entry_id)
        await asyncio.sleep(0.05)
        assert _shown(od)["code"] == code and _shown(od)["stopped"] and len(house.logins) == 1
        # Somebody asks for it: one try.
        client = await hass_ws_client(hass)
        assert (await _call(client, "house/try", house="h1"))["success"]
        await _until(lambda: len(house.logins) == 2 and _shown(od)["code"])
        await asyncio.sleep(0.05)
        assert _shown(od)["code"] == code and len(house.logins) == 2
        # Another token starts it, and what was known of the old one is gone.
        house.answer, house.event = {"type": "auth_ok"}, _event(TV)
        typed = {"house": "h1", "name": "Cottage", "address": "", "token": "another"}
        assert (await _call(client, "house/save", **typed))["success"]
        await hass.async_block_till_done()
        assert (await _came(od, CONNECTED))["data"]["off_count"] == 1
        assert "houses" not in od.runtime_data._data()


async def test_who_may_not_look_any_more_keeps_nothing(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    await house.tell({"role": "none"})
    shown = await _came(od, NOT_ALLOWED)
    assert shown["data"] is None and not shown["stopped"]


async def test_somebody_who_became_an_administrator(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    await house.tell(_event(TV) | {"role": "admin", "notify": ["notify.sim"]})
    shown = await _came(od, ADMIN)
    assert shown["data"] is None and shown["stopped"]
    await _until(lambda: not house.open)


# ---------------------------------------------------------------------- start, reload, stop


async def test_a_house_that_hangs_holds_nothing_up(hass: HomeAssistant, house: House) -> None:
    house.hang = True
    async with asyncio.timeout(3):
        od = await _add(hass, house.option())
        await evaluate(hass, od)
        await _until(lambda: house.open)
        assert await hass.config_entries.async_reload(od.entry_id)
        await evaluate(hass, od)
    await _until(lambda: len(house.headers) == 2)
    assert house.most == 1


async def test_it_begins_when_home_assistant_has_started(hass: HomeAssistant, house: House) -> None:
    hass.set_state(CoreState.starting)
    od = await _add(hass, house.option())
    await asyncio.sleep(0.05)
    assert not house.headers and _shown(od)["code"] is None
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    await _came(od, CONNECTED)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await _until(lambda: not house.open)


async def test_a_reload_keeps_what_is_known_and_one_connection(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    assert await hass.config_entries.async_reload(od.entry_id)
    assert _shown(od)["code"] == CONNECTED and _shown(od)["data"]["off_count"] == 1
    await _until(lambda: len(house.logins) == 2)
    assert house.most == 1


@pytest.mark.parametrize("how", ["unload", "remove"])
async def test_it_closes(hass: HomeAssistant, house: House, how: str) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    await getattr(hass.config_entries, f"async_{how}")(od.entry_id)
    await _until(lambda: not house.open)
    assert ("houses" in hass.data[DOMAIN]) is (how == "unload")


# ---------------------------------------------------------------------- saving


async def test_add_change_and_remove(hass: HomeAssistant, hass_ws_client: Any, house: House) -> None:
    od = await add_off_duty(hass, {}, energy_price=0.3)
    client = await hass_ws_client(hass)
    typed = {"name": "  Cottage \n by the sea ", "address": f" {house.address}/off-duty?x=1 ", "token": f" {TOKEN}\n"}
    assert (await _call(client, "house/save", **typed))["success"]
    await hass.async_block_till_done()
    [there] = od.options[CONF_HOUSES]
    assert there == {"id": there["id"], "name": "Cottage by the sea", "address": house.address, "token": TOKEN}
    assert od.options["energy_price"] == 0.3
    await _came(od, CONNECTED)
    # Another name needs no connection and no token.
    logins, mine = len(house.logins), {"house": there["id"]}
    with patch.object(houses, "async_check", side_effect=AssertionError):
        assert (await _call(client, "house/save", **mine, name="Farm", address="", token=""))["success"]
    await hass.async_block_till_done()
    assert od.options[CONF_HOUSES] == [{**there, "name": "Farm"}]
    await _until(lambda: len(house.logins) == logins + 1)
    # The link is for the moment somebody opens the row.
    assert (await _call(client, "house/link", **mine))["result"] == {"link": f"{house.address}/off-duty"}
    assert (await _call(client, "house/remove", **mine))["success"]
    await hass.async_block_till_done()
    assert od.options[CONF_HOUSES] == [] and hass.data[DOMAIN]["houses"] == {}
    await _until(lambda: not house.open)
    for command in ("house/try", "house/link"):
        assert (await _call(client, command, **mine))["error"]["code"] == GONE


async def test_the_token_never_goes_to_another_address(hass: HomeAssistant, hass_ws_client: Any, house: House) -> None:
    thief = House()
    await _serve(thief)
    od = await _add(hass, house.option())
    client = await hass_ws_client(hass)
    answer = await _call(client, "house/save", house="h1", name="Cottage", address=thief.address, token="")
    assert answer["error"]["code"] == NO_TOKEN and not thief.headers
    assert od.options[CONF_HOUSES] == [house.option()]
    # The same address again is no other one.
    assert (await _call(client, "house/save", house="h1", name="Farm", address=house.address, token=""))["success"]
    await hass.async_block_till_done()
    await thief.server.close()


@pytest.mark.parametrize(
    ("change", "code"),
    [
        ({"name": " \n"}, NO_NAME),
        ({"name": None}, NO_NAME),
        ({"address": ""}, NOT_AN_ADDRESS),
        ({"address": "cottage.invalid"}, NOT_AN_ADDRESS),
        ({"address": "ws://cottage.invalid"}, NOT_AN_ADDRESS),
        ({"address": {"a": TOKEN}}, NOT_AN_ADDRESS),
        ({"address": "https://a:b@cottage.invalid"}, WITH_USER),
        ({"token": ""}, NO_TOKEN),
        ({"token": 7}, NO_TOKEN),
        ({"token": "a b"}, NO_TOKEN),
        ({"token": "a\r\nb"}, NO_TOKEN),
        ({"token": "é"}, NO_TOKEN),
        ({"token": "x" * 2001}, NO_TOKEN),
        ({"house": "gone"}, GONE),
    ],
)
async def test_what_is_refused(
    hass: HomeAssistant, hass_ws_client: Any, caplog: pytest.LogCaptureFixture, change: dict[str, Any], code: str
) -> None:
    od = await add_off_duty(hass, {})
    typed = {"name": "Cottage", "address": "https://cottage.invalid", "token": TOKEN, **change}
    answer = await _call(await hass_ws_client(hass), "house/save", **typed)
    assert answer["error"]["code"] == code
    assert CONF_HOUSES not in od.options
    assert TOKEN not in _logged(caplog) and "cottage.invalid" not in _logged(caplog)


def test_three_at_most_and_only_whole_ones() -> None:
    one = {"id": "a", "name": "A", "address": "https://a.invalid", "token": "t"}
    options = {CONF_HOUSES: [{**one, "id": str(n)} for n in range(MAX_HOUSES)]}
    with pytest.raises(Refused) as err:
        checked(options, None, "B", "https://b.invalid", "t")
    assert err.value.code == TOO_MANY
    assert checked(options, "1", "B", "", "")["id"] == "1"
    for odd in (None, "x", [None, 7, {}, {**one, "token": 7}]):
        assert houses.saved({CONF_HOUSES: odd}) == []


def test_every_code_has_a_text_here_and_in_the_panel() -> None:
    found = re.search(r"const HOUSE_WHY = \{(.*?)\n\};", PANEL.read_text(), re.S)[1]
    assert dict(re.findall(r'^  (\w+): N\("([^"]+)"\),$', found, re.M)) == WHY
    for text in SAID.values():
        assert f'N("{text}")' in PANEL.read_text() or f't("{text}")' in PANEL.read_text(), text


# ---------------------------------------------------------------------- private


async def test_the_token_and_the_address_are_private(
    hass: HomeAssistant, hass_ws_client: Any, house: House, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    answers = [
        await _call(client, "house/save", name="Cottage", address=house.address, token=f"{TOKEN} x"),
        await _call(client, "house/save", name="Cottage", address=house.address, token=TOKEN),
    ]
    await hass.async_block_till_done()
    await _came(od, CONNECTED)
    answers += [await _call(client, "export"), await _call(client, "subscribe")]
    answers.append(await client.receive_json())
    await house.open[0].close()
    await _came(od, CLOSED)
    manager = od.runtime_data
    snapshot = manager.snapshot()
    diagnostics = await async_get_config_entry_diagnostics(hass, od)
    # An import keeps the options as they were for its undo.
    other = await hass_ws_client(hass)
    file = json.dumps((await _call(other, "export"))["result"] | {"settings": {"boot_delay": 90}})
    answers.append(await _call(other, "import/apply", text=file, settings=True))
    await hass.async_block_till_done()
    flow = await hass.config_entries.options.async_init(od.entry_id)
    said = {
        "answers": answers,
        "snapshot": snapshot,
        "diagnostics": diagnostics,
        "log": [manager.log, log_for_reader(manager.log)],
        "stored": manager._data(),
        "system health": await system_health_info(hass),
        "options flow": {key: str(value) for key, value in flow.items()},
        "known": repr(hass.data[DOMAIN]["houses"]),
        "undo": repr(hass.data[DOMAIN].get("undo")),
        "states": [state.as_dict() for state in hass.states.async_all()],
        "system log": _logged(caplog),
    }
    for where, what in said.items():
        text = json.dumps(what, default=str)
        assert TOKEN not in text, where
        assert f":{house.server.port}" not in text, where
    assert snapshot["houses"][0]["host"] == "127.0.0.1"
    # Neither the names nor anything from there in the diagnostics: only how many, and what came of it.
    text = json.dumps(diagnostics, default=str)
    assert "127.0.0.1" not in text and "Cottage" not in text and "Sim TV" not in text
    assert diagnostics["settings"][CONF_HOUSES] == 1 and diagnostics["houses"][0]["code"] == CLOSED
    assert "left_out" not in diagnostics["settings"]
    assert CONF_HOUSES in NOT_IN_A_FILE and CONF_HOUSES not in SETTINGS


async def test_a_reader_here_gets_nothing_of_it(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    await _came(od, CONNECTED)
    seen = json.dumps(for_reader(od.runtime_data.snapshot()), default=str)
    assert "houses" not in seen and "Cottage" not in seen and "Sim TV" not in seen


async def test_a_file_cannot_bring_one(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    assert CONF_HOUSES not in file["settings"]
    file["settings"][CONF_HOUSES] = [{"id": "x", "name": "x", "address": "https://x.invalid", "token": "x"}]
    await _call(client, "import/apply", text=json.dumps(file), settings=True)
    assert not (await _call(client, "settings", boot_delay=60, missing_minutes=5, houses=[]))["success"]
    await hass.async_block_till_done()
    assert CONF_HOUSES not in od.options


async def test_the_options_flow_keeps_it(hass: HomeAssistant, house: House) -> None:
    od = await _add(hass, house.option())
    flow = await hass.config_entries.options.async_init(od.entry_id)
    flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "defaults"})
    assert flow["type"] is FlowResultType.FORM
    await hass.config_entries.options.async_configure(flow["flow_id"], {})
    await hass.async_block_till_done()
    assert od.options[CONF_HOUSES] == [house.option()]


async def test_an_older_version_ignores_the_option(hass: HomeAssistant, tmp_path: Path) -> None:
    """v1.0.1 connects to nothing, starts as ever, and names only the key in its diagnostics."""
    package = tmp_path / "old_houses"
    package.mkdir()
    asked = ["git", "archive", "v1.0.1", "custom_components/off_duty"]
    found = subprocess.run(asked, cwd=Path(__file__).parent.parent, capture_output=True, check=False)
    if found.returncode:
        pytest.skip("v1.0.1 is not in this copy of the repository")
    subprocess.run(["tar", "-x", "--strip-components=2", "-C", str(package)], input=found.stdout, check=True)
    sys.path.insert(0, str(tmp_path))
    try:
        old = importlib.import_module("old_houses.manager")
        old_diagnostics = importlib.import_module("old_houses.diagnostics")
        old_access = importlib.import_module("old_houses.access")
    finally:
        sys.path.remove(str(tmp_path))
    with patch.object(houses, "async_ask", return_value=(CLOSED, None)):
        od = await _add(hass, {"id": "h1", "name": "Cottage", "address": "https://x.invalid", "token": TOKEN})
        snapshot = old.OffDutyManager(hass, od).snapshot()
        assert TOKEN not in json.dumps(snapshot, default=str)
        settings = old_diagnostics._settings(dict(od.options), old_diagnostics.Aliases(hass))
        assert settings["left_out"] == [CONF_HOUSES] and TOKEN not in json.dumps(settings)
        # And what that version sends to a reader is understood here.
        assert _taken(old_access.for_reader(snapshot))["off_count"] == 0


# ---------------------------------------------------------------------- a real Home Assistant on the other side


async def _token(hass: HomeAssistant, name: str, group: str) -> tuple[str, str]:
    user = await hass.auth.async_create_user(name, group_ids=[group])
    refresh = await hass.auth.async_create_refresh_token(user, "http://example.com")
    return user.id, hass.auth.async_create_access_token(refresh)


type Serve = Callable[[], Awaitable[str]]


@pytest.fixture
async def itself(hass: HomeAssistant, hass_owner_user: Any, socket_enabled: None) -> AsyncIterator[Serve]:
    """The Home Assistant of the test, as the address of another one: the real login and the real commands."""
    servers = []

    async def serve() -> str:
        servers.append(TestServer(hass.http.app, host="127.0.0.1"))
        await servers[0].start_server()
        return f"http://127.0.0.1:{servers[0].port}"

    yield serve
    await _hang_up(hass)
    for server in servers:
        await server.close()


async def _connect(hass: HomeAssistant, od: Any, address: str, user_id: str, token: str) -> None:
    there = [{"id": "me", "name": "Itself", "address": address, "token": token}]
    hass.config_entries.async_update_entry(od, options={**od.options, CONF_READERS: [user_id], CONF_HOUSES: there})
    await hass.async_block_till_done()
    await _came(od, CONNECTED)


async def test_a_house_that_is_connected_to_itself(hass: HomeAssistant, itself: Serve) -> None:
    """The real thing on both sides, and no loop: what is sent has no other houses in it."""
    install_fake(hass)
    hass.states.async_set("switch.plug", "off")
    await add_fake_entry(hass, ["lounge_tv"])
    tv = device_id(hass, "lounge_tv")
    od = await add_off_duty(hass, {})
    await _connect(hass, od, await itself(), *await _token(hass, "Sim Reader", GROUP_ID_USER))
    assert _shown(od)["data"]["off_count"] == 0
    hass.config_entries.async_update_entry(
        od, options={**od.options, "devices": {tv: {"rule": "plug_off", "entity": "switch.plug"}}}
    )
    await hass.async_block_till_done()
    await evaluate(hass, od)
    await _until(lambda: (_shown(od)["data"] or {}).get("off_count") == 1)
    assert [row["name"] for row in _shown(od)["data"]["off"]] == ["Lounge Tv"]
    # It comes to rest: nothing that is received makes something that is sent.
    await asyncio.sleep(0.2)
    at = hass.data[DOMAIN]["houses"]["me"].at
    await asyncio.sleep(0.2)
    assert hass.data[DOMAIN]["houses"]["me"].at == at
    assert "Itself" not in json.dumps(for_reader(od.runtime_data.snapshot()), default=str)


async def test_the_real_answers_to_the_wrong_users(hass: HomeAssistant, itself: Serve) -> None:
    od = await add_off_duty(hass, {})
    address = await itself()

    async def code(token: str) -> str:
        return (await houses.async_check(hass, {"address": address, "token": token}))[0]

    _admin, admin = await _token(hass, "Sim Admin", GROUP_ID_ADMIN)
    _other, other = await _token(hass, "Sim Other", GROUP_ID_USER)
    assert await code(admin) == ADMIN
    assert await code(other) == NOT_ALLOWED
    assert await code("nonsense") == REJECTED
    reader, token = await _token(hass, "Sim Reader", GROUP_ID_USER)
    hass.config_entries.async_update_entry(od, options={**od.options, CONF_READERS: [reader]})
    await hass.async_block_till_done()
    assert await code(token) == CONNECTED
    # Turned off there: it says nothing.
    assert await hass.config_entries.async_unload(od.entry_id)
    with patch.object(houses, "FIRST", 0.1):
        assert await code(token) == SILENT


async def test_no_off_duty_there(hass: HomeAssistant, itself: Serve) -> None:
    assert await async_setup_component(hass, "websocket_api", {})
    _user, token = await _token(hass, "Sim Reader", GROUP_ID_USER)
    assert (await houses.async_check(hass, {"address": await itself(), "token": token}))[0] == NO_OFF_DUTY


async def test_a_token_that_is_taken_back(hass: HomeAssistant, itself: Serve) -> None:
    od = await add_off_duty(hass, {})
    user_id, token = await _token(hass, "Sim Reader", GROUP_ID_USER)
    with patch.object(houses, "WAITS", (0.01,)):
        await _connect(hass, od, await itself(), user_id, token)
        [refresh] = (await hass.auth.async_get_user(user_id)).refresh_tokens.values()
        hass.auth.async_remove_refresh_token(refresh)
        assert (await _came(od, REJECTED))["stopped"]
