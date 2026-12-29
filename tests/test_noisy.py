"""An integration that fills the log while its device is away is suggested (`noisy.py`). Only lines are counted."""

from __future__ import annotations

import json
import logging
import threading
from datetime import UTC, date, datetime, timedelta
from typing import Any

import pytest
from freezegun.api import FrozenDateTimeFactory
from homeassistant.config_entries import SOURCE_REAUTH, ConfigEntryState
from homeassistant.const import EVENT_HOMEASSISTANT_STOP
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.loader import async_get_loaded_integration
from homeassistant.util import dt as dt_util
from pytest_homeassistant_custom_component.common import MockConfigEntry, MockUser, async_fire_time_changed

from custom_components.off_duty.const import STORAGE_KEY
from custom_components.off_duty.diagnostics import async_get_config_entry_diagnostics
from custom_components.off_duty.noisy import BATCH, DAYS, MOST, NEEDED, LogCounter, Record, kept

from .conftest import FAKE, add_fake_entry, add_off_duty, device_id, evaluate, install_fake

LOG = logging.getLogger(f"custom_components.{FAKE}.sensor")
TV = "sensor.lounge_tv"
SECRET = "SECRET 192.0.2.7 token=abc"
PLUG = {"rule": "plug_off", "entity": "switch.plug"}
PLUG_MARKED = {**PLUG, "mark_only": True}


def _handlers() -> list[logging.Handler]:
    return [h for h in logging.root.handlers if isinstance(h, LogCounter)]


class Home:
    """A TV and a radio, each with an entry of the same integration. It is noon on a Friday."""

    def __init__(self, hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> None:
        self.hass, self.freezer = hass, freezer
        self.at = datetime(2026, 12, 4, 12, tzinfo=UTC)

    async def build(self, rules: dict[str, dict] | None = None, together: bool = False, **options: Any) -> Home:
        await self.hass.config.async_set_time_zone("UTC")
        self.freezer.move_to(self.at)
        install_fake(self.hass)
        self.hass.states.async_set("switch.plug", "on")
        self.entry = await add_fake_entry(self.hass, ["lounge_tv", "radio"] if together else ["lounge_tv"])
        self.other = None if together else await add_fake_entry(self.hass, ["radio"])
        self.tv, self.radio = device_id(self.hass, "lounge_tv"), device_id(self.hass, "radio")
        ids = {"tv": self.tv, "radio": self.radio}
        self.od = await add_off_duty(self.hass, {ids[k]: rule for k, rule in (rules or {}).items()}, **options)
        return self

    @property
    def noisy(self) -> Any:
        return self.od.runtime_data.noisy

    @property
    def shown(self) -> list[dict[str, Any]]:
        return self.od.runtime_data.scanner.snapshot()["noisy"]

    async def go(self, seconds: float) -> None:
        self.at += timedelta(seconds=seconds)
        self.freezer.move_to(self.at)
        async_fire_time_changed(self.hass, self.at)
        await self.hass.async_block_till_done()

    async def write(self, lines: int, log: logging.Logger = LOG) -> None:
        """Lines, and the moment they are looked at."""
        for _ in range(lines):
            log.error("%s: cannot reach it", SECRET)
        await self.hass.async_block_till_done()
        await self.go(BATCH + 1)

    def set(self, state: str, *entities: str) -> None:
        for entity in entities or (TV,):
            self.hass.states.async_set(entity, state)

    async def night(self, lines: int = 40, *entities: str, log: logging.Logger = LOG) -> None:
        """Gone for some hours with lines, back, and noon of the next day."""
        noon = self.at
        await self.go(9 * 3600)
        self.set("unavailable", *entities)
        await self.go(3600)
        await self.write(lines, log)
        await self.go(3600)
        self.set("42", *entities)
        await self.go((noon + timedelta(days=1) - self.at).total_seconds())


@pytest.fixture
async def home(hass: HomeAssistant, freezer: FrozenDateTimeFactory) -> Home:
    return Home(hass, freezer)


# ---------------------------------------------------------------------- the handler


def _record(name: str, level: int = logging.ERROR, msg: Any = "x", args: Any = ()) -> logging.LogRecord:
    return logging.LogRecord(name, level, "x.py", 1, msg, args, None)


def test_which_integration_wrote_a_line() -> None:
    handler = LogCounter(lambda: None)
    handler.domains, handler.libraries = frozenset({"tv", "radio"}), {"pytv": "tv"}
    for name in ("homeassistant.components.tv", "custom_components.radio.media_player", "pytv", "pytv.lan.192.0.2.7"):
        handler.handle(_record(name))
    for name in ("homeassistant.components.sensor", "homeassistant.helpers.entity", "pytvs", "", "custom_components.x"):
        handler.handle(_record(name))
    assert handler.take()[1] == {"tv": 3, "radio": 1}
    assert handler.take()[1] == {}


def test_a_line_that_is_wrong_and_a_loop_that_is_closed() -> None:
    def closed() -> None:
        raise RuntimeError("Event loop is closed")

    handler = LogCounter(closed)
    handler.domains = frozenset({"tv"})
    handler.handle(_record("homeassistant.components.tv", msg="%d %d", args=("one",)))
    handler.handle(_record("homeassistant.components."))
    handler.handle(_record(None))  # type: ignore[arg-type]
    assert handler.take()[1] == {"tv": 1}


def test_from_many_threads_at_once() -> None:
    woken: list[int] = []
    handler = LogCounter(lambda: woken.append(1))
    handler.domains = frozenset({"tv"})
    record = _record("homeassistant.components.tv")
    threads = [threading.Thread(target=lambda: [handler.handle(record) for _ in range(2000)]) for _ in range(8)]
    for thread in threads:
        thread.start()
    for thread in threads:
        thread.join()
    assert handler.take()[1] == {"tv": 16000}
    # One timer for a batch, however many lines it has.
    assert woken == [1]


async def test_there_is_only_one(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    (first,) = _handlers()
    assert await hass.config_entries.async_reload(home.od.entry_id)
    (second,) = _handlers()
    assert second is not first
    # One that was left behind is taken away.
    logging.root.addHandler(LogCounter(lambda: None))
    assert await hass.config_entries.async_reload(home.od.entry_id)
    assert len(_handlers()) == 1
    assert await hass.config_entries.async_unload(home.od.entry_id)
    assert _handlers() == []


async def test_none_after_a_stop_or_while_suggestions_are_off(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    await home.night()
    assert home.noisy.records
    hass.config_entries.async_update_entry(home.od, options={**home.od.options, "suggestions": False})
    await hass.async_block_till_done()
    assert _handlers() == [] and home.noisy.records == {} and home.shown == []
    hass.config_entries.async_update_entry(home.od, options={**home.od.options, "suggestions": True})
    await hass.async_block_till_done()
    assert len(_handlers()) == 1
    hass.bus.async_fire(EVENT_HOMEASSISTANT_STOP)
    await hass.async_block_till_done()
    assert _handlers() == []


async def test_a_library_counts_for_the_only_integration_that_names_it(
    hass: HomeAssistant, home: Home, monkeypatch: pytest.MonkeyPatch
) -> None:
    install_fake(hass, "fake_two")
    await home.build()
    await add_fake_entry(hass, ["speaker"], "fake_two")
    for domain, loggers in ((FAKE, ["pyfake", "shared"]), ("fake_two", ["shared"])):
        monkeypatch.setitem(async_get_loaded_integration(hass, domain).__dict__, "loggers", loggers)
    home.noisy._learn()  # noqa: SLF001
    (handler,) = _handlers()
    assert handler.libraries == {"pyfake": FAKE}


# ---------------------------------------------------------------------- what is suggested


async def test_a_loud_integration_is_suggested(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    for _ in range(2):
        await home.night()
        assert home.shown == []
    await home.night()
    (found,) = home.shown
    assert found == {
        "id": home.tv,
        "name": "Lounge Tv",
        "integration": found["integration"],
        "watched": False,
        "lines": 120,
        "gone": 120,
        "days": 4,
        "since": found["since"],
    }
    assert found["since"].startswith("2026-12-04T22:01")
    # Not in the list the weekly summary and the guide go by, and there is no rule that comes with it.
    snapshot = home.od.runtime_data.scanner.snapshot()
    assert snapshot["items"] == []
    assert home.od.runtime_data.scanner.ready_rules() == {}
    # A week without a line, and it is over.
    await home.go(8 * 86400)
    await home.write(1)
    assert home.shown == []


async def test_errors_while_it_is_there_are_a_fault(home: Home) -> None:
    await home.build()
    for _ in range(4):
        await home.night()
        await home.write(10)
    assert home.shown == []
    record = home.noisy.records[home.entry.entry_id]
    assert sum(count[0] for count in record.days.values()) == 160
    assert sum(count[1] for count in record.days.values()) == 200


async def test_lines_around_the_moment_it_goes_do_not_count_as_away(home: Home) -> None:
    """The first line of the batch was written while it was still there."""
    await home.build()
    LOG.error("gone")
    await home.go(10)
    home.set("unavailable")
    await home.write(50)
    assert home.noisy.records == {}


async def test_gone_for_good_is_a_fault(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    home.set("unavailable")
    for _ in range(5):
        await home.go(86400)
        await home.write(100)
    assert home.shown == []
    assert home.noisy.records


async def test_coming_and_going_all_day_is_a_fault(home: Home) -> None:
    await home.build()
    for _ in range(40):
        await home.go(3600)
        home.set("unavailable")
        await home.go(1800)
        await home.write(20)
        home.set("42")
        await home.go(1000)
    assert home.shown == []


async def test_a_restart_does_not_make_an_old_outage_new(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    for _ in range(4):
        # Written again at each start, as Home Assistant does.
        hass.states.async_remove(TV)
        home.set("unavailable")
        assert await hass.config_entries.async_reload(home.od.entry_id)
        await home.go(3600)
        await home.write(100)
        await home.go(86400)
    assert sum(count[2] for count in home.noisy.records[home.entry.entry_id].days.values()) == 0
    assert home.shown == []


async def test_two_that_are_away_together_cannot_be_told_apart(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    for _ in range(4):
        await home.night(40, TV, "sensor.radio")
    assert home.shown == []
    # One after the other they can.
    home.noisy.records.clear()
    for _ in range(3):
        await home.night(40, TV)
        await home.night(50, "sensor.radio")
    assert [(item["id"], item["gone"], item["lines"]) for item in home.shown] == [
        (home.radio, 150, 150),
        (home.tv, 120, 120),
    ]


async def test_every_device_of_the_entry_has_to_be_away(hass: HomeAssistant, home: Home) -> None:
    await home.build(together=True)
    for _ in range(4):
        await home.night(40, TV)
    assert home.noisy.records == {}
    for _ in range(3):
        await home.night(40, TV, "sensor.radio")
    # One row for the entry.
    assert [item["id"] for item in home.shown] == [home.tv]


async def test_one_that_must_stay_on_keeps_its_integration(home: Home) -> None:
    await home.build({"radio": {"rule": "must_stay_on"}}, together=True)
    for _ in range(4):
        await home.night(40, TV, "sensor.radio")
    assert home.shown == []


async def test_one_that_looks_as_if_it_must_stay_on(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    er.async_get(hass).async_update_entity(TV, device_class="temperature", name="Freezer")
    for _ in range(4):
        await home.night()
    assert home.od.runtime_data.scanner.watch_signal(dr.async_get(hass).async_get(home.tv))
    assert home.shown == []


async def test_a_refused_login_is_a_fault(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    for _ in range(3):
        await home.night()
    assert home.shown
    flow = await hass.config_entries.flow.async_init(
        FAKE, context={"source": SOURCE_REAUTH, "entry_id": home.entry.entry_id}, data={}
    )
    assert home.shown == []
    home.set("unavailable")
    await home.go(60)
    await home.write(1)
    # What was counted before is gone too.
    assert home.noisy.records == {}
    hass.config_entries.flow.async_abort(flow["flow_id"])


async def test_one_that_cannot_connect_is_not_suggested_twice(hass: HomeAssistant, home: Home) -> None:
    """That is what failing.py is for."""
    await home.build()
    for _ in range(3):
        await home.night()
    assert home.shown
    hass.data[f"{FAKE}_fail"] = True
    await hass.config_entries.async_reload(home.entry.entry_id)
    assert home.entry.state is ConfigEntryState.SETUP_RETRY
    before = json.dumps(home.noisy.saved()["entries"][home.entry.entry_id]["days"])
    # Not with the time moved on in between: the entry stays where it is.
    for _ in range(3):
        LOG.error("no")
    home.at += timedelta(seconds=700)
    home.freezer.move_to(home.at)
    home.noisy._look(home.at)  # noqa: SLF001
    assert json.loads(before) != home.noisy.records[home.entry.entry_id].days
    assert [item["kind"] for item in home.od.runtime_data.scanner.snapshot()["items"]] == ["failing"]
    assert home.shown == []


async def test_hubs_and_off_duty_itself_are_not_counted(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    MockConfigEntry(domain="mqtt").add_to_hass(hass)
    home.noisy._learn()  # noqa: SLF001
    (handler,) = _handlers()
    assert not {"mqtt", "off_duty"} & handler.domains
    assert FAKE in handler.domains


# ---------------------------------------------------------------------- with a rule


async def test_a_rule_that_only_marks_does_not_help(hass: HomeAssistant, home: Home) -> None:
    await home.build({"tv": PLUG_MARKED})
    for _ in range(3):
        noon = home.at
        await home.go(9 * 3600)
        hass.states.async_set("switch.plug", "off")
        await evaluate(hass, home.od)
        await home.go(3600)
        await home.write(40)
        hass.states.async_set("switch.plug", "on")
        await evaluate(hass, home.od)
        await home.go((noon + timedelta(days=1) - home.at).total_seconds())
    (found,) = home.shown
    assert found["watched"] and found["id"] == home.tv and found["gone"] == 120
    # Another rule: what was counted says nothing about that one.
    hass.config_entries.async_update_entry(home.od, options={**home.od.options, "devices": {home.tv: PLUG}})
    await hass.async_block_till_done()
    assert home.noisy.records == {} and home.shown == []


async def test_a_rule_that_does_not_cover_it(hass: HomeAssistant, home: Home) -> None:
    await home.build({"tv": PLUG})
    for _ in range(3):
        await home.night()
    assert [item["watched"] for item in home.shown] == [True]
    # A rule that cannot work is pointed out as that.
    home.od.runtime_data.devices[home.tv].health = ["something"]
    assert home.shown == []


async def test_on_trial_it_waits(hass: HomeAssistant, home: Home) -> None:
    until = (home.at + timedelta(days=30)).isoformat()
    await home.build({"tv": {**PLUG, "trial_until": until}})
    for _ in range(4):
        await home.night()
    assert home.noisy.records and home.shown == []


# ---------------------------------------------------------------------- answers, and what is kept


async def test_ignored_and_brought_back(
    hass: HomeAssistant, home: Home, hass_ws_client: Any, hass_admin_user: MockUser
) -> None:
    await home.build()
    for _ in range(3):
        await home.night()
    # A token of now: the clock has moved for days.
    refresh = await hass.auth.async_create_refresh_token(hass_admin_user, "http://example.com")
    client = await hass_ws_client(hass, hass.auth.async_create_access_token(refresh))
    ignore = {"type": "off_duty/suggestions/ignore", "about": "log"}
    scanner = home.od.runtime_data.scanner
    for device, count in ((home.radio, 0), ("gone", 0), (home.tv, 1)):
        await client.send_json_auto_id({**ignore, "device_id": device})
        assert (await client.receive_json())["success"]
        assert len(home.noisy.ignored) == count
    assert home.shown == [] and scanner.snapshot()["ignored"] == 1
    # The device itself is not ignored: something else may still be suggested for it.
    assert scanner.ignored == set()
    assert await hass.config_entries.async_reload(home.od.entry_id)
    assert home.shown == [] and home.od.runtime_data.scanner.snapshot()["ignored"] == 1
    home.od.runtime_data.scanner.async_forget_ignored()
    assert len(home.shown) == 1
    # "It is never off" is about the device, so this is not said of it either.
    home.od.runtime_data.scanner.async_ignore(home.tv)
    assert home.shown == []


async def test_nothing_of_a_line_is_kept(hass: HomeAssistant, home: Home, hass_storage: dict[str, Any]) -> None:
    await home.build()
    assert "noisy" not in home.od.runtime_data._data()  # noqa: SLF001
    for _ in range(3):
        await home.night(log=logging.getLogger(f"custom_components.{FAKE}.{SECRET}"))
    assert home.shown
    await home.od.runtime_data._save_now()  # noqa: SLF001
    stored = hass_storage[STORAGE_KEY]["data"]
    assert set(stored["noisy"]) == {"entries"}
    assert set(stored["noisy"]["entries"][home.entry.entry_id]) == {"since", "rules", "seen", "days"}
    file = await async_get_config_entry_diagnostics(hass, home.od)
    assert file["suggestions"]["noisy"] == 1
    for text in (stored, home.shown, home.od.runtime_data.log, file):
        assert "SECRET" not in json.dumps(text, default=str) and "192.0.2.7" not in json.dumps(text, default=str)


async def test_it_is_written_seldom(hass: HomeAssistant, home: Home, monkeypatch: pytest.MonkeyPatch) -> None:
    await home.build()
    home.set("unavailable")
    await home.go(3600)
    saves: list[int] = []
    monkeypatch.setattr(home.od.runtime_data, "save_soon", lambda: saves.append(1) or home.noisy.saved())
    monkeypatch.setattr(home.od.runtime_data, "_save", lambda: None)
    for _ in range(100):
        await home.write(5)
    # A hundred minutes and more.
    assert len(saves) <= 2


async def test_no_timer_while_nobody_writes(home: Home) -> None:
    await home.build()
    assert home.noisy._cancel_timer is None  # noqa: SLF001
    LOG.info("not a warning")
    await home.hass.async_block_till_done()
    assert home.noisy._cancel_timer is None  # noqa: SLF001


async def test_an_entry_that_is_removed(hass: HomeAssistant, home: Home) -> None:
    await home.build()
    for _ in range(3):
        await home.night()
    home.noisy.async_ignore(home.tv)
    await hass.config_entries.async_remove(home.entry.entry_id)
    await hass.async_block_till_done()
    assert home.noisy.records == {} and home.noisy.ignored == set()


def test_the_store_can_say_anything() -> None:
    now = datetime(2026, 12, 4, 12, tzinfo=UTC)
    good = {"since": "2026-12-01T10:00:00+00:00", "rules": 5, "seen": 3.5, "days": {"2026-12-03": [1, 2, 1]}}
    for saved in (None, [], "x", 5, {"a": None}, {"a": {}}, {"a": {**good, "since": 5}}, {"a": {**good, "days": []}}):
        assert kept(saved, now) == {}
    for since in ("2027-01-01T00:00:00+00:00", "2026-12-01T10:00:00", "x"):
        assert kept({"a": {**good, "since": since}}, now) == {}
    bad = {"x": [1, 1, 1], "2026-12-02": [1, 1], "2026-12-01": ["1", 1, 1], "2026-11-01": [1, 1, 1], "2026-12-04": 5}
    found = kept({"a": {**good, "days": {**bad, **good["days"]}}, "b": {**good, "rules": "x", "seen": None}}, now)
    assert found["a"].days == {"2026-12-03": [1, 2, 1]}
    assert found["a"].saved() == good
    assert (found["b"].rules, found["b"].seen) == (0, 0.0)
    assert len(kept({str(n): good for n in range(MOST + 50)}, now)) == MOST


@pytest.mark.parametrize(
    ("days", "said"),
    [
        ([[40, 40, 1]] * 3, True),
        ([[NEEDED, NEEDED, 1]] * 2, False),
        ([[30, 30, 1]] * 3, False),
        ([[40, 45, 1]] * 3, False),
        ([[45, 50, 1]] * 3, True),
        ([[40, 40, 0], [40, 40, 1], [40, 40, 1]], False),
        ([[40, 40, 10]] * 3, False),
    ],
)
def test_when_it_says_enough(days: list[list[int]], said: bool) -> None:
    dt_util.set_default_time_zone(UTC)
    today = date(2026, 12, 7)
    one = Record(datetime(2026, 11, 1, tzinfo=UTC), days={f"2026-12-0{n + 3}": count for n, count in enumerate(days)})
    found = one.found(today)
    assert bool(found) is said
    assert not found or found["days"] == DAYS
