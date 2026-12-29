"""The outside watchdog: when it calls, what is in the call, what it says, and that the address stays private.

Every call goes to a small server on 127.0.0.1, or to a mock. Never to a real service.
"""

from __future__ import annotations

import asyncio
import importlib
import json
import logging
import ssl
import subprocess
import sys
from collections.abc import AsyncIterator
from datetime import timedelta
from pathlib import Path
from types import SimpleNamespace
from typing import Any
from unittest.mock import AsyncMock, patch

import aiohttp
import pytest
from aiohttp import web
from aiohttp.test_utils import TestServer
from freezegun.api import FrozenDateTimeFactory
from homeassistant.const import EVENT_HOMEASSISTANT_STARTED, EVENT_HOMEASSISTANT_STOP
from homeassistant.core import CoreState, HomeAssistant
from homeassistant.data_entry_flow import FlowResultType
from homeassistant.helpers.aiohttp_client import SSRFRedirectError, async_get_clientsession
from yarl import URL

from custom_components.off_duty import watchdog
from custom_components.off_duty.access import for_reader, log_for_reader
from custom_components.off_duty.const import CONF_WATCHDOG, DOMAIN
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.system_health import system_health_info
from custom_components.off_duty.watchdog import (
    ARRIVED,
    CERTIFICATE,
    ELSEWHERE,
    FAILED,
    NO_CONNECTION,
    NOT_AN_ADDRESS,
    NOT_FOUND,
    OFFLINE,
    STATUS,
    TIMEOUT,
    TOO_LONG,
    WITH_USER,
    Refused,
    checked,
)
from custom_components.off_duty.websocket import NOT_IN_A_FILE, SETTINGS

from .conftest import add_off_duty, evaluate

SECRET = "zebrafish-4711"


class Service:
    """A service on this machine that writes down what it is asked."""

    def __init__(self) -> None:
        self.calls: list[SimpleNamespace] = []
        self.answer: Any = 200
        self.location = ""
        self.hang: asyncio.Event | None = None
        self.server: TestServer | None = None

    async def handle(self, request: web.Request) -> web.StreamResponse:
        body = await request.read()
        self.calls.append(
            SimpleNamespace(method=request.method, path=request.raw_path, headers=dict(request.headers), body=body)
        )
        if self.hang:
            await self.hang.wait()
        if self.location and len(self.calls) == 1:
            return web.Response(status=302, headers={"Location": self.location})
        # A cookie, and a long answer: neither may matter.
        response = web.Response(status=self.answer, text="x" * 100_000)
        response.set_cookie("tracked", "yes")
        return response

    @property
    def address(self) -> str:
        return str(self.server.make_url(f"/ping/{SECRET}?status=up"))


@pytest.fixture
async def service(socket_enabled: None) -> AsyncIterator[Service]:
    found = Service()
    app = web.Application()
    app.router.add_route("*", "/{path:.*}", found.handle)
    found.server = TestServer(app, host="127.0.0.1")
    await found.server.start_server()
    yield found
    if found.hang:
        found.hang.set()
    await found.server.close()


async def _calls(hass: HomeAssistant, od: Any) -> None:
    """A pass, and the call that came of it."""
    await evaluate(hass, od)
    if task := od.runtime_data.watchdog._task:
        await asyncio.wait({task})
        await hass.async_block_till_done()


def _logged(caplog: pytest.LogCaptureFixture) -> str:
    """All that was logged, at any level. But for the debug log of Home Assistant's websocket, which has every command
    in it as it came: nobody but Home Assistant can change that, and the docs say so."""
    websocket = "homeassistant.components.websocket_api"
    lines = [
        r
        for r in caplog.records
        # And the server of these tests has a log of its own.
        if r.name != "aiohttp.access" and not (r.name.startswith(websocket) and r.levelno == logging.DEBUG)
    ]
    assert lines, "the check has something to look at"
    return "\n".join(f"{r.getMessage()} {r.exc_info or ''} {r.exc_text or ''}" for r in lines)


async def _turns() -> None:
    """Some turns of the loop: with a frozen clock `asyncio.sleep` of a time never ends."""
    for _ in range(50):
        await asyncio.sleep(0)


async def _call(client: Any, command: str, **data: Any) -> dict[str, Any]:
    await client.send_json_auto_id({"type": f"off_duty/{command}", **data})
    return await client.receive_json()


# ---------------------------------------------------------------------- the call


async def test_what_is_in_the_call(hass: HomeAssistant, service: Service) -> None:
    # A cookie of another integration for the same server.
    async_get_clientsession(hass).cookie_jar.update_cookies({"other": "secret"}, URL(service.address))
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    assert len(service.calls) == 1
    call = service.calls[0]
    assert (call.method, call.path, call.body) == ("GET", f"/ping/{SECRET}?status=up", b"")
    assert call.headers.pop("Host").startswith("127.0.0.1:")
    assert call.headers.pop("Accept-Encoding")
    # Nothing else: not which program this is, no version, no cookie.
    assert call.headers == {"Accept": "*/*", "User-Agent": "watchdog"}


async def test_nothing_is_called_without_an_address(hass: HomeAssistant) -> None:
    od = await add_off_duty(hass, {})
    with patch.object(watchdog, "_get", AsyncMock()) as get:
        await _calls(hass, od)
        await _calls(hass, od)
    assert not get.called and od.runtime_data.watchdog._task is None
    assert od.runtime_data.snapshot()["watchdog"] == {"host": ""}


async def test_every_five_minutes(hass: HomeAssistant, service: Service, freezer: FrozenDateTimeFactory) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    for _ in range(40):
        freezer.tick(30)
        await _calls(hass, od)
    # The first, and four in twenty minutes.
    assert len(service.calls) == 5
    # The clock is put back by an hour: not an hour without calls.
    freezer.tick(-3600)
    await _calls(hass, od)
    assert len(service.calls) == 6


async def test_a_pause_and_a_holiday_do_not_stop_it(
    hass: HomeAssistant, service: Service, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    await od.runtime_data.async_pause(None)
    await od.runtime_data.async_start_holiday([], None)
    freezer.tick(301)
    await _calls(hass, od)
    assert len(service.calls) == 2


async def test_a_pass_that_fails_or_hangs_stops_it(
    hass: HomeAssistant, service: Service, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    manager = od.runtime_data
    freezer.tick(301)
    with patch.object(manager, "_act", side_effect=RuntimeError("sim")), pytest.raises(RuntimeError):
        await manager.async_evaluate()
    never = asyncio.Event()

    async def hang(_now: Any) -> bool:
        await never.wait()
        return False

    with patch.object(manager, "_act", hang):
        stuck = hass.async_create_task(manager.async_evaluate())
        await _turns()
        freezer.tick(301)
        behind = hass.async_create_task(manager.async_evaluate())
        await _turns()
        assert len(service.calls) == 1
        never.set()
        await asyncio.gather(stuck, behind)
    await _calls(hass, od)
    assert len(service.calls) == 2


async def test_no_call_while_home_assistant_starts_or_stops(hass: HomeAssistant, service: Service) -> None:
    hass.set_state(CoreState.starting)
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    assert not service.calls
    hass.set_state(CoreState.running)
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STARTED)
    await hass.async_block_till_done()
    await _calls(hass, od)
    assert len(service.calls) == 1
    hass.data[DOMAIN]["watchdog"].called = None
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    await _calls(hass, od)
    assert len(service.calls) == 1


async def test_a_reload_neither_repeats_nor_delays(
    hass: HomeAssistant, service: Service, freezer: FrozenDateTimeFactory
) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    freezer.tick(200)
    assert await hass.config_entries.async_reload(od.entry_id)
    await _calls(hass, od)
    assert len(service.calls) == 1
    assert od.runtime_data.watchdog.shown()["code"] == ARRIVED
    freezer.tick(101)
    await _calls(hass, od)
    assert len(service.calls) == 2


async def test_a_reload_in_the_middle_of_a_call(hass: HomeAssistant, service: Service) -> None:
    service.hang = asyncio.Event()
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    old = od.runtime_data.watchdog
    test = hass.async_create_task(old.async_test())
    await asyncio.sleep(0.05)
    assert await hass.config_entries.async_reload(od.entry_id)
    assert old._task.cancelled()
    # The command that waited for it has an answer: nothing is known yet.
    assert (await test)["code"] is None
    service.hang.set()
    await _calls(hass, od)
    assert od.runtime_data.watchdog.shown()["code"] == ARRIVED


async def test_turned_off_or_removed_it_stops(hass: HomeAssistant, service: Service) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    await hass.config_entries.async_remove(od.entry_id)
    await hass.async_block_till_done()
    assert "watchdog" not in hass.data[DOMAIN] and len(service.calls) == 1


# ---------------------------------------------------------------------- what came of it


@pytest.mark.parametrize(
    ("status", "code"), [(200, ARRIVED), (204, ARRIVED), (404, STATUS), (500, STATUS), (304, STATUS)]
)
async def test_the_status_counts(hass: HomeAssistant, service: Service, status: int, code: str) -> None:
    service.answer = status
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    shown = od.runtime_data.snapshot()["watchdog"]
    assert (shown["host"], shown["code"], shown["status"]) == ("127.0.0.1", code, status)
    assert (shown["arrived"] is not None) is (code == ARRIVED) and shown["called"]


@pytest.mark.parametrize(
    ("location", "code", "calls"),
    [
        ("/other", ARRIVED, 2),
        ("http://localhost:{port}/other", ELSEWHERE, 1),
        ("https://elsewhere.invalid/x", ELSEWHERE, 1),
        ("ftp://127.0.0.1/x", ELSEWHERE, 1),
        ("http://somebody@127.0.0.1:{port}/x", ELSEWHERE, 1),
    ],
)
async def test_a_redirect_stays_on_the_same_host(
    hass: HomeAssistant, service: Service, location: str, code: str, calls: int
) -> None:
    service.location = location.format(port=service.server.port)
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    assert od.runtime_data.watchdog.shown()["code"] == code
    assert len(service.calls) == calls


async def test_redirects_have_an_end_and_never_leave_https(hass: HomeAssistant) -> None:
    def session(location: str) -> Any:
        answer = SimpleNamespace(status=302, headers={"Location": location}, close=lambda: None)
        return SimpleNamespace(get=AsyncMock(return_value=answer))

    around = session("/again")
    assert (await watchdog._get(around, URL("https://a.invalid/x")))[0] == ELSEWHERE
    assert around.get.await_count == watchdog.MAX_REDIRECTS + 1
    down = session("http://a.invalid/x")
    assert (await watchdog._get(down, URL("https://a.invalid/x")))[0] == ELSEWHERE
    assert down.get.await_count == 1


async def test_a_server_that_does_not_answer(hass: HomeAssistant, service: Service) -> None:
    service.hang = asyncio.Event()
    with patch.object(watchdog, "SECONDS", 0.1):
        od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
        await _calls(hass, od)
    assert od.runtime_data.watchdog.shown()["code"] == TIMEOUT


async def test_a_server_that_is_not_there(hass: HomeAssistant, service: Service) -> None:
    address = service.address
    await service.server.close()
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: address})
    await _calls(hass, od)
    assert od.runtime_data.watchdog.shown()["code"] == NO_CONNECTION


_KEY = SimpleNamespace(host=SECRET, port=443, ssl=True, is_ssl=True)


@pytest.mark.parametrize(
    ("error", "code", "offline"),
    [
        (aiohttp.ClientConnectorDNSError(_KEY, OSError(SECRET)), NOT_FOUND, OFFLINE),
        (aiohttp.ClientConnectorCertificateError(_KEY, ssl.CertificateError(SECRET)), CERTIFICATE, CERTIFICATE),
        (aiohttp.ClientConnectorError(_KEY, OSError(SECRET)), NO_CONNECTION, OFFLINE),
        (TimeoutError(SECRET), TIMEOUT, OFFLINE),
        (SSRFRedirectError(SECRET), ELSEWHERE, ELSEWHERE),
        (aiohttp.InvalidURL(SECRET), FAILED, FAILED),
        (ValueError(SECRET), FAILED, FAILED),
    ],
)
async def test_no_error_gets_out_with_its_text(
    hass: HomeAssistant,
    hass_ws_client: Any,
    freezer: FrozenDateTimeFactory,
    caplog: pytest.LogCaptureFixture,
    error: Exception,
    code: str,
    offline: str,
) -> None:
    caplog.set_level(logging.DEBUG)
    with patch.object(watchdog, "_get", AsyncMock(side_effect=error)):
        od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: f"https://sim.invalid/{SECRET}"})
        for _ in range(30):
            await _calls(hass, od)
            freezer.tick(60)
        client = await hass_ws_client(hass)
        answer = await _call(client, "watchdog/test")
        assert answer["result"]["code"] == code and SECRET not in json.dumps(answer)
        # Without internet it is not the fault of the address.
        with patch.object(type(od.runtime_data), "internet_up", False):
            assert (await _call(client, "watchdog/test"))["result"]["code"] == offline
    assert SECRET not in _logged(caplog) and "sim.invalid" not in _logged(caplog)


async def test_one_line_in_the_log_for_an_outage(
    hass: HomeAssistant, service: Service, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    def lines() -> list[str]:
        return [r.getMessage() for r in caplog.records if r.name.endswith("off_duty.watchdog")]

    service.answer = 503
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    # Tried again after a minute, and from then on as ever.
    freezer.tick(61)
    await _calls(hass, od)
    assert len(service.calls) == 2 and not lines()
    for _ in range(240):
        freezer.tick(30)
        await _calls(hass, od)
    assert 24 <= len(service.calls) <= 27
    assert len(lines()) == 1 and "it answers with status 503" in lines()[0]
    assert SECRET not in lines()[0] and "127.0.0.1" not in lines()[0]
    # It arrives again: the next outage has its own line, and nothing is said about this.
    service.answer = 200
    freezer.tick(301)
    await _calls(hass, od)
    assert len(lines()) == 1 and od.runtime_data.watchdog.shown()["code"] == ARRIVED
    service.answer = 503
    for _ in range(40):
        freezer.tick(30)
        await _calls(hass, od)
    assert len(lines()) == 2
    # In the log of Off Duty there is never anything about it.
    assert not od.runtime_data.log


async def test_no_line_while_there_is_no_internet(
    hass: HomeAssistant, freezer: FrozenDateTimeFactory, caplog: pytest.LogCaptureFixture
) -> None:
    hass.states.async_set("binary_sensor.net", "off", {"device_class": "connectivity"})
    options = {CONF_WATCHDOG: "https://sim.invalid/x", "internet_entity": "binary_sensor.net"}
    with patch.object(watchdog, "_get", AsyncMock(side_effect=TimeoutError)):
        od = await add_off_duty(hass, {}, **options)
        for _ in range(60):
            await _calls(hass, od)
            freezer.tick(30)
    assert od.runtime_data.watchdog.shown()["code"] == OFFLINE
    assert not [r for r in caplog.records if r.name.endswith("off_duty.watchdog")]


async def test_two_tests_are_one_call(hass: HomeAssistant, service: Service) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: service.address})
    await _calls(hass, od)
    service.hang = asyncio.Event()
    dog = od.runtime_data.watchdog
    both = asyncio.gather(dog.async_test(), dog.async_test())
    await asyncio.sleep(0.05)
    service.hang.set()
    assert [one["code"] for one in await both] == [ARRIVED, ARRIVED]
    assert len(service.calls) == 2


# ---------------------------------------------------------------------- the address


@pytest.mark.parametrize(
    "address",
    [
        f"https://hc.invalid/{SECRET}",
        f"http://192.0.2.7:3001/api/push/{SECRET}?status=up&msg=OK&ping=",
        "https://[2001:db8::7]/x",
        "https://hc.invalid/a%2Fb",
        "HTTPS://hc.invalid/x",
    ],
)
def test_an_address_that_is_fine(address: str) -> None:
    assert checked(f" {address}\n") == address


@pytest.mark.parametrize(
    ("address", "code"),
    [
        ("hc.invalid/x", NOT_AN_ADDRESS),
        ("ftp://hc.invalid/x", NOT_AN_ADDRESS),
        ("file:///etc/passwd", NOT_AN_ADDRESS),
        ("https://", NOT_AN_ADDRESS),
        ("https:///x", NOT_AN_ADDRESS),
        ("https://hc.invalid:99999/x", NOT_AN_ADDRESS),
        ("https://hc.invalid/a b", NOT_AN_ADDRESS),
        ("https://hc.invalid/\r\nX-Sim: 1", NOT_AN_ADDRESS),
        ("https://hc.invalid/é", NOT_AN_ADDRESS),
        ("https://somebody:word@hc.invalid/x", WITH_USER),
        ("https://somebody@hc.invalid/x", WITH_USER),
        ("https://hc.invalid/" + "x" * 500, TOO_LONG),
        (7, NOT_AN_ADDRESS),
        (None, NOT_AN_ADDRESS),
        ({"a": SECRET}, NOT_AN_ADDRESS),
    ],
)
async def test_an_address_that_is_refused(
    hass: HomeAssistant, hass_ws_client: Any, caplog: pytest.LogCaptureFixture, address: Any, code: str
) -> None:
    with pytest.raises(Refused) as err:
        checked(address)
    assert err.value.code == code
    od = await add_off_duty(hass, {})
    answer = await _call(await hass_ws_client(hass), "watchdog/set", address=address)
    assert answer["error"]["code"] == code and answer["error"]["message"] == watchdog.SAID[code]
    assert CONF_WATCHDOG not in od.options
    assert "hc.invalid" not in _logged(caplog) and SECRET not in _logged(caplog)


async def test_set_test_and_take_away(hass: HomeAssistant, hass_ws_client: Any, service: Service) -> None:
    od = await add_off_duty(hass, {}, energy_price=0.3)
    client = await hass_ws_client(hass)
    assert (await _call(client, "watchdog/test"))["error"]["code"] == watchdog.NOT_SET
    assert not service.calls
    assert (await _call(client, "watchdog/set", address=service.address))["success"]
    await hass.async_block_till_done()
    # The first call follows by itself.
    await _calls(hass, od)
    assert len(service.calls) == 1 and od.options["energy_price"] == 0.3
    answer = await _call(client, "watchdog/test")
    assert answer["result"]["code"] == ARRIVED and len(service.calls) == 2
    # Saving the other settings leaves it alone, and they cannot change it.
    assert (await _call(client, "settings", boot_delay=61, missing_minutes=5))["success"]
    await hass.async_block_till_done()
    assert od.options[CONF_WATCHDOG] == service.address
    assert not (await _call(client, "settings", boot_delay=61, missing_minutes=5, watchdog_url=""))["success"]
    assert (await _call(client, "watchdog/set", address=""))["success"]
    await hass.async_block_till_done()
    assert "watchdog" not in hass.data[DOMAIN]
    await _calls(hass, od)
    assert len(service.calls) == 2 and od.runtime_data.snapshot()["watchdog"] == {"host": ""}


async def test_the_address_is_private(
    hass: HomeAssistant, hass_ws_client: Any, service: Service, caplog: pytest.LogCaptureFixture
) -> None:
    caplog.set_level(logging.DEBUG)
    od = await add_off_duty(hass, {})
    client = await hass_ws_client(hass)
    answers = [
        await _call(client, "watchdog/set", address=f"https://hc.invalid/ {SECRET}"),
        await _call(client, "watchdog/set", address=service.address),
    ]
    await hass.async_block_till_done()
    await _calls(hass, od)
    answers += [await _call(client, "watchdog/test"), await _call(client, "export"), await _call(client, "subscribe")]
    answers.append(await client.receive_json())
    manager = od.runtime_data
    snapshot = manager.snapshot()
    diagnostics = await async_get_config_entry_diagnostics(hass, od)
    flow = await hass.config_entries.options.async_init(od.entry_id)
    said = {
        "answers": answers,
        "snapshot": snapshot,
        "diagnostics": diagnostics,
        "log": [manager.log, log_for_reader(manager.log)],
        "stored": manager._data(),
        "system health": await system_health_info(hass),
        "options flow": {key: str(value) for key, value in flow.items()},
        "known": repr(hass.data[DOMAIN]["watchdog"]),
        "states": [state.as_dict() for state in hass.states.async_all()],
        "system log": _logged(caplog),
    }
    for where, what in said.items():
        assert SECRET not in json.dumps(what, default=str), where
    assert snapshot["watchdog"]["host"] == "127.0.0.1"
    # Somebody who may only look does not even see that.
    assert "watchdog" not in for_reader(snapshot)
    assert diagnostics["settings"][CONF_WATCHDOG] is True and "127.0.0.1" not in json.dumps(diagnostics, default=str)
    assert "left_out" not in diagnostics["settings"]
    assert CONF_WATCHDOG in NOT_IN_A_FILE and CONF_WATCHDOG not in SETTINGS


async def test_a_file_cannot_bring_one(hass: HomeAssistant, hass_ws_client: Any) -> None:
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: ""})
    client = await hass_ws_client(hass)
    file = (await _call(client, "export"))["result"]
    assert CONF_WATCHDOG not in file["settings"]
    file["settings"][CONF_WATCHDOG] = f"https://hc.invalid/{SECRET}"
    await _call(client, "import/apply", text=json.dumps(file), settings=True)
    await hass.async_block_till_done()
    assert od.options[CONF_WATCHDOG] == ""


async def test_the_options_flow_keeps_it(hass: HomeAssistant) -> None:
    """It is not in the options of Home Assistant itself, and saving those leaves it as it was."""
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: "https://hc.invalid/x"})
    with patch.object(watchdog, "_get", AsyncMock(return_value=(ARRIVED, 200))):
        flow = await hass.config_entries.options.async_init(od.entry_id)
        flow = await hass.config_entries.options.async_configure(flow["flow_id"], {"next_step_id": "defaults"})
        assert flow["type"] is FlowResultType.FORM
        assert CONF_WATCHDOG not in [str(key) for key in flow["data_schema"].schema]
        await hass.config_entries.options.async_configure(flow["flow_id"], {})
        await hass.async_block_till_done()
    assert od.options[CONF_WATCHDOG] == "https://hc.invalid/x"


async def test_an_older_version_ignores_the_option(hass: HomeAssistant, tmp_path: Path) -> None:
    """v1.0.1 does not call anything, starts as ever, and names only the key in its diagnostics."""
    package = tmp_path / "old_watchdog"
    package.mkdir()
    asked = ["git", "archive", "v1.0.1", "custom_components/off_duty"]
    found = subprocess.run(asked, cwd=Path(__file__).parent.parent, capture_output=True, check=False)
    if found.returncode:
        pytest.skip("v1.0.1 is not in this copy of the repository")
    subprocess.run(["tar", "-x", "--strip-components=2", "-C", str(package)], input=found.stdout, check=True)
    sys.path.insert(0, str(tmp_path))
    try:
        old = importlib.import_module("old_watchdog.manager")
        old_diagnostics = importlib.import_module("old_watchdog.diagnostics")
        old_transfer = importlib.import_module("old_watchdog.websocket")
    finally:
        sys.path.remove(str(tmp_path))
    od = await add_off_duty(hass, {}, **{CONF_WATCHDOG: f"https://hc.invalid/{SECRET}"})
    manager = old.OffDutyManager(hass, od)
    assert SECRET not in json.dumps(manager.snapshot(), default=str)
    settings = old_diagnostics._settings(dict(od.options), old_diagnostics.Aliases(hass))
    assert settings["left_out"] == [CONF_WATCHDOG] and SECRET not in json.dumps(settings)
    # An export of that version takes the settings it knows, by name.
    assert CONF_WATCHDOG not in old_transfer.SETTINGS


def test_a_restart_fits_in_the_grace_time() -> None:
    """The docs say 5 minutes and 10 minutes of grace: two calls in a row can go wrong before the service warns."""
    docs = (Path(__file__).parent.parent / "docs/alerts-and-notifications.md").read_text()
    assert "**Period:** 5 minutes" in docs and "**Grace time:** 10 minutes" in docs
    grace = timedelta(minutes=10)
    assert watchdog.EVERY + watchdog.AGAIN < watchdog.EVERY + grace
