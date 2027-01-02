"""Looks through the history once a day for devices that seem to need a rule."""

from __future__ import annotations

import asyncio
import logging
import re
import time
from collections.abc import Callable
from datetime import UTC, datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.components.light import ColorMode, LightEntityCapabilityAttribute
from homeassistant.components.sensor import SensorDeviceClass, SensorEntityCapabilityAttribute
from homeassistant.config_entries import ConfigEntryState
from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_ENTITY_ID, STATE_UNAVAILABLE, STATE_UNKNOWN
from homeassistant.core import CALLBACK_TYPE, HomeAssistant, callback
from homeassistant.exceptions import HomeAssistantError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import async_call_later
from homeassistant.helpers.recorder import get_instance
from homeassistant.loader import async_get_loaded_integration
from homeassistant.util import dt as dt_util

from .companions import Companions
from .const import CONF_RULE, CONF_SUGGESTIONS, DOMAIN, NEVER_UNLOAD, RULE_MUST_STAY_ON, SUGGESTION_LABEL, SUN_ENTITY
from .devices import above, device_entities, device_name, hardware, is_own_entity, telling_entities
from .groups import name_of
from .hosts import find_host
from .power_check import fits as fits_check
from .power_check import look as look_checks
from .power_check import restored as restored_checks
from .seasonal import look as look_seasons
from .suggestions import (
    HISTORY_DAYS,
    MIN_MATCHES,
    MIN_TOGETHER,
    NETWORK,
    OFFLINE_DAYS,
    WATCH_CLASSES,
    WATCH_SIGNALS,
    Candidate,
    cold_name,
    counts_clients,
    long_outages,
    read_history,
    read_power,
    rule_for,
    suggest,
    together,
)
from .sun import sun_events
from .twins import without_rule

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

SCAN_EVERY = timedelta(hours=24)
# How long an ignored device that was removed is remembered.
KEEP_IGNORED = timedelta(days=31)
# Leaves Home Assistant alone while it is still busy starting.
FIRST_SCAN = timedelta(minutes=2)

# A device is judged by a few of its entities. Sensors come last: they can have a lot of history.
_ENTITIES_PER_DEVICE = 3
_PLUG_DOMAINS = ("switch", "light", "input_boolean")
# A network switch port that powers a camera or an access point. UniFi and Omada file it under the settings.
_POE = re.compile(r"(?<![a-z])poe(?![a-z])")
_JUDGED_STATES = (ConfigEntryState.LOADED, ConfigEntryState.SETUP_RETRY)


def _powers_a_port(entity: er.RegistryEntry) -> bool:
    """True for a switch among the settings that turns the power of a network port on and off."""
    names = (entity.translation_key, entity.unique_id, entity.original_name)
    return entity.domain == "switch" and any(_POE.search(str(name).lower()) for name in names if name)


def _counted(entity: er.RegistryEntry) -> bool:
    """True for a sensor that Home Assistant keeps long-term statistics of."""
    return entity.domain == "sensor" and bool(
        (entity.capabilities or {}).get(SensorEntityCapabilityAttribute.STATE_CLASS)
    )


class SuggestionScanner:
    """Finds devices to suggest, remembers them and leaves out the ones somebody ignored."""

    def __init__(self, hass: HomeAssistant, manager: OffDutyManager, changed: Callable[[], None]) -> None:
        self.hass = hass
        self.manager = manager
        self.at: datetime | None = None
        self.items: list[dict[str, Any]] = []
        # The integrations most of whose devices went away together: config entry id -> since and device ids.
        self.causes: dict[str, dict[str, Any]] = {}
        # The ones of those somebody ignored, until they are back.
        self.ignored_causes: set[str] = set()
        # How long the last look took, in seconds. None for one from before this was kept.
        self.took: float | None = None
        # The version of Off Duty that looked. None for a look from before this was kept.
        self.by: str | None = None
        self.ignored: set[str] = set()
        # The ignored devices that are not in Home Assistant now, and since when. See _forget_gone.
        self._ignored_gone: dict[str, datetime] = {}
        # The rooms and labels that get no advice to have one rule, as "area:<id>" or "label:<id>". See tidy.py.
        self.ignored_tidy: set[str] = set()
        # The devices with a rule that are not offered one with dates again. See seasonal.py.
        self.ignored_seasons: set[str] = set()
        # What the power of the devices that must stay on says about their longest rest, and the devices that get no
        # alert suggested for it again. See power_check.py.
        self.checks: dict[str, dict[str, Any]] = {}
        self.ignored_checks: set[str] = set()
        # What the panel was told last.
        self._told_tidy: list[dict[str, Any]] = []
        # The options they were worked out from, and the rules several devices have: only once for the same options.
        self._alike: tuple[Any, list[tuple[dict[str, Any], list[str]]]] | None = None
        self._changed = changed
        self._cancel_timer: CALLBACK_TYPE | None = None
        self._stopped = False

    @property
    def enabled(self) -> bool:
        return bool(self.manager.entry.options.get(CONF_SUGGESTIONS, True))

    # ------------------------------------------------------------------ storage

    def restore(self, saved: dict[str, Any]) -> None:
        self.at = dt_util.parse_datetime(saved["at"]) if saved.get("at") else None
        self.items = list(saved.get("items", []))
        causes = saved.get("causes")
        self.causes = {
            entry_id: cause
            for entry_id, cause in (causes.items() if isinstance(causes, dict) else ())
            if isinstance(cause, dict)
            and isinstance(cause.get("since"), (int, float))
            and isinstance(cause.get("devices"), list)
        }
        quiet = saved.get("ignored_causes")
        self.ignored_causes = {i for i in quiet if isinstance(i, str)} if isinstance(quiet, list) else set()
        took = saved.get("took")
        self.took = float(took) if isinstance(took, (int, float)) and not isinstance(took, bool) else None
        by = saved.get("by")
        self.by = by if isinstance(by, str) else None
        self.ignored = set(saved.get("ignored", []))
        gone = saved.get("ignored_gone")
        self._ignored_gone = {
            device_id: at
            for device_id, text in (gone.items() if isinstance(gone, dict) else ())
            if isinstance(text, str) and (at := dt_util.parse_datetime(text)) and at.tzinfo
        }
        tidy = saved.get("ignored_tidy")
        self.ignored_tidy = {key for key in tidy if isinstance(key, str)} if isinstance(tidy, list) else set()
        seasons = saved.get("ignored_seasons")
        self.ignored_seasons = {i for i in seasons if isinstance(i, str)} if isinstance(seasons, list) else set()
        self.checks = restored_checks(saved.get("checks"))
        checks = saved.get("ignored_checks")
        self.ignored_checks = {i for i in checks if isinstance(i, str)} if isinstance(checks, list) else set()

    def saved(self) -> dict[str, Any]:
        return {
            "at": self.at.isoformat() if self.at else None,
            "items": self.items,
            # Only once a look was timed: a store without it is one from before.
            **({"took": self.took} if self.took is not None else {}),
            **({"by": self.by} if self.by is not None else {}),
            "ignored": sorted(self.ignored),
            **(
                {"ignored_gone": {k: v.isoformat() for k, v in self._ignored_gone.items()}}
                if self._ignored_gone
                else {}
            ),
            **({"causes": self.causes} if self.causes else {}),
            **({"ignored_causes": sorted(self.ignored_causes)} if self.ignored_causes else {}),
            **({"ignored_tidy": sorted(self.ignored_tidy)} if self.ignored_tidy else {}),
            **({"ignored_seasons": sorted(self.ignored_seasons)} if self.ignored_seasons else {}),
            **({"checks": self.checks} if self.checks else {}),
            **({"ignored_checks": sorted(self.ignored_checks)} if self.ignored_checks else {}),
        }

    # ------------------------------------------------------------------ schedule

    @callback
    def async_start(self) -> None:
        """Plan the next look. Every reload comes past here, so it counts from the last one.

        After an update of Off Duty it looks again soon: what the version before found may be what was put right.
        """
        if not self.enabled:
            return
        wait = FIRST_SCAN
        if self.at and self.by == self._version():
            wait = max(wait, self.at + SCAN_EVERY - dt_util.utcnow())
        self._plan(wait)

    @callback
    def _version(self) -> str:
        return str(async_get_loaded_integration(self.hass, DOMAIN).version)

    @callback
    def async_stop(self) -> None:
        self._stopped = True
        if self._cancel_timer:
            self._cancel_timer()
            self._cancel_timer = None

    @callback
    def _plan(self, wait: timedelta) -> None:
        if self._cancel_timer:
            self._cancel_timer()
        self._cancel_timer = async_call_later(self.hass, wait, self._due)

    @callback
    def _due(self, _now: datetime) -> None:
        self._cancel_timer = None
        self._plan(SCAN_EVERY)
        self._forget_gone()
        self.manager.entry.async_create_background_task(self.hass, self._scan_quietly(), "off_duty suggestions")

    @callback
    def _forget_gone(self) -> None:
        """Forget the ignored devices that were removed long ago: Home Assistant gives them back their id for a month."""
        dev_reg, now = dr.async_get(self.hass), dt_util.utcnow()
        missing = {device_id for device_id in self.ignored if dev_reg.async_get(device_id) is None}
        gone = {device_id: self._ignored_gone.get(device_id, now) for device_id in missing}
        old = {device_id for device_id, at in gone.items() if now - at > KEEP_IGNORED}
        self.ignored -= old
        gone = {device_id: at for device_id, at in gone.items() if device_id not in old}
        self.ignored_seasons = {i for i in self.ignored_seasons if dev_reg.async_get(i) is not None}
        self.ignored_checks = {i for i in self.ignored_checks if dev_reg.async_get(i) is not None}
        if gone != self._ignored_gone:
            self._ignored_gone = gone
            self._changed()

    async def _scan_quietly(self) -> None:
        try:
            await self.async_scan()
        except HomeAssistantError as err:
            _LOGGER.debug("No suggestions: %s", err)

    # ------------------------------------------------------------------ looking

    async def async_scan(self) -> None:
        """Go through the history now."""
        if "recorder" not in self.hass.config.components:
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="no_recorder")
        recorder = get_instance(self.hass)
        days = max(1, min(HISTORY_DAYS, recorder.keep_days))
        now = dt_util.utcnow()
        began = time.monotonic()
        candidates = self._candidates(now)
        plugs = sorted({p for c in candidates for p in c.plugs})
        # A switch can be judged itself and be a plug for others. All of its changes hold its outages as well.
        entities = sorted({e for c in candidates for e in c.entities}.difference(plugs))
        # Only what is gone now can be away for a season.
        away = {
            c.device_id: sensors
            for c in candidates
            if not c.only_watch
            and not c.only_tracked
            and None not in c.entities.values()
            and (sensors := [e.entity_id for e in telling_entities(self.hass, c.device_id) if _counted(e)])
        }
        witnesses = self._witnesses() if away else []
        feeds = self._feeds()
        start = (now - timedelta(days=days)).timestamp()

        tz = dt_util.get_default_time_zone()
        # Without the sun of Home Assistant there is no rule to suggest.
        sun = sun_events(self.hass, now, back=days + 1) if self.hass.states.get(SUN_ENTITY) else ([], [])

        def look() -> tuple[list[dict[str, Any]], dict[str, dict[str, Any]], dict[str, dict[str, Any]]]:
            history = read_history(self.hass, entities, plugs, start, unknown=True)
            # Only for devices that went offline often enough: most never do.
            meters = {
                meter
                for c in candidates
                if any(len(long_outages(gone, now.timestamp())) >= MIN_MATCHES for gone in c.down(history))
                for meter in c.meters
            }
            power = read_power(self.hass, sorted(meters), start) if meters else {}
            others = {
                source.entity
                for c in candidates
                if any(len(long_outages(gone, now.timestamp())) >= MIN_MATCHES for gone in c.down(history))
                for source in c.sources
            }
            # Apart: of an entity that is judged itself, the history above has only the outages.
            said = read_history(self.hass, [], sorted(others), start) if others else {}
            found = suggest(candidates, history, now.timestamp(), days, power, tz, sun, said)
            found, causes = together(candidates, found, now.timestamp())
            seasons = look_seasons(self.hass, away, witnesses, now.timestamp(), tz) if away else []
            # Dates say more than "it is offline". A plug or the like says why, so that goes first.
            told = {item["device_id"] for item in found if item["kind"] not in ("offline", "network")}
            seasons = [item for item in seasons if item["device_id"] not in told]
            seasonal = {item["device_id"] for item in seasons}
            its = read_power(self.hass, sorted({e for entities in feeds.values() for e in entities}), start)
            checks = look_checks(feeds, its)
            return [item for item in found if item["device_id"] not in seasonal] + seasons, causes, checks

        try:
            items, causes, checks = await recorder.async_add_executor_job(look)
        except Exception as err:
            _LOGGER.warning("Could not read the history for suggestions: %s", err)
            raise HomeAssistantError(translation_domain=DOMAIN, translation_key="history_failed") from err
        if self._stopped:
            return  # Off Duty reloaded meanwhile: its new scanner has the say now
        items = await self._that_answer(items)
        if self._stopped:
            return
        # A restart writes every state again, so a long outage can look new. A device that was
        # suggested for being offline stays suggested until it is back.
        gone = {c.device_id for c in candidates if None not in c.entities.values()}
        # The same goes for an integration that is gone as a whole.
        for entry_id, cause in self.causes.items():
            still = [device_id for device_id in cause["devices"] if device_id in gone]
            if entry_id not in causes and len(still) >= MIN_TOGETHER:
                causes[entry_id] = {**cause, "devices": still}
        gone -= {device_id for cause in causes.values() for device_id in cause["devices"]}
        gone -= {c.device_id for c in candidates if c.only_tracked}
        gone -= {item["device_id"] for item in items}
        # Without its chart: that one ended at the time of the scan that made it.
        items += [
            {k: v for k, v in item.items() if k != "chart"}
            for item in self.items
            if item["kind"] == "offline" and item["device_id"] in gone
        ]
        self.at = now
        self.by = self._version()
        self.took = round(time.monotonic() - began, 2)
        self.items = items
        self.causes = causes
        self.checks = checks
        self.ignored_causes &= {*causes, *self._entries_that_fail()}
        self._changed()

    async def _that_answer(self, items: list[dict[str, Any]]) -> list[dict[str, Any]]:
        """Without the devices a ping says the wrong thing about, or nothing: a rule with it would not work.

        Many devices never answer a ping, also while they are on, and some still answer in standby.
        """

        async def fits(item: dict[str, Any]) -> bool:
            if item["kind"] != "network":
                return True
            device_id = item["device_id"]
            if (host := find_host(self.hass, device_id)) is None:
                return False
            answers = (await self.manager.pings.async_ask(host)).answers
            if answers is None:
                return False
            # What it is now, not what it was when the look began.
            judged = self.judged_by(device_id)
            return bool(judged) and answers is (None in judged.values())

        kept = await asyncio.gather(*(fits(item) for item in items))
        return [item for item, keep in zip(items, kept, strict=True) if keep]

    def _candidates(self, now: datetime) -> list[Candidate]:
        """Devices without a rule that Off Duty could do something for."""
        ent_reg = er.async_get(self.hass)
        plugs = self._plugs(ent_reg)
        meters = self._meters(ent_reg)
        companions = Companions(self.hass, {i: state.rule for i, state in self.manager.devices.items()})
        found: list[Candidate] = []
        for device in dr.async_get(self.hass).devices:
            if not self._open(device) or device.disabled_by or device.entry_type is dr.DeviceEntryType.SERVICE:
                continue
            entry = self.hass.config_entries.async_get_entry(device.config_entry_id)
            if entry is None or entry.state not in _JUDGED_STATES:
                continue
            # Off Duty never unloads a hub, so its devices get no off-duty rule suggested. Watching one
            # unloads nothing: a Zigbee smoke alarm is as good a device to watch as any other.
            hub = entry.domain in NEVER_UNLOAD
            watch = self.watch_signal(device)
            if hub and watch is None:
                continue
            entities = self.judged_by(device.id, watch == NETWORK)
            if not entities:
                continue
            seen = tuple(
                (entity_id, state.last_changed_timestamp)
                for entity_id, gone in entities.items()
                if gone is None and (state := self.hass.states.get(entity_id))
            )
            found.append(
                Candidate(
                    device_id=device.id,
                    entities=entities,
                    plugs=self._usable(device.id, plugs),
                    meters=self._usable(device.id, meters),
                    judge_offline=device.created_at <= now - timedelta(days=OFFLINE_DAYS),
                    watch=watch,
                    only_watch=hub,
                    seen=seen,
                    has_host=not hub and find_host(self.hass, device.id) is not None,
                    sources=() if hub else companions.of(device.id),
                    only_tracked=not hub and self._only_tracked(device.id),
                    entry_id=entry.entry_id,
                )
            )
        return found

    def _only_tracked(self, device_id: str) -> bool:
        """True for a device that only has a tracker, such as each phone a router ever saw. A rule does nothing there."""
        # Home Assistant adds the tracker of a device it does not know as disabled, and then there is nothing else.
        entities = telling_entities(self.hass, device_id) or device_entities(
            er.async_get(self.hass), device_id, disabled=True
        )
        return bool(entities) and all(entity.domain == "device_tracker" for entity in entities)

    def _entries_that_fail(self) -> set[str]:
        """The config entries that cannot connect now."""
        found = (self.manager.integration(item["device_id"])[1] for item in self.manager.failing.items())
        return {entry.entry_id for entry in found if entry}

    def _feeds(self) -> dict[str, list[str]]:
        """The devices with a rule of their own to stay on that measure power, each with its sensors for that."""
        found = {
            device_id: [
                e.entity_id
                for e in telling_entities(self.hass, device_id)
                if _counted(e) and (e.device_class or e.original_device_class) == SensorDeviceClass.POWER
            ]
            for device_id, rule in self.manager.watched.items()
            if rule.get(CONF_RULE) == RULE_MUST_STAY_ON and fits_check(rule)
        }
        return {device_id: entities for device_id, entities in found.items() if entities}

    def _witnesses(self) -> list[str]:
        """Sensors that have a number now: their statistics tell when Home Assistant was running."""
        return [
            state.entity_id
            for state in self.hass.states.async_all("sensor")
            if state.attributes.get(SensorEntityCapabilityAttribute.STATE_CLASS)
            and state.state not in (STATE_UNAVAILABLE, STATE_UNKNOWN)
        ]

    def watch_signal(self, device: dr.DeviceEntry) -> str | None:
        """Why somebody would want to know when this device goes missing, going by what Home Assistant knows.

        A sensor for smoke, carbon monoxide, gas or a leak, by its device class. Or a thermometer whose
        name says fridge or freezer: Home Assistant has no device class for those. Or a device with a network
        card that counts its clients: a router, an extender or an access point.
        """
        entities = [e for e in device_entities(er.async_get(self.hass), device.id) if e.disabled_by is None]
        # Not the diagnostic ones: a dishwasher that can tell about a leak is not a leak sensor.
        classes = {
            e.device_class or e.original_device_class
            for e in entities
            if e.domain == "binary_sensor" and e.entity_category is None
        }
        if found := next((signal for signal in WATCH_CLASSES if signal in classes), None):
            return found
        thermometers = [
            e
            for e in entities
            if e.domain == "sensor" and (e.device_class or e.original_device_class) == SensorDeviceClass.TEMPERATURE
        ]
        if thermometers and (
            found := cold_name([device_name(device), *(e.name or e.original_name or "" for e in thermometers)])
        ):
            return found
        # Without a network card it is a program that counts clients, such as a DNS or media server.
        itself = hardware(dr.async_get(self.hass), device)
        if itself is None or all(kind != dr.CONNECTION_NETWORK_MAC for kind, _ in itself.connections):
            return None
        counts = any(e.domain == "sensor" and counts_clients(e.translation_key) for e in entities)
        return NETWORK if counts else None

    def _usable(self, device_id: str, sources: dict[str, str | None]) -> frozenset[str]:
        """The entities that keep working while the device's integration is unloaded."""
        return frozenset(
            entity_id
            for entity_id, owner in sources.items()
            if owner != device_id and not is_own_entity(self.hass, device_id, entity_id)
        )

    def _meters(self, ent_reg: er.EntityRegistry) -> dict[str, str | None]:
        """Everything that measures power: entity id -> the device it belongs to."""
        meters: dict[str, str | None] = {}
        for state in self.hass.states.async_all("sensor"):
            if state.attributes.get(ATTR_DEVICE_CLASS) == SensorDeviceClass.POWER:
                entity = ent_reg.async_get(state.entity_id)
                meters[state.entity_id] = entity.device_id if entity else None
        return meters

    def _plugs(self, ent_reg: er.EntityRegistry) -> dict[str, str | None]:
        """Everything that could cut a device's power: entity id -> the device it belongs to."""
        plugs: dict[str, str | None] = {}
        for entity_id in self.hass.states.async_entity_ids(_PLUG_DOMAINS):
            if entity_id.startswith("light.") and not self._is_relay(entity_id):
                continue
            entity = ent_reg.async_get(entity_id)
            if entity is None:
                plugs[entity_id] = None
            elif entity.platform != DOMAIN and (entity.entity_category is None or _powers_a_port(entity)):
                plugs[entity_id] = entity.device_id
        return plugs

    def _is_relay(self, entity_id: str) -> bool:
        """True for a light that can only be on or off: a relay behind a wall switch looks like that.

        A lamp that dims powers nothing else, and a group is not one thing that can cut the power.
        """
        attributes = state.attributes if (state := self.hass.states.get(entity_id)) else {}
        return list(attributes.get(LightEntityCapabilityAttribute.SUPPORTED_COLOR_MODES) or ()) == [
            ColorMode.ONOFF
        ] and (ATTR_ENTITY_ID not in attributes)

    def judged_by(self, device_id: str, network: bool = False) -> dict[str, float | None]:
        """A few entities that tell whether the device is there, and since when they say it is not.

        `network`: for a router or extender its own tracker is left out when there is anything else. It says
        "not_home" when the device is gone and never gets unavailable, so it would be "never offline".
        """
        telling = telling_entities(self.hass, device_id)
        if network:
            telling = [e for e in telling if e.domain != "device_tracker"] or telling
        entities = sorted(
            telling,
            key=lambda e: (e.domain == "sensor", e.entity_category is not None, e.entity_id),
        )
        judged: dict[str, float | None] = {}
        for entity in entities:
            state = self.hass.states.get(entity.entity_id)
            if state is None:
                continue
            gone = state.state == STATE_UNAVAILABLE
            judged[entity.entity_id] = state.last_changed_timestamp if gone else None
            if len(judged) == _ENTITIES_PER_DEVICE:
                break
        return judged

    def _open(self, device: dr.DeviceEntry) -> bool:
        """True for a device that has no rule, was not ignored and is not Off Duty's own."""
        return (
            device.id not in self.manager.devices
            and device.id not in self.ignored
            and device.config_entry_id != self.manager.entry.entry_id
            and not self.manager.follows_a_rule(device)
        )

    # ------------------------------------------------------------------ read side

    def snapshot(self) -> dict[str, Any]:
        """What the panel shows. Labels are looked up here, so a new one shows up without a scan."""
        items: dict[str, dict[str, Any]] = {}
        causes: list[dict[str, Any]] = []
        if self.enabled:
            dev_reg = dr.async_get(self.hass)
            for device in dr.async_entries_for_label(dev_reg, SUGGESTION_LABEL):
                if self._open(device):
                    items[device.id] = {"device_id": device.id, "kind": "label"}
            # What Off Duty sees now goes before "mostly offline" and "now and then", which say less. A plug,
            # its power, a time of day from the history or a season goes before it: that comes with a rule that fits.
            failing = {item["device_id"]: item for item in self.manager.failing.items()}
            items |= failing
            for item in self.items:
                # A device to watch is never one that is off on purpose: the label and a failing integration say it is.
                if item["kind"] == "watch" and item["device_id"] in items:
                    continue
                if item["kind"] not in ("offline", "network") or item["device_id"] not in failing:
                    items[item["device_id"]] = item
            # The other half of a device that has a rule. Whatever else is known of it, this says why.
            items |= {
                twin: {"device_id": twin, "kind": "twin", "device": device_id}
                for twin, device_id in without_rule(self.hass, self.manager.rules).items()
            }
            items = {k: v for k, v in items.items() if (d := dev_reg.async_get(k)) and self._open(d)}
            # A look from before this was known can still have clients of a router.
            items = {k: v for k, v in items.items() if v["kind"] != "offline" or not self._only_tracked(k)}
            items, causes = self._one_line_each(items)
            # The device it would follow is not watched any more.
            items = {k: v for k, v in items.items() if v["kind"] != "follows" or v["device"] in self.manager.devices}
            # Advice comes after what saves noise now, strongest first. The panel shows a few at a time.
            watch = [v for v in items.values() if v["kind"] == "watch"]
            watch.sort(key=lambda v: (WATCH_SIGNALS.index(v["signal"]), device_name(dev_reg.async_get(v["device_id"]))))
            items = {k: v for k, v in items.items() if v["kind"] != "watch"} | {v["device_id"]: v for v in watch}
        # An integration one of whose devices has a suggestion already is not suggested twice.
        noisy = self.manager.noisy.items(suggested=items)
        return {
            "enabled": self.enabled,
            "at": self.at.isoformat() if self.at else None,
            # With the devices whose suggested boot delay was ignored: "Suggest again" brings those back too.
            # And the rules somebody kept when they were suggested for a look, and the devices somebody still has,
            # and the better rules somebody did not want.
            "ignored": len(self.ignored)
            + self.manager.boot_ignored
            + self.manager.unused_kept
            + self.manager.forgotten_kept
            + self.manager.better_ignored
            + self.manager.season_ignored
            + self.manager.check_ignored
            + self.manager.new_devices.left_out
            + self.manager.noisy.left_out
            + len(self.ignored_causes),
            "items": [self._describe(item) for item in items.values()],
            # Integrations that are gone as a whole, one line each. Not in `items`: it is a fault, not a rule to make.
            "causes": causes,
            # New devices to ask about. Not in `items`: the summary counts those, and tells them.
            "new": self.manager.new_devices.lines({*items, *(item["id"] for item in noisy)}) if self.enabled else [],
            # Integrations that fill the log while their device is away. Not in `items` either: the count is an estimate.
            "noisy": noisy,
            # Rooms and labels whose devices could have one rule together, and how many of them were ignored.
            "tidy": self._tell_tidy(),
            "tidy_ignored": sum(name_of(self.hass, *key.split(":", 1)) is not None for key in self.ignored_tidy),
        }

    def _one_line_each(
        self, items: dict[str, dict[str, Any]]
    ) -> tuple[dict[str, dict[str, Any]], list[dict[str, Any]]]:
        """Take the devices out whose whole integration is gone, and give one line for each such integration."""
        dev_reg = dr.async_get(self.hass)
        causes = {}
        for entry_id, cause in self.causes.items():
            there = [d for i in cause["devices"] if (d := dev_reg.async_get(i)) and self._open(d)]
            if len(there) >= MIN_TOGETHER and self._still_gone(there):
                causes[entry_id] = (datetime.fromtimestamp(cause["since"], UTC).isoformat(), there)
        # One that cannot connect says so itself, without any history.
        failing: dict[str, list[dict[str, Any]]] = {}
        for item in items.values():
            if item["kind"] == "failing" and (device := dev_reg.async_get(item["device_id"])):
                failing.setdefault(device.config_entry_id, []).append(item)
        for entry_id, found in failing.items():
            if len(found) >= MIN_TOGETHER:
                there = [d for item in found if (d := dev_reg.async_get(item["device_id"]))]
                causes[entry_id] = (found[0]["since"], there)
        explained = {device.id for _, there in causes.values() for device in there}
        left = {k: v for k, v in items.items() if k not in explained or v["kind"] not in ("failing", "offline")}
        lines = []
        for entry_id, (since, there) in causes.items():
            if entry_id in self.ignored_causes:
                continue
            # The one the others are connected through stands for them, else the first by name.
            hubs = [above(device) for device in there]
            things = [device for device in there if not self._only_tracked(device.id)]
            main = min(things or there, key=lambda d: (-hubs.count(d.id), device_name(d)))
            integration, entry = self.manager.integration(main.id)
            lines.append(
                {
                    "id": main.id,
                    "name": device_name(main),
                    "integration": integration,
                    "domain": entry.domain if entry else "",
                    "devices": len(there),
                    "since": since,
                    # Clients of a router get no rule.
                    "rule": bool(things),
                }
            )
        return left, lines

    def _still_gone(self, devices: list[dr.DeviceEntry]) -> bool:
        """The history is read once a day: an integration that is back since then needs no line any more."""
        return any(judged and None not in judged.values() for d in devices[:3] if (judged := self.judged_by(d.id)))

    def _describe(self, item: dict[str, Any]) -> dict[str, Any]:
        device = dr.async_get(self.hass).async_get(item["device_id"])
        assert device
        integration, entry = self.manager.integration(device.id)
        return {
            **{k: v for k, v in item.items() if k != "device_id"},
            "id": device.id,
            "name": device_name(device),
            "integration": integration,
            "retrying": entry is not None and entry.state is ConfigEntryState.SETUP_RETRY,
        }

    @callback
    def tidy(self) -> list[dict[str, Any]]:
        """The rooms and labels whose devices could have one rule together. See tidy.py."""
        from .tidy import advice, alike  # noqa: PLC0415 - it needs the checks of the panel, which need the manager

        if not self.enabled:
            return []
        own, options = self.manager.watched, self.manager.entry.options
        if self._alike is None or self._alike[0] is not options:
            self._alike = options, alike(own)
        return advice(self.hass, own, self.manager.groups, self.ignored_tidy, self._alike[1])

    def _tell_tidy(self) -> list[dict[str, Any]]:
        self._told_tidy = self.tidy()
        return self._told_tidy

    @callback
    def async_look_tidy(self) -> None:
        """A device moved to another room, or somebody saw advice that is old: tell the panel when it is another now."""
        if self.tidy() != self._told_tidy:
            self._changed()

    # ------------------------------------------------------------------ actions

    @callback
    def async_ignore(self, device_id: str) -> None:
        self.ignored.add(device_id)
        self._changed()

    @callback
    def async_ignore_cause(self, device_id: str) -> None:
        """Say no more about the integration of this device being gone, until it is back."""
        if device := dr.async_get(self.hass).async_get(device_id):
            self.ignored_causes.add(device.config_entry_id)
            self._changed()

    @callback
    def async_ignore_tidy(self, key: str) -> None:
        self.ignored_tidy.add(key)
        self._changed()

    def to_watch(self, device_ids: list[str]) -> list[str]:
        """The ones among these devices that are suggested as devices that must stay on, or are new, right now."""
        offered = {item["id"] for item in self.snapshot()["items"] if item["kind"] == "watch"}
        offered |= self.manager.new_devices.offered
        return [device_id for device_id in dict.fromkeys(device_ids) if device_id in offered]

    def ready_rules(self) -> dict[str, dict[str, Any]]:
        """The rule of each device that is suggested with one right now: what the first time guide can save."""
        return {item["id"]: rule for item in self.snapshot()["items"] if (rule := rule_for(item))}

    @callback
    def async_forget_ignored(self) -> None:
        self.ignored.clear()
        self.ignored_tidy.clear()
        self.ignored_causes.clear()
        self.manager.forget_boot_ignored()
        self.manager.forget_unused_kept()
        self.manager.forget_forgotten_kept()
        self.manager.forget_better_ignored()
        self.ignored_seasons.clear()
        self.ignored_checks.clear()
        self.manager.new_devices.async_forget()
        self.manager.noisy.async_forget_ignored()
        self._changed()
