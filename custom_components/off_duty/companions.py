"""What else in the house could say that a device is off, for the suggestions.

A router that tracks it, a second integration of the same TV, a receiver or a remote control, a schedule, or a
device that is watched already. Only what keeps working while the device's own integration is unloaded, and nothing
that is worked out from other entities: a template that reads the device would say "off" for ever once it is unloaded.
"""

from __future__ import annotations

from homeassistant.const import ATTR_DEVICE_CLASS, ATTR_ENTITY_ID, STATE_NOT_HOME, STATE_OFF, STATE_ON, STATE_STANDBY
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er

from .const import CONF_RULE, DOMAIN, RULE_MUST_STAY_ON
from .devices import device_name, hardware, is_own_entity
from .hosts import find_host, find_trackers
from .suggestions import MATCH_SECONDS, Source

# The states in which something is off, for each kind of entity that is looked at.
_OFF = {
    "binary_sensor": (STATE_OFF,),
    "media_player": (STATE_OFF, STATE_STANDBY),
    "remote": (STATE_OFF,),
    "schedule": (STATE_OFF,),
}
# The binary sensors that say whether something is there or on.
_CLASSES = {"connectivity", "plug", "power", "running"}
# Entities that are worked out from others, maybe from the device itself.
_DERIVED = {"bayesian", "group", "min_max", "template", "threshold", "trend", "universal"}
# A router waits some minutes before it says that something left.
_ROUTER_LAG = 600
# A watched device goes off duty when its rule says so, which can take some minutes.
_FOLLOW_LAG = 300


class Companions:
    """Everything that could tell about another device, looked up once for each look through the history."""

    def __init__(self, hass: HomeAssistant, rules: dict[str, dict]) -> None:
        self.hass = hass
        self._dev_reg = dr.async_get(hass)
        ent_reg = er.async_get(hass)
        # Entity, its state when off, and the device it belongs to.
        self._entities: list[tuple[str, str, str | None]] = []
        self._follow: list[Source] = []
        for state in hass.states.async_all(list(_OFF)):
            entity = ent_reg.async_get(state.entity_id)
            if entity is None or entity.platform in _DERIVED or entity.platform == DOMAIN:
                continue
            # A watched device can be off duty itself: that is what following it is for.
            if ATTR_ENTITY_ID in state.attributes or entity.device_id in rules:
                continue
            if state.domain == "binary_sensor" and state.attributes.get(ATTR_DEVICE_CLASS) not in _CLASSES:
                continue
            self._entities += [(state.entity_id, off, entity.device_id) for off in _OFF[state.domain]]
        for device_id, rule in rules.items():
            sensor = ent_reg.async_get_entity_id("binary_sensor", DOMAIN, f"{device_id}_off_duty")
            if sensor and rule.get(CONF_RULE) != RULE_MUST_STAY_ON and self._dev_reg.async_get(device_id):
                self._follow.append(Source(sensor, STATE_ON, _FOLLOW_LAG, follows=device_id))
        self._marks: dict[str, set[str]] = {}

    def _known_by(self, device_id: str) -> set[str]:
        """What makes a device the same one in two integrations: its name, its MAC addresses and its address."""
        if device_id not in self._marks:
            marks: set[str] = set()
            if device := self._dev_reg.async_get(device_id):
                thing = hardware(self._dev_reg, device)
                cards = thing.connections if thing else ()
                marks = {f"mac {mac}" for kind, mac in cards if kind == dr.CONNECTION_NETWORK_MAC}
                marks.add(f"name {device_name(device).strip().casefold()}")
                if host := find_host(self.hass, device_id):
                    marks.add(f"host {host}")
            self._marks[device_id] = marks
        return self._marks[device_id]

    @callback
    def of(self, device_id: str) -> tuple[Source, ...]:
        """What could tell that this device is off."""
        mine = self._known_by(device_id)
        found = [
            Source(entity, STATE_NOT_HOME, _ROUTER_LAG, same=True) for entity in find_trackers(self.hass, device_id)
        ]
        for entity_id, off, owner in self._entities:
            if owner != device_id and not is_own_entity(self.hass, device_id, entity_id):
                same = owner is not None and bool(mine & self._known_by(owner))
                found.append(Source(entity_id, off, MATCH_SECONDS, same=same))
        return (*found, *self._follow)
