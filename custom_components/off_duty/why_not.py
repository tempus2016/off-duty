"""Why a device is on duty, or off duty: every part of its rule with its answer, and what goes before the rule.

For the rule editor. Nothing is judged here. The answers are those the manager gave on its last pass (`Check`),
with the waits it counts itself (`PowerTrack`), and what goes before the rule is read from what the manager
keeps about the device. So this says what Off Duty really goes by, also when that is an old answer. Looking
changes nothing: no wait begins or ends, nothing is stored or logged.

Two things are added to the answers of the last pass. What a condition reads now (the state of its plug, who is
home) is read at the moment somebody looks. And when a condition changes next is worked out for what is known
ahead, with `ahead` and `windows` of rules.py: the clock, dates, sunsets, and the events of a calendar that were
read for the rule.

The answer names states of other entities, so it is for administrators only.
"""

from __future__ import annotations

from datetime import datetime, timedelta
from typing import Any

from homeassistant.config_entries import ConfigEntryState
from homeassistant.core import HomeAssistant
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util

from .const import (
    CONF_ATTRIBUTE,
    CONF_BELOW,
    CONF_ENTITY,
    CONF_FOLLOWED,
    CONF_HOST,
    CONF_NEGATE,
    CONF_PERSON,
    CONF_PUBLIC_HOLIDAYS,
    CONF_RULE,
    CONF_WORD,
    DOMAIN,
    JOIN_AND,
    MAX_SAID_LENGTH,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_FOLLOWS,
    RULE_GONE,
    RULE_IDLE,
    RULE_NO_ANSWER,
    RULE_ROOM,
    RULE_SUN_DOWN,
    RULE_SWITCH,
    RULE_TEMPLATE,
    STATE_HOME,
    SUN_ENTITY,
)
from .devices import away_people, device_name, reading
from .entries import busy_entries
from .idle import use_shown
from .manager import (
    ANSWERED,
    CANNOT_WORK,
    LAST_STANDS,
    Check,
    DeviceState,
    OffDutyManager,
    _early,
    _override_reason,
    _planned_until,
)
from .rooms import RoomTrack, room_shown
from .rule_health import ENTITY_UNAVAILABLE
from .rules import (
    UNSEEN,
    PublicDays,
    ahead,
    ahead_days,
    everything,
    exceptions,
    is_away,
    minutes_of,
    parts,
    reads_of,
    to_float,
    windows,
)
from .sun import sun_events
from .trial import is_over as trial_is_over

# How many of the other devices of an integration are named.
NAMED = 10
# How long the moments that are known ahead are kept for somebody who looks: working out a year of dates again
# on every pass would be a waste.
KEPT = timedelta(minutes=1)


class WhyNot:
    """The answers for one device, for one panel that looks. Asked again after every pass."""

    def __init__(self, hass: HomeAssistant, device_id: str) -> None:
        self.hass = hass
        self.device_id = device_id
        self._moments: list[dict[str, Any] | None] = []
        self._for: Any = None
        self._at: datetime | None = None

    def answer(self, manager: OffDutyManager) -> dict[str, Any] | None:
        """None for a device without a rule, and for one that must stay on: that has no conditions."""
        state = manager.devices.get(self.device_id)
        if state is None or state.must_stay_on:
            return None
        now = dt_util.utcnow()
        join, groups = parts(state.rule)
        moments = self._next(manager, state, now)
        items, offs, at = [], [], 0
        for group_join, members in groups:
            shown = [
                {**_condition(self.hass, manager, state, at + i, condition), "next": moments[at + i]}
                for i, condition in enumerate(members)
            ]
            at += len(members)
            offs.append([condition["off"] for condition in shown])
            items.append({"join": group_join, "conditions": shown})
        # As they are written, so one that holds is one that keeps the device on duty. The pass has them turned round.
        besides = [
            {**_condition(self.hass, manager, state, at + i, exception, turned=True), "next": moments[at + i]}
            for i, exception in enumerate(exceptions(state.rule))
        ]
        return {
            "off_duty": state.off_duty,
            "since": _iso(state.since),
            "holds": state.verdict[0],
            "join": join,
            "items": items,
            "unless": besides,
            "needs": needs(join, [(group_join, mine) for (group_join, _), mine in zip(groups, offs, strict=True)]),
            "besides": _besides(self.hass, manager, state),
        }

    def _next(self, manager: OffDutyManager, state: DeviceState, now: datetime) -> list[dict[str, Any] | None]:
        """When the answer of each condition changes next, as far as that is known ahead."""
        members = everything(state.rule)
        offs = [check.off for check in state.checks]
        events = {
            c[CONF_ENTITY]: found
            for c in members
            if c.get(CONF_RULE) == RULE_CALENDAR
            and c.get(CONF_ENTITY)
            and (found := manager.calendars.events(c[CONF_ENTITY], now)) is not None
        }
        key = (members, offs, events, dt_util.get_default_time_zone())
        if self._at is None or key != self._for or not timedelta(0) <= now - self._at < KEPT:
            self._for, self._at = key, now
            self._moments = [
                _changes(self.hass, condition, check, events, now, manager.public_holidays.days)
                for condition, check in zip(members, state.checks, strict=True)
            ]
        return self._moments


def needs(join: str, groups: list[tuple[str, list[bool]]]) -> dict[str, Any] | None:
    """What has to become true for the whole rule to hold, or None when it holds.

    As a group: how its parts are joined ("and": all of them, "or": one of them is enough), and the parts, each
    the number of a condition in the order of the rule, or a group again.
    """
    found: list[Any] = []
    at = 0
    for group_join, offs in groups:
        missing = [at + i for i, off in enumerate(offs) if not off]
        at += len(offs)
        if not missing if group_join == JOIN_AND else len(missing) < len(offs):
            if join != JOIN_AND:
                return None
            continue
        found.append(missing[0] if len(missing) == 1 else {"join": group_join, "items": missing})
    if not found:
        return None
    if len(found) == 1 and isinstance(found[0], dict):
        return found[0]
    return {"join": join, "items": found}


def _changes(
    hass: HomeAssistant,
    condition: dict,
    check: Check,
    events: dict[str, list],
    now: datetime,
    public: PublicDays | None = None,
) -> dict[str, Any] | None:
    """The next moment this condition begins or stops to hold, and how many days ahead that is."""
    zone = dt_util.get_default_time_zone()
    at: datetime | None = None
    if check.how != ANSWERED:
        return None
    if condition.get(CONF_RULE) == RULE_CALENDAR:
        entity = condition.get(CONF_ENTITY)
        # The events that were read end somewhere: what goes on until then has no known end.
        end = now + timedelta(hours=24)
        found = windows(condition, now, end, zone, planned=events) if entity in events else None
        spans = found[0] if found else []
        if spans and (spans[0][0] <= now) == check.off:
            at = spans[0][1] if check.off else spans[0][0]
        at = at if at and at < end else None
    else:
        sunny = condition.get(CONF_RULE) == RULE_SUN_DOWN and CONF_BELOW not in condition
        sun = sun_events(hass, now, ahead_days(condition) + 2) if sunny else ([], [])
        found = ahead(condition, now, zone, sun, public=public)
        # Not one that hangs on a day nobody knows of whether it is a public holiday.
        if found and found["off_now"] == check.off and found["on_how" if check.off else "off_how"] == "exact":
            at = found["on_at"] if check.off else found["off_at"]
    if at is None:
        return None
    return {"at": at.isoformat(), "days": (at.astimezone(zone).date() - now.astimezone(zone).date()).days}


def _condition(
    hass: HomeAssistant, manager: OffDutyManager, state: DeviceState, index: int, condition: dict, turned: bool = False
) -> dict[str, Any]:
    """One condition: what the last pass said of it, and what it reads now.

    `turned` is for an exception: what the pass said is the opposite of what is written.
    """
    check = state.checks[index]
    off = check.off != turned
    # Turned round, the minutes are those until it stops being true. The list is about what is not true yet.
    counting = check.how == ANSWERED and not off and check.track.below_since is not None
    counts = counting and not condition.get(CONF_NEGATE)
    problem = next((p for p in state.health if p.index == index), None)
    # When that is only that its entity is unavailable for long, what it reads says the same.
    works = check.how != CANNOT_WORK and (problem is None or problem.key == ENTITY_UNAVAILABLE)
    now = _reads(hass, manager, state, index, condition) if works else None
    # Two kinds are judged without a usable state as well, because their minutes go on.
    unread = now is not None and (
        now.get("state", "") in (None, *UNSEEN)
        or now.get("away", True) is None
        or now.get("occupied", True) is None
        or now.get("gone", True) is None
    )
    return {
        "rule": condition,
        "off": off,
        # Whether that is an answer of the last pass, the one from before that stands, or no answer at all.
        "how": LAST_STANDS if unread and check.how == ANSWERED else check.how,
        "since": _iso(check.since),
        # It is true, but has to last some minutes: when those are over, by the count of the manager itself.
        "counts_until": _iso(check.track.below_since + timedelta(minutes=minutes_of(condition))) if counts else None,
        "problem": problem.shown() if problem else None,
        "now": now,
    }


def _reads(
    hass: HomeAssistant, manager: OffDutyManager, state: DeviceState, index: int, condition: dict
) -> dict[str, Any] | None:
    """What a condition reads, at this moment. Nothing for the clock: everybody has one."""
    kind, entity = condition.get(CONF_RULE), condition.get(CONF_ENTITY)
    if kind == RULE_SWITCH:
        own = er.async_get(hass).async_get_entity_id("switch", DOMAIN, f"{state.device_id}_off_duty_switch")
        return {"entity": own, "state": "on" if state.switch_on else "off"} if own else None
    if kind == RULE_SUN_DOWN:
        if CONF_BELOW not in condition:
            return _state_of(hass, SUN_ENTITY)
        sun = hass.states.get(SUN_ENTITY)
        height = to_float(str(sun.attributes.get("elevation"))) if sun else None
        return _state_of(hass, SUN_ENTITY) if height is None else {"degrees": height}
    if kind == RULE_CALENDAR and condition.get(CONF_WORD):
        # Its state shows one event, which may be another one. When the next with the word is, is in "next".
        now = _state_of(hass, entity)
        return now if now["state"] is None or now["state"] in UNSEEN else None
    if entity and condition.get(CONF_ATTRIBUTE):
        said = reading(hass, condition)
        said = None if said is None or said in UNSEEN else said if isinstance(said, str) else ", ".join(said)
        return {"entity": reads_of(condition), "state": None if said is None else _cut(said) or "[]"}
    if kind == RULE_IDLE:
        # Since when nobody used it. Nothing while it is in use.
        unused = use_shown(condition, state.checks[index].track, dt_util.utcnow())["since"]
        return {**_state_of(hass, entity), "unused": unused}
    if kind == RULE_ROOM and isinstance(track := state.checks[index].track, RoomTrack):
        return room_shown(hass, condition, track, dt_util.utcnow())
    if entity:
        return _state_of(hass, entity)
    if CONF_PUBLIC_HOLIDAYS in condition:
        return {"public_holiday": manager.public_holidays.on(dt_util.now().date())}
    if kind == RULE_AWAY:
        people = away_people(hass, condition)
        away = is_away([person.state for person in people])
        # The one that decides: somebody who is home, or somebody nobody knows about.
        wanted = (STATE_HOME,) if away is False else UNSEEN
        who = next((p.entity_id for p in people if away is not True and p.state in wanted), None)
        return {"away": away, "person": condition.get(CONF_PERSON) or who}
    if kind == RULE_FOLLOWS:
        other = manager.devices.get(condition.get(CONF_FOLLOWED, ""))
        if other is None:
            return None
        # During a pause what it would be, as the rule sees it.
        return {
            "device": other.device_id,
            "off_duty": other.off_duty or other.paused_off,
            "reason": other.reason or other.paused_reason,
        }
    if kind == RULE_GONE:
        target = condition.get(CONF_FOLLOWED, "")
        now = manager.others_now(state.device_id, [target])[target]
        return {"reached": target, "gone": now["gone"], "since": now["since"], "entity": now["entity"]}
    if kind == RULE_NO_ANSWER:
        answer = manager.pings.answer(condition.get(CONF_HOST, ""))
        return {"answers": answer.answers if answer and not answer.problem else None}
    if kind == RULE_TEMPLATE:
        said = manager.templates.answer(state.device_id, index)
        # Not what the template gave: only what that counts as.
        return {"true": said.true, "unseen": next(iter(said.unseen(hass)), None)} if said else None
    return None


def _cut(said: str) -> str:
    """An attribute can be a whole text: its beginning says enough."""
    return said if len(said) <= MAX_SAID_LENGTH else f"{said[: MAX_SAID_LENGTH - 1]}…"


def _state_of(hass: HomeAssistant, entity: str) -> dict[str, Any]:
    state = hass.states.get(entity)
    return {"entity": entity, "state": state.state if state else None}


def _besides(hass: HomeAssistant, manager: OffDutyManager, state: DeviceState) -> list[dict[str, Any]]:
    """What decides besides the conditions, in the order in which the manager looks at it."""
    found: list[dict[str, Any]] = []

    def add(key: str, **more: Any) -> None:
        found.append({"key": key, **more})

    if not manager._started:
        add("starting")
    if state.woken:
        add("woken", until=_iso(state.woken_until))
    override = manager.by_hand(state)
    if override:
        # A date: it is the last day. Of a wake for a while and this, the wake goes first and this comes back.
        add("holiday" if override.get("holiday") else "hand", reason=_override_reason(override))
        if (going := state.planned_now) and "planned" not in override:
            # Both have it off duty: it stays so until the last of them is over.
            add("hand", reason=_planned_until(going.end))
    if mode := manager.modes.of(state.device_id):
        add("mode", name=mode.name, does=mode.does)
    if later := next((one for one in state.planned if not one.begun), None):
        add("planned", **later.shown())
    if state.waiting_until:
        add("wait", since=_iso(state.held_since), until=_iso(state.waiting_until), reason=state.waiting_reason)
    if state.on_trial and not manager.asked(state):
        add("trial", over=trial_is_over(state.rule, dt_util.utcnow()))
    if manager.paused and not state.off_duty and state.entry_id:
        add("paused", until=_iso(manager.paused_until), reason=state.paused_reason)
    if not state.off_duty:
        pending, waits_for = manager.order.shown(state.entry_id)
        if pending or state.tries:
            answer = {"waits_answer": True} if manager.waits_answer(state) else {}
            if waits_for:
                answer = {"waits_for": [_name(hass, manager, device_id) for device_id in waits_for]}
            tries = {"tries": state.tries, "of": manager._tries_of(state), "try_at": _iso(state.try_at)}
            add("starts", at=_iso(pending), **answer, **(tries if state.tries else {"tries": 0}))
    elif early := _runs_early(manager, state):
        entry = hass.config_entries.async_get_entry(state.entry_id)
        add(
            "early",
            until=_iso(early.early_until),
            runs=entry is not None and entry.state is ConfigEntryState.LOADED,
            # Its rule may be the one of another device on the same integration.
            name=None if early is state else _name(hass, manager, early.device_id),
        )
    elif manager._started and not state.unloaded:
        add("loaded", **_loaded(hass, manager, state))
    if state.off_duty and state.early_skip and state.early_skip > dt_util.utcnow():
        add("not_early", until=_iso(state.early_skip))
    return found


def _runs_early(manager: OffDutyManager, state: DeviceState) -> DeviceState | None:
    """The device whose rule ends soon, when the integration has its early start for that."""
    if not state.early_started or state.unloaded:
        return None
    return _early([s for s in manager.devices.values() if s.entry_id == state.entry_id and not s.must_stay_on])


def _loaded(hass: HomeAssistant, manager: OffDutyManager, state: DeviceState) -> dict[str, Any]:
    """Why the integration of a device that is off duty is still loaded: the note, and which devices are why."""
    entry = hass.config_entries.async_get_entry(state.entry_id) if state.entry_id else None
    if entry is None:
        return {"note": state.note, "in_use": False, "names": [], "more": 0}
    # A device of the same integration that is in use, or else one that is off duty but keeps it loaded.
    in_use = manager.in_use(entry.entry_id)
    others = in_use or [
        s.device_id
        for s in manager.devices.values()
        if s is not state and s.entry_id == entry.entry_id and manager._mark_only(s)
    ]
    names = [_name(hass, manager, device_id) for device_id in others]
    return {
        # Without a note Off Duty meant to unload it.
        "note": state.note,
        "disabled": entry.disabled_by is not None,
        "busy": entry.entry_id in busy_entries(hass),
        "failed": entry.state is ConfigEntryState.FAILED_UNLOAD,
        "in_use": bool(in_use),
        "names": sorted(names, key=str.casefold)[:NAMED],
        "more": max(0, len(names) - NAMED),
    }


def _name(hass: HomeAssistant, manager: OffDutyManager, device_id: str) -> str:
    device = dr.async_get(hass).async_get(device_id)
    return device_name(device) if device else device_id


def _iso(value: datetime | None) -> str | None:
    return value.isoformat() if value else None
