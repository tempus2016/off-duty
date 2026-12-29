"""Stops an app of Home Assistant while the devices that use it are off duty, and starts it before they are back.

A rule of one device may name one app (`stop_app`, the slug the Supervisor knows it by): a printer server, a slicer. An
administrator chose it. Without a Supervisor there are no apps, and nothing of this is shown.

WHICH APPS

Stopping the wrong one takes down half a house. So an app has to pass every check of `Judge`, when it is chosen and
again just before it is stopped, with what the Supervisor says at that moment. What cannot be told counts as a no:

- What the app is (`_belongs_to_the_system`). Anything from the official repository, that starts before Home Assistant,
  that offers a service or a discovery (brokers, databases, hubs), that has to do with MQTT, that may control Home
  Assistant, the Supervisor or the machine, that has a serial port or that serves the ports of the web. The list of
  words in names is only there for the few that show none of that.
- Who needs it (`Judge._needed`). A config entry whose settings point at the app, but for the integrations that rest with
  it. Another app whose settings do. A rule that reads one of its entities, and a rule by which it must stay on.

What nobody can see from here: an integration set up in YAML, an app that is only opened in a browser, a program
elsewhere that uses it. The docs say so.

STOP ONCE, START ALWAYS

An app that stays stopped is worse than one that goes on running. So what is kept of each app (`Stopped`) is written
before it is stopped, and is only forgotten when the app runs again. A crash in between leaves a note about an app that
still runs, which costs one look. The other way round nobody would ever start it again.

It is stopped after the last of its devices went off duty and its integration was unloaded, once: `Stopped` stays until
one of them is on duty again. It is started as soon as one is, or when no rule names it any more, or when Off Duty is
turned off or removed. Its integration waits for that (`holds`), but no longer than `LIMIT`. A start that fails is tried
again, later and later, and never given up. Only the first failure is told.

Somebody may start the app meanwhile. Then it is theirs, and Off Duty leaves it alone for that time. That only counts
once it was seen stopped: a stop can take longer than the Supervisor answers.

Off Duty never touches the settings of an app. The Supervisor's watchdog leaves one alone that was stopped on request.
With "Start on boot" it runs again after the whole machine restarted, and counts as started by somebody.

Everything here is in `hass.data`, so that a call goes on through a reload of Off Duty, and in the store.
"""

from __future__ import annotations

import asyncio
import logging
import re
from collections.abc import Coroutine, Iterable
from dataclasses import dataclass, field
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.config_entries import SOURCE_IGNORE, ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.hassio import is_hassio
from homeassistant.util import dt as dt_util

from . import scripts
from .const import CONF_MARK_ONLY, CONF_STOP_APP, DOMAIN, NEVER_UNLOAD
from .entries import busy_entries
from .rule_health import inputs

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

HASSIO = "hassio"
STARTED, STARTUP = "started", "startup"

# How long an integration waits for its app. The Supervisor itself answers within 60 seconds, or not at all.
LIMIT = timedelta(seconds=90)
# How long the Supervisor may take to say how its apps are, in seconds.
ASK_SECONDS = 20
# The waits between tries to start one again, in minutes. The last one goes on.
TRIES = (1, 5, 15, 60)
# When the Supervisor could not say who needs an app, it is asked again after this.
ASK_AGAIN = timedelta(minutes=5)
# One that cannot be stopped or started at this moment, or whose state is not clear, is looked at again after this.
LOOK_AGAIN = timedelta(minutes=1)

# Why an app cannot be chosen, or was not stopped.
APP_SYSTEM = "app_system"
APP_NEEDED = "app_needed"
APP_UNKNOWN = "app_unknown"
REFUSED_APPS = {
    APP_SYSTEM: "That app belongs to the system, or gives something to other things, so Off Duty never stops it.",
    APP_NEEDED: "Something else needs that app too, so Off Duty cannot stop it.",
    APP_UNKNOWN: "Nobody can tell now what needs that app. Try again in a moment.",
}

# Words in the slug or the name of apps other things lean on, for those whose settings do not show it.
_WORDS = re.compile(
    r"adguard|appdaemon|assistant|backup|bluetooth|broker|caddy|certbot|cloudflare|configurator|control ?panel|database"
    r"|dhcp|\bdns|dnsmasq|duckdns|editor|emqx|encrypt|esphome|file ?browser|firewall|frigate|gateway|go2rtc|homebridge"
    r"|influx|maria|\bmatter\b|mongo|mosquitto|mqtt|mysql|nginx|node-?red|\bnpm\b|openthread|otbr|pi-?hole|portainer"
    r"|postgres|prometheus|proxy|redis|samba|\bsmb|\bssh|studio code|supervisor|tailscale|terminal|\bthread\b"
    r"|timescale|traefik|tunnel|unbound|updater|victoria|vpn|vscode|watchtower|wireguard|zerotier|zigbee|z-?wave",
    re.IGNORECASE,
)
_WEB_PORTS = {80, 443}
_LOCAL = ("localhost", "127.0.0.1", "::1", "homeassistant", "homeassistant.local", "supervisor", "172.30.32.1")
# More of the settings of one entry or app than this is not looked at: then nobody can tell.
_MAX_VALUES = 20_000


@dataclass
class Stopped:
    """An app that was dealt with for this time off duty. `ours`: Off Duty stopped it, or may have."""

    name: str
    since: datetime
    ours: bool = True
    # The integrations that rest with it: they wait for it.
    entries: list[str] = field(default_factory=list)
    # It was seen stopped: one that runs after that was started by somebody.
    seen: bool = False
    # Tries to start it that failed, and when the next one is due.
    tries: int = 0
    try_at: datetime | None = None
    # Since when it should run again. Not stored: after a restart the wait begins again.
    wanted: datetime | None = None
    # When the Supervisor was asked about it. Not stored.
    looked: datetime | None = None

    def saved(self) -> dict[str, Any]:
        return {
            "name": self.name,
            "since": self.since.isoformat(),
            "ours": self.ours,
            "entries": self.entries,
            "seen": self.seen,
            "tries": self.tries,
        }

    @classmethod
    def restored(cls, saved: Any) -> Stopped | None:
        if not isinstance(saved, dict):
            return None
        since = dt_util.parse_datetime(str(saved.get("since"))) or dt_util.utcnow()
        tries = saved.get("tries")
        return cls(
            name=str(saved.get("name") or ""),
            since=since if since.tzinfo else dt_util.utcnow(),
            ours=saved.get("ours") is not False,
            entries=[str(one) for one in saved.get("entries") or [] if isinstance(one, str)],
            seen=saved.get("seen") is True,
            tries=tries if isinstance(tries, int) and tries > 0 else 0,
        )


# ---------------------------------------------------------------------- what the Supervisor says


async def _info(hass: HomeAssistant, slug: str) -> Any | None:
    """What the Supervisor says about one app now. None: it is not installed. Raises when nobody can tell."""
    from aiohasupervisor import SupervisorNotFoundError
    from homeassistant.components.hassio import get_supervisor_client

    try:
        async with asyncio.timeout(ASK_SECONDS):
            return await get_supervisor_client(hass).addons.addon_info(slug)
    except SupervisorNotFoundError:
        return None


async def _infos(hass: HomeAssistant) -> dict[str, Any]:
    """The same about every installed app. Raises when one of them cannot be read: it might be the one that matters."""
    from homeassistant.components.hassio import get_supervisor_client

    async with asyncio.timeout(ASK_SECONDS):
        apps = get_supervisor_client(hass).addons
        found = await asyncio.gather(*(apps.addon_info(app.slug) for app in await apps.list()))
    return {app.slug: app for app in found}


async def _call(hass: HomeAssistant, action: str, slug: str) -> None:
    """The actions of Home Assistant itself. Those with `addon` in their name are the old ones."""
    await hass.services.async_call(HASSIO, f"app_{action}", {"app": slug}, blocking=True)


# ---------------------------------------------------------------------- which app may be stopped


def _belongs_to_the_system(app: Any) -> bool:
    ports = {port for port in (app.network or {}).values() if port}
    return bool(
        app.repository == "core"
        or app.system_managed
        or app.system_managed_config_entry
        or app.startup != "application"
        or app.discovery
        or any(str(service).startswith("mqtt") or not str(service).endswith(":want") for service in app.services)
        or app.supervisor_role != "default"
        or app.homeassistant_api
        or app.auth_api
        or app.docker_api
        or app.full_access
        or app.host_pid
        or app.host_dbus
        or app.kernel_modules
        or app.privileged
        or app.uart
        or app.gpio
        or ports & _WEB_PORTS
        or _WORDS.search(app.slug.replace("_", " "))
        or _WORDS.search(app.name.replace("_", " "))
    )


@dataclass
class _Settings:
    """The settings of a config entry or an app: every text in them, and every number that can be a port."""

    text: str
    numbers: set[int]

    @classmethod
    def of(cls, data: Any) -> _Settings | None:
        """None when there is too much in them to look at."""
        todo, texts, numbers, seen = [data], [], set(), 0
        while todo:
            item = todo.pop()
            seen += 1
            if seen > _MAX_VALUES:
                return None
            if hasattr(item, "items"):
                todo.extend(value for pair in item.items() for value in pair)
            elif isinstance(item, list | tuple | set | frozenset):
                todo.extend(item)
            elif isinstance(item, str):
                texts.append(item)
                if item.isascii() and item.isdigit() and len(item) < 6:
                    numbers.add(int(item))
            elif isinstance(item, int) and not isinstance(item, bool):
                numbers.add(item)
        text = "\n".join(texts)
        return cls(text, numbers | {int(port) for port in re.findall(r":(\d{1,5})(?!\d)", text)})


def _has_one(text: str, names: Iterable[str]) -> bool:
    """Whether one of these names of a machine is in the text, as a whole."""
    wanted = "|".join(re.escape(name) for name in sorted(names) if name)
    return re.search(rf"(?<![\w.-])(?:{wanted})(?![\w-]|\.\d)", text, re.IGNORECASE) is not None


def _own_addresses(hass: HomeAssistant) -> set[str]:
    """The addresses of the machine Home Assistant runs on: a port of an app is there as well."""
    found = set(_LOCAL)
    for url in (hass.config.internal_url, hass.config.external_url):
        if url and (host := re.match(r"https?://(\[[^\]]+\]|[^/:]+)", url)):
            found.add(host[1].strip("[]"))
    if ip := getattr(hass.config.api, "local_ip", None):
        found.add(str(ip))
    return found


def _points_at(settings: _Settings | None, app: Any, own: set[str]) -> bool:
    """Whether some settings have the address of this app in them, or may have."""
    if settings is None or _has_one(
        settings.text, (app.slug, app.slug.replace("_", "-"), app.hostname, str(app.ip_address))
    ):
        return True
    if not _has_one(settings.text, own):
        return False
    # The ports of one with `host_network` are those of the machine, and nobody says which.
    return app.host_network or bool({int(port) for port in (app.network or {}).values() if port} & settings.numbers)


class Judge:
    """Says which apps can be stopped, with what the Supervisor says of every app at one moment."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, found: dict[str, Any]) -> None:
        self.hass, self.manager, self.found = hass, manager, found
        self.own = _own_addresses(hass)
        self.entries = [
            (entry, _Settings.of([entry.data, entry.options, [part.data for part in entry.subentries.values()]]))
            for entry in hass.config_entries.async_entries()
            if entry.source != SOURCE_IGNORE and entry.disabled_by is None and entry.domain not in (DOMAIN, HASSIO)
        ]
        self.apps = {slug: _Settings.of(app.options) for slug, app in found.items()}

    def refused(self, slug: str, rules: dict[str, dict[str, Any]]) -> str | None:
        """Why this app is never stopped for the devices with these rules, or None."""
        if (app := self.found.get(slug)) is None:
            return APP_UNKNOWN
        try:
            if _belongs_to_the_system(app):
                return APP_SYSTEM
            return APP_NEEDED if self._needed(app, rules) else None
        except Exception as err:  # noqa: BLE001 - a Supervisor that says it in another way: then nobody can tell
            _LOGGER.debug("Could not judge an app: %s", type(err).__name__)
            return APP_UNKNOWN

    def _needed(self, app: Any, rules: dict[str, dict[str, Any]]) -> bool:
        devices, manager = dr.async_get(self.hass), self.manager
        resting = {
            device.config_entry_id
            for device_id, rule in rules.items()
            if not rule.get(CONF_MARK_ONLY) and (device := devices.async_get(device_id)) is not None
        }
        for entry, settings in self.entries:
            if entry.entry_id in resting and entry.domain not in NEVER_UNLOAD:
                continue
            if _points_at(settings, app, self.own):
                return True
        if any(slug != app.slug and _points_at(settings, app, self.own) for slug, settings in self.apps.items()):
            return True
        if (device := _app_device(self.hass, app.slug)) is None:
            return False
        if (state := manager.devices.get(device.id)) is not None and state.must_stay_on:
            return True
        # A rule that reads the app itself could never end: the app only runs again when the rule does not hold.
        entities = er.async_get(self.hass)
        read = {entity for rule in rules.values() for _, entity in inputs(rule)} | manager._read_entities()
        return any((found := entities.async_get(one)) is not None and found.device_id == device.id for one in read)


def _app_device(hass: HomeAssistant, slug: str) -> dr.DeviceEntry | None:
    registry = dr.async_get(hass)
    for entry in hass.config_entries.async_entries(HASSIO):
        if (device := registry.async_get_device_by_identifier((HASSIO, slug), entry.entry_id)) is not None:
            return device
    return None


async def _judge(hass: HomeAssistant, manager: OffDutyManager) -> Judge | None:
    """None: there is no Supervisor, or it does not answer."""
    if not is_hassio(hass):
        return None
    try:
        return Judge(hass, manager, await _infos(hass))
    except Exception as err:  # noqa: BLE001 - whatever it is, nobody can tell
        _LOGGER.debug("The Supervisor did not answer: %s", type(err).__name__)
        return None


async def async_refused(
    hass: HomeAssistant, manager: OffDutyManager, device_id: str, rule: dict[str, Any]
) -> str | None:
    """Why the app of a rule that is about to be saved cannot be stopped, or None."""
    if (judge := await _judge(hass, manager)) is None:
        return APP_UNKNOWN
    slug = rule[CONF_STOP_APP]
    return judge.refused(slug, {**_rules_of(manager, slug), device_id: rule})


async def async_choices(hass: HomeAssistant, manager: OffDutyManager, device_id: str) -> list[dict[str, str]] | None:
    """The apps the rule of this device can stop, by name. None: there is no Supervisor, or it does not answer."""
    if (judge := await _judge(hass, manager)) is None:
        return None
    rule = manager.rules.get(device_id, {})
    can = [
        {"slug": slug, "name": str(app.name)}
        for slug, app in judge.found.items()
        if judge.refused(slug, {**_rules_of(manager, slug), device_id: rule}) is None
    ]
    return sorted(can, key=lambda one: one["name"].casefold())


# ---------------------------------------------------------------------- stopping and starting


def users_of(manager: OffDutyManager) -> dict[str, dict[str, DeviceState]]:
    """For each app that a rule names, the devices of those rules."""
    found: dict[str, dict[str, DeviceState]] = {}
    for device_id, state in manager.devices.items():
        if (slug := state.rule.get(CONF_STOP_APP)) and not state.must_stay_on:
            found.setdefault(slug, {})[device_id] = state
    return found


def _rules_of(manager: OffDutyManager, slug: str) -> dict[str, dict[str, Any]]:
    return {device_id: state.rule for device_id, state in users_of(manager).get(slug, {}).items()}


def _awake(state: DeviceState) -> bool:
    return not state.off_duty or state.early_until is not None


def _manager(hass: HomeAssistant) -> OffDutyManager | None:
    """The one of now: Off Duty may have started again during a call."""
    for entry in hass.config_entries.async_loaded_entries(DOMAIN):
        return entry.runtime_data
    return None


class Apps:
    def __init__(self, manager: OffDutyManager) -> None:
        self.manager = manager
        self.hass = manager.hass

    @property
    def records(self) -> dict[str, Stopped]:
        return self.hass.data.setdefault(DOMAIN, {}).setdefault("apps", {})

    @property
    def _busy(self) -> dict[str, asyncio.Task[None]]:
        return self.hass.data.setdefault(DOMAIN, {}).setdefault("apps_busy", {})

    @property
    def _later(self) -> dict[str, datetime]:
        """Apps nobody could judge, and when they are looked at again."""
        return self.hass.data.setdefault(DOMAIN, {}).setdefault("apps_later", {})

    def saved(self) -> dict[str, Any]:
        return {slug: one.saved() for slug, one in self.records.items()}

    def restore(self, saved: Any) -> None:
        """After a start of Home Assistant. During a reload of Off Duty what is known is newer than the store."""
        if "apps" in self.hass.data.setdefault(DOMAIN, {}):
            return
        for slug, one in (saved if isinstance(saved, dict) else {}).items():
            if record := Stopped.restored(one):
                self.records[str(slug)] = record

    # ------------------------------------------------------------------ in a pass of the manager

    def look_start(self, now: datetime) -> bool:
        """Before integrations are set up: start what is needed again. True when something changed."""
        if self.manager._stopping or self.manager._closed or not self.records:
            return False
        users, changed = users_of(self.manager), False
        for slug, record in list(self.records.items()):
            mine = users.get(slug, {})
            if mine and not any(_awake(state) for state in mine.values()):
                record.wanted = record.try_at = None
                record.tries = 0
                continue
            if slug in self._busy:
                # Perhaps it is only just being stopped: looked at again when that is over.
                record.wanted = record.wanted or now
                continue
            if not record.ours:
                del self.records[slug]
                changed = True
                continue
            record.wanted = min(record.wanted or now, now)
            if record.try_at is None or now >= record.try_at or record.try_at - now > timedelta(hours=2):
                self._begin(slug, self._async_start(slug))
        return changed

    def holds(self, entry_id: str, now: datetime) -> bool:
        """Whether the app of this integration is still being started, so that it has to wait a little."""
        return any(
            record.ours
            and entry_id in record.entries
            and record.wanted is not None
            and not record.tries
            and now - record.wanted < LIMIT
            for record in self.records.values()
        )

    def stopped_for(self, entry_id: str) -> bool:
        """Whether an app this integration may need is stopped: then it is of no use to load it for a while."""
        return any(record.ours and entry_id in record.entries for record in self.records.values())

    def look_stop(self, now: datetime) -> None:
        """After integrations were unloaded: stop what nobody needs any more."""
        if self.manager._stopping or self.manager._closed or not (users := users_of(self.manager)):
            return
        if not is_hassio(self.hass):
            return
        for slug, mine in users.items():
            if slug in self._busy:
                continue
            if (record := self.records.get(slug)) is not None:
                looked = record.looked
                if looked is not None and looked <= now < looked + LOOK_AGAIN:
                    continue
                if record.ours and not record.wanted and self._runs(slug) is record.seen:
                    # It runs although it was seen stopped, or it is stopped and that was not seen yet.
                    record.looked = now
                    self._begin(slug, self._async_look(slug))
                continue
            later = self._later.get(slug)
            if later is not None and now < later <= now + ASK_AGAIN:
                continue
            if all(self._rests(state) for state in mine.values()):
                self._begin(slug, self._async_stop(slug))

    def _runs(self, slug: str) -> bool | None:
        """What Home Assistant knows without asking: that can be some minutes old. None: nothing."""
        from homeassistant.components.hassio import HassioNotReadyError, get_apps_list

        try:
            return next((app["state"] == STARTED for app in get_apps_list(self.hass) if app["slug"] == slug), None)
        except HassioNotReadyError:
            return None

    def _rests(self, state: DeviceState) -> bool:
        """The device is off duty and nothing of it goes on: not its script, not an update, not its integration."""
        manager = self.manager
        if _awake(state) or state.turn != scripts.AWAY or state.device_id in scripts.held(self.hass):
            return False
        if state.switching or manager._installs(state):
            return False
        entry = self.hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
        if entry is None or manager._mark_only(state):
            return True
        if entry.entry_id in busy_entries(self.hass) or manager.visits.on(entry.entry_id):
            return False
        return entry.state is ConfigEntryState.NOT_LOADED

    def _still(self, slug: str, rest: bool) -> OffDutyManager | None:
        """The manager of now, when what was about to happen to the app is still wanted. None: it is not."""
        manager = _manager(self.hass)
        if manager is None or manager._closed or manager._stopping:
            return None
        mine = users_of(manager).get(slug, {})
        if rest:
            return manager if mine and all(manager.apps._rests(state) for state in mine.values()) else None
        return manager if not mine or any(_awake(state) for state in mine.values()) else None

    def _begin(self, slug: str, call: Coroutine[Any, Any, None]) -> None:
        """One thing at a time for each app, and nobody waits for it."""

        async def go() -> None:
            try:
                await call
            except Exception as err:  # noqa: BLE001 - whatever is wrong with an app must not stop Off Duty
                _LOGGER.debug("Looking at an app failed: %s", type(err).__name__)
                self._later[slug] = dt_util.utcnow() + ASK_AGAIN
            finally:
                self._busy.pop(slug, None)
            if (manager := _manager(self.hass)) is not None:
                manager.look_soon()

        # In the background: a slow Supervisor must not hold up a restart of Home Assistant.
        self._busy[slug] = self.hass.async_create_background_task(go(), f"off_duty app {slug}", eager_start=False)

    # ------------------------------------------------------------------ one app

    def _installs(self, manager: OffDutyManager, slug: str) -> bool:
        device = _app_device(self.hass, slug)
        return device is not None and manager.updating.holds_device(device.id)

    async def _async_stop(self, slug: str) -> None:
        found = await _infos(self.hass)
        if (manager := self._still(slug, rest=True)) is None:
            return
        mine, now = users_of(manager)[slug], dt_util.utcnow()
        app = found.get(slug)
        name = str(app.name) if app else slug
        if app is not None and (app.state == STARTUP or self._installs(manager, slug)):
            self._later[slug] = now + LOOK_AGAIN
            return
        record = Stopped(name, now, entries=sorted({s.entry_id for s in mine.values() if s.entry_id}))
        if app is not None and app.state != STARTED:
            # Somebody stopped it before: it is not Off Duty's to start.
            record.ours = False
            self.records[slug] = record
            manager.save_soon()
            return
        rules = {device_id: state.rule for device_id, state in mine.items()}
        why = None if app is None else Judge(self.hass, manager, found).refused(slug, rules)
        if app is None or why:
            if why == APP_UNKNOWN:
                self._later[slug] = now + ASK_AGAIN
                return
            record.ours = False
            self.records[slug] = record
            said = "Not stopped, it is not there" if app is None else "Not stopped, it is needed"
            manager.log_app(mine.values(), "app_kept", f"{said}: {name}")
            manager.save_soon()
            return
        # Before the call: a crash must not leave an app stopped that nobody knows about.
        self.records[slug] = record
        await manager._save_now()
        if self._still(slug, rest=True) is None:
            self.records.pop(slug, None)
            return
        error = None
        try:
            await _call(self.hass, "stop", slug)
        except Exception as err:  # noqa: BLE001
            error = err
        after = None if error is None else await self._state(slug)
        record.seen = error is None or after not in (STARTED, STARTUP, None)
        if not record.seen:
            _LOGGER.warning("Could not stop the app %s: %s", name, error or type(error).__name__)
        self._log(mine.values(), *(("app_stopped", name) if record.seen else ("app_failed", f"Could not stop {name}")))

    async def _async_look(self, slug: str) -> None:
        """Ask how an app is that was stopped, or was to be."""
        app = await _info(self.hass, slug)
        if (record := self.records.get(slug)) is None or record.wanted:
            return
        if app is None or (record.seen and app.state in (STARTED, STARTUP)):
            # Somebody removed it or started it. From here it is theirs, for as long as its devices are off duty.
            record.ours = False
        elif app.state not in (STARTED, STARTUP):
            record.seen = True
        if manager := _manager(self.hass):
            manager.save_soon()

    def _log(self, states: Iterable[DeviceState], action: str, reason: str) -> None:
        """In the log of the manager of now. One that was stopped meanwhile must not write over what came after it."""
        if (manager := _manager(self.hass)) is not None and not manager._closed:
            manager.log_app(states, action, reason)
            manager.save_soon()

    async def _state(self, slug: str) -> str | None:
        """How an app is now, or None when nobody can tell."""
        try:
            app = await _info(self.hass, slug)
        except Exception:  # noqa: BLE001
            return None
        return str(app.state) if app else None

    async def _async_start(self, slug: str) -> None:
        if (record := self.records.get(slug)) is None:
            return
        try:
            app = await _info(self.hass, slug)
            if (manager := self._still(slug, rest=False)) is None:
                return
            mine = users_of(manager).get(slug, {}).values()
            if app is None or app.state in (STARTED, STARTUP):
                # Removed, or somebody was faster.
                self.records.pop(slug, None)
                await manager._save_now()
                return
            if self._installs(manager, slug):
                record.try_at = dt_util.utcnow() + LOOK_AGAIN
                return
            await _call(self.hass, "start", slug)
        except Exception as err:  # noqa: BLE001
            wait = timedelta(minutes=TRIES[min(record.tries, len(TRIES) - 1)])
            record.tries, record.try_at = record.tries + 1, dt_util.utcnow() + wait
            if record.tries == 1:
                _LOGGER.warning("Could not start the app %s, trying again: %s", record.name, err or type(err).__name__)
                manager = _manager(self.hass)
                who = users_of(manager).get(slug, {}).values() if manager else ()
                self._log(who, "app_failed", f"Could not start {record.name}")
            return
        self.records.pop(slug, None)
        self._log(mine, "app_started", record.name)

    async def async_release_all(self) -> None:
        """Off Duty is turned off or removed: nobody else would start these again. Waits for it, but not for ever."""

        async def start(slug: str, record: Stopped) -> None:
            if (busy := self._busy.get(slug)) is not None:
                # A stop that is going on would come after the start.
                await asyncio.wait({busy})
            if not record.ours or self.records.get(slug) is not record:
                return
            app = await _info(self.hass, slug)
            if app is not None and app.state not in (STARTED, STARTUP):
                await _call(self.hass, "start", slug)

        async def tried(slug: str, record: Stopped) -> None:
            try:
                async with asyncio.timeout(LIMIT.total_seconds()):
                    await start(slug, record)
            except Exception as err:  # noqa: BLE001
                _LOGGER.warning(
                    "Could not start the app %s that Off Duty stopped. Start it yourself: %s",
                    record.name,
                    err or type(err).__name__,
                )

        if self.records and is_hassio(self.hass):
            await asyncio.gather(*(tried(slug, record) for slug, record in list(self.records.items())))
        self.records.clear()
        self._later.clear()

    def shown(self, state: DeviceState) -> dict[str, Any] | None:
        """The app of a rule as the panel shows it, for administrators only."""
        if not (slug := state.rule.get(CONF_STOP_APP)):
            return None
        record = self.records.get(slug)
        name = record.name if record and record.name else self._name(slug)
        return {"slug": slug, "name": name, "stopped": bool(record and record.ours and record.seen)}

    def _name(self, slug: str) -> str:
        device = _app_device(self.hass, slug)
        return (device.name_by_user or device.name or slug) if device else slug
