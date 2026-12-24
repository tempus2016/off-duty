"""Triggers for the automation editor: a device went off duty, came back, did not come back, went missing.

Each one listens to the event Off Duty fires for it (see the manager), so a trigger fires exactly when its
event does and never from a state: not when Home Assistant starts, and not when Off Duty is reloaded, for a
device that simply still is off duty. The listener is on the bus and not on the manager, which is replaced
by every reload of Off Duty.

The editor offers Off Duty's own binary sensors as the target (`triggers.yaml`), and the "Off Duty" device
they all sit on, which means every watched device. Home Assistant only offers a trigger for the entities a
device has, and Off Duty has none on the watched device itself. In YAML the target may also be the watched
device, one of its own entities, its area or a label.
"""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any

from homeassistant.core import CALLBACK_TYPE, Event, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.target import TargetSelection, async_extract_referenced_entity_ids
from homeassistant.helpers.trigger import ENTITY_STATE_TRIGGER_SCHEMA, Trigger, TriggerActionRunner, TriggerConfig
from homeassistant.helpers.typing import ConfigType

from .const import CONF_RULE, DOMAIN, EVENT_CHANGED, EVENT_MISSING, EVENT_NOT_BACK, EVENT_SWITCHED_OFF
from .rules import conditions

if TYPE_CHECKING:
    from .manager import OffDutyManager


def running(hass: HomeAssistant) -> OffDutyManager | None:
    """Off Duty's manager, also while Off Duty is being set up: it fires events from there too."""
    for entry in hass.config_entries.async_entries(DOMAIN):
        if (manager := getattr(entry, "runtime_data", None)) is not None:
            return manager
    return None


@callback
def in_target(
    hass: HomeAssistant, target: dict[str, Any] | None, device_ids: Iterable[str], sensors: Iterable[str]
) -> set[str]:
    """Those of the watched devices that a target means.

    Read each time, not once: a device that is watched later, or moved to the room, is in it from then on.
    Of Off Duty's own entities only these binary sensors name their device ("off_duty", "missing"): the ones
    the editor offers. So leaving a device's sensor out of the target leaves the device out, whatever
    other entities Off Duty has for it.
    """
    if not target:
        return set()
    found = async_extract_referenced_entity_ids(
        hass, TargetSelection(target), expand_group=False, primary_entities_only=False
    )
    registry = er.async_get(hass)
    devices, own = set(found.referenced_devices), set()
    for entity_id in found.referenced | found.indirectly_referenced:
        if (entity := registry.async_get(entity_id)) is None:
            continue
        if entity.platform == DOMAIN:
            # Off Duty's entities sit on its own device: the watched device is in their unique id.
            own.add(entity.unique_id)
        elif entity.device_id:
            devices.add(entity.device_id)
    return {d for d in device_ids if d in devices or any(f"{d}_{sensor}" in own for sensor in sensors)}


class _EventTrigger(Trigger):
    """Runs the automation when Off Duty fires its event about one of the devices of the target."""

    event: str
    flag: str  # the key in the event that says which way it went
    value: bool = True  # what that key holds when this happens. The other one is another trigger, or none
    words: str  # for the description of the run, after the name of the device
    since: str = "since"  # the moment in the device's state that this is about
    sensor: str = "off_duty"  # which of the device's two binary sensors this is about: the target, and `entity_id`

    @classmethod
    async def async_validate_config(cls, hass: HomeAssistant, config: ConfigType) -> ConfigType:
        return ENTITY_STATE_TRIGGER_SCHEMA(config)

    def __init__(self, hass: HomeAssistant, config: TriggerConfig) -> None:
        super().__init__(hass, config)
        self._target = config.target

    async def async_attach_runner(self, run_action: TriggerActionRunner, did_not_trigger: Any = None) -> CALLBACK_TYPE:
        hass = self._hass

        @callback
        def fired(event: Event) -> None:
            data = event.data
            device_id = data.get("device_id")
            manager = running(hass)
            if data.get(self.flag) is not self.value or manager is None or not isinstance(device_id, str):
                return
            # Anybody can fire an event with this name: only a watched device counts.
            if (state := manager.devices.get(device_id)) is None:
                return
            if not in_target(hass, self._target, [device_id], [self.sensor]):
                return
            since = getattr(state, self.since)
            run_action(
                {
                    "device_id": device_id,
                    "name": state.name,
                    # Why it is off duty, as in the event. Empty for the other triggers.
                    "reason": data.get("reason") or None,
                    # Of a rule with several conditions: what the first one looks at, as on the sensor.
                    "rule": next((c.get(CONF_RULE) for c in conditions(state.rule)), None),
                    "since": since.isoformat() if since else None,
                    "entity_id": er.async_get(hass).async_get_entity_id(
                        "binary_sensor", DOMAIN, f"{device_id}_{self.sensor}"
                    ),
                },
                f"{state.name} {self.words}",
                event.context,
            )

        return hass.bus.async_listen(self.event, fired)


class WentOffDuty(_EventTrigger):
    event, flag, words = EVENT_CHANGED, "off_duty", "went off duty"


class CameBack(_EventTrigger):
    event, flag, words = EVENT_CHANGED, "off_duty", "came back on duty"
    value = False


class DidNotComeBack(_EventTrigger):
    event, flag, words = EVENT_NOT_BACK, "not_back", "did not come back"


class WentMissing(_EventTrigger):
    event, flag, words = EVENT_MISSING, "missing", "went missing"
    since, sensor = "unavailable_since", "missing"


class WasSwitchedOff(_EventTrigger):
    event, flag, words = EVENT_SWITCHED_OFF, "switched_off", "was switched off"
    since, sensor = "off_since", "missing"


TRIGGERS: dict[str, type[Trigger]] = {
    "went_off_duty": WentOffDuty,
    "came_back": CameBack,
    "did_not_come_back": DidNotComeBack,
    "went_missing": WentMissing,
    "was_switched_off": WasSwitchedOff,
}


async def async_get_triggers(hass: HomeAssistant) -> dict[str, type[Trigger]]:
    return TRIGGERS
