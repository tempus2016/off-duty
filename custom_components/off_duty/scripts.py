"""Scripts a rule starts: one before its device goes off duty, one when it is back.

A rule may name one script for each (`run_before` and `run_after`, a `script.*` entity id). An administrator
chose them in the rule, and nothing else can be started: no other action, and nothing is handed to the script.

When they are due follows from what is remembered of each device, its `turn`, one of four:

- HERE: on duty, and nothing is due.
- LEAVING: it just went off duty, and nothing was done for that yet. The script before runs now.
- AWAY: off duty. A pause of Off Duty changes nothing about that: the device is as off as it was.
- RETURNING: on duty again, but not back yet: its integration does not run, or the device says nothing. Once it
  is back, the script after runs. A device that goes off duty again first never came back, so neither script
  runs for that: it is AWAY as before.

So each runs once for each time the device really goes and comes back, whatever happens in between: a reload,
a restart, more tries, a wake, a start before the rule ends. The turn is in the store, and it is written before
a script is started: a crash can cost a run, never repeat one.

The script before gets BEFORE_SECONDS. Until it is done the integration stays loaded, and only that one: the
pass goes on. After that the integration is unloaded and the script goes on by itself: it is never cut off.
"""

from __future__ import annotations

import asyncio
import logging

from homeassistant.const import STATE_UNAVAILABLE
from homeassistant.core import Context, HomeAssistant, callback
from homeassistant.helpers import entity_registry as er

from .const import CONF_RUN_AFTER, CONF_RUN_BEFORE, DOMAIN, EVENT_SCRIPT, RULE_SCRIPTS, SCRIPT_DOMAIN

_LOGGER = logging.getLogger(__name__)

HERE = "here"
LEAVING = "leaving"
AWAY = "away"
RETURNING = "returning"
TURNS = (HERE, LEAVING, AWAY, RETURNING)

# How long the integration of a device waits for the script before, in seconds.
BEFORE_SECONDS = 10

# How long the script after waits for a device that says nothing while its integration runs, in seconds. Then it
# runs all the same: it may be what switches the device on.
ANSWER_SECONDS = 60


def scripts_of(rule: dict) -> list[str]:
    """The scripts a rule names, each once."""
    return list(dict.fromkeys(rule[key] for key in RULE_SCRIPTS if rule.get(key)))


def next_turn(turn: str, off_duty: bool, paused_off: bool, on_trial: bool) -> str:
    """The turn of a device after this pass. `on_trial`: its rule holds, and is only tried now."""
    if off_duty:
        return {HERE: LEAVING, RETURNING: AWAY}.get(turn, turn)
    if paused_off:
        return turn
    if turn == LEAVING:
        # Nothing was done for it yet, so there is nothing to come back from.
        return HERE
    if turn == AWAY:
        return HERE if on_trial else RETURNING
    return turn


def held(hass: HomeAssistant) -> dict[str, asyncio.Task[None]]:
    """The devices whose integration waits for their script before, by device id.

    Kept in hass.data: a reload of Off Duty does not cut that short.
    """
    return hass.data.setdefault(DOMAIN, {}).setdefault("scripts", {})


def is_there(hass: HomeAssistant, entity_id: str) -> bool:
    """Whether there is a script by that id that can run: not one that is gone, disabled or has an error in it."""
    state = hass.states.get(entity_id)
    return (
        state is not None and state.state != STATE_UNAVAILABLE and hass.services.has_service(*_action(hass, entity_id))
    )


def _action(hass: HomeAssistant, entity_id: str) -> tuple[str, str]:
    """A script is an action of its own, by the key it was made with: that stays when its entity gets another id."""
    entity = er.async_get(hass).async_get(entity_id)
    return SCRIPT_DOMAIN, entity.unique_id if entity else entity_id.split(".", 1)[1]


@callback
def async_run(hass: HomeAssistant, entity_id: str, device_id: str, name: str, key: str) -> None:
    """Start a script for a device and do not wait for it. `key` says which of the two scripts of its rule it is."""
    # Without a user: an administrator chose this script in the rule, whoever set it off now.
    context = Context()
    hass.bus.async_fire(
        EVENT_SCRIPT,
        {"device_id": device_id, "name": name, "entity_id": entity_id, "when": _WHEN[key]},
        # The first event with this context, so the activity of Home Assistant names Off Duty as the cause.
        context=context,
    )

    async def run() -> None:
        try:
            # This waits until the script is done and says when it fails. `script.turn_on` does neither.
            await hass.services.async_call(*_action(hass, entity_id), blocking=True, context=context)
        except Exception as err:  # noqa: BLE001 - whatever is wrong with a script must not stop Off Duty
            _LOGGER.warning("%s stopped with an error, for %s: %s", entity_id, name, err)
            for entry in hass.config_entries.async_loaded_entries(DOMAIN):
                entry.runtime_data.script_failed(device_id, entity_id)

    # In the background: one that waits for hours must not hold up a restart of Home Assistant.
    task = hass.async_create_background_task(run(), f"off_duty {entity_id}")
    if key != CONF_RUN_BEFORE or task.done():
        return
    waiting = held(hass)

    async def wait() -> None:
        try:
            done, _ = await asyncio.wait({task}, timeout=BEFORE_SECONDS)
            if not done:
                _LOGGER.info("%s takes longer than %s s, not waiting for it", entity_id, BEFORE_SECONDS)
        finally:
            if waiting.get(device_id) is holder:
                del waiting[device_id]
        # The manager of now: Off Duty may have started again meanwhile.
        for entry in hass.config_entries.async_loaded_entries(DOMAIN):
            entry.runtime_data.look_soon()

    holder = hass.async_create_background_task(wait(), f"off_duty before {name}", eager_start=False)
    waiting[device_id] = holder


# What the event says about it.
_WHEN = {CONF_RUN_BEFORE: "before", CONF_RUN_AFTER: "after"}
