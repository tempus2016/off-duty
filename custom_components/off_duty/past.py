"""What a rule would have done in the last 10 days, for the editor: a rule is tested before it is saved.

Nothing here changes anything. It reads what the recorder kept and works the rule out over it, with the same
functions the manager asks on every pass: `rule_says_off` for each condition with its minutes (`PowerTrack`),
`last_stands` for a state that says nothing, `combine` for the groups with "and" and "or", `wait_at` for the
wait before unloading, and `windows` for what the clock, the sun and the events of a calendar say. A condition is
looked at when its entity changed and at the moment its minutes are over. The manager does that too, but for the
last one it may be up to 15 seconds late.

Each condition says yes, no or not known at every moment. Not known is one of two things, and the bar tells them apart:

- UNKNOWN: it is not on record. The recorder has nothing that old, or Home Assistant was off. An entity that is
  unavailable is something else: then the last answer stands, as it does live.
- MAYBE: the rule depends on a condition the past does not tell. Nobody kept what a template gave, whether a
  host answered, how a switch of Off Duty stood or when a device it follows would have been off duty.

What the device really did comes from its own entities, the few that the suggestions judge it by as well: off is
all of them unavailable. While Off Duty had its integration unloaded they are always unavailable, so those hours
are left empty: they would only say that Off Duty agrees with itself.

What is left out: what somebody does by hand (a wake, a holiday, a pause, a trial), and the other devices of the
integration, which can keep it loaded. The test is about the rule.
"""

from __future__ import annotations

import asyncio
import json
import logging
import time as clock
from bisect import bisect_left, bisect_right
from collections.abc import Awaitable, Callable, Iterable
from contextlib import suppress
from dataclasses import dataclass, field
from datetime import date, datetime, time, timedelta, tzinfo
from typing import TYPE_CHECKING, Any

from homeassistant.const import ATTR_UNIT_OF_MEASUREMENT, STATE_ON, UnitOfPower
from homeassistant.core import HomeAssistant, callback
from homeassistant.helpers import device_registry as dr
from homeassistant.helpers import entity_registry as er
from homeassistant.util import dt as dt_util
from homeassistant.util.unit_conversion import PowerConverter

from .calendars import async_fetch
from .const import (
    CONF_ATTRIBUTE,
    CONF_BELOW,
    CONF_DAYS,
    CONF_END,
    CONF_ENTITY,
    CONF_MARK_ONLY,
    CONF_NEGATE,
    CONF_ON_DUTY,
    CONF_PUBLIC_HOLIDAYS,
    CONF_ROOM,
    CONF_RULE,
    CONF_START,
    DOMAIN,
    MAX_AWAY_MINUTES,
    MAX_NUMBER_MINUTES,
    MAX_WAIT,
    RULE_AWAY,
    RULE_CALENDAR,
    RULE_DATES,
    RULE_ENTITY,
    RULE_IDLE,
    RULE_NUMBER,
    RULE_PLUG_OFF,
    RULE_PLUG_POWER,
    RULE_ROOM,
    RULE_SUN_DOWN,
    RULE_TIMES,
    STATE_HOME,
)
from .devices import away_people, reading
from .idle import IN_USE, NOT_IN_USE, IdleTrack, lasts, mark_of
from .manager import unloaded_entries
from .planned import MAX_SOURCE_EVENTS, calendars_of, sunny
from .rooms import sensors_in
from .rules import (
    UNSEEN,
    Planned,
    PowerTrack,
    PublicDays,
    Said,
    attribute_says,
    combine,
    conditions,
    everything,
    is_away,
    last_stands,
    minutes_of,
    patterned,
    rule_says_off,
    to_float,
    wait_at,
    windows,
)
from .suggestions import MIN_STATE, UNAVAILABLE, Change, Span, match_times, read_history
from .sun import SunEvents, sun_events
from .timeline import CLOSE_SECONDS, OFF, ON, UNKNOWN, Runs, fold, read_runs, steps

if TYPE_CHECKING:
    from .manager import OffDutyManager

_LOGGER = logging.getLogger(__name__)

DAYS = 10
DAY = 86400
# How long before the days shown the rule is worked out from, so that minutes and a wait that began there count.
LEAD = timedelta(minutes=max(MAX_NUMBER_MINUTES, MAX_AWAY_MINUTES) + MAX_WAIT)
# One entity: the newest states. A meter that writes every second is known for a day, and the bar says so.
MAX_STATES = 100_000
# An attribute: fewer, because with each state all the attributes of that moment are read.
MAX_ATTRIBUTE_STATES = 20_000
ATTRIBUTES_AT_ONCE = 200
# All entities of the rule together.
MAX_ALL_STATES = 300_000
# The rule reads 6 entities at most, but "everybody is away" reads every person.
MAX_ENTITIES = 30
# The devices of the integration whose Off Duty sensor says when it was unloaded.
MAX_SIBLINGS = 20
MAX_SEGMENTS = 150
# How long somebody waits for the answer, in seconds.
LIMIT = 30
CALENDAR_LIMIT = 10
# The height of the sun is looked at this often, in seconds: what Home Assistant's own sun does by day.
SUN_STEP = 240
# On for less than this in a period of the rule still counts as off: a device is seen to be gone a bit late.
GRACE = 300
# How the note of a device begins whose integration runs before the end of its rule: see the manager.
RUNNING_EARLY = "Running early"

MAYBE = 3

BUSY = "busy"
TOO_SLOW = "too_slow"
NO_RECORDER = "no_recorder"
HISTORY_FAILED = "history_failed"
_SAID = {
    BUSY: "Another test is still running",
    TOO_SLOW: "That took too long",
    NO_RECORDER: "The recorder is not running",
    HISTORY_FAILED: "The history could not be read. The Home Assistant log says why.",
}

# The kinds the recorder tells about, by the state of an entity.
_RECORDED = (RULE_PLUG_OFF, RULE_PLUG_POWER, RULE_ENTITY, RULE_NUMBER, RULE_IDLE)
# And the ones that are worked out from the clock, the sun and a calendar.
_WORKED_OUT = (RULE_TIMES, RULE_DATES, RULE_SUN_DOWN, RULE_CALENDAR)

type Answers = list[tuple[float, Any]]
# (at, state): a state, the states of several persons, or None for "not on record".
type Points = list[tuple[float, Any]]
# What a condition reads: an entity, or an entity and the name of its attribute.
type Source = str | tuple[str, str]


class PastError(Exception):
    """There is no answer. `code` says why."""

    def __init__(self, code: str) -> None:
        super().__init__(_SAID[code])
        self.code = code


class Deadline:
    """Ends work that takes too long. Looked at now and then: a thread cannot be stopped from outside."""

    def __init__(self, seconds: float) -> None:
        self._until = clock.monotonic() + seconds
        self._count = 0

    def left(self) -> float:
        return max(0.0, self._until - clock.monotonic())

    def look(self) -> None:
        if not self.left():
            raise PastError(TOO_SLOW)

    def tick(self) -> None:
        self._count += 1
        if not self._count % 2048:
            self.look()


@dataclass
class Question:
    """Everything a test needs from Home Assistant, taken in the event loop. The rest is done in a thread."""

    rule: dict
    now: datetime
    days: int
    zone: tzinfo
    boot_delay: float
    # Of each condition and exception, the entities it reads. None for one the past does not tell.
    reads: list[list[Source] | None]
    # What each of those entities says now, and since when. None for one that is not there.
    current: dict[Source, tuple[float, Said] | None] = field(default_factory=dict)
    # What a reading of a power sensor is in W.
    watts: dict[str, float] = field(default_factory=dict)
    sun: SunEvents = field(default_factory=lambda: ([], []))
    planned: Planned = field(default_factory=dict)
    # The height of the sun at a moment, for a rule that goes by it.
    height: Callable[[datetime], float] | None = None
    # Which days were public holidays, as far as that is known.
    public: PublicDays | None = None
    # The entities the device is judged by, and when Off Duty had its integration unloaded: what its log says
    # (the end is None for one without a line for that), and the sensors that say it.
    own: list[str] = field(default_factory=list)
    unloaded: list[Span] = field(default_factory=list)
    sensors: list[str] = field(default_factory=list)

    @property
    def start(self) -> float:
        return (self.now - timedelta(days=self.days)).timestamp()

    @property
    def begin(self) -> datetime:
        """From when the rule is worked out. What nobody used for 100 hours takes so much more to look at."""
        unused = [
            lasts(condition)
            for condition in everything(self.rule)
            if condition.get(CONF_RULE) in (RULE_IDLE, RULE_ROOM)
        ]
        return self.now - timedelta(days=self.days) - LEAD - max(unused, default=timedelta(0))


# ---------------------------------------------------------------------- pure


def merged(series: list[Answers], judge: Callable[[tuple], Any], deadline: Deadline | None = None) -> Answers:
    """One series from several: what `judge` makes of their values, at every moment one of them changes."""
    ats = sorted({at for one in series for at, _ in one})
    places = [0] * len(series)
    now: list[Any] = [None] * len(series)
    found: Answers = []
    for at in ats:
        if deadline:
            deadline.tick()
        for index, one in enumerate(series):
            place = places[index]
            while place < len(one) and one[place][0] <= at:
                now[index] = one[place][1]
                place += 1
            places[index] = place
        value = judge(tuple(now))
        if not found or found[-1][1] != value:
            found.append((at, value))
    return found


def spans_of(series: Answers, value: Any, end: float) -> list[tuple[float, float]]:
    """The stretches in which a series has this value."""
    ends = [*(at for at, _ in series[1:]), end]
    return [(at, last) for (at, said), last in zip(series, ends, strict=True) if said == value and last > at]


def series_of(spans: Iterable[tuple[float, float]], begin: float) -> Answers:
    """The other way round: True in these stretches, and False outside them. They do not overlap."""
    found: Answers = [(begin, False)]
    for low, high in spans:
        if found[-1][0] == low:
            found.pop()
        found += [(low, True), (high, False)]
    return found


def cut(series: Answers, start: float, end: float) -> Answers:
    """The series from `start` up to `end`."""
    ats = [at for at, _ in series]
    first = bisect_right(ats, start) - 1
    return [(start, series[first][1] if first >= 0 else None), *series[first + 1 : bisect_left(ats, end)]]


def replay(condition: dict, points: Points, begin: datetime, now: datetime, deadline: Deadline) -> Answers:
    """What a condition that goes by an entity said from `begin` to `now`: True, False or None for not known.

    While the minutes of the condition count and nobody knows whether they had begun before the record did, the
    answer is not known. It is once the condition said yes, or its entity said something that is a no.
    """
    people = condition.get(CONF_RULE) == RULE_AWAY
    lasts = timedelta(minutes=minutes_of(condition))
    track = PowerTrack()
    found: Answers = [(begin.timestamp(), None)]
    known = False

    def look(moment: datetime, state: Any) -> bool:
        """Whether the condition itself holds: its minutes are over. What it says is the opposite when turned round."""
        nonlocal known
        off = rule_says_off(
            condition,
            entity_state=None if people else state,
            sun_state=None,
            switch_on=False,
            local=moment,
            now=moment,
            track=track,
            people=state if people else None,
        )[0]
        says = is_away(state) if people else condition.get(CONF_RULE) != RULE_PLUG_POWER or to_float(state)
        holds = off is not bool(condition.get(CONF_NEGATE))
        known = known or holds or (says is not None and track.below_since is None)
        answer = off if known else None
        if found[-1][1] != answer:
            found.append((moment.timestamp(), answer))
        return holds

    for index, (at, state) in enumerate(points):
        deadline.tick()
        # Somebody who is home is enough for a no, whatever is known about the others.
        if state is None or (people and None in state and STATE_HOME not in state):
            known, track.below_since = False, None
            if found[-1][1] is not None:
                found.append((at, None))
            continue
        if not people and last_stands(condition, state):
            continue
        moment = dt_util.utc_from_timestamp(at)
        if look(moment, state) or track.below_since is None:
            continue
        # Its minutes are over before anything else changes: that is a moment of its own.
        due = track.below_since + lasts
        until = dt_util.utc_from_timestamp(points[index + 1][0]) if index + 1 < len(points) else now
        if moment < due < until:
            look(due, state)
    return found


def with_gaps(points: Points, runs: Runs | None) -> Points:
    """The states of an entity, unavailable while Home Assistant was off: nobody saw then whether it was used.

    After a crash the recorder does not know when that was, and this neither.
    """
    gaps = [
        (end, begin)
        for (_, end), (begin, _) in zip(runs or [], (runs or [])[1:], strict=False)
        if end is not None and begin > end
    ]
    found: Points = []
    place, said = 0, None
    for end, begin in gaps:
        while place < len(points) and points[place][0] < end:
            found.append(points[place])
            said = points[place][1]
            place += 1
        if said is None:
            continue
        found.append((end, UNAVAILABLE))
        # The recorder has the state again after that, but only a new one is in the points.
        if place == len(points) or points[place][0] > begin:
            found.append((begin, said))
    return found + points[place:]


def mark_of_room(states: tuple) -> str:
    """What the sensors of a room say together, as the mark of an idle count. See rooms.py."""
    if STATE_ON in states:
        return IN_USE
    return "" if any(state is None or state in UNSEEN for state in states) else NOT_IN_USE


def replay_idle(
    condition: dict, points: Points, begin: datetime, now: datetime, deadline: Deadline, marked: bool = False
) -> Answers:
    """As `replay`, for a condition that waits for an entity nobody uses. The count is the one of the manager.

    It begins at the first state on record. How long the entity was that before nobody knows, so until the time is over
    or somebody used it, the answer is not known. `marked`: the points are marks already, those of a room.
    """
    track, wait = IdleTrack(), lasts(condition)
    low = begin.timestamp()
    found: Answers = [(low, None)]
    known = False

    def note(at: float, answer: bool | None) -> None:
        at = max(at, low)
        if found[-1][0] == at:
            found.pop()
        if not found or found[-1][1] != answer:
            found.append((at, answer))

    for index, (at, state) in enumerate(points):
        deadline.tick()
        moment = dt_util.utc_from_timestamp(at)
        before = track.mark
        track.look(state if marked else mark_of(condition, state), moment, moment)
        if not track.mark or track.away:
            continue  # the last answer stands
        known = known or track.below_since is None or (bool(before) and before != track.mark)
        holds = track.counted(moment) >= wait
        note(at, holds if known or holds else None)
        if holds or track.below_since is None:
            continue
        due = track.below_since + wait
        until = dt_util.utc_from_timestamp(points[index + 1][0]) if index + 1 < len(points) else now
        if due < until:
            note(due.timestamp(), True)
    return found


def points_of(changes: list[Change], current: tuple[float, Said] | None) -> Points:
    """The states of an entity, oldest first, and the one it has now. The recorder writes some seconds late."""
    found: Points = [(change.at, change.state) for change in changes if current is None or change.at < current[0]]
    if current and (not found or found[-1][1] != current[1]):
        found.append(current)
    return found


def _sun_heights(question: Question, condition: dict, deadline: Deadline) -> Answers:
    """When the sun was lower than the condition asks."""
    found: Answers = []
    at = question.begin
    while at < question.now:
        deadline.tick()
        off = rule_says_off(
            condition,
            entity_state=None,
            sun_state=None,
            switch_on=False,
            local=at,
            now=at,
            track=PowerTrack(),
            sun_elevation=question.height(at),
        )[0]
        if not found or found[-1][1] != off:
            found.append((at.timestamp(), off))
        at += timedelta(seconds=SUN_STEP)
    return found


def _worked_out(question: Question, condition: dict, deadline: Deadline) -> Answers | None:
    """What the clock, the sun or a calendar made of a condition. None for a calendar that was not read.

    A day nobody knows of whether it was a public holiday is counted both ways: where that makes a difference, the
    answer is not known.
    """
    public, begin = question.public, question.begin

    def said(untold: bool) -> Answers | None:
        def days(day: date) -> bool:
            known = public(day)
            return untold if known is None else known

        known = windows(
            condition, begin, question.now, question.zone, question.sun, question.planned, public=public and days
        )
        if known is None:
            return None
        return series_of(((low.timestamp(), high.timestamp()) for low, high in known[0]), begin.timestamp())

    usual = said(False)
    if usual is None or not public or CONF_PUBLIC_HOLIDAYS not in condition:
        return usual
    return merged([usual, said(True)], lambda answers: answers[0] if answers[0] == answers[1] else None, deadline)


def answers_of(
    question: Question, history: dict[Source, list[Change]], deadline: Deadline, runs: Runs | None = None
) -> list[Answers | None]:
    """What each condition and exception of the rule said, or None for one the past does not tell."""
    found: list[Answers | None] = []
    for condition, reads in zip(everything(question.rule), question.reads, strict=True):
        kind = condition.get(CONF_RULE)
        if reads is None:
            found.append(None)
        elif kind == RULE_SUN_DOWN and CONF_BELOW in condition:
            found.append(_sun_heights(question, condition, deadline))
        elif kind in _WORKED_OUT:
            found.append(_worked_out(question, condition, deadline))
        elif kind == RULE_IDLE:
            points = with_gaps(points_of(history.get(reads[0], []), question.current.get(reads[0])), runs)
            found.append(replay_idle(condition, points, question.begin, question.now, deadline))
        elif kind == RULE_ROOM:
            series = [with_gaps(points_of(history.get(s, []), question.current.get(s)), runs) for s in reads]
            points = merged(series, mark_of_room, deadline)
            found.append(replay_idle(condition, points, question.begin, question.now, deadline, marked=True))
        elif isinstance(reads[0], tuple) and all(change.state == UNAVAILABLE for change in history.get(reads[0], [])):
            # Home Assistant leaves some attributes out of its records, and all of them when they are very long.
            found.append(None)
        else:
            series = [points_of(history.get(entity, []), question.current.get(entity)) for entity in reads]
            if kind == RULE_PLUG_POWER and (factor := question.watts.get(reads[0], 1)) != 1:
                series = [
                    [(at, state if (value := to_float(state)) is None else str(value * factor)) for at, state in one]
                    for one in series
                ]
            points = merged(series, list, deadline) if kind == RULE_AWAY else series[0]
            found.append(replay(condition, points, question.begin, question.now, deadline))
    return found


def lane(question: Question, answers: list[Answers | None], deadline: Deadline) -> Answers:
    """The bar of the rule from the answers of its conditions: ON, OFF, MAYBE or UNKNOWN, its wait included.

    What is not known is counted both ways. When it makes no difference, the rule is known all the same.
    """
    rule, now = question.rule, question.now.timestamp()

    def waited(low: float) -> float:
        return low + wait_at(rule, dt_util.utc_from_timestamp(low), question.zone).total_seconds()

    told = [answer is not None for answer in answers]
    series = [answer if answer is not None else [(question.begin.timestamp(), None)] for answer in answers]

    def holds(untold: bool, unseen: bool) -> Answers:
        said: dict[tuple, bool] = {}

        def judge(values: tuple) -> bool:
            if values not in said:
                filled = [
                    value if value is not None else unseen if tells else untold
                    for value, tells in zip(values, told, strict=True)
                ]
                said[values] = combine(rule, [(off, "") for off in filled])[0]
            return said[values]

        # A stretch that is over before the wait is, never has the device off duty.
        spans = spans_of(merged(series, judge, deadline), True, now)
        begun = ((waited(low), high) for low, high in spans)
        return series_of(((low, high) for low, high in begun if low < high), question.begin.timestamp())

    def kind(values: tuple) -> int:
        no, no_unseen, yes, yes_unseen = values
        if no != no_unseen or yes != yes_unseen:
            return UNKNOWN
        # With another wait at some hours, one that began sooner can end later: then that is not known either.
        return OFF if no and yes else MAYBE if no or yes else ON

    sure = [holds(False, unseen) for unseen in (False, True)]
    could = sure if all(told) else [holds(True, unseen) for unseen in (False, True)]
    return cut(merged([*sure, *could], kind, deadline), question.start, now)


def device_lane(question: Question, history: dict[str, list[Change]], runs: Runs | None) -> Answers:
    """Whether the device was really off: all of its entities unavailable. None for not known."""
    start, now = question.start, question.now.timestamp()

    def gone(state: str) -> str:
        return "on" if state == UNAVAILABLE else "off"

    said = []
    for entity in question.own:
        current = question.current.get(entity)
        said.append(
            steps(
                [Change(change.at, gone(change.state), None) for change in history.get(entity, [])],
                (current[0], gone(current[1])) if current else None,
                runs,
                start,
                now,
            )
        )
    if not said:
        return [(start, None)]
    return merged(said, lambda values: False if False in values else None if None in values else True)


def unloaded_lane(question: Question, sensors: dict[str, list[tuple[float, bool]]], real: Answers) -> Answers:
    """When Off Duty had the integration unloaded: what its sensors say, and what its log says."""
    start, now = question.start, question.now.timestamp()
    said: list[Answers] = [[(start, False)]]
    for changes in sensors.values():
        if changes:
            said.append([(min(start, changes[0][0]), False), *changes])
    # A line without an end: nobody knows until the device was seen again.
    seen = [at for at, off in real if off is False]
    for span in question.unloaded:
        end = span.end if span.end is not None else next((at for at in seen if at > span.start), now)
        if end > span.start:
            said.append(series_of([(span.start, end)], min(start, span.start)))
    return cut(merged(said, any), start, now)


@dataclass(frozen=True)
class Score:
    """How well a rule fits what the device did."""

    total: int  # the periods in which the rule had it off duty
    right: int
    wrong: int  # it was still on
    missed: int  # times it was off while the rule had it on duty

    @property
    def untold(self) -> int:
        return self.total - self.right - self.wrong

    @property
    def judged(self) -> int:
        return self.right + self.wrong

    def better_than(self, other: Score) -> bool:
        """More of its periods right, or as many and fewer outages it says nothing about."""
        mine, theirs = self.right * other.judged, other.right * self.judged
        return bool(self.right) and (mine > theirs or (mine == theirs and self.missed < other.missed))


def score(rule_lane: Answers, real: Answers, now: float, boot_delay: float, deadline: Deadline) -> Score:
    """Hold the periods of the rule against what the device did."""
    both = merged([rule_lane, real], lambda values: values, deadline)
    ends = [*(at for at, _ in both[1:]), now]
    total = right = wrong = 0
    periods = spans_of(rule_lane, OFF, now)
    place = 0
    for low, high in periods:
        lasted = high - low
        spent = {True: 0.0, False: 0.0, None: 0.0}
        while place < len(both) and both[place][0] < high:
            if both[place][0] >= low:
                spent[both[place][1][1]] += ends[place] - both[place][0]
            place += 1
        if high == now and lasted < 2 * GRACE:
            continue  # it has only just begun
        total += 1
        if spent[False] > min(GRACE, lasted / 2):
            wrong += 1
        elif spent[None] <= max(GRACE, lasted / 10):
            right += 1
    # The integration is only set up after the boot delay: off for that long after the rule is no surprise.
    over = {high for _, high in periods}
    late = [
        (low + boot_delay if low in over else low, high)
        for low, high in ((at, end) for (at, value), end in zip(both, ends, strict=True) if value == (ON, True))
    ]
    outages = [low for low, _ in spans_of(real, True, now)]
    missed = {bisect_right(outages, low) for low, high in late if high - low >= MIN_STATE}
    return Score(total, right, wrong, len(missed))


def better_times(question: Question, real: Answers, old: Score, deadline: Deadline) -> dict[str, Any] | None:
    """Times that fit better, for a rule that is one time of day. They are only shown: nothing is saved."""
    rule, now = question.rule, question.now.timestamp()
    members = everything(rule)
    # With an exception, other times would be a guess about both.
    if len(members) != 1 or members[0].get(CONF_RULE) != RULE_TIMES:
        return None
    # Nor for hours on duty, or times that are not the same every week: a habit is looked for in every week.
    if members[0].get(CONF_ON_DUTY) or patterned(members[0]):
        return None
    ends = [*(at for at, _ in real[1:]), None]
    # Only outages that begin and end on record: of the others nobody knows the times.
    down = [
        Span(at, end)
        for index, ((at, off), end) in enumerate(zip(real, ends, strict=True))
        if off and index and real[index - 1][1] is False and (end is None or real[index + 1][1] is False)
    ]
    if (habit := match_times(down, now, question.zone)) is None:
        return None
    new = {key: value for key, value in rule.items() if key != CONF_DAYS}
    new |= {CONF_START: habit.start, CONF_END: habit.end} | ({CONF_DAYS: habit.days} if habit.days else {})
    other = Question(new, question.now, question.days, question.zone, question.boot_delay, [[]])
    found = score(lane(other, answers_of(other, {}, deadline), deadline), real, now, question.boot_delay, deadline)
    if not found.better_than(old):
        return None
    return {
        "start": habit.start,
        "end": habit.end,
        "weekdays": habit.days,
        "total": found.judged,
        "right": found.right,
    }


def result(
    question: Question,
    history: dict[Source, list[Change]],
    mine: dict[str, list[Change]],
    sensors: dict[str, list[tuple[float, bool]]],
    runs: Runs | None,
    deadline: Deadline,
) -> dict[str, Any]:
    """The two bars and the numbers, as the panel gets them. `mine` is the history of the device's own entities."""
    start, now = question.start, question.now.timestamp()
    answers = answers_of(question, history, deadline, runs)
    rule_lane = lane(question, answers, deadline)
    seen = device_lane(question, mine, runs)
    unloaded = unloaded_lane(question, sensors, seen)
    real = merged([seen, unloaded], lambda values: None if values[1] else values[0], deadline)
    found = score(rule_lane, real, now, question.boot_delay, deadline)
    # Home Assistant was off: the rule did nothing then. The periods above are not cut in two by it.
    gaps = [
        (max(end, start), begin)
        for (_, end), (begin, _) in zip(runs or [], (runs or [])[1:], strict=False)
        if end is not None and begin - end >= CLOSE_SECONDS and begin > start
    ]
    off = series_of(gaps, min([start, *(low for low, _ in gaps)]))
    shown = cut(merged([rule_lane, off], lambda values: UNKNOWN if values[1] else values[0], deadline), start, now)

    def drawn(series: Answers) -> list[list[int]]:
        return [[int(at - start), kind] for at, kind in fold(series, now, MAX_SEGMENTS)[0]]

    def seconds(series: Answers, values: tuple) -> int:
        return round(sum(high - low for value in values for low, high in spans_of(series, value, now)))

    kinds = {True: OFF, False: ON, None: UNKNOWN}
    today = question.now.astimezone(question.zone).date()
    midnights = (
        datetime.combine(today - timedelta(days=back), time(0), tzinfo=question.zone).timestamp()
        for back in range(question.days)
    )
    return {
        "start": int(start),
        "now": int(now - start),
        "days": question.days,
        "midnights": sorted(int(at - start) for at in midnights if at > start),
        "rule": drawn(shown),
        "real": drawn([(at, kinds[value]) for at, value in real]),
        "total": found.total,
        "right": found.right,
        "wrong": found.wrong,
        "missed": found.missed,
        "untold": found.untold,
        # In seconds. Of the device, and of the rule when it could be told.
        "known": seconds(real, (True, False)),
        "off": seconds(real, (True,)),
        "unloaded": seconds(unloaded, (True,)),
        "rule_known": seconds(shown, (ON, OFF, MAYBE)),
        "not_told": list(
            dict.fromkeys(
                condition.get(CONF_RULE)
                for condition, answer in zip(everything(question.rule), answers, strict=True)
                if answer is None
            )
        ),
        "better": better_times(question, real, found, deadline),
    }


# ---------------------------------------------------------------------- the recorder


def read_newest(hass: Any, entities: list[str], begin: float, deadline: Deadline) -> dict[str, list[Change]]:
    """The states of these entities since `begin`, with the last one from before it, oldest first.

    Not `read_history`: that lets the database go through all there is of an entity, and a rule can be about any
    entity. Here the newest MAX_STATES are read and what is older is not known.
    """
    from homeassistant.components.recorder.db_schema import States, StatesMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import select

    history: dict[str, list[Change]] = {}
    left = MAX_ALL_STATES
    with session_scope(hass=hass, read_only=True) as session:
        for entity in entities:
            deadline.look()
            rows = (
                select(States.last_updated_ts, States.state)
                .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
                .where(StatesMeta.entity_id == entity, States.state.is_not(None))
                .order_by(States.last_updated_ts.desc())
            )
            most = min(MAX_STATES, left)
            found = session.execute(rows.where(States.last_updated_ts >= begin).limit(most)).all() if most else []
            left -= len(found)
            if len(found) < most:
                found += session.execute(rows.where(States.last_updated_ts < begin).limit(1)).all()
            changes: list[Change] = []
            for at, state in reversed(found):
                deadline.tick()
                if not changes or changes[-1].state != state:
                    changes.append(Change(at, state, changes[-1].state if changes else None))
            history[entity] = changes
    return history


def read_attribute(hass: Any, source: tuple[str, str], begin: float, most: int, deadline: Deadline) -> list[Change]:
    """What an attribute said since `begin`, as `read_newest` reads a state: "unavailable" while it was not there.

    Many rows share one text with all the attributes of that moment: each is read once, and only the value is kept.
    """
    from homeassistant.components.recorder.db_schema import StateAttributes, States, StatesMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import select

    entity, attribute = source
    rows = (
        select(States.last_updated_ts, States.state, States.attributes_id)
        .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
        .where(StatesMeta.entity_id == entity, States.state.is_not(None))
        .order_by(States.last_updated_ts.desc())
    )
    with session_scope(hass=hass, read_only=True) as session:
        found = session.execute(rows.where(States.last_updated_ts >= begin).limit(most)).all() if most else []
        if len(found) < most:
            found += session.execute(rows.where(States.last_updated_ts < begin).limit(1)).all()
        ids = list({row[2] for row in found if row[2] is not None and row[1] not in UNSEEN})
        said: dict[int, Said] = {}
        for first in range(0, len(ids), ATTRIBUTES_AT_ONCE):
            deadline.look()
            some = ids[first : first + ATTRIBUTES_AT_ONCE]
            texts = select(StateAttributes.attributes_id, StateAttributes.shared_attrs)
            for number, text in session.execute(texts.where(StateAttributes.attributes_id.in_(some))):
                deadline.tick()
                with suppress(ValueError, AttributeError):
                    said[number] = attribute_says(json.loads(text or "{}").get(attribute))
    changes: list[Change] = []
    for at, _, number in reversed(found):
        deadline.tick()
        now = said.get(number, UNAVAILABLE)
        if not changes or changes[-1].state != now:
            changes.append(Change(at, now, changes[-1].state if changes else None))
    return changes


def read_unloaded(hass: Any, sensors: list[str], start: float, deadline: Deadline) -> dict[str, list]:
    """When Off Duty's sensors said that the integration of their device was unloaded."""
    from homeassistant.components.recorder.db_schema import StateAttributes, States, StatesMeta
    from homeassistant.helpers.recorder import session_scope
    from sqlalchemy import select

    found: dict[str, list[tuple[float, bool]]] = {}
    with session_scope(hass=hass, read_only=True) as session:
        for entity in sensors:
            deadline.look()
            rows = (
                select(States.last_updated_ts, States.state, StateAttributes.shared_attrs)
                .join(StatesMeta, StatesMeta.metadata_id == States.metadata_id)
                .outerjoin(StateAttributes, StateAttributes.attributes_id == States.attributes_id)
                .where(StatesMeta.entity_id == entity)
                .order_by(States.last_updated_ts.desc())
            )
            newest = session.execute(rows.where(States.last_updated_ts >= start).limit(MAX_STATES // 10)).all()
            newest += session.execute(rows.where(States.last_updated_ts < start).limit(1)).all()
            changes: list[tuple[float, bool]] = []
            for at, state, attributes in reversed(newest):
                deadline.tick()
                try:
                    about = json.loads(attributes or "{}")
                    # Started before the end of its rule: seen in those minutes because Off Duty wanted that,
                    # so it says as little about the rule as the hours before.
                    early = str(about.get("note")).startswith(RUNNING_EARLY)
                    said = early or about.get("unloaded")
                except (ValueError, AttributeError):
                    continue
                if state is None:
                    said = False  # the sensor was taken away: the device is not watched any more
                # Off Duty itself was being reloaded: what it said before stands.
                if said is not None and (not changes or changes[-1][1] != said):
                    changes.append((at, bool(said)))
            found[entity] = changes
    return found


def look(hass: Any, question: Question, deadline: Deadline) -> dict[str, Any]:
    """The whole test. Runs in the recorder's executor."""
    sources = list(dict.fromkeys(source for reads in question.reads for source in reads or []))
    begin = question.begin.timestamp()
    history: dict[Source, list[Change]] = dict(
        read_newest(hass, [source for source in sources if isinstance(source, str)], begin, deadline)
    )
    for source in sources:
        if isinstance(source, tuple):
            deadline.look()
            history[source] = read_attribute(hass, source, begin, MAX_ATTRIBUTE_STATES, deadline)
    deadline.look()
    mine = read_history(hass, question.own, [], question.start, unknown=True) if question.own else {}
    sensors = read_unloaded(hass, question.sensors, question.start, deadline)
    runs = read_runs(hass)
    deadline.look()
    return result(question, history, mine, sensors, runs, deadline)


# ---------------------------------------------------------------------- Home Assistant


async def _async_ask(hass: HomeAssistant, manager: OffDutyManager, device_id: str, rule: dict, days: int) -> Question:
    """Take what the test needs from Home Assistant. Everything it reads is read here, and nothing is written."""
    now = dt_util.utcnow()
    delay = 0 if rule.get(CONF_MARK_ONLY) else manager.delay_of(device_id, rule)
    question = Question(rule, now, days, dt_util.get_default_time_zone(), delay, [])
    question.public = manager.public_holidays.days
    entities: set[Source] = set()
    for condition in everything(rule):
        kind = condition.get(CONF_RULE)
        reads: list[Source] | None = None
        if kind in _RECORDED:
            entity, attribute = condition[CONF_ENTITY], condition.get(CONF_ATTRIBUTE)
            reads = [(entity, attribute) if attribute else entity]
            if attribute:
                # Since when it says that is not kept, only when anything about the entity last changed.
                state = hass.states.get(entity)
                question.current[entity, attribute] = (
                    (state.last_updated_timestamp, reading(hass, condition)) if state else None
                )
        elif kind == RULE_AWAY:
            reads = [person.entity_id for person in away_people(hass, condition)]
            if not reads or len(entities.union(reads)) > MAX_ENTITIES:
                reads = None
        elif kind == RULE_ROOM:
            # The sensors that count now: which ones the room had then, nobody kept.
            reads = list(sensors_in(hass, device_id, condition[CONF_ROOM]))
            if not reads or len(entities.union(reads)) > MAX_ENTITIES:
                reads = None
        elif kind in _WORKED_OUT:
            reads = []
        question.reads.append(reads)
        entities.update(reads or [])
        if kind == RULE_SUN_DOWN and CONF_BELOW in condition and question.height is None:
            question.height = _sun_height(hass)
    if sunny(rule):
        question.sun = sun_events(hass, now, back=(now - question.begin).days + 3)

    question.own = list(manager.scanner.judged_by(device_id))
    for entity in {entity for entity in entities if isinstance(entity, str)}.union(question.own):
        state = hass.states.get(entity)
        question.current[entity] = (state.last_changed_timestamp, state.state) if state else None
        unit = state.attributes.get(ATTR_UNIT_OF_MEASUREMENT) if state else None
        if unit in PowerConverter.VALID_UNITS:
            question.watts[entity] = PowerConverter.convert(1, unit, UnitOfPower.WATT)
    _note_unloaded(hass, manager, device_id, question)

    async def events(entity: str) -> None:
        try:
            async with asyncio.timeout(CALENDAR_LIMIT):
                found = await async_fetch(hass, entity, question.begin, now)
        except Exception as err:  # noqa: BLE001 - whatever a calendar raises: the result says it was left out
            _LOGGER.debug("Could not read the events of %s: %s", entity, err)
            return
        if len(found) <= MAX_SOURCE_EVENTS:
            question.planned[entity] = found

    await asyncio.gather(*(events(entity) for entity in sorted(calendars_of(rule))))
    return question


@callback
def _sun_height(hass: HomeAssistant) -> Callable[[datetime], float]:
    """How high the sun stood, worked out as Home Assistant's own sun does."""
    from astral import sun  # noqa: PLC0415
    from homeassistant.helpers.sun import get_astral_observer  # noqa: PLC0415

    observer = get_astral_observer(hass)
    return lambda at: round(sun.elevation(observer, at), 2)


@callback
def _note_unloaded(hass: HomeAssistant, manager: OffDutyManager, device_id: str, question: Question) -> None:
    """Where it says when Off Duty had the integration of this device unloaded, also for one of its other devices."""
    device = dr.async_get(hass).async_get(device_id)
    if device is None or not device.config_entry_id:
        return
    ids = [state.device_id for state in manager.devices.values() if state.entry_id == device.config_entry_id]
    registry = er.async_get(hass)
    sensors = (registry.async_get_entity_id("binary_sensor", DOMAIN, f"{one}_off_duty") for one in ids[:MAX_SIBLINGS])
    question.sensors = [sensor for sensor in sensors if sensor]
    # The log goes back further than a sensor that is new, and it knows a device that had a rule before.
    began: dict[str, float] = {}
    for line in manager.log:
        about = line.get("device_id")
        at = dt_util.parse_datetime(str(line.get("at")))
        if at is None or (about != device_id and about not in ids):
            continue
        if line.get("action") == "unloaded":
            began.setdefault(about, at.timestamp())
        elif about in began and line.get("action") in ("set_up", "set_up_failed", "not_started"):
            question.unloaded.append(Span(began.pop(about), at.timestamp()))
    question.unloaded += [Span(at, None) for at in began.values()]
    # And right now. Off Duty keeps this one through its own reload.
    if since := unloaded_entries(hass).get(device.config_entry_id, {}).get("since"):
        question.unloaded.append(Span(since.timestamp(), question.now.timestamp()))


async def async_alone[T](hass: HomeAssistant, name: str, prepare: Callable[[], Awaitable[Callable[[], T]]]) -> T:
    """Do long work in a thread, one of its name at a time for the whole house. `prepare` gives the work.

    Work that took too long goes on in its thread until it notices (`Deadline`), and counts until then.
    """
    data = hass.data.setdefault(DOMAIN, {})
    if data.get(name):
        raise PastError(BUSY)
    data[name] = True

    try:
        work = await prepare()

        def alone() -> T:
            try:
                return work()
            finally:
                data[name] = False

        job = hass.async_add_executor_job(alone)
    except BaseException:
        data[name] = False
        raise
    return await job


def can_tell(rule: dict) -> bool:
    """Whether the past says anything about this rule. Not for one of which it only knows the exceptions."""
    return any(c.get(CONF_RULE) in (*_RECORDED, *_WORKED_OUT, RULE_AWAY, RULE_ROOM) for c in conditions(rule))


async def async_test(
    hass: HomeAssistant, manager: OffDutyManager, who: Any, device_id: str, rule: dict
) -> dict[str, Any] | None:
    """Work out what this rule would have done. None for a rule the past says nothing about.

    `who` asks, the connection: it can have one test at a time. A test that took too long goes on in its thread
    until it notices, and counts until then.
    """
    if not can_tell(rule):
        return None
    if "recorder" not in hass.config.components:
        raise PastError(NO_RECORDER)
    running: set[Any] = hass.data.setdefault(DOMAIN, {}).setdefault("past", set())
    if who in running:
        raise PastError(BUSY)
    from homeassistant.helpers.recorder import get_instance  # noqa: PLC0415

    recorder = get_instance(hass)
    running.add(who)
    job: asyncio.Future[dict[str, Any]] | None = None

    @callback
    def over(done: asyncio.Future[dict[str, Any]]) -> None:
        running.discard(who)
        if not done.cancelled():
            done.exception()  # looked at: nobody may be waiting for it any more

    try:
        deadline = Deadline(LIMIT)
        question = await _async_ask(hass, manager, device_id, rule, max(1, min(DAYS, recorder.keep_days)))
        job = recorder.async_add_executor_job(look, hass, question, deadline)
        job.add_done_callback(over)
        async with asyncio.timeout(deadline.left()):
            return await asyncio.shield(job)
    except TimeoutError as err:
        raise PastError(TOO_SLOW) from err
    except PastError:
        raise
    except Exception as err:
        _LOGGER.warning("Could not read the history to test a rule: %s", err)
        raise PastError(HISTORY_FAILED) from err
    finally:
        if job is None:
            running.discard(who)
