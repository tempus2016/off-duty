"""NFC tags: scan a tag that Home Assistant knows, and its device is woken, set off duty, or switched between the two.

Tags are Home Assistant's own (its integration `tag`): they are made, written and named there. A scan is an event,
`tag_scanned`, with the id of the tag and the context of whoever scanned it. Here is only which tag does what for which
device (`tags` in the options):

    [{"tag": "<id of its entity in the entity registry>", "device": "<device id>", "does": "wake"}]

THE ID OF A TAG IS PRIVATE. Whoever knows it can send a scan without the tag. So Off Duty never keeps it: a link has the
id the entity registry gave the entity of the tag, which says nothing about the tag, and stays the same when the tag or
its entity gets another name. The id is only read from the event and from the registry, to find that entry. It is in no
option, log, error, export, diagnostics or answer. Mind the name: Home Assistant calls a tag without a name "Tag <id>",
and gives its entity an id with it. See `_name`.

WHO MAY

The user of the event (`access.async_check_scan`), as for the actions: whoever may wake a device may do so with a tag,
and the same for setting it off duty. A scan has no user when it came from a reader that is not a phone, or from an
automation. Nobody can say who that was, so with *Administrators only* it is refused, also for a wake. Whether a device
can be scanned with says nothing about rights: everybody who is logged in can read the id of a tag in Home Assistant.

WHAT IT DOES

What the buttons of the panel do, through the same functions of the manager (`_wake`, `_off`). Setting a device off
that is off duty already does nothing: something set by hand would stay after its rule ends.

WHICH LINKS COUNT

- One tag does one thing for one device. A device has `MAX_EACH` tags at most.
- A device that must stay on has none, and neither has one that is not watched. `pruned` takes such links out whenever
  the rules are saved, and undoing the delete of a rule brings them back (undo.py). A link that is still there, because
  a label was taken off a device, does nothing, and does not stop anybody from using its tag for something else.
- A tag that was deleted in Home Assistant leaves a link that leads nowhere. The panel says so. When it is scanned
  again Home Assistant makes the same tag again by itself, and from then on it works again.

An Off Duty from before this does not know the option, and leaves it as it is.
"""

from __future__ import annotations

import logging
from collections.abc import Mapping
from datetime import datetime, timedelta
from typing import TYPE_CHECKING, Any

from homeassistant.core import Context, Event, HomeAssistant, callback
from homeassistant.exceptions import ServiceValidationError
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.dispatcher import async_dispatcher_send
from homeassistant.util import dt as dt_util

from .access import async_check_scan
from .better_rule import async_by_person
from .const import CONF_DEVICES, CONF_GROUPS, CONF_RULE, CONF_TAGS, DOMAIN, RULE_MUST_STAY_ON, SIGNAL_UPDATE
from .groups import members

if TYPE_CHECKING:
    from .manager import DeviceState, OffDutyManager

_LOGGER = logging.getLogger(__name__)

# Of Home Assistant's own integration. Not imported: Off Duty works without it.
TAG = "tag"
EVENT = "tag_scanned"

WAKE, OFF, SWITCH = "wake", "off", "switch"
DOES = (WAKE, OFF, SWITCH)
MAX_EACH = 5
# The options are only a file: never more than this is read from them.
MAX_ALL = 500
# A phone can send a scan twice, and a reader again and again while the tag lies on it. A scan of the same tag this soon
# after the last one does nothing.
AGAIN = timedelta(seconds=5)
MAX_NAME = 80
# An id shorter than this is no secret, and can be in a name by chance.
_LONG_ID = 8

# Why a tag cannot be linked, as the key of the text that says so.
TAG_GONE = "tag_gone"
TAG_TAKEN = "tag_taken"
TAG_TOO_MANY = "tag_too_many"
TAG_MUST_STAY_ON = "tag_must_stay_on"


# ---------------------------------------------------------------------- the links


def saved(options: Mapping[str, Any]) -> list[dict[str, str]]:
    """The links as the options have them. What is not one is left out, and so is a second one of the same tag."""
    found: dict[str, dict[str, str]] = {}
    listed = options.get(CONF_TAGS)
    for one in listed[:MAX_ALL] if isinstance(listed, list) else []:
        if not isinstance(one, dict) or one.get("does") not in DOES:
            continue
        if isinstance(one.get("tag"), str) and isinstance(one.get("device"), str):
            found.setdefault(one["tag"], {key: one[key] for key in ("tag", "device", "does")})
    return list(found.values())


def with_links(options: Mapping[str, Any], links: list[dict[str, str]]) -> dict[str, Any]:
    """The options with these links. Without any they are as they were before the first one."""
    rest = {key: value for key, value in options.items() if key != CONF_TAGS}
    return rest | ({CONF_TAGS: links} if links else {})


def pruned(hass: HomeAssistant, options: Mapping[str, Any]) -> dict[str, Any]:
    """The options without the links of devices that have no rule in them, or must stay on."""
    if CONF_TAGS not in options:
        return dict(options)
    own = options.get(CONF_DEVICES) or {}
    rules = {device_id: rule for device_id, (rule, _) in members(hass, own, options.get(CONF_GROUPS) or []).items()}
    rules |= own
    return with_links(
        options,
        [
            link
            for link in saved(options)
            if (rule := rules.get(link["device"])) and rule.get(CONF_RULE) != RULE_MUST_STAY_ON
        ],
    )


def put_back(options: Mapping[str, Any], kept: list[dict[str, str]]) -> dict[str, Any]:
    """The change that brings these links back, but for a tag that does something else by now."""
    now = saved(options)
    taken = {link["tag"] for link in now}
    back = [link for link in kept if link["tag"] not in taken]
    return {CONF_TAGS: [*now, *back]} if back else {}


# ---------------------------------------------------------------------- the tags of Home Assistant


@callback
def _entry(hass: HomeAssistant, tag: str) -> er.RegistryEntry | None:
    """The entity of a tag, by the id a link has."""
    found = er.async_get(hass).async_get(tag)
    # The registry also takes an entity id here.
    return found if found and found.id == tag and found.domain == found.platform == TAG else None


def _name(entry: er.RegistryEntry) -> str:
    """The name somebody gave a tag, or nothing. PRIVATE otherwise: the name Home Assistant makes up has the id in it."""
    name = " ".join((entry.name or "").split())
    if len(entry.unique_id) >= _LONG_ID and entry.unique_id.casefold() in name.casefold():
        return ""
    return name[:MAX_NAME]


def _scanned(hass: HomeAssistant, entry: er.RegistryEntry) -> str | None:
    """When a tag was last scanned, which is how somebody finds the one that has no name yet."""
    state = hass.states.get(entry.entity_id)
    at = dt_util.parse_datetime(state.state) if state else None
    return at.isoformat() if at else None


@callback
def known(hass: HomeAssistant) -> list[dict[str, Any]]:
    """Every tag of Home Assistant, for an administrator to choose from. Never with its id."""
    return [
        {"tag": entry.id, "name": _name(entry), "scanned": _scanned(hass, entry)}
        for entry in er.async_get(hass).entities.values()
        if entry.domain == entry.platform == TAG
    ]


@callback
def shown(hass: HomeAssistant, links: list[dict[str, str]]) -> list[dict[str, Any]]:
    """The links of one device, for the page of that device. `gone`: Home Assistant has no such tag any more."""
    return [
        {
            "tag": link["tag"],
            "does": link["does"],
            "name": _name(entry) if (entry := _entry(hass, link["tag"])) else "",
            "gone": entry is None,
        }
        for link in links
    ]


@callback
def refused(hass: HomeAssistant, manager: OffDutyManager, device_id: str, tag: str) -> tuple[str, str] | None:
    """Why this tag cannot do something for this device: the key, and the name of the device it is about. Or None."""
    state = manager.devices[device_id]
    if state.must_stay_on:
        return TAG_MUST_STAY_ON, state.name
    if _entry(hass, tag) is None:
        return TAG_GONE, state.name
    links = saved(manager.entry.options)
    other = next((manager.devices.get(link["device"]) for link in links if link["tag"] == tag), None)
    if other and other is not state and not other.must_stay_on:
        return TAG_TAKEN, other.name
    if sum(link["device"] == device_id and link["tag"] != tag for link in links) >= MAX_EACH:
        return TAG_TOO_MANY, state.name
    return None


# ---------------------------------------------------------------------- a scan


async def _wake(manager: OffDutyManager, state: DeviceState, person: bool) -> None:
    """As the Wake button."""
    await manager.async_wake([state.device_id], person=person)


async def _off(manager: OffDutyManager, state: DeviceState) -> None:
    """Off duty now, by the way that ends best: what has it off duty already goes before setting it by hand."""
    if manager.held_awake(state):
        # Somebody woke it. Without the wake its rule, or what was set by hand, has it off duty again.
        await manager.async_end_wake(state.device_id)
    elif not state.waiting_until:
        await manager.async_set([state.device_id], None, False)
    if state.waiting_until:
        # Its rule holds, and would wait some minutes first.
        await manager.async_skip_wait([state.device_id])


class Tags:
    """The one listener for scans, for as long as Home Assistant runs: a manager is gone during a reload of Off Duty."""

    def __init__(self, hass: HomeAssistant) -> None:
        self.hass = hass
        # When each linked tag was last scanned.
        self._last: dict[str, datetime] = {}

    @callback
    def async_start(self) -> None:
        self.hass.bus.async_listen(EVENT, self._scan)
        self.hass.bus.async_listen(er.EVENT_ENTITY_REGISTRY_UPDATED, self._changed)

    @callback
    def _changed(self, event: Event[er.EventEntityRegistryUpdatedData]) -> None:
        """A tag got a name, or was deleted: the page of its device says so."""
        if event.data["entity_id"].startswith(f"{TAG}."):
            async_dispatcher_send(self.hass, SIGNAL_UPDATE)

    def _link(self, tag: str) -> dict[str, str] | None:
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            return next((link for link in saved(entry.options) if link["tag"] == tag), None)
        return None

    @callback
    def _scan(self, event: Event) -> None:
        registry = er.async_get(self.hass)
        text = event.data.get("tag_id")
        entity_id = registry.async_get_entity_id(TAG, TAG, text) if isinstance(text, str) else None
        entry = registry.async_get(entity_id) if entity_id else None
        if entry is None or self._link(entry.id) is None:
            return
        now, last = dt_util.utcnow(), self._last.get(entry.id)
        self._last[entry.id] = now
        if last is not None and timedelta(0) <= now - last < AGAIN:
            return
        self.hass.async_create_task(self._async_do(entry.id, _name(entry), event.context), "off_duty tag")

    async def _async_do(self, tag: str, name: str, context: Context) -> None:
        # Somebody just saved a rule: whoever stands at the device does not know, so the scan waits for that.
        for entry in self.hass.config_entries.async_entries(DOMAIN):
            async with entry.setup_lock:
                pass
        link = self._link(tag)
        entries = self.hass.config_entries.async_loaded_entries(DOMAIN)
        manager: OffDutyManager | None = entries[0].runtime_data if entries else None
        state = manager.devices.get(link["device"]) if manager and link else None
        if state is None or state.must_stay_on:
            return
        # While Off Duty is paused, one that would be off duty counts as off duty.
        off = state.off_duty or state.paused_off
        wake = link["does"] == WAKE or (link["does"] == SWITCH and off)
        try:
            await async_check_scan(self.hass, context, wake)
        except ServiceValidationError:
            _LOGGER.warning(
                "A tag of %s was scanned by somebody who may not do this (user %s)", state.name, context.user_id
            )
            return
        _LOGGER.info("A tag of %s was scanned by user %s", state.name, context.user_id)
        manager.log_action(state, "tag", name)
        manager.save_soon()
        if wake:
            await _wake(manager, state, await async_by_person(self.hass, context))
        elif not off:
            await _off(manager, state)
        # Also when it did nothing: the log has a line more.
        async_dispatcher_send(self.hass, SIGNAL_UPDATE)
