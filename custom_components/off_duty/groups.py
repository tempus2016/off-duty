"""Rules for a label or a room: every device with that label, or in that room, gets the rule.

They are kept in the options under `groups`, a list of rules that each also have a `label` or an `area` key:

    [{"label": "seasonal", "rule": "dates", "start": "11-01", "end": "03-31"},
     {"area": "guest_room", "rule": "plug_off", "entity": "switch.guest_plug"}]

Which rule a device gets:

1. its own rule (`devices` in the options), always. So one device of a label can be an exception, or must stay on;
2. else the rule of the first label in the list that it has;
3. else the rule of the room it is in.

A rule for a label or a room is never `must_stay_on`, `switch` or `manual`, and never has `whole_integration`:
those are for one device, chosen on purpose. It may have `mark_only`: then its devices are only marked. Off Duty's own device, service devices and disabled devices are
never members.

Membership follows the device registry. The manager works it out when it starts, and reloads Off Duty when
a device gets or loses a label, moves to another room, or is added or removed.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from homeassistant.core import HomeAssistant
from homeassistant.helpers import area_registry as ar
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import label_registry as lr

from .const import CONF_AREA, CONF_LABEL, RULE_MUST_STAY_ON
from .devices import device_name

KINDS = (CONF_LABEL, CONF_AREA)

# Why a device with the label, or in the room, does not get the rule.
OWN_RULE = "own_rule"
MUST_STAY_ON = "must_stay_on"
OTHER_GROUP = "other_group"


@dataclass(frozen=True)
class Source:
    """The label or the room a device has its rule from."""

    kind: str  # CONF_LABEL or CONF_AREA
    id: str
    # As it was when Off Duty started. A label that gets another name is still the same label.
    name: str = field(compare=False)

    @property
    def key(self) -> str:
        return f"{self.kind}:{self.id}"


def target(group: dict[str, Any]) -> tuple[str, str]:
    """What a rule is for: ("label", label id) or ("area", area id)."""
    kind = CONF_LABEL if CONF_LABEL in group else CONF_AREA
    return kind, group.get(kind, "")


def rule_of(group: dict[str, Any]) -> dict[str, Any]:
    """The rule itself, as each member gets it."""
    return {key: value for key, value in group.items() if key not in KINDS}


def name_of(hass: HomeAssistant, kind: str, group_id: str) -> str | None:
    """The name of the label or the room, or None when it is not in Home Assistant any more."""
    if kind == CONF_LABEL:
        label = lr.async_get(hass).async_get_label(group_id)
        return label.name if label else None
    area = ar.async_get(hass).async_get_area(group_id)
    return area.name if area else None


def candidates(hass: HomeAssistant, kind: str, group_id: str) -> list[dr.DeviceEntry]:
    """The devices with this label, or in this room, that a rule can be for."""
    dev_reg = dr.async_get(hass)
    found = (
        dr.async_entries_for_label(dev_reg, group_id)
        if kind == CONF_LABEL
        else dr.async_entries_for_area(dev_reg, group_id)
    )
    return [d for d in found if d.disabled_by is None and d.entry_type is not dr.DeviceEntryType.SERVICE]


def members(hass: HomeAssistant, own: dict[str, dict], groups: list[dict]) -> dict[str, tuple[dict, Source]]:
    """Every device that gets its rule from a label or a room: device id -> (rule, where it is from)."""
    found: dict[str, tuple[dict, Source]] = {}
    for wanted in KINDS:
        for group in groups:
            kind, group_id = target(group)
            if kind != wanted or (name := name_of(hass, kind, group_id)) is None:
                continue
            source = Source(kind, group_id, name)
            for device in candidates(hass, kind, group_id):
                if device.id not in own and device.id not in found:
                    found[device.id] = (rule_of(group), source)
    return found


def with_group(groups: list[dict], group: dict[str, Any]) -> list[dict]:
    """The list with this rule in it: in the place of the one its label or room had, or else at the end."""
    if target(group) in map(target, groups):
        return [group if target(old) == target(group) else old for old in groups]
    return [*groups, group]


def overview(hass: HomeAssistant, own: dict[str, dict], groups: list[dict], kind: str, group_id: str) -> dict:
    """Who would get the rule of this label or room, and who is left out and why. For the panel.

    For one that has no rule yet: as if it got one now, at the end of the list.
    """
    listed = groups if (kind, group_id) in map(target, groups) else [*groups, {kind: group_id}]
    resolved = members(hass, own, listed)
    inside: list[dict[str, str]] = []
    left_out: list[dict[str, str]] = []
    for device in candidates(hass, kind, group_id):
        entry = {"id": device.id, "name": device_name(device)}
        if device.id in own:
            why = MUST_STAY_ON if own[device.id].get("rule") == RULE_MUST_STAY_ON else OWN_RULE
            left_out.append({**entry, "why": why})
        elif (source := resolved[device.id][1]).key != f"{kind}:{group_id}":
            left_out.append({**entry, "why": OTHER_GROUP, "kind": source.kind, "group": source.name})
        else:
            inside.append(entry)
    return {
        "kind": kind,
        "id": group_id,
        "name": name_of(hass, kind, group_id),
        "devices": sorted(inside, key=lambda d: d["name"].casefold()),
        "left_out": sorted(left_out, key=lambda d: d["name"].casefold()),
    }


def choices(hass: HomeAssistant, own: dict[str, dict], groups: list[dict]) -> list[dict]:
    """Every label and room of Home Assistant, with who would get its rule. For the panel's editor."""
    found = [(CONF_LABEL, label.label_id) for label in lr.async_get(hass).async_list_labels()]
    found += [(CONF_AREA, area.id) for area in ar.async_get(hass).async_list_areas()]
    return [overview(hass, own, groups, kind, group_id) for kind, group_id in found]
