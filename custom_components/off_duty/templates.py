"""The templates of template rules: a device is off duty while its template gives true.

Home Assistant works a template out again when an entity it read changes, with its own limits on how often
(`async_track_template_result`, as its template entities use). The rules only read the last answer, so the
15 second pass never works a template out.

The templates are the normal ones of Home Assistant, not the limited ones: a limited template cannot read
states, which is all a rule is for. They are strict: a name the template does not know is an error, not an
empty text that counts as false and a warning in the log on every render.

A template must not unload anything by accident, so an answer only counts when the template could be
worked out and every entity it names has a state. And it must not read what its own rule takes away: once
unloaded, those entities are unavailable, and the template could never say "back on". A template can pick
its entities while it runs, so what it listens to is looked at again on every pass.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from homeassistant.core import Event, EventStateChangedData, HomeAssistant, callback
from homeassistant.exceptions import TemplateError
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.helpers.event import (
    TrackTemplate,
    TrackTemplateResult,
    TrackTemplateResultInfo,
    async_track_template_result,
)
from homeassistant.helpers.template import RenderInfo, Template, result_as_boolean

from .const import (
    DOMAIN,
    NEVER_UNLOAD,
    TEMPLATE_ALL_STATES,
    TEMPLATE_ERROR,
    TEMPLATE_NOTHING,
    TEMPLATE_OFF_DUTY_ENTITY,
    TEMPLATE_OWN_DOMAIN,
    TEMPLATE_OWN_ENTITY,
    TEMPLATE_SLOW,
)
from .devices import is_own_entity
from .rules import UNSEEN

# How long a template may take when a rule is saved. Home Assistant works it out in its event loop after
# that, on every change of what it reads: a slow one would hold up the whole house.
TIMEOUT = 1.0
# How much of a result or an error the rule editor is sent.
SHOWN = 300
# How many of the entities a template listens to the rule editor is sent by name.
NAMED = 20

type Key = tuple[str, int]  # the device id, and which condition of its rule


@dataclass(frozen=True)
class Listens:
    """What a template read the last time it was worked out, so what makes Home Assistant work it out again."""

    entities: frozenset[str] = frozenset()
    domains: frozenset[str] = frozenset()
    all_states: bool = False
    time: bool = False
    # Only entities that come and go: `states.light | count`.
    lifecycle: bool = False

    @property
    def nothing(self) -> bool:
        return not (self.entities or self.domains or self.all_states or self.time or self.lifecycle)


@dataclass(frozen=True)
class Answer:
    """What a template last said. `true` is None when it could not be worked out, and `error` says why."""

    true: bool | None
    result: Any
    error: str
    listens: Listens

    def unseen(self, hass: HomeAssistant) -> list[str]:
        """The entities it names that have no state to go by: not there, unavailable or unknown."""
        return sorted(
            entity_id
            for entity_id in self.listens.entities
            if (state := hass.states.get(entity_id)) is None or state.state in UNSEEN
        )


def _answer(info: RenderInfo) -> Answer:
    listens = Listens(
        frozenset(info.entities),
        frozenset(info.domains),
        info.all_states,
        info.has_time,
        bool(info.domains_lifecycle or info.all_states_lifecycle),
    )
    if info.exception is not None:
        return Answer(None, None, str(info.exception), listens)
    result = info.result()
    return Answer(result_as_boolean(result), result, "", listens)


def refused_listens(hass: HomeAssistant, device_id: str, listens: Listens) -> tuple[str, str] | None:
    """Why a template rule for this device cannot read these, as an error key and what it is about, or None.

    Every entity in the house: refused, because the template would be worked out again on each change of
    any of them, and the integration's own entities are among them. Every entity of one kind (`states.light`)
    is fine unless the integration Off Duty would unload has an entity of that kind.
    """
    if listens.all_states:
        return TEMPLATE_ALL_STATES, ""
    ent_reg = er.async_get(hass)
    for entity_id in sorted(listens.entities):
        entity = ent_reg.async_get(entity_id)
        if entity is not None and entity.platform == DOMAIN:
            return TEMPLATE_OFF_DUTY_ENTITY, entity_id
        if is_own_entity(hass, device_id, entity_id):
            return TEMPLATE_OWN_ENTITY, entity_id
    if listens.domains:
        device = dr.async_get(hass).async_get(device_id)
        entry = hass.config_entries.async_get_entry(device.config_entry_id) if device else None
        if entry is not None and entry.domain not in NEVER_UNLOAD:
            own = {entity.domain for entity in er.async_entries_for_config_entry(ent_reg, entry.entry_id)}
            if shared := sorted(own & listens.domains):
                return TEMPLATE_OWN_DOMAIN, shared[0]
    return None


async def async_check(hass: HomeAssistant, text: str) -> tuple[Answer, str]:
    """Work a template out once, for saving a rule and for the rule editor. Returns its answer and an error key.

    The first time is in a thread with a time limit, as Home Assistant's own template editor does: nobody
    knows yet how long this one takes. The key is for what is wrong whatever the device: it has an error,
    is too slow, or reads nothing, so its answer would never change.
    """
    template = Template(text, hass)
    try:
        if await template.async_render_will_timeout(TIMEOUT, strict=True):
            return Answer(None, None, "", Listens()), TEMPLATE_SLOW
    except TemplateError as err:
        return Answer(None, None, str(err), Listens()), TEMPLATE_ERROR
    answer = _answer(template.async_render_to_info(strict=True))
    if answer.error:
        return answer, TEMPLATE_ERROR
    return answer, TEMPLATE_NOTHING if answer.listens.nothing else ""


def refused_template(hass: HomeAssistant, device_id: str, checked: tuple[Answer, str]) -> tuple[str, str] | None:
    """Why this device cannot have a rule with the template that was checked, as `refused_listens` says it."""
    answer, problem = checked
    if problem:
        return problem, answer.error[:SHOWN]
    return refused_listens(hass, device_id, answer.listens)


def preview(hass: HomeAssistant, device_id: str, checked: tuple[Answer, str]) -> dict[str, Any]:
    """What the rule editor shows about a template while somebody types it."""
    answer, _ = checked
    refused = refused_template(hass, device_id, checked)
    named = sorted(answer.listens.entities)
    return {
        "true": answer.true,
        "result": None if answer.true is None else str(answer.result)[:SHOWN],
        # Anything else than yes or no counts as no, which is worth saying.
        "plain": isinstance(answer.result, bool | int | float) or str(answer.result).strip().lower() in _YES_NO,
        "error": answer.error[:SHOWN],
        "refused": refused[0] if refused else "",
        "about": refused[1] if refused else "",
        "count": len(named),
        "entities": named[:NAMED],
        "domains": sorted(answer.listens.domains),
        "time": answer.listens.time,
        "unseen": answer.unseen(hass)[:NAMED],
    }


_YES_NO = frozenset({"1", "true", "yes", "on", "enable", "0", "false", "no", "off", "disable"})


class _Tracked(Template):
    """A template that keeps its answer, and tells each time Home Assistant has worked it out again."""

    __slots__ = ("answer", "seen")

    def __init__(self, text: str, hass: HomeAssistant, seen: Callable[[], None]) -> None:
        super().__init__(text, hass)
        self.answer: Answer | None = None
        self.seen = seen

    @callback
    def async_render_to_info(self, *args: Any, **kwargs: Any) -> RenderInfo:
        info = super().async_render_to_info(*args, **kwargs)
        first, self.answer = self.answer is None, _answer(info)
        # Home Assistant only tells when the result changes. A render with the same result matters as much:
        # it may have read an entity of the integration the rule unloads, or one that was unavailable until
        # now. Home Assistant limits how often it works a template out, so this is no more often than that.
        if not first:
            self.seen()
        return info


class Templates:
    """Keeps the templates of the rules worked out, and tells when one of them changes."""

    def __init__(self, hass: HomeAssistant, changed: Callable[[], None]) -> None:
        self.hass = hass
        self._changed = changed
        self._templates: dict[Key, _Tracked] = {}
        self._trackers: list[TrackTemplateResultInfo] = []

    @callback
    def start(self, wanted: dict[Key, str]) -> None:
        """Start listening for these templates. Each one is worked out here, once."""
        for key, text in wanted.items():
            template = self._templates[key] = _Tracked(text, self.hass, self._changed)
            self._trackers.append(
                async_track_template_result(
                    self.hass,
                    [TrackTemplate(template, None)],
                    self._result_changed,
                    strict=True,
                    # Without this Home Assistant writes the error of a template to its log at every start.
                    # The rule shows it instead.
                    log_fn=_quiet,
                )
            )

    @callback
    def stop(self) -> None:
        for tracker in self._trackers:
            tracker.async_remove()
        self._trackers.clear()
        self._templates.clear()

    def answer(self, device_id: str, index: int) -> Answer | None:
        """What the template of this condition last said, or None when there is none."""
        template = self._templates.get((device_id, index))
        return template.answer if template else None

    @callback
    def _result_changed(self, _event: Event[EventStateChangedData] | None, _updates: list[TrackTemplateResult]) -> None:
        self._changed()


def _quiet(_level: int, _message: str) -> None:
    """An error of a template is kept with its answer, not logged."""
