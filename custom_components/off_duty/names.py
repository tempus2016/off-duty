"""Says why an integration is not loaded, in the name Home Assistant lists it under.

Home Assistant only shows a reason for an integration that failed, not for one that was unloaded. The
name belongs to the user, so only what Off Duty put behind it is remembered, and only that is removed:
a name somebody changes in the meantime is kept.
"""

from __future__ import annotations

from collections.abc import Awaitable, Callable
from typing import Any

from homeassistant.config_entries import ConfigEntry, ConfigEntryState
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.util import dt as dt_util

from .alerts import message_text
from .const import (
    CONF_ABOVE,
    CONF_ATTRIBUTE,
    CONF_BELOW,
    CONF_END,
    CONF_END_OFFSET,
    CONF_ENTITY,
    CONF_FOLLOWED,
    CONF_HOST,
    CONF_NEGATE,
    CONF_ON_DUTY,
    CONF_PERSON,
    CONF_ROOM,
    CONF_RULE,
    CONF_START,
    CONF_START_OFFSET,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_DATES,
    RULE_ENTITY,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_NO_ANSWER,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    RULE_TIMES,
)
from .devices import condition_unit, device_name
from .rooms import room_name
from .rules import PublicDays, off_for_public_holiday, state_among, states_of, with_unit

_TEXTS = {
    RULE_PLUG_OFF: "why_plug_off",
    RULE_PLUG_POWER: "why_plug_power",
    RULE_TIMES: "why_between",
    RULE_DATES: "why_between",
    RULE_SUN_DOWN: "why_sun_down",
    RULE_SWITCH: "why_switch",
    # Not the template itself: a name is no place for it.
    RULE_TEMPLATE: "why_template",
}


async def _text(
    hass: HomeAssistant, condition: dict[str, Any], language: str | None, public: PublicDays | None = None
) -> str:
    """One condition that holds. `public` tells the public holidays."""
    kind = condition[CONF_RULE]
    if kind == RULE_TIMES and off_for_public_holiday(condition, dt_util.now(), public):
        return await message_text(hass, "why_public_holiday", language)
    if condition.get(CONF_NEGATE):
        if kind == RULE_FOLLOWS:
            # "follows" says nothing about which of the two it is.
            device = dr.async_get(hass).async_get(condition[CONF_FOLLOWED])
            name = device_name(device) if device else condition[CONF_FOLLOWED]
            return await message_text(hass, "why_on_duty", language, device=name)
        plain = {key: value for key, value in condition.items() if key != CONF_NEGATE}
        return await message_text(hass, "why_not", language, reason=await _text(hass, plain, language))
    if kind == RULE_ENTITY:
        state = hass.states.get(condition[CONF_ENTITY])
        if attribute := condition.get(CONF_ATTRIBUTE):
            # Not what it says: that can be private, and everybody sees this name or can hear it.
            return f"{state.name if state else condition[CONF_ENTITY]} ({attribute})"
        # The one of its states it is in. While it is in none, the last answer stands: then all of them.
        said = state_among(condition, state.state if state else None) or " / ".join(states_of(condition))
        return f"{state.name if state else condition[CONF_ENTITY]}: {said}"
    if kind == RULE_NUMBER:
        state = hass.states.get(condition[CONF_ENTITY])
        name = state.name if state else condition[CONF_ENTITY]
        if attribute := condition.get(CONF_ATTRIBUTE):
            name = f"{name} ({attribute})"
        under = CONF_BELOW in condition
        limit = with_unit(condition[CONF_BELOW if under else CONF_ABOVE], condition_unit(hass, condition))
        text = "why_under" if under else "why_over"
        return await message_text(hass, text, language, entity=name, limit=limit)
    if kind == RULE_IDLE:
        state = hass.states.get(condition[CONF_ENTITY])
        name = state.name if state else condition[CONF_ENTITY]
        return await message_text(hass, "why_idle", language, entity=name)
    if kind == RULE_ROOM:
        return await message_text(hass, "why_room", language, room=room_name(hass, condition[CONF_ROOM]))
    if kind == RULE_FOLLOWS:
        device = dr.async_get(hass).async_get(condition[CONF_FOLLOWED])
        name = device_name(device) if device else condition[CONF_FOLLOWED]
        return await message_text(hass, "why_follows", language, device=name)
    if kind == RULE_GONE:
        device = dr.async_get(hass).async_get(condition[CONF_FOLLOWED])
        name = device_name(device) if device else condition[CONF_FOLLOWED]
        return await message_text(hass, "why_gone", language, device=name)
    if kind == RULE_CALENDAR:
        state = hass.states.get(condition[CONF_ENTITY])
        name = state.name if state else condition[CONF_ENTITY]
        return await message_text(hass, "why_calendar", language, calendar=name)
    if kind == RULE_AWAY and condition.get(CONF_PERSON):
        state = hass.states.get(condition[CONF_PERSON])
        name = state.name if state else condition[CONF_PERSON]
        return await message_text(hass, "why_away", language, person=name)
    if kind == RULE_AWAY:
        return await message_text(hass, "why_nobody_home", language)
    if kind == RULE_NO_ANSWER:
        return await message_text(hass, "why_no_answer", language, host=condition[CONF_HOST])
    if kind == RULE_SUN_DOWN and CONF_BELOW in condition:
        return await message_text(hass, "why_sun_below", language, degrees=f"{condition[CONF_BELOW]:g}")
    if kind == RULE_SUN_DOWN and (condition.get(CONF_START_OFFSET) or condition.get(CONF_END_OFFSET)):
        # With offsets the sun can still be up.
        return await message_text(hass, "why_sun_offset", language)
    if kind in _TEXTS:
        values = {"start": condition.get(CONF_START, ""), "end": condition.get(CONF_END, "")}
        on_duty_hours = kind == RULE_TIMES and condition.get(CONF_ON_DUTY)
        return await message_text(hass, "why_outside" if on_duty_hours else _TEXTS[kind], language, **values)
    return ""


async def why(
    hass: HomeAssistant,
    conditions: list[dict[str, Any]],
    override: dict[str, Any] | None,
    language: str | None = None,
    public: PublicDays | None = None,
) -> str:
    """Why a device is off duty, short enough for a name. `conditions` are the ones that hold.

    `public` tells the public holidays, for times that treat those in their own way.
    """
    if override and (mode := override.get("mode")):
        # Its name says enough, in the language of whoever gave it.
        return mode
    if override:
        return await message_text(hass, "why_holiday" if override.get("holiday") else "why_by_hand", language)
    texts = [text for condition in conditions if (text := await _text(hass, condition, language, public))]
    if len(texts) > 2:
        # A name is no place for a list: the first one, and how many more there are.
        return await message_text(hass, "why_more", language, reason=texts[0], count=str(len(texts) - 1))
    return ", ".join(texts)


async def suffix(hass: HomeAssistant, reasons: set[str]) -> str:
    """What to put behind the name. Devices with different reasons only get "off duty"."""
    off_duty = await message_text(hass, "why_off_duty")
    reason = reasons.pop() if len(reasons) == 1 else ""
    return f" ({off_duty}: {reason})" if reason else f" ({off_duty})"


class EntryNames:
    """Adds the reason to the names of config entries, and takes it away again."""

    def __init__(self, hass: HomeAssistant, save: Callable[[], Awaitable[None]]) -> None:
        self.hass = hass
        self.added: dict[str, str] = {}  # entry id -> what was put behind its name
        self._save = save

    def original(self, entry: ConfigEntry) -> str:
        return entry.title.removesuffix(self.added.get(entry.entry_id, ""))

    @callback
    def restore(self, entry_id: str) -> None:
        """Give an entry its own name back."""
        entry = self.hass.config_entries.async_get_entry(entry_id)
        if entry is not None:
            self._rename(entry, self.original(entry))
        self.added.pop(entry_id, None)

    @callback
    def restore_all(self) -> None:
        for entry_id in list(self.added):
            self.restore(entry_id)

    async def async_show(self, wanted: dict[str, str]) -> None:
        """Make the names of these entries, and of no others, end like this."""
        for entry_id in [e for e in self.added if e not in wanted]:
            self.restore(entry_id)
        renames: list[tuple[ConfigEntry, str]] = []
        for entry_id, text in wanted.items():
            entry = self.hass.config_entries.async_get_entry(entry_id)
            if entry is None or not self._may_rename(entry):
                continue
            name = self.original(entry)
            if name and entry.title != name + text:
                renames.append((entry, name + text))
                self.added[entry_id] = text
        if not renames:
            return
        # Saved first: after a crash in between, a name must not keep a reason nobody knows about.
        await self._save()
        for entry, title in renames:
            if self._may_rename(entry):
                self._rename(entry, title)

    @staticmethod
    def _may_rename(entry: ConfigEntry) -> bool:
        """Not while it is running, nor when it still listens for changes: it could load itself again."""
        return entry.state is ConfigEntryState.NOT_LOADED and not entry.disabled_by and not entry.update_listeners

    def _rename(self, entry: ConfigEntry, title: str) -> None:
        if title != entry.title:
            self.hass.config_entries.async_update_entry(entry, title=title)
