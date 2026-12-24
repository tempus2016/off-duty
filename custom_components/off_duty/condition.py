"""Conditions for the automation editor: a device is off duty, or is on duty.

They read what Off Duty knows of the device, which is what its binary sensor shows. The target is the same
as for the triggers (see trigger.py). A target with nothing that Off Duty watches is neither: both are false,
and so are both while Off Duty is not running.
"""

from __future__ import annotations

from typing import Any

import probatio
from homeassistant.const import CONF_OPTIONS, CONF_TARGET
from homeassistant.core import HomeAssistant
from homeassistant.helpers import config_validation as cv
from homeassistant.helpers.condition import Condition, ConditionConfig
from homeassistant.helpers.typing import ConfigType

from .trigger import in_target, running

BEHAVIOR = "behavior"
ANY, ALL = "any", "all"

# With probatio and not voluptuous: Home Assistant only reports a mistake in a condition that is made by
# the library its own schemas are made with.
_SCHEMA = probatio.Schema(
    {
        probatio.Required(CONF_TARGET): cv.TARGET_FIELDS,
        probatio.Required(CONF_OPTIONS, default={}): {
            probatio.Required(BEHAVIOR, default=ANY): probatio.In([ANY, ALL]),
        },
    }
)


class _Duty(Condition):
    off: bool

    @classmethod
    async def async_validate_config(cls, hass: HomeAssistant, config: ConfigType) -> ConfigType:
        return _SCHEMA(config)

    def __init__(self, hass: HomeAssistant, config: ConditionConfig) -> None:
        super().__init__(hass, config)
        self._target = config.target
        self._all = (config.options or {}).get(BEHAVIOR) == ALL

    def _async_check(self, **kwargs: Any) -> bool:
        if (manager := running(self._hass)) is None:
            return False
        found = [
            manager.devices[d].off_duty is self.off
            for d in in_target(self._hass, self._target, manager.devices, ("off_duty", "missing"))
        ]
        return bool(found) and (all(found) if self._all else any(found))


class IsOffDuty(_Duty):
    off = True


class IsOnDuty(_Duty):
    off = False


CONDITIONS: dict[str, type[Condition]] = {"is_off_duty": IsOffDuty, "is_on_duty": IsOnDuty}


async def async_get_conditions(hass: HomeAssistant) -> dict[str, type[Condition]]:
    return CONDITIONS
